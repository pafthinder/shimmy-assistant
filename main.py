"""
ShimmyTours WhatsApp Assistant — Telegram bot entry point.

Commands:
  /send [client name] [template_code]  — preview & send a WhatsApp message
  /list                                — list clients without an offer sent
  /confirm                             — confirm and send the previewed message
  /cancel                              — cancel the pending send
  /help                                — show available commands

Transfer messages (no slash) go straight to the monthly transfer sheet:
  "wylot 10:30", "przylot 10:20, koszt 5 zł", "AB 6:15", "AB HP 7:00", "SM 13:00"
  → buttons "Dziś" / "Inny dzień" → written via sheet/entry.py

Architecture:
  - python-telegram-bot v20+ (async)
  - Pending send state stored in context.user_data (per-user, survives handler calls)
  - 5-minute timeout managed via JobQueue; job name keyed by user_id
  - All errors reported to Telegram with emoji prefix
"""

import asyncio
import logging
import os
import sys

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import config
import sheets
import transfers
from sheet import entry as sheet_entry
import whatsapp

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Auth guard — decorator that rejects non-allowed users
# ---------------------------------------------------------------------------

def allowed_only(handler):
    """Decorator: silently ignore messages from non-allowed Telegram users."""
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if user is None or user.id != config.TELEGRAM_ALLOWED_USER_ID:
            ts = update.message.date.isoformat() if update.message else "unknown"
            log.warning(
                "Unauthorized access attempt at %s from user_id=%s username=%s",
                ts,
                user.id if user else "?",
                user.username if user else "?",
            )
            return  # ignore silently
        return await handler(update, context)
    return wrapper


# ---------------------------------------------------------------------------
# Timeout job
# ---------------------------------------------------------------------------

