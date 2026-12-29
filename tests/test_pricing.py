import itertools

import pytest

from app import pricing
from app.model import RenewalModel


@pytest.fixture
def products(conn):
    return pricing.load_products(conn)


def test_margin_by_hand():
    # 32 gün: 0,83 * 38 + 0,17 * 30 - 34 = 2,64 puan
    assert pricing.unit_margin(32, 34.0) == pytest.approx(2.64)


@pytest.mark.parametrize("target", [57, 60, 65, 70, 75, 80, 84])
def test_optimizer_is_close_to_exhaustive_search(products, target):
    """4 üründe bütün birleşimleri dener; motorun sonucu en iyiden en fazla %1 geride olabilir."""
    subset = products[:4]
    grids = [pricing.candidate_rates(p, 1.5) for p in subset]
    table = [[tuple(map(float, pricing.evaluate(p, r))) for r in g] for p, g in zip(subset, grids)]
    needed = sum(p.amount for p in subset) * target / 100
    best = max((sum(n for _, n in c) for c in itertools.product(*table) if sum(v for v, _ in c) >= needed), default=None)
    if best is None:
        with pytest.raises(pricing.TargetUnreachable):
            pricing.optimize(subset, target, 1.5)
        return
    rates, _ = pricing.optimize(subset, target, 1.5)
    got = pricing.totals(subset, rates)
    assert got["volume_mn"] >= needed
    assert best * 0.99 <= got["nii_mn"] <= best + 1e-9


def test_target_and_rate_limits_hold(products):
    r = pricing.recommend(products, 75, 1.0)
    assert r["total"]["renewal_pct"] >= 75
    assert all(abs(x["change_pp"]) <= 1.0 for x in r["lines"])


def test_impossible_target_is_reported(products):
    with pytest.raises(pricing.TargetUnreachable):
        pricing.recommend(products, 99, 0.5)


def test_more_liquidity_never_earns_more(products):
    nii = [p["nii_mn"] for p in pricing.frontier(products, 1.5)]
    # %1'lik sezgisel sapma payı dışında eğri aşağı iner
    assert all(b <= a * 1.01 for a, b in zip(nii, nii[1:]))


def test_unreliable_model_freezes_price(products):
    p = pricing.Product(**{**products[0].__dict__, "model": RenewalModel(1.0, -0.2)})
    assert list(pricing.candidate_rates(p, 1.5)) == [p.current_rate]
