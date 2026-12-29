"""Bankaların ilan ettiği faizler: sayfa okuma, güncelleme ve müşteri çekme senaryosu."""
import csv

import pytest

from app import attract, bank_rates, config, pricing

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
    assert mid["net_nii_mn"] == pytest.approx(mid["nii_mn"] + r["existing"]["nii_change_mn"])
    assert r["break_even_rate"] == pytest.approx(36.64)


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
