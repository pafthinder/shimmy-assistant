"""
WhatsApp dispatch message → Google Sheet autofill.

Parses new-format messages (2026-04-14 HH:MM // TYPE // ...) and writes
rows into the correct date section of the Raport miesięczny sheet.

Usage:
    (from the shimmy-assistant folder)
    python -m sheet.autofill               # paste message, then Ctrl+D
    python -m sheet.autofill data/msg.txt  # read from file
    python -m sheet.autofill --minimum     # top up days below 190

Entries already in the sheet (same time + type, e.g. sent earlier via the
Telegram bot) are skipped and listed; the rest of the day is written.
"""

import re
import sys
import time
from pathlib import Path

from google_auth import get_sheets_service
from config import REPORT_SPREADSHEET_ID as SPREADSHEET_ID, REPORT_TAB as SHEET_NAME

MONTH_ABBR = {
    '01': 'sty', '02': 'lut', '03': 'mar', '04': 'kwi',
    '05': 'maj', '06': 'cze', '07': 'lip', '08': 'sie',
    '09': 'wrz', '10': 'paź', '11': 'lis', '12': 'gru'
}

# Sheet columns (1-indexed for Sheets API, A=1)
COL_GODZ     = 3   # C
COL_ZLECENIE = 4   # D
COL_KLIENT   = 5   # E
COL_KOSZTY   = 6   # F
COL_POBRANIE = 7   # G
COL_KARTA    = 8   # H
COL_PROWIZJA = 9   # I


# ── Parsing ────────────────────────────────────────────────────────────────

def _date_label(date_str):
    """'2026-04-14' → '14-kwi'"""
    m = re.match(r'\d{4}-(\d{2})-(\d{2})', date_str)
    if not m:
        return None
    month, day = m.groups()
    return f"{int(day)}-{MONTH_ABBR[month]}"


DATE_TIME_RE = r'\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}'


