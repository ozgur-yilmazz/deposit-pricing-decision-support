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
