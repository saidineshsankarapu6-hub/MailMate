"""
The "brain" of MailMate — rule-based classification (NO AI).

Given an email, it decides:
  1. Is this email RELEVANT at all, or spam/promotion we should ignore?
  2. If relevant, which CATEGORY is it?
        JOB   -> company jobs / internships
        EXAM  -> competitive exams (GATE, CAT, JEE, GRE...)
        COURSE-> online courses (NPTEL, SWAYAM, Coursera, Udemy...)
        GOVT  -> government exams (SSC, UPSC, IBPS, RRB, Railways...)
        STUDY -> general academic / college mail that isn't spam
  3. What is the STATUS within that category (Applied, Admit card, Result...)?

How it works (simple to explain):
  - We keep lists of known sender domains and keywords for each category.
  - Each match adds "points" to that category's score.
  - Spammy words add NEGATIVE points so promotions get filtered out.
  - The category with the highest score wins (if it beats a small threshold).
  - Confidence = how strong that winning score is.
"""
import re
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# 1. Signal catalogs — the lists of clues for each category.
#    (domain hits are worth more than plain keyword hits.)
# ---------------------------------------------------------------------------

JOB_DOMAINS = [
    "greenhouse.io", "lever.co", "myworkday.com", "workday.com", "ashbyhq.com",
    "smartrecruiters.com", "icims.com", "naukri.com", "indeed.com",
    "internshala.com", "hackerrank.com", "hackerearth.com", "codility.com",
    "wellfound.com", "instahyre.com", "cutshort.io", "zoho.com", "freshteam.com",
]
JOB_WORDS = [
    "your application", "application received", "we received your application",
    "applied", "job", "internship", "interview", "assessment", "coding test",
    "coding challenge", "online test", "shortlisted", "offer letter", "offer",
    "recruiter", "hiring", "opportunity", "position", "role", "ctc", "package",
    "we regret", "not selected", "moving forward", "next round", "hr round",
]

# LinkedIn is its own section. Inside it we separate emails about jobs the
# student actually applied to (or has an interview/assessment for) from all the
# other LinkedIn noise (profile views, posts, invitations, job alerts…).
LINKEDIN_DOMAINS = ["linkedin.com"]
LINKEDIN_APPLIED_WORDS = [
    "your application was sent", "application was sent to", "you applied",
    "your application to", "application was viewed", "your application was viewed",
    "application sent", "applied on linkedin", "your application",
]

EXAM_DOMAINS = [
    "iisc.ac.in", "gate.iisc.ac.in", "ntaonline.in", "iimcat.ac.in", "cdn.digialm.com",
    "nic.in", "ets.org", "mba.com",
]
EXAM_WORDS = [
    "gate", "goaps", "graduate aptitude test", "cat exam", "common admission test",
    "iim", "jee", "neet", "gre", "gmat", "toefl", "ielts", "exam city",
    "application form", "registration", "scorecard", "mock test", "exam date",
    "admit card", "hall ticket",
]

COURSE_DOMAINS = [
    "nptel.ac.in", "onlinecourses.nptel.ac.in", "swayam.gov.in", "coursera.org",
    "udemy.com", "edx.org", "udacity.com", "greatlearning.in", "futurelearn.com",
]
COURSE_WORDS = [
    "nptel", "swayam", "course", "assignment", "week ", "deadline", "enrolled",
    "enrollment", "certificate", "proctored exam", "lecture", "video",
    "submit your assignment", "quiz", "module",
]

GOVT_DOMAINS = [
    "ssc.nic.in", "upsc.gov.in", "ibps.in", "sbi.co.in", "rrbcdg.gov.in",
    "rrb.gov.in", "joinindianarmy.nic.in", "nic.in", "gov.in",
]
GOVT_WORDS = [
    "ssc", "upsc", "ibps", "rrb", "railway", "staff selection", "union public service",
    "civil services", "bank po", "clerk", "constable", "recruitment", "notification",
    "sarkari", "government exam", "govt exam", "answer key", "merit list",
    "hall ticket", "admit card", "vacancy", "posts",
]

STUDY_DOMAINS = [
    ".edu", ".ac.in", "classroom.google.com", "moodle", "canvas", "turnitin.com",
]
STUDY_WORDS = [
    "assignment", "exam", "semester", "result", "attendance", "lecture",
    "timetable", "syllabus", "university", "college", "professor", "faculty",
    "submission", "lab", "project", "marks", "grade", "mid term", "end sem",
    "practical", "viva", "class", "department", "seminar", "workshop",
]

