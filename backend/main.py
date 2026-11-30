"""
MailMate web server (FastAPI).

Responsibilities:
  * expose a small REST API under /api/...
  * serve the frontend (index.html, app.js, styles.css) so ONE command runs
    the whole app:  uvicorn main:app --reload

Run from the backend folder:
    uvicorn main:app --reload
Then open http://127.0.0.1:8000
"""
import asyncio
import logging
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from classifier import CATEGORY_LABELS
from config import settings
from database import get_conn, init_db
from imap_client import ImapError, test_connection
from pipeline import reclassify_all, run_sync

log = logging.getLogger("mailmate")
app = FastAPI(title="MailMate", version="1.0.0")

# Signed, HttpOnly session cookie that remembers you're logged in.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SESSION_SECRET,
    session_cookie="mm_session",
    same_site="lax",
    https_only=False,  # true only matters behind HTTPS; lax works either way
    max_age=60 * 60 * 24 * 30,  # stay logged in for 30 days
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def require_auth(request: Request):
    """Block the request when a password is set and the user isn't logged in."""
    if settings.login_required and not request.session.get("auth"):
        raise HTTPException(status_code=401, detail="Login required")


@app.on_event("startup")
async def _startup():
    init_db()
    # Option 2: start the background auto-sync loop (runs while the server is up).
    if settings.AUTO_SYNC_ENABLED:
        asyncio.create_task(_auto_sync_loop())


async def _auto_sync_loop():
    """Every AUTO_SYNC_MINUTES, pull new mail in the background (non-blocking)."""
    await asyncio.sleep(8)  # let startup finish first
    while True:
        if settings.gmail_configured:
            try:
                # run_sync does blocking IO, so run it in a worker thread.
                result = await asyncio.to_thread(run_sync)
                log.info("Auto-sync: %s", result)
            except Exception as e:  # never let the loop die
                log.warning("Auto-sync skipped: %s", e)
        await asyncio.sleep(max(1, settings.AUTO_SYNC_MINUTES) * 60)


# ---------------------------------------------------------------------------
# Auth (these endpoints are public)
# ---------------------------------------------------------------------------

@app.get("/api/auth")
def auth_state(request: Request):
    """Pre-login check: does the app need a password, and am I logged in?"""
    return {
        "loginRequired": settings.login_required,
        "authenticated": (not settings.login_required) or bool(request.session.get("auth")),
    }


@app.post("/api/login")
def login(request: Request, body: dict):
    password = (body or {}).get("password", "")
    if not settings.login_required:
        return {"ok": True}  # no password configured → nothing to log in to
    if not password or password != settings.APP_PASSWORD:
        raise HTTPException(status_code=401, detail="Wrong password")
    request.session["auth"] = True
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


# ---------------------------------------------------------------------------
# API (everything below requires login when a password is set)
# ---------------------------------------------------------------------------

@app.get("/api/status")
def status(_: None = Depends(require_auth)):
    """Tells the UI whether Gmail is configured and shows the last sync."""
    with get_conn() as conn:
        last = conn.execute(
            "SELECT started_at, fetched, stored, skipped FROM sync_log "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        total = conn.execute("SELECT COUNT(*) c FROM emails").fetchone()["c"]
    return {
        "gmailConfigured": settings.gmail_configured,
        "gmailAddress": settings.GMAIL_ADDRESS if settings.gmail_configured else None,
        "totalTracked": total,
        "lastSync": dict(last) if last else None,
    }


@app.post("/api/sync")
def sync(_: None = Depends(require_auth)):
    """Pull new mail from Gmail and classify it."""
    try:
        result = run_sync()
    except ImapError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result


@app.get("/api/cron/sync")
@app.post("/api/cron/sync")
def cron_sync(key: str = ""):
    """Triggered by an external scheduler (not a logged-in user). Key-protected."""
    if not settings.CRON_KEY or key != settings.CRON_KEY:
        raise HTTPException(status_code=403, detail="Forbidden")
    try:
        return run_sync()
    except ImapError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/reclassify")
def reclassify(_: None = Depends(require_auth)):
    """Re-sort emails already stored, using the current rules (no re-download)."""
    return reclassify_all()


@app.post("/api/test-connection")
def test_conn(_: None = Depends(require_auth)):
    try:
        test_connection()
    except ImapError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "message": "Connected to Gmail successfully."}


