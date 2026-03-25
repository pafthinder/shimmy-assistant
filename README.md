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

> Google auth libraries are shared from the repo root — no extra install needed
> if you've already set up the `admin_task_tabelki_antifragile_workflow` venv.
> If running in a fresh venv, also run:
> `pip install google-auth google-auth-oauthlib google-api-python-client`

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
