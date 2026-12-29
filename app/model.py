"""Yenileme modeli: müşteri, faiz farkına göre mevduatını ne oranda yeniler?

logit(yenileme) = a + b * (bizim faiz - rakip ortalaması)

Tek değişkenli lojistik eğri bilerek seçildi: iki katsayısı da sözle anlatılabilir
ve tahmin her zaman %0 ile %100 arasında kalır.
"""
import sqlite3
from dataclasses import dataclass

import numpy as np

from . import config


class DataIncomplete(Exception):
    """Karar için gereken veri eksik: yanlış öneri üretmektense durulur."""


@dataclass(frozen=True)
class RenewalModel:
    a: float
    b: float

    @property
    def reliable(self) -> bool:
        """Faiz artınca yenileme artmalı. Tersi çıkıyorsa modele güvenilmez."""
        return self.b > 0

    def predict(self, spread):
        return 1 / (1 + np.exp(-(self.a + self.b * np.asarray(spread, dtype=float))))


def fit(spread, renewal, iterations: int = 25) -> RenewalModel:
    """Lojistik regresyon, Newton yöntemiyle. 25 tekrar bu veri için fazlasıyla yeterli."""
    x = np.column_stack([np.ones(len(spread)), np.asarray(spread, dtype=float)])
    y = np.asarray(renewal, dtype=float)
    # Duyarlılık ölçülemezse geçmiş ortalama kullanılır: b = 0, yani reliable False.
    mean = np.clip(y.mean(), 0.001, 0.999)
    constant = RenewalModel(float(np.log(mean / (1 - mean))), 0.0)
    if np.ptp(x[:, 1]) < 1e-9:
        return constant
    beta = np.zeros(2)
    for _ in range(iterations):
        p = 1 / (1 + np.exp(-x @ beta))
        gradient = x.T @ (y - p)
        hessian = (x * (p * (1 - p))[:, None]).T @ x
        try:
            step = np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError:
            return constant
        beta += step
        if np.abs(step).max() < 1e-10:
            return RenewalModel(float(beta[0]), float(beta[1]))
    return constant  # yakınsamadı


def history(conn: sqlite3.Connection, product_id: str) -> list[sqlite3.Row]:
    rows = conn.execute(
        "SELECT * FROM v_renewal_history WHERE product_id = ? ORDER BY week", (product_id,)
    ).fetchall()
    if len(rows) <= config.HOLDOUT_WEEKS:
        raise DataIncomplete(f"{config.PRODUCTS[product_id]['name']}: en az {config.HOLDOUT_WEEKS + 1} haftalık geçmiş gerekir")
    return rows


def fit_all(conn: sqlite3.Connection) -> dict[str, RenewalModel]:
    models = {}
    for pid in config.PRODUCTS:
        rows = history(conn, pid)
        models[pid] = fit([r["spread"] for r in rows], [r["renewal_rate"] for r in rows])
    return models


def backtest(conn: sqlite3.Connection) -> list[dict]:
    """Son haftaları saklar, öncesiyle eğitir. "Hep geçmiş ortalama" tahminiyle kıyaslar.

    Faiz farkı biliniyor sayılır: rakip faizini tahmin etme hatası ölçülmez.
    """
    weeks, out = config.HOLDOUT_WEEKS, []
    for pid, p in config.PRODUCTS.items():
        rows = history(conn, pid)
        train, test = rows[:-weeks], rows[-weeks:]
        m = fit([r["spread"] for r in train], [r["renewal_rate"] for r in train])
        actual = np.array([r["renewal_rate"] for r in test])
        naive = np.mean([r["renewal_rate"] for r in train])
        out.append({
            "product_id": pid, "name": p["name"],
            "model_error_pp": float(np.abs(m.predict([r["spread"] for r in test]) - actual).mean() * 100),
            "naive_error_pp": float(np.abs(naive - actual).mean() * 100),
        })
    return out
