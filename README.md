# ShimmyTours WhatsApp Assistant

A Telegram-controlled bot that reads clients from Google Sheets and sends
personalised WhatsApp messages via WhatsApp Web (Playwright).

---

## 1. Install dependencies

```bash
cd shimmy-assistant
pip install -r requirements.txt
playwright install chromium
```

> `requirements.txt` covers everything: the bot, the Google libraries and the
> monthly-report tools in `sheet/` (openpyxl, anthropic). Linux/VPS: see §10.

---

## 2. Configure .env

Copy `.env.example` to `.env` and fill in the values:

```
TELEGRAM_BOT_TOKEN=        # From @BotFather — create a new bot, copy the token
TELEGRAM_ALLOWED_USER_ID=  # Your Telegram numeric user ID (message @userinfobot)
WHATSAPP_SESSION_DIR=./whatsapp_session   # Where the browser session is stored
```

Google credentials are handled by the shared repo-root `google_auth.py` —
no extra setup needed as long as `credentials.json` and `token.json` exist
at the repo root.

---

## 3. Run the bot

```bash
python main.py
```

The bot starts polling Telegram for commands.

---

## 4. First run — WhatsApp QR scan

On the **very first** `/send` or `/confirm`, Playwright will:
1. Open a **visible** Chromium window
2. Navigate to WhatsApp Web
3. Print in the terminal: **"ACTION REQUIRED: Scan the QR code..."**
4. Wait up to 2 minutes for you to scan with your phone

After scanning, the session is saved to `WHATSAPP_SESSION_DIR`.
Subsequent runs use a **headless** (invisible) browser automatically.

If you need to re-scan (e.g. logged out), delete
`<WHATSAPP_SESSION_DIR>/.logged_in` and restart.

---

## 5. Telegram command reference

| Command | Description |
|---|---|
| `/send Amy Bunny A` | Preview a message to Amy Bunny using Template A |
| `/list` | Show all clients where offer has not been sent |
| `/confirm` | Send the previewed message via WhatsApp |
| `/cancel` | Abort the pending send |
| `/help` | Show all commands |

**Workflow:**
1. `/send [name] [template code]` — bot finds the client, fills the template,
   shows a preview
2. Review the preview in Telegram
3. `/confirm` — bot sends via WhatsApp Web, marks row in sheet, sends a
   screenshot back
4. Or `/cancel` to abort (auto-cancels after 5 minutes with no action)

---

## 6. Google Sheet structure

Spreadsheet ID: `1tZnUO4lVo51d9JKLRfw3ZYDcmDPo0Kt8ecAhetwuKJo`

**clients/friends** tab:
- Row 2: headers
- Column A: checkbox — offer sent (TRUE/FALSE)
- Column B: Full name
- Column C: Phone number (any format, e.g. `+48 123 456 789`)
- Column D: Comment / context
- Column E: Date of arrival
- Column F: Date of departure

**message templates** tab:
- Column B: Template name (e.g. `Template A`)
- Column C: Message text

---

## 7. Adding message templates

Templates live in the **"message templates"** sheet tab — no code changes needed.

Add a new row:
- Column B: `Template X` (X = the code you'll type in `/send`)
- Column C: The message text

**Variable substitution** — use these placeholders in your template text:

| Placeholder | Value |
|---|---|
| `{name}` | Client full name |
| `{phone}` | Phone number |
| `{arrival_date}` | Date of arrival |
| `{departure_date}` | Date of departure |
| `{notes}` | Comment / context |

Example template text:
```
Hi {name}! It's Shimmy from ShimmyTours Kraków. I'd love to arrange your
private tour for {arrival_date}. Let me know what you think!
```

---

## 8. Screenshots

Confirmation screenshots are saved to `shimmy-assistant/screenshots/`
with timestamps (e.g. `sent_20260325_143022.png`) and also sent back to
your Telegram chat after each successful send.

---

## 9. Transfer messages → monthly transfer sheet

Send a plain message (no slash) to the bot:

| Message | Written to the sheet |
|---|---|
| `wylot 10:30` | D=wylot, I=26 |
| `przylot 10:20, koszt 5 zł` | D=przylot, F=5, I=30 (40 from 23:00) |
| `AB 6:15` / `AB HP 7:00` | D=AB, I=220 / D=AB HP, I=250 |
| `SM 13:00` / `SM HP 13:00` | D=SM / D=SM HP, I=115 |

- Cost is only read after the word `koszt` (`5 PLN`, `5PLN`, `5 zł`, `5zł`, `5zl`, `5,50`).
- The bot answers with buttons **Dziś** / **Inny dzień**. "Inny dzień" asks for a date as `DD.MM`.
- The tab is picked from the date (e.g. 10.11.2026 → `Listopad 26`), the day from column B (`10-lis`).
- If the same time + type already exists that day, nothing is written and the bot warns.
- "Today" and the 23:00 night rate use Polish time (Europe/Warsaw), not the server clock.
- An entry sent late lands below that day's existing rows (not re-sorted by time).

The writing is done by `sheet/entry.py` (rates live there), called directly by the bot, one write
at a time. The month-end tools (`sheet/autofill.py`, `sheet/bookings_to_dispatch.py`, …) live in
the same `sheet/` package — see `CLAUDE.md`. The month-end import skips entries already sent via
Telegram (same time + type) and writes the rest.

---

## 10. Running on Linux / the VPS (Ubuntu)

Only this one folder is needed on the server.

```bash
cd shimmy-assistant
python3 -m venv venv && venv/bin/pip install -r requirements.txt
venv/bin/playwright install chromium && sudo venv/bin/playwright install-deps chromium
```

Updating an existing install: `git pull && venv/bin/pip install -r requirements.txt && sudo systemctl restart shimmy-assistant`.

Secrets are not in git — copy them by hand: `.env`, `credentials.json`, `token.json`.
`token.json` only needs the Google Sheets permission (the old one also had Drive — still works).

Google login needs a browser, so log in on your own computer and copy `token.json` to the server.
If the Google Cloud app is in "Testing" mode, that login dies after ~7 days without use — switch it
to "In production" (Google Cloud Console → APIs & Services → OAuth consent screen).

Run as a service (`/etc/systemd/system/shimmy-assistant.service`, adjust paths/user):

```ini
[Unit]
Description=ShimmyTours Telegram assistant
After=network-online.target

[Service]
User=YOUR_USER
WorkingDirectory=/home/YOUR_USER/ShimmyTours/shimmy-assistant
ExecStart=/home/YOUR_USER/ShimmyTours/shimmy-assistant/venv/bin/python main.py
Restart=always
Environment=PYTHONIOENCODING=utf-8

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now shimmy-assistant
journalctl -u shimmy-assistant -f   # logs
```

Only one copy of the bot may run per token: don't start it on your laptop while the VPS one is
running (Telegram returns 409 Conflict). To test the sheet side locally without the bot:
`venv/bin/python -m sheet.entry --date 2026-11-10 --time 10:20 --type przylot --cost 5 --dry-run`

The old `shimmyassistant/` folder is a Windows venv and can be deleted.
