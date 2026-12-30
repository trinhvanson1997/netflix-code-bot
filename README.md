# Netflix Code Bot

A small self-hosted Telegram bot that fetches Netflix temporary access codes from
your Gmail, so your household doesn't have to ask the account owner every time.

Someone requests a code on their device, sends `/code` in your Telegram group, and
gets a reply like this:

```text
🔑 Code: 1234
Request: Requested by Alex from a Mac Safari - Web browser at 30 December 12:05 pm GMT+7
Email received 1 min ago. Codes expire after ~15 minutes.
```

## Features

- **Finds the code for you**: reads it from the email, or opens the "Get Code" link.
- **Falls back to the link**: if no code can be extracted, the bot sends the link instead.
- **Private by default**: only replies to `/code` in the chats you allow.
- **Limited mailbox access**: opens a single Gmail label, read-only.
- **Handles repeat requests**: codes from links are cached, since a link may only work once.
- **Easy to host**: uses long polling, so no domain, webhook or open port is needed.
- **English and Vietnamese** replies and emails.

## How it works

1. Netflix emails a code or link to the account owner's Gmail.
2. A Gmail filter puts the email under a dedicated label.
3. On `/code`, the bot looks in that label for the newest matching email from the last
   15 minutes.
4. It replies with the code, or with the link if it could not extract one.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (recommended) or pip
- A Gmail account that receives the Netflix emails, with 2-Step Verification enabled
- A Telegram account

## Setup

### 1. Prepare Gmail

1. Create a label named `netflix-code`. In Gmail **Settings → Labels**, make sure
   **Show in IMAP** is ticked for it.
2. Create a filter with **From** set to `info@account.netflix.com` and the action
   **Apply the label** `netflix-code`.
3. Create an [App Password](https://myaccount.google.com/apppasswords) for the bot. Your
   normal Gmail password will not work.

### 2. Create the Telegram bot

1. Send `/newbot` to [@BotFather](https://t.me/BotFather) and copy the token.
2. Add the bot to your group.

### 3. Install

```bash
git clone https://github.com/<your-username>/netflix-code-bot.git
cd netflix-code-bot
cp .env.example .env
```

Fill in `IMAP_USER`, `IMAP_PASSWORD` and `BOT_TOKEN` in `.env`. Leave
`ALLOWED_CHAT_IDS` empty for now.

### 4. Run

With uv:

```bash
uv run python bot.py
```

With pip:

```bash
python3 -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install python-telegram-bot==21.6 requests==2.32.3 python-dotenv==1.0.1
python bot.py
```

### 5. Allow your group

1. Send `/whereami` in the group and copy the `chat_id`. Group IDs are negative; keep the
   minus sign.
2. Set `ALLOWED_CHAT_IDS` in `.env` and restart the bot.
3. Send `/ping` to check that the bot replies.

## Commands

| Command | Description | Who can use it |
|---|---|---|
| `/code` | Get the latest code | Allowed chats |
| `/ping` | Check that the bot is running | Allowed chats |
| `/whereami` | Show the chat ID and your user ID | Anyone until `ALLOWED_CHAT_IDS` is set, then admins only |

## Configuration

All settings are environment variables, read from `.env` if present.

| Variable | Required | Default | Description |
|---|---|---|---|
| `IMAP_USER` | Yes | | Gmail address |
| `IMAP_PASSWORD` | Yes | | Gmail App Password |
| `BOT_TOKEN` | Yes | | Telegram bot token |
| `ALLOWED_CHAT_IDS` | For `/code` | empty | Comma-separated chat IDs allowed to use the bot |
| `ADMIN_USER_IDS` | No | empty | Comma-separated user IDs that can use `/whereami` after setup |
| `BOT_LANGUAGE` | No | `en` | Reply language: `en` or `vi` |
| `IMAP_HOST` | No | `imap.gmail.com` | IMAP server |
| `IMAP_PORT` | No | `993` | IMAP port (SSL) |
| `IMAP_LABEL` | No | `netflix-code` | Label to read |
| `FRESH_MINUTES` | No | `15` | Ignore emails older than this |
| `COOLDOWN_SECONDS` | No | `30` | Delay between two `/code` calls by the same user |
| `DB_PATH` | No | `state.db` | SQLite cache file |
| `DEBUG_DUMP` | No | `false` | Save verification pages for debugging |
| `DUMP_DIR` | No | `dumps` | Where to save those pages |

## Run as a service (Linux)

First check that the bot works in the foreground, then stop it. Run `uv sync` in the project
folder **as the user that will run the service**, not as root: otherwise the service may not
be able to read Python or write to `state.db`.

Create `/etc/systemd/system/netflix-code-bot.service`, adjusting the user and paths:

```ini
[Unit]
Description=Netflix Code Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/opt/netflix-code-bot
ExecStart=/opt/netflix-code-bot/.venv/bin/python bot.py
Restart=on-failure
RestartSec=10
# Hardening: the bot only needs its own folder and outbound network access
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=read-only
ReadWritePaths=/opt/netflix-code-bot

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now netflix-code-bot
journalctl -u netflix-code-bot -f
```

After changing `.env` or the code, run `sudo systemctl restart netflix-code-bot`.

The bot loads `.env` by itself, so `EnvironmentFile=` is not needed. If you use it anyway, keep
comments in `.env` on their own lines: systemd treats `FRESH_MINUTES=15  # minutes` as one value.

Run only one instance per bot token. Telegram rejects a second one.

## Security

- **Anyone in an allowed chat can get account sign-in codes**, not only temporary access
  codes, and may receive household update links. Only allow chats whose members you trust.
- **An App Password gives access to the whole mailbox**, even though the bot only opens one
  label. Protect `.env`, and revoke the password in your Google Account if it leaks.
- **Never commit or share** `.env`, `state.db` or `dumps/`. They are in `.gitignore`.

## Troubleshooting

| Problem | What to check |
|---|---|
| No reply to `/code` or `/ping` | Is the bot running? Is the chat ID in `ALLOWED_CHAT_IDS`? The ID changes when a group is upgraded to a supergroup. |
| "Could not read the mailbox" | See the logs. Usually a wrong App Password, or a label that is missing or hidden from IMAP. |
| "No request found" | Request the code first and wait about 30 seconds. Check that the Gmail filter applies the label. |
| The bot sends a link instead of a code | The link may have expired, or Netflix may have changed its page. Request a new code; if it keeps happening, set `DEBUG_DUMP=true` and inspect the saved HTML. |
| The service keeps restarting | Run `journalctl -u netflix-code-bot -n 50 --no-pager`; `systemctl status` hides the full error. `status=2` usually means a wrong script path in `ExecStart`. |
| `unable to open database file` or `readonly database` | The service user must own the project folder and `state.db`, and `ReadWritePaths` must point to that folder. |
| Frequent Telegram timeouts | Run `curl -s -o /dev/null -w "%{time_total}s\n" https://api.telegram.org` on the server. If it is slow or fails, the problem is the network route to Telegram. |
| `Conflict: terminated by other getUpdates request` | Another instance is using the same bot token. Stop it. |

## Adding a language

1. Add the replies to `messages.py`.
2. Add the `Accept-Language` value to `config.py`.
3. For sign-in emails in that language, add the sentence shown before the code to
   `INLINE_OTP_RE` in `netflix_mail.py`.

## Disclaimer

This is an unofficial project, not affiliated with or endorsed by Netflix. Use it only with
an account you own and in line with the Netflix Terms of Use. It may stop working if Netflix
changes its emails or pages.

## License

[MIT](LICENSE)
