"""Telegram bot: /code replies with the latest Netflix access or sign-in code."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from telegram import Message, Update
from telegram.constants import ChatAction
from telegram.error import BadRequest, NetworkError, TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes
from telegram.request import HTTPXRequest

import config
from messages import text
from netflix_mail import fetch_code_from_url, fetch_latest_verify_mail
from store import Store

logging.basicConfig(
    format="%(asctime)s %(levelname)-8s %(name)s | %(message)s",
    level=logging.INFO,
)
# httpx logs full request URLs at INFO level, and those contain the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("netflix-bot")

store = Store(config.DB_PATH)
_last_call: dict[int, float] = {}  # user_id -> time of the last /code

TELEGRAM_TIMEOUT = 20.0  # seconds; the library default (5s) is tight on slow routes
REPLY_RETRY_DELAYS = (2, 4)  # seconds to wait before each retry


def _t(key: str, **values: object) -> str:
    """Return a reply in the configured language."""
    return text(config.BOT_LANGUAGE, key, **values)


def _authorized(update: Update) -> bool:
    """Allow only configured chats; deny everything if none are configured."""
    chat = update.effective_chat
    if not chat or not config.ALLOWED_CHAT_IDS:
        return False
    return chat.id in config.ALLOWED_CHAT_IDS


def _can_whereami(user_id: int) -> bool:
    """Open to anyone during first-time setup, then restricted to admins."""
    return not config.ALLOWED_CHAT_IDS or user_id in config.ADMIN_USER_IDS


def _cooldown_left(user_id: int) -> int:
    """Seconds the user still has to wait before calling /code again."""
    last = _last_call.get(user_id, 0.0)
    left = config.COOLDOWN_SECONDS - (time.time() - last)
    return int(left) if left > 0 else 0


async def _reply(message: Message, reply: str) -> None:
    """Send a reply, retrying on network errors: a code is only valid for minutes.

    A timed-out request may still have been delivered, so a duplicate is possible.
    """
    for delay in REPLY_RETRY_DELAYS:
        try:
            await message.reply_text(reply)
            return
        except BadRequest:
            raise  # subclass of NetworkError, but retrying cannot fix it
        except NetworkError as exc:
            log.warning("Reply failed (%s), retrying in %ss", exc, delay)
            await asyncio.sleep(delay)
    await message.reply_text(reply)


async def cmd_code(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Find the newest Netflix email and reply with its code."""
    if not _authorized(update):
        log.warning(
            "Rejected unknown chat_id: %s",
            update.effective_chat.id if update.effective_chat else "?",
        )
        return

    # effective_message also covers edited messages, where update.message is None.
    message = update.effective_message
    user = update.effective_user
    left = _cooldown_left(user.id)
    if left:
        await _reply(message, _t("cooldown", seconds=left))
        return
    _last_call[user.id] = time.time()

    try:
        await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
    except TelegramError:
        # The typing indicator is cosmetic, so carry on without it.
        log.warning("Could not send chat action (ignored)", exc_info=True)
    log.info("/code from %s (%s)", user.full_name, user.id)

    try:
        # imaplib and requests are blocking: run them off the event loop.
        mail = await asyncio.to_thread(
            fetch_latest_verify_mail,
            config.IMAP_HOST,
            config.IMAP_PORT,
            config.IMAP_USER,
            config.IMAP_PASSWORD,
            config.IMAP_LABEL,
            config.FRESH_MINUTES,
        )
    except Exception:
        # Keep the details in the logs; server errors do not belong in a group chat.
        log.exception("IMAP error")
        _last_call.pop(user.id, None)  # a failed attempt should not cost a cooldown
        await _reply(message, _t("mail_error"))
        return

    if mail is None:
        await _reply(message, _t("no_request", minutes=config.FRESH_MINUTES))
        return

    age = int((datetime.now(timezone.utc) - mail.received_at).total_seconds() // 60)
    device = mail.device_line or _t("unknown_device")

    # 1) The code is written in the email itself.
    code = mail.inline_code

    # 2) This email was already processed: reuse the code (links may be single-use).
    if not code and mail.guid:
        code = store.get(mail.guid)
        if code:
            log.info("Serving cached code for guid=%s", mail.guid)

    # 3) Open the verification link on the user's behalf.
    if not code and mail.verify_url:
        try:
            code, _ = await asyncio.to_thread(
                fetch_code_from_url,
                mail.verify_url,
                config.DUMP_DIR if config.DEBUG_DUMP else None,
                accept_language=config.ACCEPT_LANGUAGE,
            )
        except Exception:
            log.exception("Failed to open the verification page")
            code = None
        if code and mail.guid:
            store.put(mail.guid, code, device)

    if code:
        await _reply(message, _t("code", code=code, device=device, age=age))
    elif mail.verify_url:
        # Last resort: hand over the link so the user can open it manually.
        log.warning("No code found on the page. Set DEBUG_DUMP=true to save its HTML.")
        await _reply(message, _t("open_link", url=mail.verify_url))
    else:
        await _reply(message, _t("nothing_found"))


async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Health check."""
    if not _authorized(update):
        return
    await _reply(update.effective_message, _t("ping"))


async def cmd_whereami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the chat and user IDs needed to fill in .env during setup."""
    user = update.effective_user
    if not user or not _can_whereami(user.id):
        return
    await _reply(
        update.effective_message,
        f"chat_id = {update.effective_chat.id}\nuser_id = {user.id}",
    )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log unhandled errors and let the affected user retry immediately."""
    if isinstance(update, Update) and update.effective_user:
        _last_call.pop(update.effective_user.id, None)
    log.error("Unhandled error", exc_info=context.error)


def _request() -> HTTPXRequest:
    """Build a Telegram HTTP client with our timeouts."""
    return HTTPXRequest(
        connect_timeout=TELEGRAM_TIMEOUT,
        read_timeout=TELEGRAM_TIMEOUT,
        write_timeout=TELEGRAM_TIMEOUT,
        pool_timeout=TELEGRAM_TIMEOUT,
    )


def main() -> None:
    """Start the bot with long polling (no public URL or open port needed)."""
    store.purge_older_than()
    # Polling uses its own HTTP client, so the timeouts must be set on both.
    app = (
        Application.builder()
        .token(config.BOT_TOKEN)
        .request(_request())
        .get_updates_request(_request())
        .build()
    )
    app.add_handler(CommandHandler("code", cmd_code))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler("whereami", cmd_whereami))
    app.add_error_handler(on_error)
    log.info(
        "Bot started. Label=%s, allowed chats=%s",
        config.IMAP_LABEL,
        config.ALLOWED_CHAT_IDS or "NOT CONFIGURED",
    )
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
