"""
Parse transfer messages sent to the bot, e.g.
    "wylot 10:30"
    "przylot 10:20, koszt 5 PLN"      (also 5zł, 5 zł, 5zl, 5PLN, 5,50 zł)
    "AB HP 7:15", "SM 13.00 koszt 10"

Types: przylot, wylot, AB, AB HP, SM, SM HP. The cost is only read after the
word "koszt" — so a later "napiwek 20 zł" can never be mistaken for a cost.
Writing to the sheet happens in tabelki_much_fucking_quicker_gr8/telegram_entry.py.
"""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

WARSAW = ZoneInfo('Europe/Warsaw')

TYPE_RE = re.compile(r'^\s*(przylot|wylot|AB\s*HP|SM\s*HP|AB|SM)\b', re.I)
COST_RE = re.compile(r'\bkoszt[yu]?\b\s*[:=]?\s*(\d+(?:[.,]\d{1,2})?)\s*(?:pln|zł|zl)?', re.I)
TIME_RE = re.compile(r'\b(\d{1,2})[:.](\d{2})\b')
DATE_RE = re.compile(r'^\s*(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s*$')


def today_warsaw():
    return datetime.now(WARSAW).date()


def parse_transfer(text):
    """Return {'type', 'time', 'cost'} or None if the message isn't a transfer."""
    m = TYPE_RE.match(text or '')
    if not m:
        return None
    kind = re.sub(r'\s+', ' ', m.group(1)).strip()
    kind = kind.lower() if kind.lower() in ('przylot', 'wylot') else kind.upper()
    rest = text[m.end():]

    cost = None
    cm = COST_RE.search(rest)
    if cm:
        cost = cm.group(1).replace(',', '.')
        rest = rest[:cm.start()] + rest[cm.end():]

    tm = TIME_RE.search(rest)
    if not tm:
        return None
    hh, mm = int(tm.group(1)), int(tm.group(2))
    if hh > 23 or mm > 59:
        return None
    return {'type': kind, 'time': f'{hh:02d}:{mm:02d}', 'cost': cost}


def parse_day(text, today=None):
    """'09.11' / '9.11' / '09.11.2026' → date. Without a year: a date in the
    future means last year (entries are always for today or the past)."""
    today = today or today_warsaw()
    m = DATE_RE.match(text or '')
    if not m:
        return None
    day, month = int(m.group(1)), int(m.group(2))
    year = int(m.group(3)) if m.group(3) else today.year
    try:
        d = date(year, month, day)
    except ValueError:
        return None
    if not m.group(3) and d > today:
        d = date(year - 1, month, day)
    return d


def describe(entry, day):
    cost = f", koszt {entry['cost']}" if entry.get('cost') else ''
    return f"{entry['type']} {entry['time']}{cost} — {day.strftime('%d.%m.%Y')}"