@app.get("/api/dashboard")
def dashboard(_: None = Depends(require_auth)):
    """Counts per category + upcoming dates, for the overview screen."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT category, COUNT(*) c FROM emails GROUP BY category"
        ).fetchall()
        counts = {r["category"]: r["c"] for r in rows}

        categories = [
            {"key": k, "label": v, "count": counts.get(k, 0)}
            for k, v in CATEGORY_LABELS.items()
        ]

        upcoming = conn.execute(
            """SELECT id, category, title, organization, important_date, date_label
               FROM emails
               WHERE important_date IS NOT NULL AND important_date >= date('now')
               ORDER BY important_date ASC LIMIT 15"""
        ).fetchall()

        action = conn.execute(
            "SELECT COUNT(*) c FROM emails WHERE action_required = 1"
        ).fetchone()["c"]

        # Emails received today (in the computer's local timezone).
        today = conn.execute(
            "SELECT COUNT(*) c FROM emails "
            "WHERE date(received_at, 'localtime') = date('now', 'localtime')"
        ).fetchone()["c"]

    return {
        "categories": categories,
        "totalTracked": sum(counts.values()),
        "actionRequired": action,
        "todayCount": today,
        "upcoming": [dict(r) for r in upcoming],
    }


def _strip_body(rows):
    """Drop the heavy body_text from list results (only the detail view needs it)."""
    out = []
    for r in rows:
        d = dict(r)
        d.pop("body_text", None)
        out.append(d)
    return out


@app.get("/api/today")
def today_items(_: None = Depends(require_auth)):
    """Emails that arrived today (local date), newest first."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM emails "
            "WHERE date(received_at, 'localtime') = date('now', 'localtime') "
            "ORDER BY received_at DESC"
        ).fetchall()
    return _strip_body(rows)


@app.get("/api/items")
def list_items(category: str | None = None, q: str | None = None, limit: int = 200,
               _: None = Depends(require_auth)):
    """List tracked emails, optionally filtered by category or search text."""
    sql = "SELECT * FROM emails WHERE 1=1"
    params: list = []
    if category and category != "ALL":
        sql += " AND category = ?"
        params.append(category)
    if q:
        sql += " AND (subject LIKE ? OR organization LIKE ? OR title LIKE ? OR sender_email LIKE ?)"
        like = f"%{q}%"
        params += [like, like, like, like]
    sql += " ORDER BY received_at DESC LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return _strip_body(rows)


@app.get("/api/items/{item_id}")
def get_item(item_id: int, _: None = Depends(require_auth)):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (item_id,)).fetchone()
        if row:
            conn.execute("UPDATE emails SET is_read = 1 WHERE id = ?", (item_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return dict(row)


@app.patch("/api/items/{item_id}")
def update_item(item_id: int, body: dict, _: None = Depends(require_auth)):
    """Let the student fix a wrong category or status by hand."""
    allowed = {"category", "status", "organization", "title", "important_date", "date_label"}
    fields = {k: v for k, v in body.items() if k in allowed}
    if not fields:
        raise HTTPException(status_code=400, detail="Nothing to update")
    sets = ", ".join(f"{k} = ?" for k in fields)
    with get_conn() as conn:
        exists = conn.execute("SELECT 1 FROM emails WHERE id = ?", (item_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Not found")
        conn.execute(f"UPDATE emails SET {sets} WHERE id = ?", [*fields.values(), item_id])
    return {"ok": True}


@app.delete("/api/items/{item_id}")
def delete_item(item_id: int, _: None = Depends(require_auth)):
    with get_conn() as conn:
        conn.execute("DELETE FROM emails WHERE id = ?", (item_id,))
    return {"ok": True}


@app.post("/api/items/bulk-delete")
def bulk_delete(body: dict, _: None = Depends(require_auth)):
    """Delete several emails from MailMate at once (never touches Gmail)."""
    raw = (body or {}).get("ids") or []
    ids = [int(i) for i in raw if str(i).lstrip("-").isdigit()]
    if not ids:
        return {"deleted": 0}
    with get_conn() as conn:
        placeholders = ",".join("?" * len(ids))
        cur = conn.execute(f"DELETE FROM emails WHERE id IN ({placeholders})", ids)
        deleted = cur.rowcount
    return {"deleted": deleted}


# ---------------------------------------------------------------------------
# Serve the frontend (mounted last so it doesn't shadow /api routes)
# ---------------------------------------------------------------------------

@app.get("/")
def index():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/login")
def login_page():
    return FileResponse(FRONTEND_DIR / "login.html")


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
