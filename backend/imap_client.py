"""
Reads email from Gmail over IMAP using only Python's standard library.

We connect, go to the INBOX, ask for messages newer than SYNC_DAYS, download
them, and turn each one into a simple Python dict the rest of the app can use.

Nothing is changed in your mailbox — we only READ (we never delete or send).
"""
import email
import email.message  # load submodules explicitly so they always resolve,
import email.utils     # even when the app is imported without a web framework
import imaplib
import logging
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.utils import parsedate_to_datetime

from config import settings
from database import get_meta_int, set_meta

log = logging.getLogger("mailmate")


class ImapError(Exception):
    """Raised when we cannot connect or log in (shown nicely to the user)."""


def _safe_decode(raw: bytes, enc: str | None) -> str:
    """Decode bytes, tolerating junk/unknown charsets (common in spam)."""
    for e in (enc, "utf-8", "latin-1"):
        if not e:
            continue
        try:
            return raw.decode(e, errors="replace")
        except (LookupError, TypeError):
            continue  # e.g. charset "unknown-8bit" — try the next one
    return raw.decode("utf-8", errors="replace")


def _decode(value: str | None) -> str:
    """Decode an email header that may be encoded (e.g. =?UTF-8?...?=)."""
    if not value:
        return ""
    try:
        parts = decode_header(value)
    except Exception:
        return str(value)
    out = ""
    for text, enc in parts:
        if isinstance(text, bytes):
            out += _safe_decode(text, enc)
        else:
            out += text
    return out.strip()


def _body_text(msg: email.message.Message) -> str:
    """Extract readable text from an email (prefers plain text over HTML)."""
    if msg.is_multipart():
        # First pass: look for a plain-text part.
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and \
                    "attachment" not in str(part.get("Content-Disposition", "")):
                return _payload(part)
        # Fall back to HTML, stripped of tags.
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                return _strip_html(_payload(part))
        return ""
    if msg.get_content_type() == "text/html":
        return _strip_html(_payload(msg))
    return _payload(msg)


def _payload(part: email.message.Message) -> str:
    try:
        raw = part.get_payload(decode=True)
        if raw is None:
            return ""
        return _safe_decode(raw, part.get_content_charset())
    except Exception:
        return ""


def _strip_html(html: str) -> str:
    import re
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def test_connection() -> None:
    """Try to log in; raise ImapError with a clear message if it fails."""
    if not settings.gmail_configured:
        raise ImapError("Gmail is not configured. Fill GMAIL_ADDRESS and "
                        "GMAIL_APP_PASSWORD in backend/.env")
    try:
        conn = imaplib.IMAP4_SSL(settings.IMAP_HOST, settings.IMAP_PORT)
        conn.login(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD)
        conn.logout()
    except imaplib.IMAP4.error:
        raise ImapError("Login failed. Check the email address and make sure you used a "
                        "Gmail App Password (not your normal password).")
    except Exception as e:
        raise ImapError(f"Could not reach the mail server: {e}")


def fetch_recent() -> list[dict]:
    """
    Download recent messages from the Inbox (and the Spam folder, if enabled) and
    return them as a list of dicts:
      { message_key, sender_email, sender_name, subject, body, received_at, from_spam }
    """
    if not settings.gmail_configured:
        raise ImapError("Gmail is not configured. Fill in backend/.env first.")

    try:
        conn = imaplib.IMAP4_SSL(settings.IMAP_HOST, settings.IMAP_PORT)
        conn.login(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD)
    except imaplib.IMAP4.error:
        raise ImapError("Login failed — check your app password in backend/.env.")
    except Exception as e:
        raise ImapError(f"Could not connect to Gmail: {e}")

    # (folder, meta key for its last-UID, whether it is the Spam folder)
    folders = [(settings.IMAP_FOLDER, "last_uid", False)]
    if settings.SCAN_SPAM:
        folders.append((settings.SPAM_FOLDER, "last_uid_spam", True))

    messages: list[dict] = []
    try:
        for folder, meta_key, from_spam in folders:
            try:
                messages.extend(_fetch_from_folder(conn, folder, meta_key, from_spam))
            except Exception as e:
                # A missing/renamed folder (e.g. non-Gmail Spam path) shouldn't
                # break the whole sync — just skip it.
                log.warning("Skipping folder %s: %s", folder, e)
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    return messages


def _fetch_from_folder(conn, folder: str, meta_key: str, from_spam: bool) -> list[dict]:
    """Incrementally fetch new messages from one IMAP folder."""
    status, _ = conn.select(folder, readonly=True)  # readonly = we never change mail
    if status != "OK":
        raise ImapError(f"Could not open folder {folder}")

    # IMAP UIDs are stable per folder; we remember the highest one already seen,
    # so later syncs download ONLY new mail from that folder.
    last_uid = get_meta_int(meta_key, 0)

    if last_uid > 0:
        status, data = conn.uid("search", None, f"UID {last_uid + 1}:*")
        uids = [u for u in (data[0].split() if data and data[0] else [])
                if int(u) > last_uid]
    else:
        since = (datetime.now(timezone.utc)
                 - timedelta(days=settings.SYNC_DAYS)).strftime("%d-%b-%Y")
        status, data = conn.uid("search", None, f'(SINCE "{since}")')
        uids = (data[0].split() if data and data[0] else [])[-settings.MAX_EMAILS:]

    if status != "OK":
        return []

    out: list[dict] = []
    max_uid = last_uid
    for uid in uids:
        status, raw = conn.uid("fetch", uid, "(RFC822)")
        if status != "OK" or not raw or not raw[0]:
            continue
        uid_int = int(uid)
        max_uid = max(max_uid, uid_int)
        try:
            msg = email.message_from_bytes(raw[0][1])
            sender_name, sender_email = _parse_from(msg.get("From", ""))
            key = (msg.get("Message-ID") or f"{folder}-uid-{uid_int}").strip()
            out.append({
                "message_key": key[:500],
                "sender_email": sender_email,
                "sender_name": sender_name,
                "subject": _decode(msg.get("Subject")),
                "body": _body_text(msg)[:20000],  # cap very long bodies
                "received_at": _received_at(msg),
                "from_spam": from_spam,
            })
        except Exception as e:
            # One malformed message (common in Spam) must not stop the rest.
            log.warning("Skipping message uid %s in %s: %s", uid_int, folder, e)

    if max_uid > last_uid:
        set_meta(meta_key, max_uid)
    return out


def _parse_from(raw_from: str) -> tuple[str, str]:
    decoded = _decode(raw_from)
    name, addr = email.utils.parseaddr(decoded)
    return name, addr.lower()


def _received_at(msg: email.message.Message) -> str:
    try:
        dt = parsedate_to_datetime(msg.get("Date"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return datetime.now(timezone.utc).isoformat()
