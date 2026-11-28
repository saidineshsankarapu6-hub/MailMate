"""
Pulls useful details out of an email's text using pattern matching (regex).

Still NO AI — just "find text that looks like X":
  * important_date : a deadline / exam date / interview date
  * organization   : company, exam board, or course platform
  * title          : job title, exam name, or course name
  * link           : the first useful http link in the body
"""
import re
from datetime import datetime

from classifier import CATEGORY_LABELS  # noqa: F401 (kept for reference)

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# Known organisation names we can recognise directly in the text.
KNOWN_ORGS = {
    "gate": "GATE (IISc/IITs)", "goaps": "GATE (IISc/IITs)", "cat": "CAT (IIMs)",
    "jee": "JEE", "neet": "NEET", "gre": "GRE", "gmat": "GMAT",
    "nptel": "NPTEL", "swayam": "SWAYAM", "coursera": "Coursera", "udemy": "Udemy",
    "edx": "edX", "ssc": "SSC", "upsc": "UPSC", "ibps": "IBPS", "rrb": "RRB",
    "sbi": "SBI", "railway": "Indian Railways",
}


def _normalize_date(day: int, month: int, year: int) -> str | None:
    try:
        return datetime(year, month, day).strftime("%Y-%m-%d")
    except ValueError:
        return None


def extract_date(text: str) -> tuple[str | None, str | None]:
    """
    Return (YYYY-MM-DD, label) for the most useful date we can find, else (None, None).
    The label describes what the date means based on nearby words.
    """
    t = text.lower()
    found: str | None = None

    # Pattern A: "12 Jan 2026" / "12 January 2026" / "12th Jan 2026"
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\s+(\d{4})", t)
    if m and m.group(2)[:3] in MONTHS:
        found = _normalize_date(int(m.group(1)), MONTHS[m.group(2)[:3]], int(m.group(3)))

    # Pattern B: "Jan 12, 2026" / "January 12 2026"
    if not found:
        m = re.search(r"([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", t)
        if m and m.group(1)[:3] in MONTHS:
            found = _normalize_date(int(m.group(2)), MONTHS[m.group(1)[:3]], int(m.group(3)))

    # Pattern C: "12/01/2026" or "12-01-2026" (day-month-year, common in India)
    if not found:
        m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", t)
        if m:
            found = _normalize_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    if not found:
        return None, None

    # What does this date mean? Look for nearby keywords.
    label = "Important date"
    if any(w in t for w in ["last date", "deadline", "closes on", "due", "submit by"]):
        label = "Deadline"
    elif any(w in t for w in ["admit card", "hall ticket"]):
        label = "Admit card"
    elif any(w in t for w in ["exam date", "exam on", "test date", "exam schedule"]):
        label = "Exam date"
    elif "interview" in t:
        label = "Interview"
    elif "result" in t:
        label = "Result date"
    return found, label


def extract_organization(sender_email: str, sender_name: str, subject: str,
                         body: str, category: str) -> str | None:
    """Best-effort guess of the company / exam board / platform."""
    text = f"{subject} {body}".lower()

    # 1. For jobs, try "application to X" / "at X" patterns in the subject FIRST,
    #    so a real company name (e.g. Google) wins over a generic exam keyword.
    if category == "JOB":
        m = re.search(r"(?:application (?:to|at|for)|at)\s+([A-Z][A-Za-z0-9&.\- ]{2,40})", subject)
        if m:
            return m.group(1).strip().rstrip(".")

    # 2. A directly recognised name — but match WHOLE words only, so "cat" does
    #    not match inside "appli-cat-ion" or "notifi-cat-ion".
    sender = sender_email.lower()
    for key, name in KNOWN_ORGS.items():
        if re.search(rf"\b{re.escape(key)}\b", text) or re.search(rf"\b{re.escape(key)}\b", sender):
            return name

    # 3. Fall back to a clean sender name, or the sender's domain.
    if sender_name and "@" not in sender_name and len(sender_name) <= 40:
        clean = re.sub(r"\b(team|careers|jobs|no.?reply|notifications?|hr|recruiting)\b",
                       "", sender_name, flags=re.I).strip()
        if clean:
            return clean
    domain = sender_email.split("@")[-1] if "@" in sender_email else ""
    if domain:
        return domain.split(".")[0].capitalize()
    return None


def extract_title(subject: str, body: str, category: str) -> str | None:
    """Guess a job title / exam name / course name from the subject line."""
    subj = subject.strip()
    if not subj:
        return None

    if category == "JOB":
        # Common job keywords -> keep the subject as the title (trimmed).
        if re.search(r"(engineer|developer|intern|analyst|manager|designer|"
                     r"scientist|consultant|associate|trainee)", subj, re.I):
            return subj[:120]

    if category == "COURSE":
        m = re.search(r"(?:course|assignment|week\s*\d+)[:\-]?\s*(.+)", subj, re.I)
        if m:
            return m.group(1).strip()[:120]

    # Default: the subject line itself is a reasonable title.
    return subj[:120]


def extract_link(body: str) -> str | None:
    m = re.search(r"https?://[^\s<>\"')]+", body)
    return m.group(0)[:500] if m else None
