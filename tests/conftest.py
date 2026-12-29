import pytest
from fastapi.testclient import TestClient

from app import config, db, ingest, security, synth


@pytest.fixture(scope="session")
def raw(tmp_path_factory):
    folder = tmp_path_factory.mktemp("raw")
    synth.generate(folder)
    return folder


@pytest.fixture
def conn(raw, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    c = db.connect()
    db.init(c)
    ingest.load(c, raw)
    yield c
    c.close()


@pytest.fixture
def api(conn):
    from app.main import app
    keys = {role: security.create_user(conn, f"{role}_1", role) for role in ("analist", "onaylayan")}
    client = TestClient(app)

    def call(method, path, role=None, **kw):
        return client.request(method, path, headers={"X-API-Key": keys[role]} if role else {}, **kw)
    return call
