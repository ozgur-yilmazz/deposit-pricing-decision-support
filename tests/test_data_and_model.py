import shutil
from datetime import date, timedelta

import pytest

from app import config, ingest, model, synth


def dump(conn):
    return [tuple(r) for t in ("deposits", "competitor_rates", "policy_rates", "quarantine") for r in conn.execute(f"SELECT * FROM {t}")]


def test_bad_rows_are_quarantined_with_reason(conn):
    reasons = " | ".join(r["reason"] for r in conn.execute("SELECT reason FROM quarantine"))
    for expected in ("tekrar eden", "tanımsız ürün", "aralık dışında: 3450", "büyük", "boş"):
        assert expected in reasons
    assert conn.execute("SELECT COUNT(*) FROM deposits").fetchone()[0] == 104 * 6


def test_reload_is_idempotent(conn, raw):
    before = dump(conn)
    ingest.load(conn, raw)
    assert dump(conn) == before


def test_failed_load_leaves_old_data(conn, tmp_path):
    before = dump(conn)
    with pytest.raises(FileNotFoundError):
        ingest.load(conn, tmp_path / "yok")
    assert dump(conn) == before


def test_missing_column_stops_the_load(conn, raw, tmp_path):
    """Sütun adı değişmişse satırlar karantinaya alınmaz: tablo boşalır, eski veri kaybolurdu."""
    before = dump(conn)
    shutil.copytree(raw, tmp_path / "raw")
    path = tmp_path / "raw" / "upcoming_maturities.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("amount_mn", "tutar"), encoding="utf-8")
    with pytest.raises(KeyError):
        ingest.load(conn, tmp_path / "raw")
    assert dump(conn) == before


@pytest.mark.parametrize("name,line,reason", [
    ("upcoming_maturities", "kitle_32,12,5", "fazladan alan"),
    ("competitor_rates", "2026-12-21,   ,kitle_32,34", "banka adı boş"),
])
def test_malformed_rows_are_quarantined(conn, raw, tmp_path, name, line, reason):
    shutil.copytree(raw, tmp_path / "raw")
    with (tmp_path / "raw" / f"{name}.csv").open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    ingest.load(conn, tmp_path / "raw")
    assert reason in [r["reason"] for r in conn.execute("SELECT reason FROM quarantine")]


def test_model_recovers_known_parameters(conn):
    for pid, m in model.fit_all(conn).items():
        a, b = synth.TRUE_PARAMS[pid]
        assert m.a == pytest.approx(a, abs=0.05)
        assert m.b == pytest.approx(b, abs=0.05)


def test_model_beats_naive_on_unseen_weeks(conn):
    assert all(b["model_error_pp"] < b["naive_error_pp"] for b in model.backtest(conn))


def test_constant_spread_gives_unreliable_model_not_crash():
    m = model.fit([0.3] * 4, [0.60, 0.65, 0.70, 0.75])
    assert not m.reliable and m.predict(0.3) == pytest.approx(0.675)


@pytest.mark.parametrize("spread,renewal", [([-1, 1], [0, 1]), ([1 - 2**-27, 1 + 2**-27], [0.4, 0.6])])
def test_fit_without_a_solution_is_unreliable(spread, renewal):
    assert not model.fit(spread, renewal).reliable


def test_empty_file_keeps_old_data(conn, raw, tmp_path):
    before = dump(conn)
    shutil.copytree(raw, tmp_path / "raw")
    (tmp_path / "raw" / "deposits.csv").write_text("week,product_id,our_rate,maturing_mn,renewed_mn\n")
    with pytest.raises(ValueError, match="geçerli satır yok"):
        ingest.load(conn, tmp_path / "raw")
    assert dump(conn) == before


def policy_in(conn, week):
    return conn.execute("SELECT DISTINCT policy_rate FROM v_renewal_history WHERE week = ?", (week,)).fetchone()[0]


def test_each_week_uses_the_policy_rate_in_force(conn):
    """Karar 23.10.2026'da yürürlüğe girdi: önceki pazartesi %37, sonraki %36."""
    assert policy_in(conn, "2026-10-19") == 37.0
    assert policy_in(conn, "2026-10-26") == 36.0


@pytest.mark.parametrize("line", ["2026-12-11,35.00", "11.12.2026,3500", "11.12.2026,35,00", "23.10.2026,35.00",
                                  "11.12.2062,35.00"])
def test_bad_policy_row_stops_the_load(conn, raw, tmp_path, monkeypatch, line):
    """Bozuk karar satırı atlansaydı eski faiz sessizce kullanılırdı."""
    before = dump(conn)
    path = tmp_path / "policy.csv"
    path.write_text(config.POLICY_FILE.read_text(encoding="utf-8") + line + "\n", encoding="utf-8")
    monkeypatch.setattr(config, "POLICY_FILE", path)
    with pytest.raises(ValueError, match="policy_rates: 14. satır"):
        ingest.load(conn, raw)
    assert dump(conn) == before
    with pytest.raises(ValueError, match="policy_rates: 14. satır"):  # veri üretimi de aynı denetimden geçer
        synth.generate(tmp_path / "raw")


def test_repeated_column_name_stops_the_load(conn, raw, tmp_path, monkeypatch):
    before = dump(conn)
    path = tmp_path / "policy.csv"
    path.write_text("Tarih,Borç Verme,Borç Verme\n23.10.2026,36.00,38.00\n", encoding="utf-8")
    monkeypatch.setattr(config, "POLICY_FILE", path)
    with pytest.raises(ValueError, match="iki kez"):
        ingest.load(conn, raw)
    assert dump(conn) == before


def test_policy_decision_may_start_within_a_week():
    """Açıklanan karar dosyaya hemen yazılabilir; bir haftadan ilerisi yazım hatası sayılır."""
    def row(days):
        return {"Tarih": (date.today() + timedelta(days=days)).strftime("%d.%m.%Y"), "Borç Verme": "35.00"}
    assert ingest._policy(row(7))[1] == 35.0
    with pytest.raises(ValueError, match="çok ileride"):
        ingest._policy(row(8))


def test_policy_dates_out_of_order_stop_the_load(conn, raw, tmp_path, monkeypatch):
    """Yılı yanlış yazılan son karar (2026 yerine 2024) hiç uygulanmazdı."""
    path = tmp_path / "policy.csv"
    path.write_text(config.POLICY_FILE.read_text(encoding="utf-8").replace("23.10.2026", "23.10.2024"), encoding="utf-8")
    monkeypatch.setattr(config, "POLICY_FILE", path)
    with pytest.raises(ValueError, match="sıralı değil"):
        ingest.load(conn, raw)