def parse_message(message):
    """
    Returns list of dicts, one per transfer entry found in the message.
    Each dict: date_label, time, zlecenie, klient, prowizja (or None)

    The dispatcher's messages are always for one single day, so a line whose
    date is clearly mangled — day digits and the space dropped, gluing
    straight into the time, e.g. '2026-09-09:50' meant '2026-09-20 09:50' —
    is repaired using whatever date the rest of the message already
    establishes, rather than silently dropping that entry. Anything else
    that looks date-prefixed but still doesn't parse is flagged, not dropped.
    """
    raw_lines = message.splitlines()
    raw_dates = [m.group(1) for line in raw_lines
                 if (m := re.match(r'(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}', line.strip()))]
    dominant_date = max(set(raw_dates), key=raw_dates.count) if raw_dates else None

    entries = []
    for line in raw_lines:
        line = line.strip()
        if not re.match(DATE_TIME_RE, line):
            # Day + space dropped: "YYYY-MM-H:MM..." right after the month —
            # recover using the message's dominant date, same year-month only.
            m = re.match(r'(\d{4}-\d{2})-(\d{1,2}:\d{2}\b.*)', line)
            if m and dominant_date and dominant_date.startswith(m.group(1)):
                fixed = f"{dominant_date} {m.group(2)}"
                print(f"  [fixed malformed date] '{line.split('//')[0].strip()}' -> "
                      f"'{fixed.split('//')[0].strip()}'")
                line = fixed
            elif re.match(r'\d{4}-\d{2}', line) and '//' in line:
                print(f"  [SKIPPED — looks like an entry but date didn't parse] {line[:80]}")
                continue
            else:
                continue

        parts = [p.strip() for p in line.split('//')]
        if len(parts) < 3:
            continue

        dt_m = re.match(r'(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})', parts[0])
        if not dt_m:
            continue
        raw_date, time = dt_m.groups()
        dlabel = _date_label(raw_date)
        ttype = parts[1].upper()

        # kasuj amount → karta column; "kasuj: 230,00 zł" → 230
        karta = ''
        kasuj_m = re.search(r'kasuj[:\s]+([\d\s]+[,.]?\d*)\s*z', line, re.IGNORECASE)
        if kasuj_m and 'nie kasuj' not in line.lower():
            raw_amount = kasuj_m.group(1).replace(' ', '').replace(',', '.')
            try:
                val = float(raw_amount)
                karta = int(val) if val == int(val) else val
            except ValueError:
                pass

        if ttype == 'TR':
            # DYSPO (standby/on-call) is its own category — 35 zł/hour, but
            # duration isn't in the message text, so prowizja is left blank
            # for manual entry rather than guessed.
            is_dyspo = any(re.search(r'\bdyspo', p, re.IGNORECASE) for p in parts[2:])
            # "Podwózka" (drop-off FOR a group, e.g. to an SM tour's bus) is
            # always plain miejski, even when "SM" appears elsewhere in the
            # line — checked before the Salt Mine match so it takes priority.
            is_podwozka = any(re.search(r'podw[oó]zk', p, re.IGNORECASE) for p in parts[2:])
            # Katowice Airport (Pyrzowice) runs have a fixed rate of 100 —
            # dispatcher writes "PYRZO"/"PYRZOWICE" or "Katowice ... Airport".
            is_pyrzowice = any(re.search(r'pyrzo|katowice', p, re.IGNORECASE)
                               for p in parts[2:])
            # "SM REG" is the scheduled/regular Salt Mine tour (shared van,
            # multiple pickups) — gets its own zlecenie label, same 115 rate
            # as a chartered Salt Mine trip.
            is_sm_reg = any(re.search(r'\bSM\s*REG\b', p, re.IGNORECASE) for p in parts[2:])
            # "AB REG" is the scheduled/regular Auschwitz-Birkenau tour —
            # same shared-van/multi-pickup shape as SM REG, rate 220.
            is_ab_reg = any(re.search(r'\bAB\s*REG\b', p, re.IGNORECASE) for p in parts[2:])
            # "AB HP" is a distinct (chartered/private) Auschwitz category,
            # separate from the scheduled "AB REG" tour — rate 250.
            is_ab_hp = any(re.search(r'\bAB\s*HP\b', p, re.IGNORECASE) for p in parts[2:])
            # Zakopane / Bielsko (any spelling: "Bielsko", "Bielsko Biała",
            # "Bielsko-Biała") are long-distance, either direction — fixed
            # rate 120, own zlecenie (just the city name, not "miejski").
            is_zakopane = any(re.search(r'\bzako', p, re.IGNORECASE) for p in parts[2:])
            is_bielsko = any(re.search(r'bielsko', p, re.IGNORECASE) for p in parts[2:])
            if is_dyspo:
                zlecenie = 'dyspozycja'
                prowizja = None
            elif is_podwozka:
                zlecenie = 'miejski'
                prowizja = 26
            elif is_pyrzowice:
                zlecenie = 'miejski'
                prowizja = 100
            elif is_sm_reg:
                zlecenie = 'SM regular'
                prowizja = 115
            elif is_ab_reg:
                zlecenie = 'AB regular'
                prowizja = 220
            elif is_ab_hp:
                zlecenie = 'AB HP'
                prowizja = 250
            elif is_zakopane:
                zlecenie = 'Zakopane'
                prowizja = 120
            elif is_bielsko:
                zlecenie = 'Bielsko'
                prowizja = 120
            else:
                zlecenie = 'miejski'
                # Salt Mine has a fixed rate of 115 — dispatcher writes it as
                # the bare abbreviation "SM" or spells out "Wieliczka"/"Salt
                # Mine".
                is_sm = any(re.search(r'\bSM\b|salt\s*mine|wieliczka', p, re.IGNORECASE)
                            for p in parts[2:])
                prowizja = 115 if is_sm else 26

        elif ttype == 'P':
            zlecenie = 'przylot'
            hour = int(time.split(':')[0])
            prowizja = 40 if hour >= 23 else 30

        elif ttype == 'W':
            zlecenie = 'wylot'
            prowizja = 26

        # Explicit, already-decided entry, emitted by bookings_to_dispatch.py:
        #   "YYYY-MM-DD HH:MM // X // <zlecenie> // <prowizja> // ..."
        # No keyword logic — label and commission are copied as-is.
        elif ttype == 'X':
            zlecenie = parts[2]
            prowizja = int(parts[3])

        else:
            continue

        entries.append({
            'date_label': dlabel,
            'time':       time,
            'zlecenie':   zlecenie,
            'klient':     '',
            'karta':      karta,
            'prowizja':   prowizja,
        })

    return entries


# ── Sheet helpers ──────────────────────────────────────────────────────────

def read_col_b(svc):
    """Return list of (row_number_1indexed, value) for column B."""
    result = svc.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{SHEET_NAME}'!B:B",
        valueRenderOption='FORMATTED_VALUE',
    ).execute(num_retries=8)
    rows = result.get('values', [])
    return [(i + 1, row[0].strip() if row else '') for i, row in enumerate(rows)]


