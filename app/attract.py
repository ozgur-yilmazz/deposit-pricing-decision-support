"""Rakiplerden ne kadar mevduat ve müşteri çekilebilir? Senaryo hesabı, tahmin modeli değildir.

Hangi müşterinin hangi bankadan ayrıldığını gösteren veri yok. Bu yüzden tek sayı yerine,
açık varsayımlı üç senaryo verilir:

çekilen = havuz / banka sayısı × min(tavan, puan başına geçiş × bizim faizin üstünlüğü)

Faizi bizden yüksek veya eşit bankadan kimse gelmez sayılır.
"""
from . import config
from .model import DataIncomplete
from .pricing import Product, evaluate, unit_margin


def estimate(product: Product, segment: str, banks: list[dict], rate: float, pool_mn: float) -> dict:
    if not banks:
        raise DataIncomplete("Banka faizi yok, önce 'python -m app.cli banka' çalıştırılmalı")
    margin = float(unit_margin(product.tenor, product.policy_rate, rate))
    # Aynı faiz mevcut müşteriye de verilir: daha çok para kalır ama hepsine yeni faiz ödenir.
    old_volume, old_nii = evaluate(product, product.current_rate)
    new_volume, new_nii = evaluate(product, rate)
    ticket = config.SEGMENT_AMOUNT[segment]
    scenarios = []
    for name, per_point in config.SWITCH_PER_POINT.items():
        lines = [{"bank": b["bank"], "advantage_pp": rate - b["rate"],
                  "volume_mn": pool_mn / len(banks) * min(config.SWITCH_CAP, per_point * max(0.0, rate - b["rate"]))}
                 for b in banks]
        volume = sum(x["volume_mn"] for x in lines)
        nii = volume * margin / 100
        scenarios.append({"name": name, "per_point_pct": per_point * 100, "volume_mn": volume,
                          "customers": round(volume * 1e6 / ticket), "nii_mn": nii,
                          "net_nii_mn": nii + float(new_nii - old_nii), "banks": lines})
    return {"rate": rate, "current_rate": product.current_rate, "margin_pp": margin,
            "break_even_rate": margin + rate, "ticket_tl": ticket, "pool_mn": pool_mn, "cap_pct": config.SWITCH_CAP * 100,
            "existing": {"volume_change_mn": float(new_volume - old_volume), "nii_change_mn": float(new_nii - old_nii),
                         "extrapolated": abs(rate - product.current_rate) > 3},
            "scenarios": scenarios}
