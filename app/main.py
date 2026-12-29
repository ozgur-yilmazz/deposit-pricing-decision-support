import json
import sqlite3
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import attract, bank_rates, config, db, explain, model, pricing, security

app = FastAPI(title="Mevduat Fiyatlama Karar Destek", version="1.0")
PAGE = Path(__file__).parent / "static" / "index.html"


def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


def current_user(conn: Conn, x_api_key: Annotated[str, Header()] = "") -> sqlite3.Row:
    user = security.find_user(conn, x_api_key)
    if user is None:
        raise HTTPException(401, "Geçersiz erişim anahtarı")
    return user


User = Annotated[sqlite3.Row, Depends(current_user)]


def require(user: sqlite3.Row, role: str) -> None:
    if user["role"] != role:
        raise HTTPException(403, f"Bu işlem için '{role}' rolü gerekir")


class ScenarioIn(BaseModel):
    target_pct: float = Field(70, ge=0, le=100)
    max_change: float = Field(1.5, ge=0, le=3, multiple_of=config.RATE_STEP)
    shock_bp: int = Field(0, ge=-1000, le=1000)


class AttractIn(BaseModel):
    segment: Literal["kitle", "varlikli"]
    tenor: Literal[32, 92, 181]
    rate: float = Field(ge=1, le=100)
    pool_mn: float = Field(10_000, gt=0, le=10_000_000)
    leak_pct: float = Field(config.CAMPAIGN_LEAK * 100, ge=0, le=100)


class DecisionIn(BaseModel):
    decision: Literal["onaylandi", "reddedildi"]
    note: str = Field(min_length=5, max_length=500)


class ExplainIn(BaseModel):
    provider: Literal["sablon", "claude", "hatali_ornek"] = "sablon"
    lang: Literal["tr", "en"] = "tr"


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/docs"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(model.DataIncomplete)
def data_incomplete(request, err):
    return JSONResponse({"detail": str(err)}, status_code=503)


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(PAGE)


@app.get("/api/overview")
def overview(conn: Conn, user: User):
    """Ekranın açılışında gereken her şey: varsayımlar, veri kalitesi, model kalitesi."""
    models = model.fit_all(conn)
    policy = conn.execute(
        "SELECT effective_date, rate FROM policy_rates WHERE effective_date <= (SELECT MAX(week) FROM deposits) "
        "ORDER BY effective_date DESC LIMIT 1").fetchone()
    return {
        "user": dict(user), "providers": list(explain.available_providers()),
        "assumptions": {
            "policy_rate": dict(policy) if policy else None, "reserve_remuneration": config.RESERVE_REMUNERATION,
            "reserve_ratio": config.RESERVE_RATIO, "ftp_spread": config.FTP_SPREAD,
        },
        "last_week": conn.execute("SELECT MAX(week) FROM deposits").fetchone()[0],
        "row_count": conn.execute(
            "SELECT (SELECT COUNT(*) FROM deposits) + (SELECT COUNT(*) FROM competitor_rates)").fetchone()[0],
        "quarantine": [dict(r) for r in conn.execute("SELECT source, row_no, reason FROM quarantine ORDER BY source, row_no")],
        "backtest": [{**b, "sensitivity": models[b["product_id"]].b} for b in model.backtest(conn)],
    }


@app.post("/api/recommendations", status_code=201)
def create_recommendation(body: ScenarioIn, conn: Conn, user: User):
    require(user, "analist")
    products = pricing.load_products(conn)
    try:
        result = pricing.recommend(products, body.target_pct, body.max_change, body.shock_bp)
    except pricing.TargetUnreachable as err:
        raise HTTPException(422, str(err))
    result["frontier"] = pricing.frontier(products, body.max_change, body.shock_bp)
    result["curves"] = {p.id: pricing.curve(p, body.max_change, body.shock_bp) for p in products}
    stored = json.dumps(result)
    with security.transaction(conn):
        rec_id = conn.execute(
            "INSERT INTO recommendations (created_at, created_by, result) VALUES (?, ?, ?)",
            (security.now(), user["name"], stored),
        ).lastrowid
        security.audit(conn, user["name"], "oneri_olusturuldu", {
            "id": rec_id, "girdi": result["inputs"], "sonuc_ozeti": security.result_hash(stored),
            "faizler": {x["product_id"]: x["new_rate"] for x in result["lines"]},
        })
    return {"id": rec_id, "status": "bekliyor", "created_by": user["name"], "result": result}


