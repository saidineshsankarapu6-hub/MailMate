"""
Central place for all configuration.

Everything is read from environment variables (loaded from the .env file),
so no secrets are ever written inside the code.
"""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

# Load the .env file that sits next to this backend folder.
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _random_secret() -> str:
    """A throwaway secret used when SESSION_SECRET isn't set (fine for local)."""
    return secrets.token_hex(32)


class Settings:
    """Simple settings holder. Reads once at startup."""

    # --- Gmail / IMAP ---
    GMAIL_ADDRESS: str = os.getenv("GMAIL_ADDRESS", "").strip()
    GMAIL_APP_PASSWORD: str = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    IMAP_HOST: str = os.getenv("IMAP_HOST", "imap.gmail.com").strip()
    IMAP_PORT: int = int(os.getenv("IMAP_PORT", "993"))
    IMAP_FOLDER: str = os.getenv("IMAP_FOLDER", "INBOX").strip()

    # Safety net: also scan the Spam folder and rescue any IMPORTANT mail Gmail
    # wrongly flagged as spam. Junk in Spam is still filtered out as usual.
    SCAN_SPAM: bool = os.getenv("SCAN_SPAM", "true").lower() == "true"
    SPAM_FOLDER: str = os.getenv("SPAM_FOLDER", "[Gmail]/Spam").strip()

    # --- Sync behaviour ---
    SYNC_DAYS: int = int(os.getenv("SYNC_DAYS", "120"))
    MAX_EMAILS: int = int(os.getenv("MAX_EMAILS", "300"))

    # --- Background auto-sync (Option 2) ---
    AUTO_SYNC_ENABLED: bool = os.getenv("AUTO_SYNC_ENABLED", "true").lower() == "true"
    AUTO_SYNC_MINUTES: int = int(os.getenv("AUTO_SYNC_MINUTES", "10"))

    # --- Storage ---
    DB_PATH: str = str(BASE_DIR / "mailmate.db")

    # --- Login / security ---
    # Set APP_PASSWORD to require a login. Leave it blank to keep the app open
    # (handy for local use). SESSION_SECRET signs the login cookie; set a fixed
    # value in production so restarts don't log you out.
    APP_PASSWORD: str = os.getenv("APP_PASSWORD", "").strip()
    SESSION_SECRET: str = os.getenv("SESSION_SECRET", "").strip() or _random_secret()
    # Secret used by an external scheduler (e.g. cron-job.org) to trigger a sync
    # without logging in: it calls /api/cron/sync?key=<CRON_KEY>.
    CRON_KEY: str = os.getenv("CRON_KEY", "").strip()

    @property
    def login_required(self) -> bool:
        return bool(self.APP_PASSWORD)

    @property
    def gmail_configured(self) -> bool:
        """True only when both the address and app password are present."""
        return bool(self.GMAIL_ADDRESS and self.GMAIL_APP_PASSWORD)


settings = Settings()