# Strong "this is probably junk" signals -> subtract points.
SPAM_WORDS = [
    "unsubscribe", "sale", "% off", "discount", "lottery", "you won", "winner",
    "credit card", "loan", "emi", "insurance", "cashback", "limited time",
    "buy now", "shop now", "order", "shipped", "delivery", "invoice",
    "otp", "one time password", "verify your account", "password was",
    "newsletter", "deal", "offer ends", "upgrade now", "free trial",
    "digest", "webinar", "promo", "flat 50", "flat 60", "flat 70", "mega offer",
    "best price", "coupon", "gift card", "survey", "feedback form",
]

# Greetings / festival wishes — never a real job/exam/course mail, even when the
# sender is a company or a government department. These strongly push to "junk".
GREETING_WORDS = [
    "happy diwali", "happy deepavali", "happy new year", "season's greetings",
    "seasons greetings", "festival of lights", "happy holi", "eid mubarak",
    "merry christmas", "happy christmas", "happy dussehra", "happy navratri",
    "happy pongal", "happy sankranti", "happy ganesh chaturthi", "happy raksha bandhan",
    "happy independence day", "happy republic day", "happy women's day",
    "festive offer", "festive season", "wishing you a", "warm greetings",
]

# Spammy senders that often pretend to be useful.
SPAM_DOMAINS = [
    "amazon.", "flipkart.", "myntra.", "swiggy.", "zomato.", "paytm.",
    "noreply.youtube.com", "facebookmail.com", "instagram.com",
]


@dataclass
class ClassificationResult:
    category: str          # JOB / EXAM / COURSE / GOVT / STUDY / NOT_RELEVANT
    status: str            # a label inside the category
    confidence: float      # 0.0 - 1.0
    reason: str            # short human-readable explanation

    @property
    def is_relevant(self) -> bool:
        return self.category != "NOT_RELEVANT"


# ---------------------------------------------------------------------------
# 2. Helpers
# ---------------------------------------------------------------------------

def _count_hits(text: str, words: list[str]) -> list[str]:
    """Return the keywords from `words` that appear in `text` (case-insensitive)."""
    return [w for w in words if w in text]


def _domain_hit(sender: str, domains: list[str]) -> bool:
    return any(d in sender for d in domains)


# ---------------------------------------------------------------------------
# 3. Status detection within each category
# ---------------------------------------------------------------------------

def _linkedin_status(text: str) -> str:
    """
    Decide which LinkedIn sub-group an email belongs to.

    We only treat an email as application-related when it actually contains
    application wording ("your application was sent/viewed", "you applied", …).
    This avoids false positives from feed posts that merely mention "offer" or
    "interview" inside someone's post — those stay in "Other".
    """
    if not any(w in text for w in LINKEDIN_APPLIED_WORDS):
        return "OTHER"  # profile views, posts, invitations, job alerts, etc.

    # It IS about an application the student made — refine the stage.
    if any(w in text for w in ["not selected", "unfortunately", "regret",
                               "position has been filled", "no longer being considered"]):
        return "REJECTED"
    if "offer" in text:
        return "OFFER"
    if "interview" in text:
        return "INTERVIEW"
    if any(w in text for w in ["assessment", "coding test", "online test", "skill assessment"]):
        return "ASSESSMENT"
    return "APPLIED"


def _job_status(text: str) -> str:
    if any(w in text for w in ["regret", "not selected", "unfortunately", "not moving forward"]):
        return "REJECTED"
    if "offer" in text:
        return "OFFER"
    if any(w in text for w in ["interview", "next round", "hr round"]):
        return "INTERVIEW"
    if any(w in text for w in ["assessment", "coding test", "coding challenge", "online test"]):
        return "ASSESSMENT"
    if any(w in text for w in ["shortlisted", "under review"]):
        return "SHORTLISTED"
    return "APPLIED"


def _exam_like_status(text: str) -> str:
    """Shared status logic for competitive and government exams."""
    if any(w in text for w in ["result", "scorecard", "merit list", "answer key"]):
        return "RESULT"
    if any(w in text for w in ["admit card", "hall ticket"]):
        return "ADMIT_CARD"
    if any(w in text for w in ["exam date", "exam city", "exam schedule"]):
        return "EXAM_SCHEDULE"
    if any(w in text for w in ["application", "registration", "apply", "form"]):
        return "REGISTRATION"
    if any(w in text for w in ["notification", "vacancy", "recruitment", "posts"]):
        return "NOTIFICATION"
    return "UPDATE"


def _course_status(text: str) -> str:
    if "certificate" in text:
        return "CERTIFICATE"
    if any(w in text for w in ["assignment", "quiz", "submit"]):
        return "ASSIGNMENT"
    if any(w in text for w in ["proctored exam", "exam"]):
        return "EXAM"
    if any(w in text for w in ["enrolled", "enrollment", "welcome to"]):
        return "ENROLLED"
    return "UPDATE"


