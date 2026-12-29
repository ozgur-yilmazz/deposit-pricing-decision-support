import itertools

import pytest

from app import pricing, synth
from app.model import DataIncomplete, RenewalModel


@pytest.fixture
def products(conn):
    return pricing.load_products(conn)


def test_margin_by_hand():
    # 32 gün: 0,83 * 38 + 0,17 * 30 - 34 = 2,64 puan
    assert pricing.unit_margin(32, 36.0, 34.0) == pytest.approx(2.64)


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


def test_rate_limit_is_never_rounded_up(products):
    p = products[0]
    assert max(abs(pricing.candidate_rates(p, 0.40) - p.current_rate)) == 0.25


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


def test_two_products_can_move_together():
    """λ yöntemi ve tek ürünlük değişiklik bu örnekte %15 düşük katkıda kalıyordu."""
    pair = [pricing.Product("a", "A", 32, 100, 36, 36, 36, RenewalModel(0, 1)),
            pricing.Product("b", "B", 181, 10, 35.25, 35.25, 36, RenewalModel(0, 1))]
    rates, _ = pricing.optimize(pair, 44, 0.25)
    assert rates == [35.75, 35.25]


@pytest.mark.parametrize("sql", [
    "DELETE FROM upcoming_maturities WHERE product_id = 'varlikli_32'",
    "DELETE FROM competitor_rates WHERE product_id = 'varlikli_32' AND week = (SELECT MAX(week) FROM deposits)",
    "DELETE FROM competitor_rates WHERE product_id = 'varlikli_32' AND week = (SELECT MAX(week) FROM deposits) AND bank = 'Banka B'",
])
def test_missing_product_stops_pricing(conn, sql):
    conn.execute(sql)
    with pytest.raises(DataIncomplete, match="Varlıklı 32 gün"):
        pricing.load_products(conn)


def test_engine_beats_past_rates_at_same_predicted_renewal(conn):
    weeks = pricing.policy_backtest(conn, synth.TRUE_PARAMS)
    assert len(weeks) == 13
    assert all(w["nii_gain_mn"] > 0 and w["renewal_gain_pp"] > 0 for w in weeks)


def test_policy_backtest_needs_the_same_weeks(conn):
    conn.execute("DELETE FROM competitor_rates WHERE product_id = 'kitle_32' AND week = (SELECT MAX(week) FROM deposits)")
    with pytest.raises(DataIncomplete):
        pricing.policy_backtest(conn, synth.TRUE_PARAMS)


def test_rounding_at_the_limit_does_not_loop_forever():
    """Hedef ulaşılabilen en yüksek hacme eşitken yuvarlama farkı aramayı kilitliyordu."""
    for amount in range(100, 200):
        fixed = [pricing.Product(str(i), str(i), 32, amount + i / 7, 36, 36, 36, RenewalModel(0.1 * i, 0)) for i in range(3)]
        target = pricing.totals(fixed, [36] * 3)["renewal_pct"]
        assert pricing.optimize(fixed, target, 1.5)[0] == [36, 36, 36]


def test_policy_backtest_needs_a_policy_rate_every_week(conn):
    conn.execute("DELETE FROM policy_rates WHERE effective_date < '2026-10-23'")
    with pytest.raises(DataIncomplete, match="Politika faizi"):
        pricing.policy_backtest(conn, synth.TRUE_PARAMS)


def test_missing_policy_rate_stops_pricing(conn):
    conn.execute("DELETE FROM policy_rates")
    with pytest.raises(DataIncomplete, match="politika faizi"):
        pricing.load_products(conn)


def test_policy_rate_reaches_the_margin(conn):
    before = pricing.recommend(pricing.load_products(conn), 40, 0)
    conn.execute("INSERT INTO policy_rates VALUES ('2026-12-11', 35)")
    after = pricing.recommend(pricing.load_products(conn), 40, 0)
    assert after["inputs"]["policy_rate"] == 35
    # 32 gün, %17 karşılık: politika faizindeki 1 puan marjı 0,83 puan değiştirir
    assert before["lines"][0]["margin_pp"] - after["lines"][0]["margin_pp"] == pytest.approx(0.83)
