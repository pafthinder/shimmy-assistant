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

BRAVE_PATH = os.getenv(
    "BRAVE_PATH",
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
)

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is not set in .env")
if not TELEGRAM_ALLOWED_USER_ID:
    raise RuntimeError("TELEGRAM_ALLOWED_USER_ID is not set in .env")
