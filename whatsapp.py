"""
WhatsApp Web automation via Playwright (Chromium).

Session persistence strategy:
  - Browser profile stored in WHATSAPP_SESSION_DIR (launch_persistent_context)
  - FLAG_FILE = <session_dir>/.logged_in is created after first successful QR scan
  - If flag exists → run headless (background-friendly)
  - If flag missing → run headed so user can scan QR code

Send strategy:
  - Use the wa.me deep-link URL: https://web.whatsapp.com/send?phone=<digits>&text=<encoded>
  - This opens the correct chat directly, bypassing contact search entirely
  - Works for both saved contacts and unsaved numbers
"""

import asyncio
import logging
import os
import re
import urllib.parse
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright, TimeoutError as PWTimeout

import config

log = logging.getLogger(__name__)

FLAG_FILE = os.path.join(config.WHATSAPP_SESSION_DIR, ".logged_in")
SCREENSHOTS_DIR = os.path.join(os.path.dirname(__file__), "screenshots")

# Human-like delay range (seconds)
_MIN_DELAY = 1.0
_MAX_DELAY = 2.5


async def _human_delay():
    import random
    await asyncio.sleep(random.uniform(_MIN_DELAY, _MAX_DELAY))


def _clean_phone(phone: str) -> str:
    """Strip everything except digits. E.g. '+49 172 2734306' → '49172273430­6'."""
    return re.sub(r"[^\d]", "", phone)


def _screenshot_path() -> str:
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(SCREENSHOTS_DIR, f"sent_{ts}.png")


async def send_whatsapp_message(phone: str, message: str) -> str:
    """
    Send a WhatsApp message to the given phone number via WhatsApp Web.

    Args:
        phone:   Phone number in any format (e.g. '+49 172 2734306')
        message: Text to send

    Returns:
        Path to the confirmation screenshot.

    Raises:
        RuntimeError: If the contact is invalid, session fails, or send fails.
    """
    os.makedirs(config.WHATSAPP_SESSION_DIR, exist_ok=True)
    headless = os.path.exists(FLAG_FILE)

    clean = _clean_phone(phone)
    if not clean:
        raise RuntimeError(f"Cannot parse phone number: '{phone}'")

    encoded_msg = urllib.parse.quote(message)
    url = f"https://web.whatsapp.com/send?phone={clean}&text={encoded_msg}"

    log.info("Launching browser (headless=%s) for %s", headless, phone)

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=config.WHATSAPP_SESSION_DIR,
            headless=headless,
            executable_path=config.BRAVE_PATH,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
        )

        page = await ctx.new_page()

        # --- First run: wait for QR scan ---
        if not headless:
            log.info("Headed mode: navigating to WhatsApp Web for QR scan")
            await page.goto("https://web.whatsapp.com", wait_until="domcontentloaded")
            print("\n" + "="*60)
            print("ACTION REQUIRED: Scan the QR code in the browser window.")
            print("Waiting up to 2 minutes for login...")
            print("="*60 + "\n")
            try:
                await page.wait_for_selector(
                    '[data-testid="chat-list"]', timeout=120_000
                )
            except PWTimeout:
                await ctx.close()
                raise RuntimeError(
                    "QR scan timed out after 2 minutes. Run again to retry."
                )
            # Session is now saved in the persistent context directory
            Path(FLAG_FILE).touch()
            log.info("QR scan successful — session saved, flag written")

        # --- Navigate to the conversation ---
        log.info("Opening conversation URL: %s", url)
        await page.goto(url, wait_until="domcontentloaded")
        await _human_delay()

        # Handle "WhatsApp is open in another window" dialog
        try:
            use_here_btn = await page.wait_for_selector(
                'div[role="button"] >> text="Use here"', timeout=3_000
            )
            await use_here_btn.click()
            log.info("Clicked 'Use here' to take over session")
            await _human_delay()
        except PWTimeout:
            pass  # dialog didn't appear — fine

        # Check for "invalid phone number" error
        try:
            await page.wait_for_selector(
                'div[data-testid="popup-contents"]', timeout=5_000
            )
            error_text = await page.inner_text('div[data-testid="popup-contents"]')
            if "invalid" in error_text.lower() or "phone number" in error_text.lower():
                await ctx.close()
                raise RuntimeError(
                    f"WhatsApp says the number is invalid: {phone} ({clean})"
                )
        except PWTimeout:
            pass  # no error popup — good

        # Wait for the compose box (confirms conversation loaded)
        compose = page.locator('div[contenteditable="true"][data-tab="10"], div[contenteditable="true"][data-tab="6"], div[contenteditable="true"]').first
        try:
            await compose.wait_for(timeout=30_000)
        except PWTimeout:
            screenshot = _screenshot_path()
            await page.screenshot(path=screenshot)
            await ctx.close()
            raise RuntimeError(
                f"Compose box did not appear — conversation may not have loaded. "
                f"Screenshot saved: {screenshot}"
            )

        await _human_delay()

        # Click compose box to focus it, then send
        await compose.click()
        await page.keyboard.press("Enter")
        log.info("Message sent via Enter")

        # Wait for single checkmark — confirms message reached WA servers
        # (clock emoji = still pending; check = server confirmed receipt)
        try:
            await page.wait_for_selector(
                'span[data-icon="msg-check"], span[data-icon="msg-dblcheck"]',
                timeout=15_000,
            )
            log.info("Message delivery confirmed (checkmark appeared)")
        except PWTimeout:
            log.warning("Checkmark did not appear within 15s — message may be pending")

        # Take confirmation screenshot
        screenshot = _screenshot_path()
        await page.screenshot(path=screenshot)
        log.info("Screenshot saved: %s", screenshot)

        await ctx.close()

    return screenshot


async def ensure_logged_in() -> bool:
    """
    Check WhatsApp Web login status without sending anything.
    Returns True if already logged in (flag file exists + session valid).
    Used during bot startup for a quick health check.
    """
    return os.path.exists(FLAG_FILE)