def find_date_section(svc, col_b, date_label):
    """
    Find the label row and the end of its section, using the day's own
    B-column merge rather than "the next non-blank cell in column B" — the
    latter can skip past unrelated rows further down (a running-total row,
    a "Sprzedaż" summary section, ...) that aren't part of any day at all,
    silently treating that gap as free space inside the wrong section.

    Returns (label_row, first_empty_row, section_boundary_row), where
    section_boundary_row is the first 1-indexed row *after* the section
    (i.e. "insert/write before this row"), or None if no merge is found.
    Raises ValueError if label not found.
    """
    label_row = next((rn for rn, val in col_b if val == date_label), None)
    if label_row is None:
        raise ValueError(f"Date label '{date_label}' not found in column B")

    sheet_id = get_sheet_id(svc)
    meta = svc.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute(num_retries=8)
    merges = next(s.get('merges', []) for s in meta['sheets']
                  if s['properties']['sheetId'] == sheet_id)
    b_merge = next((m for m in merges if m['startColumnIndex'] == 1
                     and m['startRowIndex'] + 1 == label_row), None)
    section_boundary = b_merge['endRowIndex'] + 1 if b_merge else None
    return label_row, label_row + 1, section_boundary


def _time_key(val):
    """'9:30', '09:30', '09:30:00' → (9, 30); None if not a time."""
    m = re.match(r'(\d{1,2}):(\d{2})', val or '')
    return (int(m.group(1)), int(m.group(2))) if m else None


def _label_key(zlecenie):
    """'SM HP' / 'sm' → 'sm': the Telegram bot writes 'SM HP' but the booking
    export only knows 'SM' — same transfer, so compare without ' HP'."""
    z = zlecenie.strip().lower()
    return z[:-3].strip() if z.endswith(' hp') else z


def find_already_written_for_day(svc, date_entries, first_empty_row, boundary):
    """
    Read THIS day's own current rows (first_empty_row up to boundary, fresh,
    right now) and return the subset of date_entries whose (time, zlecenie)
    already appears there — i.e. this day (or part of it) has already been
    written. Scoped to the day's actual section rather than a flat whole-sheet
    scan, so it reflects exactly what's really there right now, not whatever
    a global label-tracking scan happens to associate with the label.
    """
    if boundary is None:
        return []
    existing_rows = read_rows(svc, first_empty_row, boundary - first_empty_row)
    existing = set()
    for row in existing_rows:
        c = row[2].strip() if len(row) > 2 else ''
        d = row[3].strip() if len(row) > 3 else ''
        t = _time_key(c)
        if t and d:
            existing.add((t, _label_key(d)))
    return [e for e in date_entries
            if (_time_key(e['time']), _label_key(e['zlecenie'])) in existing]


def get_sheet_id(svc):
    """Return the numeric sheetId for SHEET_NAME."""
    meta = svc.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute(num_retries=8)
    for s in meta['sheets']:
        if s['properties']['title'] == SHEET_NAME:
            return s['properties']['sheetId']
    raise ValueError(f"Sheet '{SHEET_NAME}' not found")


