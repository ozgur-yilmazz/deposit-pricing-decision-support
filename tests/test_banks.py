"""Bankaların ilan ettiği faizler: sayfa okuma, güncelleme ve müşteri çekme senaryosu."""
import csv
from dataclasses import replace

import pytest

from app import attract, bank_rates, config, pricing
from app.model import RenewalModel

HEAD = ["Vade", "5.000 - 99.999,99 TL", "100.000 - 499.999,99 TL", "500.000,00 TL ve üzeri"]
ROWS = [["1 - 31 gün", "%20", "%21", "%22"], ["32 - 45 gün", "27,00", "30,00", "31,00"],
        ["92 - 100 gün", "25", "29", "30"], ["181 - 364 gün", "24", "25", "26"]]
EXPECTED = {("kitle", 32): 30, ("kitle", 92): 29, ("kitle", 181): 25,
            ("varlikli", 32): 31, ("varlikli", 92): 30, ("varlikli", 181): 26}


def html(*tables):
    return "".join("<table>" + "".join("<tr>" + "".join(f"<td> {c}\n</td>" for c in r) + "</tr>" for r in t) + "</table>"
                   for t in tables)


def test_reads_tenor_in_rows_or_columns():
    table = [HEAD, *ROWS]
    assert bank_rates.parse(html(table)) == EXPECTED
    assert bank_rates.parse(html([list(c) for c in zip(*table)])) == EXPECTED


def test_english_number_format_and_upper_header_row():
    table = [["Portföy", "Vade"], ["", "32-35 gün", "92-120 gün", "150-181 gün"],
             ["5,000-249,999", "28.00%", "28.25%", "28.25%"], ["1,000,000-4,999,999", "30.75%", "31.50%", "31.25%"]]
    grid = bank_rates.parse(html(table))
    assert grid["kitle", 92] == 28.25 and grid["varlikli", 181] == 31.25


def test_empty_last_cell_like_anadolubank():
    """Gerçek sayfada başlık ve satırların sonunda boş bir hücre var."""
    table = [["Vade", "Faiz Oranı"], ["Gün", "0-100.000 TL", "100.000-500.000 TL", "500.000-1.000.000 TL", ""],
             ["32-91", "%37,00", "%37,50", "%38,00", ""], ["92-180", "%32,00", "%32,50", "%33,00", ""],
             ["181-364", "%30,00", "%30,50", "%31,00", ""]]
    grid = bank_rates.parse(html(table))
    assert [grid["kitle", t] for t in (32, 92, 181)] == [37, 32, 30]
    assert [grid["varlikli", t] for t in (32, 92, 181)] == [38, 33, 31]


def test_footnote_number_is_not_part_of_the_rate():
    grid = bank_rates.parse(html(table(["0-200.000 TL", "200.001 TL üzeri"], DAYS, "%40,5<sup>1</sup>", "%41")))
    assert grid["kitle", 32] == 40.5


def test_shifted_row_is_rejected():
    """Fazladan hücresi olan satırda faizler bir sütun kayar; yanlış okunmaz, reddedilir."""
    with pytest.raises(bank_rates.PageError):
        bank_rates.parse(html([HEAD, *ROWS[:3], [*ROWS[3], ""]]))


def table(columns, tenors, *rates):
    return [["Vade", *columns], *[[t, *rates] for t in tenors]]


DAYS = ["32-91 gün", "92-180 gün", "181-364 gün"]


@pytest.mark.parametrize("tables", [
    [table(["0-200.000 TL", "200.001 TL üzeri"], DAYS, "35", "35"), table(["0-200.000 TL", "200.001 TL üzeri"], DAYS, "45", "45")],
    [table(["0-200.000 TL", "200.001 TL üzeri"], ["1-12 ay", "13-36 ay", "37-400 ay"], "40", "41")],
    [table(["100-500 bin TL", "500 bin TL ve üzeri"], DAYS, "40", "45")],
    [table(["0-500.000 TL", "100.000-250.000 TL", "500.001 TL üzeri"], DAYS, "35", "45", "46")],
    [table(["0-200.000 USD", "200.001 USD üzeri"], DAYS, "12", "12")],
    [table(["100-500bin TL", "500bin TL ve üzeri"], DAYS, "40", "45")],
    [[["Vade (Ay)", "0-200.000 TL", "200.001 TL üzeri"], ["1-12", "38", "38"], ["13-91", "40", "40"], ["92-400", "41", "41"]]],
    [table(["0 ≤ Tutar &lt; 100.000 TL", "100.000 TL ve üzeri"], DAYS, "35", "45")],
    [table(["0-100.000 TL (hariç)", "100.000 TL ve üzeri"], DAYS, "35", "45")],
], ids=["iki tablo", "ay", "bin", "çakışan dilim", "döviz", "bitişik birim", "başlıkta birim", "küçüktür", "hariç"])
def test_ambiguous_page_is_rejected(tables):
    with pytest.raises(bank_rates.PageError):
        bank_rates.parse(html(*tables))


