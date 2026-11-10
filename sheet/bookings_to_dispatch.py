"""
Booking-platform export (.xlsx) → categorized review workbook + dispatch .txt.

Every booking is categorized ONCE here; sheet/autofill.py then copies
the decided label and commission as-is (type code "X"). Rules, first match wins:

    skip      customer "Mercedes Vito ..." (02:00 Kraków→Kraków entries)
    dyspozycja  customer contains "dyspo"                           220
    Zakopane  T or U around Zakopane (Białka, Chramcówki, Krupówki…) 120
    Bielsko   T or U in Bielsko(-Biała), either direction           120
    Kocierz   T or U Kocierz / Targanice                             50
    Energylandia  T or U Energylandia / Zator                        50
    Kielce -> Balice   T in Kielce, U airport                       150
    SM -> Balice       T Salt Mine, U airport                        30
    Oświęcim (transfer)  U a place in Oświęcim, not the Memorial     80
    AB HP     U Auschwitz/Oświęcim, customer "AB HP"                250
    AB        U Auschwitz/Oświęcim                                  220
    SM        U Wieliczka Salt Mine                                 115
    wylot     U airport, T a Kraków address                          26
    przylot   everything else                       30 (40 at 23:00+)

No-show and Canceled bookings count like any other booking.

Outputs (next to the input file):
    <name>_categorized.xlsx   date-sorted, colored by group, one tab per group,
                              "Do sprawdzenia" tab for rows no rule recognized
    <name>_dispatch.txt       lines for sheet/autofill.py

Usage:
    python -m sheet.bookings_to_dispatch data/BookingDetails.xlsx
"""

import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill

# Column indices in the export (0-based, header on row 4, data from row 5)
C_ID, C_STATUS, C_SERVICE_TYPE, C_CUSTOMER = 0, 2, 6, 8
C_PICKUP_TIME, C_PICKUP, C_DEST = 11, 19, 20
C_TOTAL, C_PAY_STATUS = 24, 27

AIRPORT_RE   = re.compile(r'airport|lotnisko|balice|medweck', re.I)
KRAKOW_RE    = re.compile(r'krak|cracov|краков|קרקוב|\b3[01]-\d{3}\b', re.I)
SM_RE        = re.compile(r'wieliczka|daniłowicza|danilowicza|salt\s*mine', re.I)
MEMORIAL_RE  = re.compile(r'auschwitz|birkenau|memorial|museum|muzeum', re.I)
OSWIECIM_RE  = re.compile(r'oświęcim|oswiecim', re.I)
ZAKOPANE_RE  = re.compile(r'zakopane|\bzako|białka|bialka|chramcówk|chramcowk|krupówk|krupowk|'
                          r'bukowin|poronin|kościelisko|koscielisko', re.I)
BIELSKO_RE   = re.compile(r'bielsko', re.I)
KOCIERZ_RE   = re.compile(r'kocierz|targanice', re.I)
ENERGY_RE    = re.compile(r'energylandia|\bzator\b', re.I)
KIELCE_RE    = re.compile(r'kielce', re.I)

GROUP_COLORS = {
    'AB':       'F4CCCC',   # red
    'SM':       'FFF2CC',   # yellow
    'wylot':    'CFE2F3',   # blue
    'przylot':  'D9EAD3',   # green
    'Zakopane': 'D9D2E9',   # purple
    'inne':     'FCE5CD',   # orange — special routes / one-offs
}


def categorize(row, hour):
    """Return (label, prowizja, group, flags), or None to skip the row."""
    customer = str(row[C_CUSTOMER] or '')
    pickup, dest = str(row[C_PICKUP] or ''), str(row[C_DEST] or '')
    either = pickup + ' ' + dest

    if 'mercedes vito' in customer.lower():
        return None
    if re.search(r'\bdyspo', customer, re.I):
        return 'dyspozycja', 220, 'inne', []
    if ZAKOPANE_RE.search(either):
        return 'Zakopane', 120, 'Zakopane', []
    if BIELSKO_RE.search(either):
        return 'Bielsko', 120, 'inne', []
    if KOCIERZ_RE.search(either):
        return 'Kocierz', 50, 'inne', []
    if ENERGY_RE.search(either):
        return 'Energylandia', 50, 'inne', []
    if KIELCE_RE.search(pickup) and AIRPORT_RE.search(dest):
        return 'Kielce -> Balice', 150, 'inne', []
    if SM_RE.search(pickup) and AIRPORT_RE.search(dest):
        return 'SM -> Balice', 30, 'inne', []
    if OSWIECIM_RE.search(dest) and not MEMORIAL_RE.search(dest) \
            and dest.strip().lower() not in ('oświęcim, poland', 'oswiecim, poland'):
        return 'Oświęcim (transfer)', 80, 'inne', []
    if MEMORIAL_RE.search(dest) or OSWIECIM_RE.search(dest):
        if re.search(r'\bAB\s*HP\b', customer, re.I):
            return 'AB HP', 250, 'AB', []
        return 'AB', 220, 'AB', []
    if SM_RE.search(dest):
        return 'SM', 115, 'SM', []
    if AIRPORT_RE.search(dest) and KRAKOW_RE.search(pickup) and not AIRPORT_RE.search(pickup):
        return 'wylot', 26, 'wylot', []

    flags = []
    if not (KRAKOW_RE.search(dest) or AIRPORT_RE.search(dest)):
        flags.append('cel nierozpoznany (spoza Krakowa) → przylot domyślnie')
    elif not (KRAKOW_RE.search(pickup) or AIRPORT_RE.search(pickup)):
        flags.append('start nierozpoznany (spoza Krakowa) → przylot domyślnie')
    return 'przylot', 40 if hour >= 23 else 30, 'przylot', flags


