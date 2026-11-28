"""
The processing pipeline: takes raw emails and runs them through the whole flow.

For each email:
    already seen? -> skip
    classify      -> is it relevant, and which category?
    not relevant  -> remember it as "seen" (so we don't re-check it) but DON'T
                     store its content  (privacy: we only COUNT junk)
    relevant      -> extract details -> save a row in the `emails` table

Returns a small summary used by the dashboard / "Sync Now" button.
"""
from classifier import classify
from database import get_conn
from extractor import (extract_date, extract_link, extract_organization,
                       extract_title)
from imap_client import fetch_recent


def _snippet(body: str, length: int = 180) -> str:
    text = " ".join(body.split())
    return text[:length]


def process_emails(raw_emails: list[dict]) -> dict:
    stored = 0
    skipped = 0

    with get_conn() as conn:
        for em in raw_emails:
            key = em["message_key"]

            # Have we already handled this exact message?
            if conn.execute("SELECT 1 FROM seen WHERE message_key = ?", (key,)).fetchone():
                continue

            result = classify(em["sender_email"], em["subject"], em["body"])

            # Always mark as seen so we never re-process it.
            conn.execute("INSERT OR IGNORE INTO seen (message_key) VALUES (?)", (key,))

            if not result.is_relevant:
                skipped += 1
                continue  # junk/spam: counted, never stored

            # --- extract the useful details ---
            date_val, date_label = extract_date(f"{em['subject']} {em['body']}")
            org = extract_organization(em["sender_email"], em["sender_name"],
                                       em["subject"], em["body"], result.category)
            title = extract_title(em["subject"], em["body"], result.category)
            link = extract_link(em["body"])
            action = 1 if date_label in ("Deadline", "Admit card", "Interview") else 0

            conn.execute(
                """INSERT OR IGNORE INTO emails
                   (message_key, sender_email, sender_name, subject, snippet, received_at,
                    category, status, organization, title, confidence, reason,
                    important_date, date_label, action_required, link, from_spam, body_text)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, em["sender_email"], em["sender_name"], em["subject"],
                 _snippet(em["body"]), em["received_at"],
                 result.category, result.status, org, title, result.confidence,
                 result.reason, date_val, date_label, action, link,
                 1 if em.get("from_spam") else 0,
                 (em["body"] or "")[:15000]),  # full readable body for the detail view
            )
            stored += 1

        conn.execute(
            "INSERT INTO sync_log (fetched, stored, skipped, message) VALUES (?,?,?,?)",
            (len(raw_emails), stored, skipped, "ok"),
        )

    return {"fetched": len(raw_emails), "stored": stored, "skipped": skipped}


def run_sync() -> dict:
    """Fetch from Gmail and process. Raises ImapError if Gmail isn't reachable."""
    raw = fetch_recent()
    return process_emails(raw)


def reclassify_all() -> dict:
    """
    Re-run the current classification rules on emails ALREADY stored, and update
    their category/status in place. Useful after the rules change (e.g. adding
    the LinkedIn section) so old mail is re-sorted without downloading again.

    Only category/status/confidence/reason are updated; the extracted date,
    organization and title (taken from the full body at sync time) are kept.
    """
    from classifier import classify

    updated = 0
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, sender_email, subject, snippet, category FROM emails"
        ).fetchall()
        for r in rows:
            res = classify(r["sender_email"] or "", r["subject"] or "", r["snippet"] or "")
            if not res.is_relevant:
                # Re-sort only has the short snippet to work with, so it must NOT
                # delete anything (the full body may hold keywords it can't see).
                # A full re-sync is the accurate way to drop now-irrelevant mail.
                continue
            conn.execute(
                "UPDATE emails SET category=?, status=?, confidence=?, reason=? WHERE id=?",
                (res.category, res.status, res.confidence, res.reason, r["id"]),
            )
            updated += 1
    return {"updated": updated}


def full_resync() -> dict:
    """
    Wipe the stored mail + sync position and re-read everything from Gmail with
    the CURRENT rules, using full email bodies (the accurate classification).
    Used after a rules change so nothing is wrongly kept or dropped.
    """
    with get_conn() as conn:
        conn.execute("DELETE FROM emails")
        conn.execute("DELETE FROM seen")
        conn.execute("DELETE FROM meta WHERE k IN ('last_uid', 'last_uid_spam')")
    return run_sync()