def insert_rows_in_section(svc, next_label_row, count, first_data_row=None):
    """
    Insert count rows just before next_label_row (1-indexed), extending only the
    current section. Uses insertDimension — the next section shifts down automatically,
    untouched. Then extends the B and J merges to cover the new rows, and moves the
    thick day-end separator border down to the new last row (insertDimension doesn't
    carry per-cell borders along, so without this it stays on the old last row and
    the newly added entries visually look like they spilled into the next day).

    If first_data_row is given, also rewrites the day-total formula (column J
    of the label row, first_data_row - 1) to explicitly cover through the new
    last row — Sheets' automatic range-expansion on insert is inconsistent
    right at a range's edge and can silently leave the total stale.
    """
    sheet_id = get_sheet_id(svc)
    insert_0 = next_label_row - 1  # 0-indexed: end of current section / start of next

    meta = svc.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute(num_retries=8)
    merges = next(s.get('merges', []) for s in meta['sheets']
                  if s['properties']['sheetId'] == sheet_id)

    # Insert rows — next section shifts down automatically
    svc.spreadsheets().batchUpdate(
        spreadsheetId=SPREADSHEET_ID,
        body={'requests': [{'insertDimension': {
            'range': {'sheetId': sheet_id, 'dimension': 'ROWS',
                      'startIndex': insert_0, 'endIndex': insert_0 + count},
            'inheritFromBefore': True,
        }}]}
    ).execute(num_retries=8)

    # Extend B and J merges for the current section only
    unmerges, remerges = [], []
    for col in (1, 9):
        m = next((x for x in merges
                  if x['endRowIndex'] == insert_0 and x['startColumnIndex'] == col), None)
        if m:
            unmerges.append({'unmergeCells': {'range': {'sheetId': sheet_id,
                'startRowIndex': m['startRowIndex'], 'endRowIndex': m['endRowIndex'],
                'startColumnIndex': col, 'endColumnIndex': col + 1}}})
            remerges.append({'mergeCells': {'mergeType': 'MERGE_ALL', 'range': {'sheetId': sheet_id,
                'startRowIndex': m['startRowIndex'], 'endRowIndex': insert_0 + count,
                'startColumnIndex': col, 'endColumnIndex': col + 1}}})
    if unmerges:
        svc.spreadsheets().batchUpdate(
            spreadsheetId=SPREADSHEET_ID,
            body={'requests': unmerges + remerges}
        ).execute(num_retries=8)

    # Move the thick end-of-day bottom border (cols C–J) from the old last
    # row of the section to the new one.
    old_last_row = next_label_row - 1       # 1-indexed, last data row before insertion
    new_last_row = old_last_row + count     # 1-indexed, last data row after insertion

    def border_range(row_1idx):
        return {'sheetId': sheet_id,
                'startRowIndex': row_1idx - 1, 'endRowIndex': row_1idx,
                'startColumnIndex': 2, 'endColumnIndex': 10}  # C:J

    svc.spreadsheets().batchUpdate(
        spreadsheetId=SPREADSHEET_ID,
        body={'requests': [
            {'repeatCell': {
                'range': border_range(old_last_row),
                'cell': {'userEnteredFormat': {'borders': {'bottom': {'style': 'NONE'}}}},
                'fields': 'userEnteredFormat.borders.bottom',
            }},
            {'repeatCell': {
                'range': border_range(new_last_row),
                'cell': {'userEnteredFormat': {'borders': {
                    'bottom': {'style': 'SOLID_MEDIUM', 'width': 2}}}},
                'fields': 'userEnteredFormat.borders.bottom',
            }},
        ]}
    ).execute(num_retries=8)

    if first_data_row is not None:
        label_row = first_data_row - 1
        svc.spreadsheets().values().update(
            spreadsheetId=SPREADSHEET_ID, range=f"'{SHEET_NAME}'!J{label_row}",
            valueInputOption='USER_ENTERED',
            body={'values': [[f'=SUM(I{first_data_row}:I{new_last_row})']]},
        ).execute(num_retries=8)

    print(f"Inserted {count} rows before row {next_label_row} (next section shifted down)")


def pad_all_sections(svc, buffer=5):
    """
    One-time utility: insert buffer empty rows at the end of every day section.
    Processes bottom-to-top so earlier row indices stay valid throughout.
    """
    sheet_id = get_sheet_id(svc)
    meta = svc.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute(num_retries=8)
    sheet_meta = next(s for s in meta['sheets'] if s['properties']['title'] == SHEET_NAME)
    merges = sheet_meta.get('merges', [])

    col_b = read_col_b(svc)
    day_rows = [(rn, v) for rn, v in col_b if re.match(r'\d+-\w', v)]
    day_rows.sort(key=lambda x: x[0], reverse=True)  # bottom-to-top

    print(f"Padding {len(day_rows)} sections with +{buffer} rows each (bottom-to-top)...")
    for row_1, label in day_rows:
        b_merge = next((m for m in merges
                        if m['startColumnIndex'] == 1 and m['startRowIndex'] == row_1 - 1), None)
        if not b_merge:
            print(f"  {label}: no merge found, skipping")
            continue

        end_0 = b_merge['endRowIndex']  # 0-indexed exclusive end of section

        svc.spreadsheets().batchUpdate(
            spreadsheetId=SPREADSHEET_ID,
            body={'requests': [{'insertDimension': {
                'range': {'sheetId': sheet_id, 'dimension': 'ROWS',
                          'startIndex': end_0, 'endIndex': end_0 + buffer},
                'inheritFromBefore': True,
            }}]}
        ).execute(num_retries=8)

        unmerges, remerges = [], []
        for col in (1, 9):
            m = next((x for x in merges
                      if x['startColumnIndex'] == col and x['startRowIndex'] == row_1 - 1), None)
            if m:
                unmerges.append({'unmergeCells': {'range': {'sheetId': sheet_id,
                    'startRowIndex': m['startRowIndex'], 'endRowIndex': m['endRowIndex'],
                    'startColumnIndex': col, 'endColumnIndex': col + 1}}})
                remerges.append({'mergeCells': {'mergeType': 'MERGE_ALL', 'range': {'sheetId': sheet_id,
                    'startRowIndex': m['startRowIndex'], 'endRowIndex': end_0 + buffer,
                    'startColumnIndex': col, 'endColumnIndex': col + 1}}})
        if unmerges:
            svc.spreadsheets().batchUpdate(
                spreadsheetId=SPREADSHEET_ID,
                body={'requests': unmerges + remerges}
            ).execute(num_retries=8)

        print(f"  {label}: +{buffer} rows")
        time.sleep(0.5)

    print("Done. All sections padded.")


