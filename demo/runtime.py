"""Uygulamanın kendisini ziyaretçinin tarayıcısında çalıştırır (Pyodide). Sunucu yoktur.

Ekran /api isteklerini ağa göndermez; bu dosya onları doğrudan FastAPI uygulamasına verir.
Veritabanı sayfanın belleğindedir: her ziyaretçinin kendi kopyası vardır, sayfa kapanınca silinir.
"""
import json

import anyio.to_thread


async def _inline(func, *args, **_):
    return func(*args)


def start() -> str:
    """Veriyi üretir, yükler; bu sekmeye özel iki geçici anahtar döner."""
    anyio.to_thread.run_sync = _inline  # tarayıcıda iş parçacığı açılamaz
    from app import config, db, ingest, security, synth
    conn = db.connect()
    db.init(conn)
    synth.generate(config.DATA_DIR / "raw")
    ingest.load(conn, config.DATA_DIR / "raw")
    keys = {role: security.create_user(conn, f"{role}_demo", role) for role in ("analist", "onaylayan")}
    conn.close()
    return json.dumps(keys)


async def call(method: str, path: str, key: str, body: str | None) -> str:
    """Tek bir isteği uygulamaya verir, {"status", "body"} döner."""
    from app.main import app
    status, chunks, sent = 500, [], False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": (body or "").encode(), "more_body": False}

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "https",
               "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "", "client": None, "server": None,
               "headers": [(b"host", b"demo"), (b"content-type", b"application/json"), (b"x-api-key", key.encode())]},
              receive, send)
    return json.dumps({"status": status, "body": b"".join(chunks).decode()})
