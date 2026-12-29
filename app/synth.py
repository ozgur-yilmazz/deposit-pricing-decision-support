"""Sentetik veri üretir. Gerçek banka veya müşteri verisi YOKTUR.

Müşteri davranışı bilinen bir formülle (TRUE_PARAMS) üretilir. Böylece modelin
doğru katsayıları bulup bulmadığı testle ölçülebilir; gerçek veride bu mümkün olmaz.
Dosyalara bilerek birkaç bozuk satır eklenir ki veri kontrolleri görülebilsin.
"""
import csv
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from . import config
from .ingest import read_policy_file

# (sabit, faiz duyarlılığı): logit(yenileme) = sabit + duyarlılık * (bizim faiz - piyasa)
TRUE_PARAMS = {
    "kitle_32": (1.30, 0.45), "kitle_92": (1.05, 0.55), "kitle_181": (0.70, 0.60),
    "varlikli_32": (0.80, 1.00), "varlikli_92": (0.60, 1.15), "varlikli_181": (0.30, 1.25),
}
MARKET_DISCOUNT = {32: 1.6, 92: 2.0, 181: 2.6}  # piyasa mevduat faizi, politika faizinin altında
MATURING = {
    "kitle_32": 900, "kitle_92": 600, "kitle_181": 180,
    "varlikli_32": 1400, "varlikli_92": 750, "varlikli_181": 260,
}
LAST_WEEK = date(2026, 12, 21)
WEEKS = 104


def _write(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def generate(out: Path, seed: int = 7) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    # Tek gerçek seri: mevduat faizleri, o hafta yürürlükteki TCMB politika faizinin çevresinde üretilir.
    decisions = sorted(read_policy_file())
    deposits, competitors = [], []
    for w in range(WEEKS):
        week = (LAST_WEEK - timedelta(weeks=WEEKS - 1 - w)).isoformat()
        policy = [rate for effective, rate in decisions if effective <= week][-1]
        for pid, p in config.PRODUCTS.items():
            base = policy - MARKET_DISCOUNT[p["tenor"]] + (0.4 if p["segment"] == "varlikli" else 0)
            quotes = [round(base + rng.normal(0, 0.5), 2) for _ in range(4)]
            competitors += [[week, f"Banka {b}", pid, q] for b, q in zip("ABCD", quotes)]
            ours = round((base + rng.uniform(-1.5, 1.2)) / 0.25) * 0.25
            a, b = TRUE_PARAMS[pid]
            logit = a + b * (ours - np.mean(quotes)) + rng.normal(0, 0.12)
            maturing = MATURING[pid] * rng.uniform(0.8, 1.2)
            renewed = maturing / (1 + np.exp(-logit))
            deposits.append([week, pid, ours, round(maturing, 2), round(renewed, 2)])

    # Bilerek eklenen hatalar
    deposits += [
        deposits[10][:],                                              # tekrar eden satır
        ["2026-12-21", "kitle_45", 34.0, 100, 70],                     # tanımsız ürün
        ["2026-12-28", "kitle_32", 3450, 900, 700],                    # virgül kayması
        ["2026-12-28", "kitle_92", 34.0, 600, 660],                    # yenilenen > vadesi dolan
    ]
    competitors += [["2026-12-28", "Banka A", "kitle_32", ""]]         # eksik faiz
    _write(out / "deposits.csv", ["week", "product_id", "our_rate", "maturing_mn", "renewed_mn"], deposits)
    _write(out / "competitor_rates.csv", ["week", "bank", "product_id", "rate"], competitors)
    _write(out / "upcoming_maturities.csv", ["product_id", "amount_mn"], [[k, v] for k, v in MATURING.items()])
