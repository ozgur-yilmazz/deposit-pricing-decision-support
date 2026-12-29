import pytest

from app import ingest, model, synth


def dump(conn):
    return [tuple(r) for t in ("deposits", "competitor_rates", "quarantine") for r in conn.execute(f"SELECT * FROM {t}")]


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


def test_model_recovers_known_parameters(conn):
    for pid, m in model.fit_all(conn).items():
        a, b = synth.TRUE_PARAMS[pid]
        assert m.a == pytest.approx(a, abs=0.05)
        assert m.b == pytest.approx(b, abs=0.05)


def test_model_beats_naive_on_unseen_weeks(conn):
    assert all(b["model_error_pp"] < b["naive_error_pp"] for b in model.backtest(conn))