def read_rows(svc, start_row, count):
    """Read `count` rows starting at start_row (1-indexed), columns A–J."""
    end_row = start_row + count - 1
    result = svc.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{SHEET_NAME}'!A{start_row}:J{end_row}",
        valueRenderOption='FORMATTED_VALUE',
    ).execute(num_retries=8)
    return result.get('values', [])


def write_entries(svc, entries, first_empty_row, next_label_row=None):
    """
    Write entries into the sheet starting at first_empty_row.
    Inserts rows before the next date section if there isn't enough free
    space for `entries` on top of whatever's already there. Skips rows that
    already have content in any column. Returns the row numbers written.
    """
    needed = len(entries)

    # Read the whole section up front so "how much free space is there" is
    # based on rows actually free, not just the section's raw size — a day
    # written to twice (e.g. a correction patched in later) already has some
    # rows occupied, and the raw span alone would under-count the shortage.
    if next_label_row is not None:
        total_rows = next_label_row - first_empty_row
        existing = read_rows(svc, first_empty_row, total_rows)
        # The Sheets API trims trailing blank rows from a range read, so
        # `existing` can be shorter than `total_rows` whenever free space is
        # trailing (the normal case) — len(existing) is NOT the section size.
        occupied = sum(1 for row in existing if any(v.strip() for v in row[2:9] if v))
        free = total_rows - occupied
        if free < needed:
            shortage = needed - free
            insert_rows_in_section(svc, next_label_row, shortage, first_data_row=first_empty_row)
            next_label_row += shortage
            existing = read_rows(svc, first_empty_row, next_label_row - first_empty_row)
    else:
        existing = read_rows(svc, first_empty_row, needed + 4)

    data = []
    current_row = first_empty_row

    for entry in entries:
        # Skip rows that already have entry data (cols C–I only). A/B and J
        # are structural: B carries the day-label merge, J the per-day total
        # formula — both anchor on the section's first row and would read
        # back as "content" there even when no entry has been written yet.
        while True:
            offset = current_row - first_empty_row
            if offset < len(existing):
                row_data = existing[offset][2:9]  # C..I
                any_content = any(v.strip() for v in row_data if v)
            else:
                any_content = False

            if not any_content:
                break
            current_row += 1

        # Build the row: A..J (10 cols)
        row = [''] * 10  # A–J
        row[2] = entry['time']           # C = godz.
        row[3] = entry['zlecenie']       # D = zlecenie
        row[4] = entry.get('klient', '') # E = klient/komentarz
        if entry.get('koszty', '') != '':
            row[5] = entry['koszty']     # F = koszty
        if entry.get('karta', '') != '':
            row[7] = entry['karta']      # H = karta
        if entry['prowizja'] is not None:
            row[8] = entry['prowizja']   # I = prowizja

        data.append({
            'range': f"'{SHEET_NAME}'!A{current_row}:J{current_row}",
            'values': [row],
        })
        current_row += 1

    if not data:
        print("Nothing to write.")
        return []

    body = {'valueInputOption': 'USER_ENTERED', 'data': data}
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=SPREADSHEET_ID,
        body=body,
    ).execute(num_retries=8)

    rows_written = [int(d['range'].rsplit('!A', 1)[1].split(':')[0]) for d in data]
    print(f"Written {len(data)} rows: {', '.join(map(str, rows_written))}.")
    return rows_written


