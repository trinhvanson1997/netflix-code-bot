"""User-facing bot replies, keyed by language.

To add a language: add a block here with the same keys, then register its
Accept-Language header in config.py.
"""

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "cooldown": "Please wait {seconds}s before trying again.",
        "mail_error": "Could not read the mailbox. Check the bot logs for details.",
        "no_request": (
            "No request found in the last {minutes} minutes.\n"
            "Request a code on your TV/phone first, wait ~30s, then send /code again."
        ),
        "unknown_device": "unknown device",
        "code": (
            "🔑 Code: {code}\n"
            "Request: {device}\n"
            "Email received {age} min ago. Codes expire after ~15 minutes."
        ),
        "open_link": (
            "Could not extract the code automatically. "
            "Open this link within 15 minutes:\n{url}"
        ),
        "nothing_found": "Found a Netflix email, but no code or link in it.",
        "ping": "Bot is running. Send /code to get a code.",
    },
    "vi": {
        "cooldown": "Đợi thêm {seconds}s rồi gõ lại nhé.",
        "mail_error": "Không đọc được mail. Xem log của bot để biết chi tiết.",
        "no_request": (
            "Chưa có yêu cầu nào trong {minutes} phút gần đây.\n"
            "Bạn bấm đăng nhập trên TV/điện thoại trước, đợi ~30s rồi gõ /code lại."
        ),
        "unknown_device": "thiết bị không xác định",
        "code": (
            "🔑 Mã: {code}\n"
            "Yêu cầu từ: {device}\n"
            "Mail nhận {age} phút trước — mã hết hạn sau ~15 phút."
        ),
        "open_link": "Chưa tự lấy được mã. Bấm link này trong 15 phút:\n{url}",
        "nothing_found": "Có mail Netflix nhưng không tìm thấy mã hay link.",
        "ping": "Bot đang chạy. Gõ /code để lấy mã.",
    },
}


def text(language: str, key: str, **values: object) -> str:
    """Return the reply for `key` in `language`, with placeholders filled in."""
    return MESSAGES[language][key].format(**values)
