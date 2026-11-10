import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_ALLOWED_USER_ID = int(os.getenv("TELEGRAM_ALLOWED_USER_ID", "0"))
WHATSAPP_SESSION_DIR = os.path.abspath(
    os.getenv("WHATSAPP_SESSION_DIR", "./whatsapp_session")
)

SPREADSHEET_ID = "1tZnUO4lVo51d9JKLRfw3ZYDcmDPo0Kt8ecAhetwuKJo"
CLIENTS_SHEET = "clients/friends"
TEMPLATES_SHEET = "message templates"

SEND_TIMEOUT_SECONDS = 300  # 5 minutes to confirm/cancel

# Browser for WhatsApp Web. Unset (or a path that doesn't exist, e.g. the old
# Windows Brave path) → None → Playwright's own bundled Chromium (Linux/VPS).
_brave = os.getenv("BRAVE_PATH", "")
BRAVE_PATH = _brave if _brave and os.path.exists(_brave) else None

# Monthly transfer report ("Raport miesięczny") — a DIFFERENT spreadsheet from
# SPREADSHEET_ID above (clients). Written by the sheet/ package.
REPORT_SPREADSHEET_ID = "1iC1Tv1Izj1F2YbA4q7it_MAo0ocz-Py-Crw1XBj5n7U"
# Tab used by the manual CLI tools (sheet.autofill, sheet.receipts_to_sheet).
# Telegram entries pick the tab from the date ("Listopad 26") automatically.
REPORT_TAB = "Październik 26"

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is not set in .env")
if not TELEGRAM_ALLOWED_USER_ID:
    raise RuntimeError("TELEGRAM_ALLOWED_USER_ID is not set in .env")
