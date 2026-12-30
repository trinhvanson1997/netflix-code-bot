"""Application settings, loaded from environment variables (or a local .env file).

Nothing sensitive is hard-coded: see .env.example for every supported variable.
Real environment variables take precedence over values in .env.
"""
import os

from dotenv import load_dotenv

load_dotenv()

# Accept-Language header sent to Netflix for each supported bot language.
_ACCEPT_LANGUAGE = {
    "en": "en-US,en;q=0.9",
    "vi": "vi-VN,vi;q=0.9,en-US;q=0.8",
}


def _req(key: str) -> str:
    """Return a mandatory variable, failing fast at startup if it is missing."""
    val = os.getenv(key)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {key}")
    return val


def _int_list(key: str) -> set[int]:
    """Parse a comma-separated list of integers, e.g. "-1001234,5678"."""
    raw = os.getenv(key, "").strip()
    if not raw:
        return set()
    return {int(x.strip()) for x in raw.split(",") if x.strip()}


def _language() -> str:
    """Return the configured reply language, rejecting unsupported values."""
    lang = os.getenv("BOT_LANGUAGE", "en").strip().lower()
    if lang not in _ACCEPT_LANGUAGE:
        supported = ", ".join(sorted(_ACCEPT_LANGUAGE))
        raise RuntimeError(f"Unsupported BOT_LANGUAGE '{lang}'. Use one of: {supported}")
    return lang


# --- Mailbox (IMAP) ---
IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
IMAP_PORT = int(os.getenv("IMAP_PORT", "993"))
IMAP_USER = _req("IMAP_USER")
IMAP_PASSWORD = _req("IMAP_PASSWORD")  # Gmail: 16-character App Password
IMAP_LABEL = os.getenv("IMAP_LABEL", "netflix-code")  # the only label ever opened

# --- Telegram ---
BOT_TOKEN = _req("BOT_TOKEN")
# Chats allowed to use the bot. While empty, /code and /ping are disabled.
ALLOWED_CHAT_IDS = _int_list("ALLOWED_CHAT_IDS")
# Users who may still run /whereami once ALLOWED_CHAT_IDS is configured.
ADMIN_USER_IDS = _int_list("ADMIN_USER_IDS")

# --- Behaviour ---
BOT_LANGUAGE = _language()
ACCEPT_LANGUAGE = _ACCEPT_LANGUAGE[BOT_LANGUAGE]
FRESH_MINUTES = int(os.getenv("FRESH_MINUTES", "15"))  # ignore older emails
COOLDOWN_SECONDS = int(os.getenv("COOLDOWN_SECONDS", "30"))  # per user
DB_PATH = os.getenv("DB_PATH", "state.db")
DUMP_DIR = os.getenv("DUMP_DIR", "dumps")
DEBUG_DUMP = os.getenv("DEBUG_DUMP", "false").lower() == "true"
