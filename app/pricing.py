"""Fiyatlama motoru: likidite hedefini tutturan, en yüksek net faiz katkılı faiz seti."""
import sqlite3
from dataclasses import dataclass

import numpy as np

from . import config
from .model import RenewalModel, fit_all


class TargetUnreachable(Exception):
    def __init__(self, max_pct: float):
        self.max_pct = max_pct
        super().__init__(f"Bu sınırlarla en fazla %{max_pct:.1f} yenileme mümkün".replace('.', ','))


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    tenor: int
    amount: float        # önümüzdeki hafta vadesi dolan, mn TL
    current_rate: float
    market_rate: float
    model: RenewalModel


def load_products(conn: sqlite3.Connection) -> list[Product]:
    models = fit_all(conn)
    rows = conn.execute(
        """SELECT p.id, p.name, p.tenor_days, u.amount_mn, l.our_rate, l.market_rate
           FROM products p JOIN upcoming_maturities u ON u.product_id = p.id
           JOIN v_latest l ON l.product_id = p.id ORDER BY p.segment, p.tenor_days"""
    ).fetchall()
    return [Product(*r, models[r["id"]]) for r in rows]


def unit_margin(tenor: int, rate, shock: float = 0.0):
    """1 TL mevduatın yıllık net katkısı, puan.

    Mevduatın zorunlu karşılık kadarı TCMB'de durur, kalanı FTP'den değerlenir.
    """
    reserve = config.RESERVE_RATIO[tenor]
    ftp = config.POLICY_RATE + config.FTP_SPREAD[tenor] + shock
    return (1 - reserve) * ftp + reserve * (config.RESERVE_REMUNERATION + shock) - rate


def evaluate(p: Product, rate, shock: float = 0.0):
    """Verilen faizde (yenilenen mn TL, yıllıklandırılmış net faiz katkısı mn TL)."""
    volume = p.amount * p.model.predict(np.asarray(rate) - (p.market_rate + shock))
    return volume, volume * unit_margin(p.tenor, np.asarray(rate), shock) / 100


def candidate_rates(p: Product, max_change: float) -> np.ndarray:
    """Mevcut faizin çevresinde 25 bp'lik adımlar. Modeli güvenilmez ürün sabit kalır."""
    if not p.model.reliable:
        return np.array([p.current_rate])
    n = int(round(max_change / config.RATE_STEP))
    return p.current_rate + np.arange(-n, n + 1) * config.RATE_STEP


def optimize(products: list[Product], target_pct: float, max_change: float, shock: float = 0.0):
    """Döndürür: (ürün başına faiz, likiditenin gölge fiyatı).

    Ürünleri birbirine bağlayan tek şey toplam hacim hedefidir. Bu yüzden her ürün
    ayrı ayrı "katkı + λ * hacim" değerini en büyütür; hedef tutana kadar λ yükselir.
    λ, 1 TL ek mevduatı tutmak için vazgeçilen yıllık kazançtır.
    """
    grids = [candidate_rates(p, max_change) for p in products]
    values = [evaluate(p, g, shock) for p, g in zip(products, grids)]
    total = sum(p.amount for p in products)
    needed = total * target_pct / 100

    def choose(lam: float) -> list[int]:
        return [int(np.argmax(nii + lam * vol)) for vol, nii in values]

    def volume(picks: list[int]) -> float:
        return sum(float(vol[i]) for i, (vol, _) in zip(picks, values))

    max_volume = sum(float(vol.max()) for vol, _ in values)
    if max_volume < needed - 1e-9:
        raise TargetUnreachable(max_volume / total * 100)

    low, high = 0.0, 0.0
    if volume(choose(0.0)) < needed:
        high = 0.01
        while volume(choose(high)) < needed:
            high *= 2
        for _ in range(50):
            mid = (low + high) / 2
            if volume(choose(mid)) >= needed:
                high = mid
            else:
                low = mid
    picks = choose(high)

    # λ yöntemi ızgarada hedefi biraz aşabilir. Hedefi bozmadan katkıyı artıran
    # tek ürünlük değişiklik kaldıysa onu da uygula.
    while True:
        slack, best = volume(picks) - needed, None
        for k, (vol, nii) in enumerate(values):
            for j in range(len(vol)):
                gain = float(nii[j] - nii[picks[k]])
                if gain > 1e-9 and float(vol[picks[k]] - vol[j]) <= slack and (best is None or gain > best[0]):
                    best = (gain, k, j)
        if best is None:
            break
        picks[best[1]] = best[2]
    return [float(g[i]) for g, i in zip(grids, picks)], high


def totals(products: list[Product], rates: list[float], shock: float = 0.0) -> dict:
    pairs = [evaluate(p, r, shock) for p, r in zip(products, rates)]
    volume = sum(float(v) for v, _ in pairs)
    return {
        "volume_mn": volume, "nii_mn": sum(float(n) for _, n in pairs),
        "renewal_pct": volume / sum(p.amount for p in products) * 100,
    }


def recommend(products: list[Product], target_pct: float, max_change: float, shock_bp: int = 0) -> dict:
    shock = shock_bp / 100
    rates, shadow = optimize(products, target_pct, max_change, shock)
    current = [p.current_rate for p in products]
    lines = []
    for p, rate in zip(products, rates):
        vol, nii = evaluate(p, rate, shock)
        vol0, nii0 = evaluate(p, p.current_rate, shock)
        lines.append({
            "product_id": p.id, "name": p.name, "amount_mn": p.amount,
            "market_rate": p.market_rate + shock, "current_rate": p.current_rate, "new_rate": rate,
            "change_pp": rate - p.current_rate,
            "margin_pp": float(unit_margin(p.tenor, rate, shock)),
            "renewal_pct": float(vol) / p.amount * 100, "current_renewal_pct": float(vol0) / p.amount * 100,
            "nii_mn": float(nii), "current_nii_mn": float(nii0), "model_reliable": p.model.reliable,
        })
    return {
        "inputs": {"target_pct": target_pct, "max_change": max_change, "shock_bp": shock_bp},
        "lines": lines, "total": totals(products, rates, shock), "current_total": totals(products, current, shock),
        "shadow_price_pct": shadow * 100,
        # Önerilen faizler sabit kalırken piyasa hareket ederse ne olur?
        "stress": [{"move_bp": bp, **totals(products, rates, shock + bp / 100)} for bp in (-200, 0, 200)],
    }


def frontier(products: list[Product], max_change: float, shock_bp: int = 0) -> list[dict]:
    """Her yenileme hedefi için ulaşılabilen en yüksek katkı: kârlılık-likidite takası."""
    points = []
    for target in range(40, 100):
        try:
            rates, _ = optimize(products, target, max_change, shock_bp / 100)
        except TargetUnreachable:
            break
        points.append({"target_pct": target, **totals(products, rates, shock_bp / 100)})
    return points


def curve(p: Product, max_change: float, shock_bp: int = 0) -> list[dict]:
    out = []
    for rate in p.current_rate + np.arange(-max_change, max_change + 1e-9, config.RATE_STEP):
        vol, nii = evaluate(p, rate, shock_bp / 100)
        out.append({"rate": float(rate), "renewal_pct": float(vol) / p.amount * 100, "nii_mn": float(nii)})
    return out
