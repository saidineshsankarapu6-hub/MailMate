"""
Tiny database layer using Python's built-in sqlite3.

SQLite stores everything in a single file (mailmate.db) — there is no database
server to install or run, which keeps the project easy to set up.

Two tables:
  * emails    -> one row per RELEVANT email we decided to keep and track.
  * seen      -> remembers which messages we already processed, so we never
                 handle the same email twice (and so non-relevant mail is
                 *counted* but its content is never stored -> privacy).
  * sync_log  -> a short history of each "Sync Now" run (for the dashboard).
"""
import sqlite3
from contextlib import contextmanager

from config import settings


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row  # lets us read columns by name, like a dict
    conn.execute("PRAGMA journal_mode = WAL;")  # better for concurrent reads
    return conn


@contextmanager
def get_conn():
    """Use as:  with get_conn() as conn: ...  (auto commit / close)."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create the tables if they don't exist yet. Safe to call every startup."""
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS emails (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                message_key      TEXT UNIQUE,          -- message-id or uid
                sender_email     TEXT,
                sender_name      TEXT,
                subject          TEXT,
                snippet          TEXT,                 -- short preview of the body
                received_at      TEXT,                 -- ISO date string

                category         TEXT,                 -- JOB / EXAM / COURSE / GOVT / STUDY
                status           TEXT,                 -- e.g. APPLIED, ADMIT_CARD, ASSIGNMENT...
                organization     TEXT,                 -- company / exam board / platform
                title            TEXT,                 -- job title / exam / course name
                confidence       REAL,                 -- 0.0 - 1.0
                reason           TEXT,                 -- human-readable "why this category"

                important_date   TEXT,                 -- extracted deadline / exam date (YYYY-MM-DD)
                date_label       TEXT,                 -- what that date means ("Exam date", "Deadline"...)
                action_required  INTEGER DEFAULT 0,    -- 1 if the student needs to do something
                link             TEXT,                 -- first useful URL found in the email

                from_spam        INTEGER DEFAULT 0,    -- 1 if rescued from the Spam folder
                is_read          INTEGER DEFAULT 0,
                created_at       TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS seen (
                message_key  TEXT PRIMARY KEY,
                seen_at      TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS sync_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at   TEXT DEFAULT (datetime('now')),
                fetched      INTEGER DEFAULT 0,
                stored       INTEGER DEFAULT 0,
                skipped      INTEGER DEFAULT 0,
                message      TEXT
            );

            -- Small key/value store. We use it to remember the highest IMAP UID
            -- we've already fetched, so each sync only downloads NEW mail.
            CREATE TABLE IF NOT EXISTS meta (
                k  TEXT PRIMARY KEY,
                v  TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_emails_category ON emails(category);
            CREATE INDEX IF NOT EXISTS idx_emails_date     ON emails(important_date);
            """
        )
        _add_column_if_missing(conn, "emails", "from_spam", "INTEGER DEFAULT 0")
        _add_column_if_missing(conn, "emails", "body_text", "TEXT")  # full readable body


def _add_column_if_missing(conn, table: str, column: str, decl: str) -> None:
    """SQLite has no 'ADD COLUMN IF NOT EXISTS', so check first (DB migration)."""
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def get_meta_int(key: str, default: int = 0) -> int:
    with get_conn() as conn:
        row = conn.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
    try:
        return int(row["v"]) if row else default
    except (TypeError, ValueError):
        return default


def set_meta(key: str, value) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO meta (k, v) VALUES (?, ?) "
            "ON CONFLICT(k) DO UPDATE SET v = excluded.v",
            (key, str(value)),
        )
