"""One-off fix from June 2026 (rates in Czerwiec 26). Kept for reference.
Run: python -m sheet.patch_rates"""
from google_auth import get_sheets_service

SPREADSHEET_ID = '1iC1Tv1Izj1F2YbA4q7it_MAo0ocz-Py-Crw1XBj5n7U'
SHEET_NAME = 'Czerwiec 26'

svc = get_sheets_service()

result = svc.spreadsheets().values().get(
    spreadsheetId=SPREADSHEET_ID,
    range=f"'{SHEET_NAME}'!D1:I300",
    valueRenderOption='FORMATTED_VALUE',
).execute()
rows = result.get('values', [])

rate_map = {'wylot': 26, 'przylot': 30, 'miejski': 26}
updates = []

for i, row in enumerate(rows):
    row_num = i + 1
    d_val = row[0].strip() if len(row) > 0 else ''
    i_val = row[5].strip() if len(row) > 5 else ''
    if d_val in rate_map:
        new_prowizja = rate_map[d_val]
        if i_val != str(new_prowizja):
            updates.append({
                'range': f"'{SHEET_NAME}'!I{row_num}",
                'values': [[new_prowizja]],
            })
            print(f'  row {row_num}: {d_val} | {i_val} -> {new_prowizja}')

print(f'Total updates: {len(updates)}')
if updates:
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=SPREADSHEET_ID,
        body={'valueInputOption': 'USER_ENTERED', 'data': updates},
    ).execute()
    print('Done.')