async def _pending_timeout_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Called by JobQueue after SEND_TIMEOUT_SECONDS if /confirm was not issued."""
    job = context.job
    user_id = job.user_id
    chat_id = job.chat_id

    user_data = context.application.user_data.get(user_id, {})
    if user_data.get("pending"):
        user_data.pop("pending", None)
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "⏱ Preview timed out after 5 minutes — no action taken.\n"
                "Use /send again when ready."
            ),
        )


def _cancel_timeout_job(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> None:
    """Remove the pending timeout job for this user, if any."""
    job_name = f"timeout_{user_id}"
    for job in context.job_queue.get_jobs_by_name(job_name):
        job.schedule_removal()


# ---------------------------------------------------------------------------
# /help
# ---------------------------------------------------------------------------

@allowed_only
async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "ShimmyTours Assistant — available commands:\n\n"
        "/send [name] [template] — preview & send a WhatsApp offer\n"
        "  Example: /send Amy Bunny A\n\n"
        "/list — show clients who haven't received an offer yet\n\n"
        "/confirm — send the previewed message\n\n"
        "/cancel — abort the pending send\n\n"
        "/help — this message\n\n"
        "Transfer do arkusza (bez ukośnika):\n"
        "  wylot 10:30\n"
        "  przylot 10:20, koszt 5 zł\n"
        "  AB 6:15 / AB HP 7:00 / SM 13:00\n"
        "→ potem przycisk Dziś / Inny dzień (data DD.MM)"
    )


# ---------------------------------------------------------------------------
# /list
# ---------------------------------------------------------------------------

@allowed_only
async def list_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("Fetching client list...")
    try:
        clients = sheets.get_all_clients()
    except Exception as exc:
        log.exception("Failed to fetch clients")
        await update.message.reply_text(f"🔴 Could not read sheet: {exc}")
        return

    unsent = [c for c in clients if not c["offer_sent"]]

    if not unsent:
        await update.message.reply_text("✅ All clients have offers marked as sent.")
        return

    lines = [
        f"{i + 1}. {c['name']} — arrival: {c['arrival_date']}"
        for i, c in enumerate(unsent)
    ]
    await update.message.reply_text("\n".join(lines))


# ---------------------------------------------------------------------------
# /send [name] [template_code]
# ---------------------------------------------------------------------------

@allowed_only
async def send_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if not args or len(args) < 2:
        await update.message.reply_text(
            "Usage: /send [client name] [template code]\n"
            "Example: /send Amy Bunny A"
        )
        return

    template_code = args[-1].upper()
    client_name = " ".join(args[:-1])

    # --- Load templates ---
    try:
        templates = sheets.load_templates()
    except Exception as exc:
        log.exception("Failed to load templates")
        await update.message.reply_text(f"🔴 Could not read templates: {exc}")
        return

    if not templates:
        await update.message.reply_text(
            "⚠️ No templates configured yet. Coming soon."
        )
        return

    if template_code not in templates:
        available = ", ".join(sorted(templates.keys()))
        await update.message.reply_text(
            f"⚠️ Template '{template_code}' not found.\n"
            f"Available: {available}"
        )
        return

    # --- Search for client ---
    try:
        matches = sheets.find_client(client_name)
    except Exception as exc:
        log.exception("Failed to search clients")
        await update.message.reply_text(f"🔴 Could not read sheet: {exc}")
        return

    if not matches:
        await update.message.reply_text(f"❌ '{client_name}' not found in sheet.")
        return

    if len(matches) > 1:
        names = ", ".join(m["name"] for m in matches)
        await update.message.reply_text(
            f"Found {len(matches)} matches: {names}\n— be more specific."
        )
        return

    client = matches[0]
    template_text = templates[template_code]
    message = sheets.fill_template(template_text, client)

    preview = (
        f"--- PREVIEW ---\n"
        f"To: {client['name']}\n"
        f"Phone: {client['phone']}\n"
        f"Template: {template_code}\n\n"
        f"{message}\n\n"
        f"/confirm to send · /cancel to abort\n"
        f"(auto-cancels in 5 minutes)\n"
        f"---------------"
    )

    # --- Store pending state in user_data ---
    # Cancel any existing timeout job before overwriting
    _cancel_timeout_job(context, update.effective_user.id)

    context.user_data["pending"] = {
        "client":  client,
        "message": message,
        "template_code": template_code,
    }

    # Schedule timeout job
    context.job_queue.run_once(
        _pending_timeout_job,
        config.SEND_TIMEOUT_SECONDS,
        chat_id=update.effective_chat.id,
        user_id=update.effective_user.id,
        name=f"timeout_{update.effective_user.id}",
    )

    await update.message.reply_text(preview)


# ---------------------------------------------------------------------------
# /confirm
# ---------------------------------------------------------------------------

@allowed_only
async def confirm_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = context.user_data.get("pending")
    if not pending:
        await update.message.reply_text(
            "❌ Nothing to confirm. Use /send first."
        )
        return

    # Consume the pending state immediately to prevent double-confirm
    context.user_data.pop("pending")
    _cancel_timeout_job(context, update.effective_user.id)

    client = pending["client"]
    message = pending["message"]

    await update.message.reply_text(
        f"Sending to {client['name']} ({client['phone']})..."
    )

    try:
        screenshot_path = await whatsapp.send_whatsapp_message(
            phone=client["phone"],
            message=message,
        )
    except Exception as exc:
        log.exception("WhatsApp send failed")
        await update.message.reply_text(f"🔴 WhatsApp error: {exc}")
        return

    # Mark offer as sent in the sheet
    try:
        sheets.mark_offer_sent(client["sheet_row"])
    except Exception as exc:
        log.exception("Failed to mark offer sent in sheet")
        await update.message.reply_text(
            f"⚠️ Message sent, but couldn't update sheet: {exc}"
        )

    # Send screenshot as confirmation
    await update.message.reply_text(f"✅ Sent to {client['name']}")
    try:
        with open(screenshot_path, "rb") as f:
            await update.message.reply_photo(
                photo=f,
                caption=f"Screenshot: {os.path.basename(screenshot_path)}",
            )
    except Exception as exc:
        log.warning("Could not send screenshot: %s", exc)
        await update.message.reply_text(
            f"⚠️ Screenshot saved locally but could not be sent: {screenshot_path}"
        )


# ---------------------------------------------------------------------------
# /cancel
# ---------------------------------------------------------------------------

@allowed_only
async def cancel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.user_data.get("pending"):
        await update.message.reply_text("❌ No pending send to cancel.")
        return

    context.user_data.pop("pending")
    _cancel_timeout_job(context, update.effective_user.id)
    await update.message.reply_text("❌ Cancelled.")


# ---------------------------------------------------------------------------
# Transfer messages → monthly transfer sheet (tabelki project)
# ---------------------------------------------------------------------------

TRANSFER_HINT = (
    "Nie rozpoznano. Przykłady:\n"
    "  wylot 10:30\n"
    "  przylot 10:20, koszt 5 zł\n"
    "  AB 6:15 / AB HP 7:00 / SM 13:00"
)


# One sheet write at a time: two quick messages for the same day would
# otherwise race for the same empty row (and sheet.entry isn't thread-safe).
_sheet_lock = asyncio.Lock()


async def _write_transfer(message, entry: dict, day) -> None:
    """Write one transfer to the monthly report sheet and report the result."""
    await message.reply_text(f"Zapisuję: {transfers.describe(entry, day)}…")
    async with _sheet_lock:
        # Google's client blocks — run it off the event loop so the bot stays responsive.
        res = await asyncio.to_thread(
            sheet_entry.write_transfer, day.isoformat(), entry["time"], entry["type"], entry.get("cost"))
    if res.get("status") == "error":
        log.error("Transfer write failed: %s", res.get("message"))

    if res.get("status") == "written":
        cost = f", koszt {res['cost']}" if res.get("cost") is not None else ""
        await message.reply_text(
            f"✅ {res['zlecenie']} {entry['time']} → {res['day_label']} ({res['tab']}), "
            f"wiersz {res['row']}, prowizja {res['prowizja']}{cost}"
        )
    elif res.get("status") == "duplicate":
        await message.reply_text(f"⚠️ {res['message']}")
    else:
        await message.reply_text(f"🔴 {res.get('message', 'nieznany błąd')}")


@allowed_only
async def transfer_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text or ""
    pending = context.user_data.get("transfer")
    entry = transfers.parse_transfer(text)

    if entry is None:
        if pending and pending.get("awaiting_date"):
            day = transfers.parse_day(text)
            if day is None:
                await update.message.reply_text("Nie rozumiem daty. Wpisz DD.MM, np. 09.11")
                return
            context.user_data.pop("transfer", None)
            await _write_transfer(update.message, pending["entry"], day)
            return
        await update.message.reply_text(TRANSFER_HINT)
        return

    # A new transfer message replaces anything still pending.
    # "Dziś" = the day the message arrived, fixed now (not at tap time, which
    # could already be after midnight).
    today = transfers.today_warsaw()
    context.user_data["transfer"] = {"entry": entry, "awaiting_date": False, "today": today}
    cost = f", koszt {entry['cost']}" if entry.get("cost") else ""
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(f"Dziś ({today:%d.%m})", callback_data="tr_today"),
        InlineKeyboardButton("Inny dzień", callback_data="tr_other"),
    ]])
    await update.message.reply_text(
        f"{entry['type']} {entry['time']}{cost} — który dzień?", reply_markup=keyboard
    )


@allowed_only
async def transfer_button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    pending = context.user_data.get("transfer")
    if not pending:
        await query.edit_message_text("Brak oczekującego wpisu — wyślij go jeszcze raz.")
        return

    if query.data == "tr_today":
        # Clear before writing so a double tap can't write twice.
        context.user_data.pop("transfer", None)
        day = pending["today"]
        await query.edit_message_text(f"{transfers.describe(pending['entry'], day)}")
        await _write_transfer(query.message, pending["entry"], day)
    elif query.data == "tr_other":
        pending["awaiting_date"] = True
        await query.edit_message_text(
            f"{pending['entry']['type']} {pending['entry']['time']} — "
            f"podaj datę w formacie DD.MM (np. 09.11)"
        )


# ---------------------------------------------------------------------------
# Global error handler
# ---------------------------------------------------------------------------

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled exception", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            f"🔴 Unexpected error: {context.error}"
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    log.info("Starting ShimmyTours WhatsApp Assistant...")

    app = (
        Application.builder()
        .token(config.TELEGRAM_BOT_TOKEN)
        .build()
    )

    app.add_handler(CommandHandler("help",    help_handler))
    app.add_handler(CommandHandler("list",    list_handler))
    app.add_handler(CommandHandler("send",    send_handler))
    app.add_handler(CommandHandler("confirm", confirm_handler))
    app.add_handler(CommandHandler("cancel",  cancel_handler))
    app.add_handler(CallbackQueryHandler(transfer_button_handler, pattern=r"^tr_"))
    # MESSAGE only: edited messages arrive without update.message — editing a
    # sent transfer changes nothing; send a new message instead.
    app.add_handler(MessageHandler(
        filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND, transfer_text_handler))
    app.add_error_handler(error_handler)

    log.info("Bot running. Allowed user ID: %d", config.TELEGRAM_ALLOWED_USER_ID)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