@app.get("/api/bank-rates")
def published_bank_rates(conn: Conn, user: User):
    """Bankaların ilan ettiği gerçek faizler ve bizim (sentetik) güncel faizimiz."""
    ours = conn.execute("SELECT p.segment, p.tenor_days AS tenor, l.our_rate AS rate FROM v_latest l "
                        "JOIN products p ON p.id = l.product_id")
    return {"banks": bank_rates.latest(conn), "ours": [dict(r) for r in ours], "ticket_tl": config.SEGMENT_AMOUNT}


@app.post("/api/attraction")
def attraction(body: AttractIn, conn: Conn, user: User):
    product = next(p for p in pricing.load_products(conn) if p.id == f"{body.segment}_{body.tenor}")
    banks = [b for b in bank_rates.latest(conn) if (b["segment"], b["tenor"]) == (body.segment, body.tenor)]
    return attract.estimate(product, body.segment, banks, body.rate, body.pool_mn, body.leak_pct / 100)


def _recommendation(conn: sqlite3.Connection, rec_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM recommendations WHERE id = ?", (rec_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Öneri bulunamadı")
    return row


@app.get("/api/recommendations/latest")
def latest_recommendation(conn: Conn, user: User):
    row = conn.execute("SELECT * FROM recommendations ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return {"id": row["id"], "status": row["status"], "created_by": row["created_by"], "result": json.loads(row["result"])}


@app.post("/api/recommendations/{rec_id}/explanation")
def create_explanation(rec_id: int, body: ExplainIn, conn: Conn, user: User):
    result = json.loads(_recommendation(conn, rec_id)["result"])
    providers = explain.available_providers()
    if body.provider not in providers:
        raise HTTPException(409, "Claude için ANTHROPIC_API_KEY tanımlı değil")
    out = explain.explain(result, providers[body.provider](), body.lang)
    with security.transaction(conn):
        security.audit(conn, user["name"], "aciklama_uretildi", {
            "id": rec_id, "istenen": body.provider, "dil": body.lang, "gosterilen": out["provider"],
            "reddedilen_deneme": sum(bool(a["errors"]) for a in out["attempts"]),
        })
    return out


@app.post("/api/recommendations/{rec_id}/decision")
def decide(rec_id: int, body: DecisionIn, conn: Conn, user: User):
    require(user, "onaylayan")
    with security.transaction(conn):
        rec = _recommendation(conn, rec_id)
        if rec["created_by"] == user["name"]:
            raise HTTPException(403, "Öneriyi hazırlayan kişi onaylayamaz")
        if rec["status"] != "bekliyor":
            raise HTTPException(409, "Bu öneri için karar zaten verilmiş")
        if not security.verify_chain(conn)["valid"] or rec_id in security.altered_recommendations(conn):
            raise HTTPException(409, "Denetim kaydı bozulmuş veya öneri bu kayıtla uyuşmuyor")
        conn.execute("UPDATE recommendations SET status = ? WHERE id = ?", (body.decision, rec_id))
        security.audit(conn, user["name"], f"oneri_{body.decision}", {"id": rec_id, "not": body.note})
    return {"id": rec_id, "status": body.decision}


@app.get("/api/audit")
def audit_trail(conn: Conn, user: User):
    rows = conn.execute("SELECT seq, ts, actor, action, payload, hash FROM audit_log ORDER BY seq DESC LIMIT 50")
    return {"chain": security.verify_chain(conn), "altered": security.altered_recommendations(conn), "entries": [dict(r) for r in rows]}
