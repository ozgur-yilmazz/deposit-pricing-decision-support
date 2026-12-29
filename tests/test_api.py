import json

import pytest

from app import security

REC = "/api/recommendations"


def test_key_is_required(api):
    assert api("GET", "/api/overview").status_code == 401
    assert api("GET", "/api/overview", "analist").status_code == 200


def test_full_flow_and_roles(api):
    assert api("POST", REC, "onaylayan", json={}).status_code == 403
    rec = api("POST", REC, "analist", json={"target_pct": 70}).json()
    url = f"{REC}/{rec['id']}"
    assert api("POST", f"{url}/explanation", "analist", json={"provider": "sablon"}).json()["fallback"] is False
    body = {"decision": "onaylandi", "note": "Likidite hedefi uygun"}
    assert api("POST", f"{url}/decision", "analist", json=body).status_code == 403
    assert api("POST", f"{url}/decision", "onaylayan", json=body).status_code == 200
    assert api("POST", f"{url}/decision", "onaylayan", json=body).status_code == 409
    trail = api("GET", "/api/audit", "analist").json()
    assert trail["chain"] == {"valid": True, "broken_at": None, "count": 3}


def test_creator_cannot_approve_even_after_role_change(api, conn):
    rec = api("POST", REC, "analist", json={}).json()
    conn.execute("UPDATE users SET role = 'onaylayan' WHERE name = 'analist_1'")
    r = api("POST", f"{REC}/{rec['id']}/decision", "analist", json={"decision": "onaylandi", "note": "kendi önerim"})
    assert r.status_code == 403


def test_bad_input_and_unreachable_target(api):
    assert api("POST", REC, "analist", json={"max_change": 0.3}).status_code == 422
    r = api("POST", REC, "analist", json={"target_pct": 99, "max_change": 0.5})
    assert r.status_code == 422 and "en fazla" in r.json()["detail"]


def test_tampering_breaks_the_chain(api, conn):
    for _ in range(3):
        api("POST", REC, "analist", json={})
    conn.execute("UPDATE audit_log SET actor = 'baskasi' WHERE seq = 2")
    assert security.verify_chain(conn) == {"valid": False, "broken_at": 2, "count": 2}


def test_keys_are_not_stored_in_plain_text(conn):
    key = security.create_user(conn, "x", "analist")
    assert key not in str([tuple(r) for r in conn.execute("SELECT * FROM users")])


@pytest.mark.parametrize("change", ["status = 'onaylandi'", "result = '{}'", "created_by = 'onaylayan_1'"])
def test_altered_recommendation_is_reported_and_cannot_be_approved(api, conn, change):
    rec = api("POST", REC, "analist", json={}).json()
    assert api("GET", "/api/audit", "analist").json()["altered"] == []
    conn.execute(f"UPDATE recommendations SET {change}")
    audit = api("GET", "/api/audit", "analist").json()
    assert audit["chain"]["valid"] and audit["altered"] == [rec["id"]]
    body = {"decision": "onaylandi", "note": "uygun görüldü"}
    assert api("POST", f"{REC}/{rec['id']}/decision", "onaylayan", json=body).status_code in (403, 409)


def test_missing_data_is_explained(api, conn):
    conn.execute("DELETE FROM deposits WHERE product_id = 'kitle_92'")
    for r in (api("GET", "/api/overview", "analist"), api("POST", REC, "analist", json={})):
        assert r.status_code == 503 and "Kitle 92 gün" in r.json()["detail"]


@pytest.mark.parametrize("payload", ["bozuk", "{}", "1"])
def test_unreadable_audit_row_does_not_crash_the_screen(api, conn, payload):
    rec = api("POST", REC, "analist", json={}).json()
    conn.execute("UPDATE audit_log SET payload = ?", (payload,))
    audit = api("GET", "/api/audit", "analist").json()
    assert not audit["chain"]["valid"] and audit["altered"] == [rec["id"]]


def test_broken_chain_blocks_decisions(api, conn):
    """Öneri ile özeti birlikte değiştirilse bile zincir bozulur ve karar verilemez."""
    rec = api("POST", REC, "analist", json={}).json()
    conn.execute("UPDATE recommendations SET result = '{}'")
    payload = json.loads(conn.execute("SELECT payload FROM audit_log").fetchone()[0])
    conn.execute("UPDATE audit_log SET payload = ?", (json.dumps({**payload, "sonuc_ozeti": security.result_hash("{}")}),))
    assert security.altered_recommendations(conn) == []
    r = api("POST", f"{REC}/{rec['id']}/decision", "onaylayan", json={"decision": "onaylandi", "note": "uygun görüldü"})
    assert r.status_code == 409
