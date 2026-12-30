"""Read Netflix emails from a dedicated label and extract the verification code.

Flow:
  1. IMAP SELECT the configured label only (the inbox is never opened)
  2. Take the newest relevant email within the FRESH_MINUTES window
  3. Extract the account/travel/verify (or update-primary-location) link
  4. GET the link and parse the 4-digit code from the returned HTML
"""
from __future__ import annotations

import email
import html
import imaplib
import logging
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parsedate_to_datetime

import requests

log = logging.getLogger(__name__)

IMAP_TIMEOUT = 30  # seconds

# Browser-like User-Agent, so Netflix serves the regular web page.
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# "Get Code" link (travel / temporary access) and the household update link.
VERIFY_HREF_RE = re.compile(
    r'href="((?:https?:)?//[^"]*netflix\.com/account/'
    r'(?:travel/verify|update-primary-location)[^"]*)"',
    re.I,
)
GUID_RE = re.compile(r"messageGuid=([0-9a-fA-F-]{36})")

# Tried in order: most specific first, the loosest one as a last resort.
OTP_PATTERNS = [
    re.compile(r'"travelVerificationOtp"\s*:\s*\{[^{}]{0,300}?"(\d{4})"', re.S),
    re.compile(r'"(?:otp|code|verificationCode)"\s*:\s*"?(\d{4})"?', re.I),
    re.compile(r'data-uia="[^"]*(?:otp|code)[^"]*"[^>]*>\s*(\d{4})\s*<', re.I),
    re.compile(r">\s*(\d{4})\s*<"),
]

# Sign-in emails contain the code itself, right after one of these sentences.
# Keep this strict: Netflix emails also contain other 4-digit numbers (profile PINs,
# the last digits of a payment card, digits in the recipient's address) that must
# never be mistaken for a code. To support another language, add its sentence here.
INLINE_OTP_RE = re.compile(
    r"(?:enter this code to sign in|nhập mã này để đăng nhập)"
    r"\D{0,40}(\d{4})(?!\d)",
    re.I,
)


@dataclass
class VerifyMail:
    """The parts of a Netflix email needed to answer /code."""

    uid: str
    guid: str | None
    subject: str
    received_at: datetime
    verify_url: str | None
    inline_code: str | None
    device_line: str | None
    html_body: str


# --------------------------------------------------------------------------- #
# IMAP
# --------------------------------------------------------------------------- #
def _decode(value: str | None) -> str:
    """Decode a MIME-encoded header such as "=?UTF-8?...?="."""
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _html_part(msg: Message) -> str:
    """Return the decoded HTML body, falling back to plain text if there is none."""
    candidates: list[str] = []
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/html", "text/plain"):
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, errors="replace")
        except LookupError:
            text = payload.decode("utf-8", errors="replace")
        if ctype == "text/html":
            return text
        candidates.append(text)
    return candidates[0] if candidates else ""


def fetch_latest_verify_mail(
    host: str,
    port: int,
    user: str,
    password: str,
    label: str,
    fresh_minutes: int,
) -> VerifyMail | None:
    """Return the newest email with a code or link in the time window, or None."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=fresh_minutes)
    # IMAP SINCE only has day precision; the exact cutoff is applied below.
    since = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%d-%b-%Y")

    # Without a timeout, a stalled connection would block the bot indefinitely.
    conn = imaplib.IMAP4_SSL(host, port, timeout=IMAP_TIMEOUT)
    try:
        conn.login(user, password)
        # readonly=True keeps the emails unread
        status, _ = conn.select(f'"{label}"', readonly=True)
        if status != "OK":
            raise RuntimeError(f"Could not open label '{label}' over IMAP")

        status, data = conn.search(None, "SINCE", since)
        if status != "OK" or not data or not data[0]:
            return None

        uids = data[0].split()
        # Newest to oldest; stop at the first email outside the time window
        for uid in reversed(uids[-20:]):
            status, raw = conn.fetch(uid, "(RFC822)")
            if status != "OK" or not raw or not isinstance(raw[0], tuple):
                continue
            msg = email.message_from_bytes(raw[0][1])

            try:
                received = parsedate_to_datetime(msg.get("Date"))
            except Exception:
                continue
            if received.tzinfo is None:
                received = received.replace(tzinfo=timezone.utc)
            if received < cutoff:
                break

            body = _html_part(msg)
            url = extract_verify_url(body)
            inline = extract_inline_code(body)
            if not url and not inline:
                continue

            return VerifyMail(
                uid=uid.decode(),
                guid=extract_guid(url) if url else None,
                subject=_decode(msg.get("Subject")),
                received_at=received,
                verify_url=url,
                inline_code=inline,
                device_line=extract_device(body),
                html_body=body,
            )
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass
        conn.logout()


# --------------------------------------------------------------------------- #
# Parse
# --------------------------------------------------------------------------- #
def extract_verify_url(html_body: str) -> str | None:
    """Return the first Netflix verification link in the email, if any."""
    m = VERIFY_HREF_RE.search(html_body)
    if not m:
        return None
    url = html.unescape(m.group(1))       # &amp; -> & (do NOT url-decode nftoken)
    if url.startswith("//"):
        url = "https:" + url
    return url


def extract_guid(url: str | None) -> str | None:
    """Return the messageGuid that identifies the email, used as cache key."""
    if not url:
        return None
    m = GUID_RE.search(url)
    return m.group(1) if m else None


def extract_inline_code(html_body: str) -> str | None:
    """Return a sign-in code written directly in the email body, if any."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", html_body))
    # NFC: match accented letters whether they arrive composed or decomposed.
    text = unicodedata.normalize("NFC", re.sub(r"\s+", " ", text))
    m = INLINE_OTP_RE.search(text)
    return m.group(1) if m else None


def extract_device(html_body: str) -> str | None:
    """Return the "Requested by X from <device> at ..." line, shown in the reply."""
    text = re.sub(r"<[^>]+>", " ", html_body)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    m = re.search(
        r"((?:Được yêu cầu bởi|Requested by)\s+.{0,120}?)(?:Nhận mã|Get Code|$)",
        text,
        re.I,
    )
    return m.group(1).strip() if m else None


# --------------------------------------------------------------------------- #
# Verification page
# --------------------------------------------------------------------------- #
def fetch_code_from_url(
    url: str,
    dump_dir: str | None = None,
    timeout: int = 20,
    accept_language: str = "en-US,en;q=0.9",
) -> tuple[str | None, str]:
    """Open the verification link; return (4-digit code or None, raw HTML).

    If `dump_dir` is set, the HTML is saved there to help debug parsing. Dumps may
    contain account data: never commit or share them.
    """
    resp = requests.get(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": accept_language,
        },
        timeout=timeout,
        allow_redirects=True,
    )
    body = resp.text

    if dump_dir:
        os.makedirs(dump_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(dump_dir, f"verify-{stamp}.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        log.info("Saved verification page HTML: %s", path)

    if resp.status_code != 200:
        log.warning("Verification page returned HTTP %s", resp.status_code)
        return None, body

    for pattern in OTP_PATTERNS:
        m = pattern.search(body)
        if m:
            return m.group(1), body
    return None, body