def test_skips_currency_and_placeholder_tables():
    low = [HEAD, *[[r[0], "2,00", "2,00", "2,00"] for r in ROWS]]
    assert bank_rates.parse(html(low, [HEAD, *ROWS])) == EXPECTED
    with pytest.raises(bank_rates.PageError):
        bank_rates.parse(html(low))


@pytest.mark.parametrize("table", [[HEAD, *ROWS[:3]], [HEAD, *ROWS[:3], ["181 - 364 gün", "24", "-", "26"]], [HEAD[:3], *ROWS]])
def test_incomplete_table_is_rejected(table):
    """Eksik vade veya tutar tahmin edilmez, sayfa okunamadı sayılır."""
    with pytest.raises(bank_rates.PageError):
        bank_rates.parse(html(table))


def test_failed_bank_keeps_its_old_dated_rates(tmp_path, monkeypatch):
    path = tmp_path / "b.csv"
    monkeypatch.setattr(bank_rates, "BANKS", {"A": ("standart", "https://a"), "B": ("standart", "https://b")})
    path.write_text(",".join(bank_rates.FIELDS) + "\n2026-01-05,B,standart,kitle,32,33,https://b\n", encoding="utf-8")

    def fake(url):
        if url == "https://b":
            raise bank_rates.PageError("kapalı")
        return EXPECTED
    monkeypatch.setattr(bank_rates, "fetch_bank", fake)
    status = bank_rates.refresh(path)
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert status["A"] == "güncellendi" and "2026-01-05" in status["B"]
    assert [(r["fetched_on"], r["rate"]) for r in rows if r["bank"] == "B"] == [("2026-01-05", "33")]
    assert len([r for r in rows if r["bank"] == "A"]) == 6


def test_robots_rule_is_respected(monkeypatch):
    pages = {"https://a.example/robots.txt": "User-agent: *\nDisallow: /", "https://a.example/faiz": html([HEAD, *ROWS])}
    monkeypatch.setattr(bank_rates, "_get", pages.__getitem__)
    with pytest.raises(bank_rates.PageError, match="robots"):
        bank_rates.fetch_bank("https://a.example/faiz")
    pages["https://a.example/robots.txt"] = ""
    assert bank_rates.fetch_bank("https://a.example/faiz") == EXPECTED


def product(conn):
    return next(p for p in pricing.load_products(conn) if p.id == "kitle_32")


def test_attraction_by_hand(conn):
    """100 mn TL, iki banka: yalnızca 2 puan geride kalandan 50 × %3 × 2 = 3 mn TL, 30 müşteri gelir."""
    banks = [{"bank": "A", "rate": 33.0}, {"bank": "B", "rate": 36.0}]
    r = attract.estimate(product(conn), "kitle", banks, 35.0, 100)
    mid = r["scenarios"][1]
    assert mid["volume_mn"] == pytest.approx(3) and mid["customers"] == 30
    assert r["margin_pp"] == pytest.approx(1.64) and mid["nii_mn"] == pytest.approx(3 * 0.0164)
    assert r["break_even_rate"] == pytest.approx(36.64)


def test_net_effect_is_the_effect_of_changing_the_rate(conn):
    p = product(conn)
    banks = [{"bank": "A", "rate": p.current_rate - 1}]
    same = attract.estimate(p, "kitle", banks, p.current_rate, 100)["scenarios"][1]
    assert same["volume_mn"] == same["current_volume_mn"] == pytest.approx(3) and same["net_nii_mn"] == pytest.approx(0)
    r = attract.estimate(p, "kitle", banks, p.current_rate + 1, 100)
    mid, old_margin = r["scenarios"][1], r["margin_pp"] + 1
    assert mid["net_nii_mn"] == pytest.approx(mid["nii_mn"] - 3 * old_margin / 100 + r["existing"]["nii_change_mn"])


def test_unreliable_model_gives_no_net_effect(conn):
    p = replace(product(conn), model=RenewalModel(0.5, 0.0))
    r = attract.estimate(p, "kitle", [{"bank": "A", "rate": 30.0}], 35.0, 100)
    assert r["existing"]["nii_change_mn"] is None and all(s["net_nii_mn"] is None and s["volume_mn"] > 0 for s in r["scenarios"])


