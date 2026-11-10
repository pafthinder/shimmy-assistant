"""
Receipt image parser → Google Sheet koszty (column F).

Usage:
    python -m sheet.receipts_to_sheet                  # all images in data/receipts_expenses/
    python -m sheet.receipts_to_sheet path/to/img.jpg  # single image

For each image:
1. Send to Claude Haiku vision → extract date, time, amount
2. Find matching date section in the SHEET_NAME tab (config.REPORT_TAB)
3. Write amount to column F of closest unfilled airport transfer row
"""

import os
import sys
import re
import base64
import json
from pathlib import Path
from datetime import datetime, timedelta

import anthropic
from google_auth import get_sheets_service
from config import REPORT_SPREADSHEET_ID as SPREADSHEET_ID, REPORT_TAB as SHEET_NAME

RECEIPTS_DIR = Path(__file__).resolve().parent.parent / 'data' / 'receipts_expenses'
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp'}

MONTH_ABBR = {
    '01': 'sty', '02': 'lut', '03': 'mar', '04': 'kwi',
    '05': 'maj', '06': 'cze', '07': 'lip', '08': 'sie',
    '09': 'wrz', '10': 'paź', '11': 'lis', '12': 'gru'
}

AIRPORT_TYPES = {'wylot', 'przylot'}


# ── Vision ────────────────────────────────────────────────────────────────────

def parse_receipt_image(image_path: Path) -> dict:
    """Send image to Claude Haiku, return {date, time, amount}."""
    client = anthropic.Anthropic()

    ext = image_path.suffix.lower()
    mime = 'image/jpeg' if ext in ('.jpg', '.jpeg') else f'image/{ext[1:]}'
    data = base64.standard_b64encode(image_path.read_bytes()).decode()

    msg = client.messages.create(
        model='claude-haiku-4-5-20251001',
        max_tokens=128,
        messages=[{
            'role': 'user',
            'content': [
                {'type': 'image', 'source': {'type': 'base64', 'media_type': mime, 'data': data}},
                {'type': 'text', 'text': (
                    'This is a parking receipt. Reply with JSON only, no markdown:\n'
                    '{"date":"YYYY-MM-DD","time":"HH:MM","amount":N}\n'
                    'date = Data field, time = Godzina field (HH:MM only), '
                    'amount = SPRZEDAZ or Razem value as a number.'
                )},
            ],
        }],
    )

    raw = msg.content[0].text.strip()
    raw = re.sub(r'^```[a-z]*\n?', '', raw)
    raw = re.sub(r'\n?```$', '', raw)
    return json.loads(raw)


# ── Sheet helpers ─────────────────────────────────────────────────────────────

def date_label(date_str: str) -> str:
    """'2026-06-13' → '13-cze'"""
    m = re.match(r'\d{4}-(\d{2})-(\d{2})', date_str)
    if not m:
        return None
    month, day = m.groups()
    return f"{int(day)}-{MONTH_ABBR.get(month, '?')}"


def read_sheet(svc):
    """Read columns B–F (rows 1-300). Returns list of (row_1idx, b, c, d, e, f)."""
    result = svc.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{SHEET_NAME}'!B1:F300",
        valueRenderOption='FORMATTED_VALUE',
    ).execute()
    rows = result.get('values', [])
    out = []
    for i, row in enumerate(rows):
        def col(n): return row[n].strip() if len(row) > n else ''
        out.append((i + 1, col(0), col(1), col(2), col(3), col(4)))
    return out


def find_best_row(sheet_rows, dlabel: str, receipt_time: str) -> int | None:
    """
    Find the row number (1-indexed) of the closest unfilled airport transfer
    in the given date section.
    """
    in_section = False
    section_rows = []

    for row_num, b, c, d, e, f in sheet_rows:
        if b == dlabel:
            in_section = True
            continue
        if in_section:
            if b and b != dlabel:
                break
            if d in AIRPORT_TYPES and not f:
                section_rows.append((row_num, c, d))

    if not section_rows:
        return None

    try:
        rh, rm = map(int, receipt_time.split(':'))
        receipt_minutes = rh * 60 + rm
    except Exception:
        return section_rows[0][0]

    def delta(entry_time):
        try:
            eh, em = map(int, entry_time.split(':'))
            return abs(eh * 60 + em - receipt_minutes)
        except Exception:
            return 9999

    best = min(section_rows, key=lambda x: delta(x[1]))
    return best[0]


def write_koszty(svc, row_num: int, amount):
    svc.spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{SHEET_NAME}'!F{row_num}",
        valueInputOption='USER_ENTERED',
        body={'values': [[amount]]},
    ).execute()


# ── Main ──────────────────────────────────────────────────────────────────────

def process_image(image_path: Path, svc, sheet_rows):
    print(f'\n{image_path.name}')
    try:
        parsed = parse_receipt_image(image_path)
    except Exception as e:
        print(f'  ERROR parsing image: {e}')
        return False

    print(f'  Parsed: {parsed}')

    dlabel = date_label(parsed.get('date', ''))
    if not dlabel:
        print(f'  ERROR: could not parse date from {parsed.get("date")}')
        return False

    row_num = find_best_row(sheet_rows, dlabel, parsed.get('time', ''))
    if not row_num:
        print(f'  ERROR: no matching unfilled airport row for {dlabel}')
        return False

    amount = parsed.get('amount')
    write_koszty(svc, row_num, amount)
    print(f'  Written {amount} PLN → row {row_num} ({dlabel})')
    return True


def main():
    svc = get_sheets_service()
    sheet_rows = read_sheet(svc)

    if len(sys.argv) > 1:
        images = [Path(sys.argv[1])]
    else:
        images = sorted(
            p for p in RECEIPTS_DIR.iterdir()
            if p.suffix.lower() in IMAGE_EXTS
        )

    if not images:
        print('No images found.')
        return

    print(f'Processing {len(images)} image(s)...')
    ok = sum(process_image(img, svc, sheet_rows) for img in images)
    print(f'\nDone: {ok}/{len(images)} written.')


if __name__ == '__main__':
    main()
