"""
Write ONE transfer into the monthly report sheet. The Telegram bot calls
write_transfer() directly; the CLI is for testing by hand:

    python -m sheet.entry --date 2026-11-10 --time 10:20 --type przylot [--cost 5] [--dry-run]

write_transfer() returns / the CLI prints one JSON object:
    {"status": "written" | "duplicate" | "dry_run" | "error",
     "tab", "day_label", "row", "zlecenie", "prowizja", "cost", "message"}
Everything else (auth, progress logs) goes to stderr.
"""

import argparse
import contextlib
import json
import sys
from datetime import date

from sheet import autofill as t

MONTHS_PL = ['Styczeń', 'Luty', 'Marzec', 'Kwiecień', 'Maj', 'Czerwiec', 'Lipiec',
             'Sierpień', 'Wrzesień', 'Październik', 'Listopad', 'Grudzień']

# zlecenie label (column D) → prowizja (column I). przylot from 23:00 → 40.
RATES = {'wylot': 26, 'przylot': 30, 'AB': 220, 'AB HP': 250, 'SM': 115, 'SM HP': 115}


def tab_for(d):
    """date(2026, 11, 10) → 'Listopad 26'"""
    return f"{MONTHS_PL[d.month - 1]} {d.strftime('%y')}"


def parse_cost(raw):
    if raw is None or raw == '':
        return ''
    val = float(str(raw).replace(',', '.'))
    return int(val) if val == int(val) else val


def write_transfer(date_iso, time_hm, kind, cost=None, dry_run=False):
    """Not thread-safe (sets autofill's module-level tab name) — the bot runs
    it under one lock, so only one sheet write happens at a time."""
    args = argparse.Namespace(date=date_iso, time=time_hm, type=kind, cost=cost, dry_run=dry_run)
    try:
        return run(args)
    except Exception as exc:
        name = type(exc).__name__
        msg = (f"logowanie Google wygasło ({name}) — zaloguj się ponownie i podmień token.json"
               if name == 'RefreshError' else f"{name}: {exc}")
        return {'status': 'error', 'message': msg}


def run(args):
    d = date.fromisoformat(args.date)
    hh, mm = (int(x) for x in args.time.split(':'))
    time_str = f"{hh:02d}:{mm:02d}"
    tab = tab_for(d)
    result = {'tab': tab, 'day_label': t._date_label(args.date), 'row': None,
              'zlecenie': args.type, 'prowizja': None, 'cost': None}

    if args.type not in RATES:
        return {**result, 'status': 'error', 'message': f"nieznany typ: {args.type}"}
    prowizja = RATES[args.type]
    if prowizja is None:
        return {**result, 'status': 'error', 'message': f"{args.type}: brak stawki — nic nie zapisano"}
    if args.type == 'przylot' and hh >= 23:
        prowizja = 40
    cost = parse_cost(args.cost)
    result.update(prowizja=prowizja, cost=cost if cost != '' else None)

    t.SHEET_NAME = tab   # every helper in autofill reads this global (sheet/autofill.py)
    svc = t.get_sheets_service()
    try:
        t.get_sheet_id(svc)
    except ValueError:
        return {**result, 'status': 'error', 'message': f"brak zakładki '{tab}' w arkuszu"}

    try:
        _, first_empty, boundary = t.find_date_section(svc, t.read_col_b(svc), result['day_label'])
    except ValueError:
        return {**result, 'status': 'error',
                'message': f"brak dnia '{result['day_label']}' w kolumnie B zakładki '{tab}'"}

    entry = {'time': time_str, 'zlecenie': args.type, 'klient': '', 'karta': '',
             'koszty': cost, 'prowizja': prowizja}
    if t.find_already_written_for_day(svc, [entry], first_empty, boundary):
        return {**result, 'status': 'duplicate',
                'message': f"{time_str} {args.type} już jest w {result['day_label']} — nie zapisano"}
    if args.dry_run:
        return {**result, 'status': 'dry_run', 'message': 'wszystko gotowe, nic nie zapisano (--dry-run)'}

    rows = t.write_entries(svc, [entry], first_empty, boundary)
    return {**result, 'status': 'written', 'row': rows[0] if rows else None, 'message': 'zapisano'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', required=True, help='YYYY-MM-DD')
    ap.add_argument('--time', required=True, help='HH:MM')
    ap.add_argument('--type', required=True, help=', '.join(RATES))
    ap.add_argument('--cost', default=None)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    real_stdout = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        out = write_transfer(args.date, args.time, args.type, args.cost, args.dry_run)
    print(json.dumps(out, ensure_ascii=False), file=real_stdout)


if __name__ == '__main__':
    main()