def test_no_advantage_no_customers_and_cap(conn):
    p = product(conn)
    assert all(s["volume_mn"] == 0 for s in attract.estimate(p, "kitle", [{"bank": "A", "rate": 35.0}], 35.0, 100)["scenarios"])
    top = attract.estimate(p, "kitle", [{"bank": "A", "rate": 10.0}], 35.0, 100)["scenarios"][-1]
    assert top["volume_mn"] == pytest.approx(100 * config.SWITCH_CAP)


def test_api(api, conn):
    assert api("GET", "/api/bank-rates").status_code == 401
    data = api("GET", "/api/bank-rates", "analist").json()
    assert len(data["ours"]) == 6 and all(b["source_url"].startswith("https://") and b["fetched_on"] for b in data["banks"])
    body = {"segment": "kitle", "tenor": 32, "rate": 35}
    volumes = [s["volume_mn"] for s in api("POST", "/api/attraction", "analist", json=body).json()["scenarios"]]
    assert 0 < volumes[0] < volumes[1] < volumes[2]
    assert api("POST", "/api/attraction", "analist", json={**body, "rate": 0}).status_code == 422
    conn.execute("DELETE FROM bank_rates")
    assert api("POST", "/api/attraction", "analist", json=body).status_code == 503


def test_published_rates_do_not_touch_the_model(conn):
    before = [p.market_rate for p in pricing.load_products(conn)]
    conn.execute("DELETE FROM bank_rates")
    assert [p.market_rate for p in pricing.load_products(conn)] == before


def test_campaign_by_hand(conn):
    """Yalnızca yeni müşteriye: yeni para - bugün de gelecek para - mevcutların kayan kısmına ödenen fazla faiz."""
    p = product(conn)
    r = attract.estimate(p, "kitle", [{"bank": "A", "rate": p.current_rate - 1}], p.current_rate + 1, 1000, leak=0.1)
    staying = float(pricing.evaluate(p, p.current_rate)[0])
    old_margin = float(pricing.unit_margin(32, p.policy_rate, p.current_rate))
    expected = 1000 * 0.06 * (old_margin - 1) / 100 - 1000 * 0.03 * old_margin / 100 - staying * 0.1 * 1 / 100
    assert r["scenarios"][1]["campaign"]["net_nii_mn"] == pytest.approx(expected)


def test_campaign_limits_match_every_step(conn):
    """En kârlı ve en fazla faiz, bütün adımlar tek tek denenerek doğrulanır."""
    p, banks = product(conn), [{"bank": "A", "rate": 33.0}, {"bank": "B", "rate": 34.5}]  # bugün kimse gelmiyor
    for i, s in enumerate(attract.estimate(p, "kitle", banks, 35.0, 10_000, leak=0.05)["scenarios"]):
        nets, profits = {}, {}
        for k in range(60):
            rate = p.current_rate + k * config.RATE_STEP
            c = attract.estimate(p, "kitle", banks, rate, 10_000, leak=0.05)["scenarios"][i]["campaign"]
            nets[rate], profits[rate] = c["net_nii_mn"], c["profit_mn"]
        assert s["campaign"]["max_rate"] == max(r for r, n in profits.items() if n > 1e-9)
        assert s["campaign"]["best"]["net_nii_mn"] == pytest.approx(max(nets.values()))
        assert nets[s["campaign"]["best"]["rate"]] == pytest.approx(max(nets.values()))


def test_campaign_leak_only_costs(conn):
    p, banks = product(conn), [{"bank": "A", "rate": 30.0}]
    nets = [attract.estimate(p, "kitle", banks, 35.0, 10_000, leak=x)["scenarios"][1]["campaign"]["net_nii_mn"] for x in (0, 0.1, 1)]
    assert nets[0] > nets[1] > nets[2]
    # Ucuz bankadan bugün de para geliyorsa marjı düşürmek kazandırmaz: kampanya kendi kârını etse de.
    now = attract.estimate(p, "kitle", [{"bank": "A", "rate": 29.0}], 35.0, 10_000, leak=0)["scenarios"][1]["campaign"]
    assert now["best"] is None and now["profit_mn"] > 0 and now["net_nii_mn"] < 0
    no_gain = attract.estimate(p, "kitle", [{"bank": "A", "rate": 50.0}], 35.0, 10_000)["scenarios"][2]["campaign"]
    assert no_gain["best"] is None and no_gain["max_rate"] is None