def build(path):
    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    rows = [r for r in ws.iter_rows(min_row=5, values_only=True)
            if r[C_PICKUP_TIME] and re.match(r'\d{2}/\d{2}/\d{4} \d{2}:\d{2}', str(r[C_PICKUP_TIME]))]
    records, skipped = [], 0
    for r in rows:
        dt = datetime.strptime(r[C_PICKUP_TIME], '%m/%d/%Y %H:%M')
        result = categorize(r, dt.hour)
        if result is None:
            skipped += 1
            continue
        label, prowizja, group, flags = result
        records.append({'row': r, 'dt': dt, 'label': label, 'prowizja': prowizja,
                        'group': group, 'flags': flags})
    records.sort(key=lambda rec: rec['dt'])
    return records, skipped


HEADERS = ['Data', 'Godz.', 'Zlecenie', 'Prowizja', 'Uwagi', 'Status', 'Typ',
           'Klient', 'Start (T)', 'Cel (U)', 'Kwota (PLN)', 'Płatność', 'Booking ID']
WIDTHS = [11, 7, 20, 9, 45, 11, 9, 40, 50, 50, 11, 15, 13]


def write_sheet(ws, records):
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for rec in records:
        r = rec['row']
        ws.append([rec['dt'].strftime('%Y-%m-%d'), rec['dt'].strftime('%H:%M'),
                   rec['label'], rec['prowizja'], ' | '.join(rec['flags']),
                   r[C_STATUS], r[C_SERVICE_TYPE], r[C_CUSTOMER], r[C_PICKUP],
                   r[C_DEST], r[C_TOTAL], r[C_PAY_STATUS], r[C_ID]])
        fill = PatternFill('solid', fgColor=GROUP_COLORS[rec['group']])
        for cell in ws[ws.max_row]:
            cell.fill = fill
        if rec['flags']:
            ws.cell(ws.max_row, 5).font = Font(bold=True, color='C00000')
    for i, w in enumerate(WIDTHS, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    ws.freeze_panes = 'A2'


def write_outputs(path, records):
    path = Path(path)
    wb = openpyxl.Workbook()
    write_sheet(wb.active, records)
    wb.active.title = 'Wszystkie'
    for group in GROUP_COLORS:
        write_sheet(wb.create_sheet(group), [r for r in records if r['group'] == group])
    write_sheet(wb.create_sheet('Do sprawdzenia'), [r for r in records if r['flags']])
    xlsx_out = path.with_name(path.stem + '_categorized.xlsx')
    wb.save(xlsx_out)

    clean = lambda s: str(s or '').replace('//', '/').strip()
    lines = [f"{rec['dt'].strftime('%Y-%m-%d %H:%M')} // X // {rec['label']} // {rec['prowizja']} // "
             f"{clean(rec['row'][C_CUSTOMER])} // {clean(rec['row'][C_PICKUP])} -> "
             f"{clean(rec['row'][C_DEST])} // nie kasuj //"
             for rec in records]
    txt_out = path.with_name(path.stem + '_dispatch.txt')
    txt_out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return xlsx_out, txt_out


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    records, skipped = build(sys.argv[1])
    xlsx_out, txt_out = write_outputs(sys.argv[1], records)
    groups = Counter(r['group'] for r in records)
    print(f"{len(records)} bookings kept, {skipped} skipped (Mercedes Vito): "
          + ', '.join(f"{g} {groups[g]}" for g in GROUP_COLORS))
    print(f"Unrecognized (Do sprawdzenia): {sum(bool(r['flags']) for r in records)}")
    print(f"→ {xlsx_out}\n→ {txt_out}")


if __name__ == '__main__':
    main()