def _study_status(text: str) -> str:
    if "result" in text or "marks" in text or "grade" in text:
        return "RESULT"
    if "assignment" in text or "submission" in text or "project" in text:
        return "ASSIGNMENT"
    if "exam" in text or "timetable" in text:
        return "EXAM"
    return "UPDATE"


# ---------------------------------------------------------------------------
# 4. The main classify() function
# ---------------------------------------------------------------------------

def classify(sender_email: str, subject: str, body: str) -> ClassificationResult:
    sender = sender_email.lower()
    text = f"{subject} {body}".lower()

    # --- LinkedIn gets its own section (checked before spam filtering) ---
    # We always keep LinkedIn mail and split it into "applied jobs / interviews"
    # vs "other LinkedIn" based on the status below.
    if _domain_hit(sender, LINKEDIN_DOMAINS):
        status = _linkedin_status(text)
        job_like = status in ("APPLIED", "INTERVIEW", "ASSESSMENT", "OFFER", "REJECTED")
        reason = ("LinkedIn job you applied to / interview" if job_like
                  else "Other LinkedIn notification")
        return ClassificationResult("LINKEDIN", status, 0.9, reason)

    # --- spam / promotion / greeting penalty ----------------------------
    spam_hits = _count_hits(text, SPAM_WORDS)
    greeting_hits = _count_hits(text, GREETING_WORDS)
    spam_penalty = len(spam_hits) * 2
    spam_penalty += len(greeting_hits) * 4  # festival wishes are almost never relevant
    if _domain_hit(sender, SPAM_DOMAINS):
        spam_penalty += 3

    # --- score every category -------------------------------------------
    scores: dict[str, float] = {}
    hits: dict[str, list[str]] = {}

    def score(cat, domains, words, domain_weight=5, word_weight=1, require_word=False):
        word_hits = _count_hits(text, words)
        s = len(word_hits) * word_weight
        # When require_word is set (Govt / Exam), a matching sender domain only
        # counts if there's ALSO a real keyword — so a govt sender saying
        # "Happy Diwali" no longer gets tagged as a Govt exam.
        if _domain_hit(sender, domains) and (word_hits or not require_word):
            s += domain_weight
        scores[cat] = s
        hits[cat] = word_hits

    score("JOB", JOB_DOMAINS, JOB_WORDS)
    score("EXAM", EXAM_DOMAINS, EXAM_WORDS, require_word=True)
    score("COURSE", COURSE_DOMAINS, COURSE_WORDS)
    score("GOVT", GOVT_DOMAINS, GOVT_WORDS, require_word=True)
    # STUDY is the weakest / catch-all signal, so its words count a bit less.
    score("STUDY", STUDY_DOMAINS, STUDY_WORDS, domain_weight=3, word_weight=0.7)

    # Pick the best category.
    best_cat = max(scores, key=scores.get)
    best_score = scores[best_cat]

    # --- decide if it's relevant at all ---------------------------------
    # Needs a minimum signal, and the real signal must beat the spam penalty.
    if best_score < 1 or best_score <= spam_penalty:
        reason = "No strong job/exam/course/study signal"
        if greeting_hits:
            reason = f"Greeting / festival wishes ({', '.join(greeting_hits[:2])})"
        elif spam_hits:
            reason = f"Looks like promotion/spam ({', '.join(spam_hits[:3])})"
        return ClassificationResult("NOT_RELEVANT", "IGNORED", 0.0, reason)

    # --- figure out the status label ------------------------------------
    status = {
        "JOB": _job_status,
        "EXAM": _exam_like_status,
        "GOVT": _exam_like_status,
        "COURSE": _course_status,
        "STUDY": _study_status,
    }[best_cat](text)

    # --- confidence: how dominant was the winner? -----------------------
    total = sum(scores.values()) or 1
    confidence = round(min(0.99, best_score / total + 0.15), 2)

    matched = hits[best_cat][:4]
    domain_note = f"sender {sender.split('@')[-1]}" if _domain_hit(
        sender, {"JOB": JOB_DOMAINS, "EXAM": EXAM_DOMAINS, "COURSE": COURSE_DOMAINS,
                 "GOVT": GOVT_DOMAINS, "STUDY": STUDY_DOMAINS}[best_cat]) else ""
    reason_bits = [b for b in [domain_note, ", ".join(matched)] if b]
    reason = "Matched " + "; ".join(reason_bits) if reason_bits else "Matched category keywords"

    return ClassificationResult(best_cat, status, confidence, reason)


# Friendly names used by the UI / API.
CATEGORY_LABELS = {
    "JOB": "Job Applications",
    "LINKEDIN": "LinkedIn",
    "EXAM": "Competitive Exams",
    "COURSE": "Online Courses",
    "GOVT": "Government Exams",
    "STUDY": "Study / Academic",
}