def top_up_to_minimum(svc, minimum):
    """
    For every worked day whose total (column J of its label row) is above 0
    but below `minimum`, add one entry under the existing ones: zlecenie
    "wyrównanie do minimalnej", prowizja = the difference. Days with no
    entries (total 0) are left alone. Run after the month's entries are in.
    """
    labels = read_col_b(svc)
    totals = svc.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{SHEET_NAME}'!J:J",
        valueRenderOption='UNFORMATTED_VALUE',
    ).execute(num_retries=8).get('values', [])

    short = []
    for row_num, label in labels:
        if not re.match(r'^\d{1,2}-\S+$', label):
            continue
        cell = totals[row_num - 1] if row_num - 1 < len(totals) else []
        total = cell[0] if cell else 0
        if isinstance(total, (int, float)) and 0 < total < minimum:
            diff = minimum - total
            short.append((label, int(diff) if diff == int(diff) else diff, total))

    if not short:
        print(f"Every worked day is already at {minimum} or more.")
        return
    for label, diff, total in short:
        # Re-read positions per day: a top-up row may push later days down.
        _, first_empty, next_label = find_date_section(svc, read_col_b(svc), label)
        print(f"\n{label}: total {total} → adding {diff}")
        write_entries(svc, [{'time': '', 'zlecenie': 'wyrównanie do minimalnej',
                             'klient': '', 'karta': '', 'prowizja': diff}],
                      first_empty, next_label)


# ── Main ───────────────────────────────────────────────────────────────────

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('file', nargs='?', help='Text file with dispatch messages')
    parser.add_argument('--pad', type=int, nargs='?', const=5, metavar='N',
                        help='Add N buffer rows to every day section (default 5). Run once to fix/expand template.')
    parser.add_argument('--minimum', type=int, nargs='?', const=190, metavar='PLN',
                        help='Top up every worked day below PLN (default 190) with a '
                             '"wyrównanie do minimalnej" entry. Run after the month is filled.')
    args = parser.parse_args()

    svc = get_sheets_service()

    if args.pad is not None:
        pad_all_sections(svc, buffer=args.pad)
        return

    if args.minimum is not None:
        top_up_to_minimum(svc, args.minimum)
        return

    if args.file:
        message = Path(args.file).read_text(encoding='utf-8')
    else:
        print("Paste message, then Ctrl+D to finish:")
        message = sys.stdin.read()

    entries = parse_message(message)
    if not entries:
        print("No entries parsed.")
        return

    # Group by date_label, then sort each day chronologically — the
    # dispatcher doesn't always paste entries in time order (e.g. a round
    # trip tacked on at the end of the message), but the sheet should read
    # top-to-bottom by time of day.
    from collections import defaultdict
    by_date = defaultdict(list)
    for e in entries:
        by_date[e['date_label']].append(e)
    for date_entries in by_date.values():
        date_entries.sort(key=lambda e: _time_key(e['time']))

    print(f"Parsed {len(entries)} entries across {len(by_date)} date(s).")

    for date_label, date_entries in by_date.items():
        print(f"\n{date_label}: {len(date_entries)} entries")
        for e in date_entries:
            print(f"  {e['time']}  {e['zlecenie']:<10}  {e['klient']}")

        # Re-read column B for every day: rows inserted for an earlier day
        # shift every later day's label down, so a single read up front
        # would point later days at stale row numbers.
        col_b = read_col_b(svc)
        try:
            _, first_empty, next_label = find_date_section(svc, col_b, date_label)
        except ValueError as err:
            print(f"  ERROR: {err} — skipping")
            continue

        # Check THIS day's own current rows, right now: anything already there
        # (earlier run, or sent during the month via the Telegram bot) is
        # skipped, the rest is written. Two real transfers with the same time
        # and type on one day collapse into one — add the second by hand.
        duplicates = find_already_written_for_day(svc, date_entries, first_empty, next_label)
        if duplicates:
            print(f"  !!! SKIPPED {len(duplicates)} — already in the sheet:")
            for e in duplicates:
                print(f"  !!!   {e['time']}  {e['zlecenie']}  {e['klient']}")
            date_entries = [e for e in date_entries if e not in duplicates]
            if not date_entries:
                continue

        # write_entries grows the section by the exact shortfall if there
        # isn't enough room (see insert_rows_in_section) — no fixed-size
        # buffer, no gap: entries are always written back-to-back.
        write_entries(svc, date_entries, first_empty, next_label)

    print(f"\nDone. Sheet: https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}")


if __name__ == '__main__':
    main()
