"""Tarayıcıda çalışan demo: aynı uygulama, sunucusuz çağrı."""
import asyncio
import io
import json
import zipfile

import anyio.to_thread
import pytest

from app import config
from demo import build, runtime


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "demo.db")
    monkeypatch.setattr(anyio.to_thread, "run_sync", anyio.to_thread.run_sync)  # start() değiştirir, sonra geri alınır
    keys = json.loads(runtime.start())

    def call(role, method, path, body=None):
        out = json.loads(asyncio.run(runtime.call(method, path, keys.get(role, ""), body and json.dumps(body))))
        return out["status"], json.loads(out["body"])
    return call


def test_whole_flow_without_a_server(demo):
    status, rec = demo("analist", "POST", "/api/recommendations", {"target_pct": 70})
    assert status == 201
    decision = {"decision": "onaylandi", "note": "uygun görüldü"}
    path = f"/api/recommendations/{rec['id']}/decision"
    assert demo("analist", "POST", path, decision)[0] == 403
    assert demo("onaylayan", "POST", path, decision) == (200, {"id": rec["id"], "status": "onaylandi"})
    assert demo(None, "GET", "/api/audit")[0] == 401
    assert demo("analist", "POST", "/api/recommendations", {"target_pct": 500})[0] == 422


def test_package_holds_only_listed_files():
    names = zipfile.ZipFile(io.BytesIO(build.app_zip())).namelist()
    assert "app/main.py" in names and "runtime.py" in names
    assert all(n == "runtime.py" or n == "sql/schema.sql" or n.startswith(("app/", "external/")) and n.endswith((".py", ".csv")) for n in names)


def test_stray_data_file_is_not_published(tmp_path, monkeypatch):
    for name in ("app/a.py", "external/banka_faizleri.csv", "external/musteriler.csv"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    monkeypatch.setattr(build, "ROOT", tmp_path)
    assert zipfile.ZipFile(io.BytesIO(build.app_zip())).namelist() == ["app/a.py", "external/banka_faizleri.csv", "runtime.py"]


def test_page_only_gains_the_demo_script():
    html = (config.ROOT / "app/static/index.html").read_text(encoding="utf-8")
    page = build.page(html)
    assert ' id="login" hidden' in page
    assert page.count("demo.js") == 1 and "connect-src 'self'" in page
    with pytest.raises(SystemExit):
        build.page("<html></html>")
