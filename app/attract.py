"""Rakiplerden ne kadar mevduat ve müşteri çekilebilir? Senaryo hesabı, tahmin modeli değildir.

Hangi müşterinin hangi bankadan ayrıldığını gösteren veri yok. Bu yüzden tek sayı yerine,
açık varsayımlı üç senaryo verilir:

çekilen = havuz / banka sayısı × min(tavan, puan başına geçiş × bizim faizin üstünlüğü)

Net etki, faizi değiştirmenin etkisidir: bugünkü faizle zaten gelecek paranın katkısı düşülür.
Faizi bizden yüksek veya eşit bankadan kimse gelmez sayılır.
"""
import math

from . import config
from .model import DataIncomplete
from .pricing import Product, evaluate, unit_margin


def _attracted(banks: list[dict], rate: float, pool_mn: float, per_point: float) -> list[float]:
    return [pool_mn / len(banks) * min(config.SWITCH_CAP, per_point * max(0.0, rate - b["rate"])) for b in banks]


def _campaign(product: Product, banks: list[dict], rate: float, pool_mn: float, per_point: float, leak: float) -> dict:
    """Faiz yalnızca yeni müşteriye verilirse yıllık sonuç, mn TL.

    profit_mn: kampanyanın kendi kârı = yeni paranın katkısı - zaten kalacak mevcut paranın
               kampanyaya kayan kısmına ödenen fazla faiz
    net_nii_mn: bugünkü faizle devam etmeye göre fark. Bugün de gelecek yeni paranın katkısı düşülür.
    """
    def attracted_nii(r: float) -> float:
        return sum(_attracted(banks, r, pool_mn, per_point)) * float(unit_margin(product.tenor, product.policy_rate, r)) / 100
    staying = float(evaluate(product, product.current_rate)[0])
    profit = attracted_nii(rate) - staying * leak * max(0.0, rate - product.current_rate) / 100
    return {"rate": rate, "profit_mn": profit, "net_nii_mn": profit - attracted_nii(product.current_rate)}


def _campaign_rates(product: Product) -> list[float]:
    """Bugünkü faizden, yeni paranın marjının sıfırlandığı faize kadar 25 baz puanlık adımlar. Ötesi her zaman zarardır."""
    top = float(unit_margin(product.tenor, product.policy_rate, 0.0))
    steps = max(0, math.floor((top - product.current_rate) / config.RATE_STEP + 1e-9))
    return [product.current_rate + i * config.RATE_STEP for i in range(steps + 1)]


def estimate(product: Product, segment: str, banks: list[dict], rate: float, pool_mn: float,
             leak: float = config.CAMPAIGN_LEAK) -> dict:
    if not banks:
        raise DataIncomplete("Banka faizi yok, önce 'python -m app.cli banka' çalıştırılmalı")
    margin, old_margin = (float(unit_margin(product.tenor, product.policy_rate, r)) for r in (rate, product.current_rate))
    # Aynı faiz mevcut müşteriye de verilir: daha çok para kalır ama hepsine yeni faiz ödenir.
    old_volume, old_nii = evaluate(product, product.current_rate)
    new_volume, new_nii = evaluate(product, rate)
    # Güvenilmez yenileme modeliyle mevcut müşteri etkisi, dolayısıyla net etki hesaplanmaz.
    reliable = product.model.reliable
    ticket = config.SEGMENT_AMOUNT[segment]
    rates, scenarios = _campaign_rates(product), []
    for name, per_point in config.SWITCH_PER_POINT.items():
        lines = [{"bank": b["bank"], "advantage_pp": rate - b["rate"], "volume_mn": v}
                 for b, v in zip(banks, _attracted(banks, rate, pool_mn, per_point))]
        volume = sum(x["volume_mn"] for x in lines)
        current_volume = sum(_attracted(banks, product.current_rate, pool_mn, per_point))
        nii = volume * margin / 100
        extra = nii - current_volume * old_margin / 100
        curve = [_campaign(product, banks, r, pool_mn, per_point, leak) for r in rates]
        gains = [c for c in curve if c["net_nii_mn"] > 1e-9]
        scenarios.append({"name": name, "per_point_pct": per_point * 100, "volume_mn": volume,
                          "current_volume_mn": current_volume,
                          "customers": round(volume * 1e6 / ticket), "nii_mn": nii,
                          "net_nii_mn": extra + float(new_nii - old_nii) if reliable else None, "banks": lines,
                          "campaign": {**_campaign(product, banks, rate, pool_mn, per_point, leak), "curve": curve,
                                       "best": max(gains, key=lambda c: c["net_nii_mn"], default=None),
                                       "max_rate": max((c["rate"] for c in curve if c["profit_mn"] > 1e-9), default=None)}})
    return {"rate": rate, "current_rate": product.current_rate, "margin_pp": margin,
            "break_even_rate": margin + rate, "ticket_tl": ticket, "pool_mn": pool_mn, "cap_pct": config.SWITCH_CAP * 100, "leak_pct": leak * 100,
            "existing": {"model_reliable": reliable,
                         "volume_change_mn": float(new_volume - old_volume) if reliable else None,
                         "nii_change_mn": float(new_nii - old_nii) if reliable else None,
                         "extrapolated": abs(rate - product.current_rate) > 3},
            "scenarios": scenarios}
