"""
Google Sheets reader/writer for the ShimmyTours client sheet.

Sheet structure (discovered 2026-03-25):
  - Sheet: "clients/friends"
  - Row 1: empty
  - Row 2: headers — col A (no header, checkbox=offer_sent), B=Full name,
            C=Phone number, D=Comment / context, E=Date of arrival, F=Date of departure
  - Row 3: empty (spacer)
  - Row 4+: client data

  - Sheet: "message templates"
  - Row 2: headers — col B=template name ("Template A"), C=message text
  - Row 3+: template rows

Column A is a checkbox column with no header text. It is always treated as
offer_sent regardless of the dynamic mapping.
"""

import logging
import os

from google_auth import get_sheets_service
import config

log = logging.getLogger(__name__)

# Maps normalized header text → internal field name
FIELD_ALIASES: dict[str, list[str]] = {
    "name":           ["full name"],
    "phone":          ["phone number", "phone", "mobile", "whatsapp"],
    "notes":          ["comment / context", "notes", "context", "comment"],
    "arrival_date":   ["date of arrival", "arrival date", "arrival", "check in"],
    "departure_date": ["date of departure", "departure date", "departure", "check out"],
}


def _get_service():
    return get_sheets_service()


def _build_col_map(headers: list[str]) -> dict[str, int]:
    """Return {field_name: col_index} by matching headers against FIELD_ALIASES."""
    col_map = {}
    for idx, raw in enumerate(headers):
        normalized = raw.strip().lower()
        if not normalized:
            continue  # column A has no header — handled separately
        matched = False
        for field, aliases in FIELD_ALIASES.items():
            if normalized in aliases:
                col_map[field] = idx
                matched = True
                break
        if not matched:
            log.warning("Unrecognized column header '%s' at index %d — skipping", raw, idx)
    return col_map


def _safe_get(row: list[str], idx: int) -> str:
    """Return row[idx] or '' if index is out of range."""
    return row[idx].strip() if idx < len(row) else ""


def get_all_clients() -> list[dict]:
    """
    Return all non-empty client rows from the clients/friends sheet.

    Each dict has keys: name, phone, notes, arrival_date, departure_date,
    offer_sent (bool), sheet_row (1-indexed row number for updates).
    """
    svc = _get_service()
    result = svc.spreadsheets().values().get(
        spreadsheetId=config.SPREADSHEET_ID,
        range=f"'{config.CLIENTS_SHEET}'!A:F",
    ).execute()
    rows = result.get("values", [])

    if len(rows) < 2:
        log.warning("Sheet has fewer than 2 rows — no headers found")
        return []

    header_row = rows[1]  # row 2 (0-indexed = 1)
    col_map = _build_col_map(header_row)

    clients = []
    # Data starts at row 4 (0-indexed = 3). Skip row index 0 (empty), 1 (headers), 2 (spacer).
    for row_idx, row in enumerate(rows):
        if row_idx < 3:
            continue  # skip rows 1-3

        # Skip entirely empty rows
        non_empty = [v for v in row if v.strip()]
        if not non_empty:
            continue

        # Column A (index 0) is always offer_sent checkbox
        offer_val = row[0].strip().upper() if len(row) > 0 else ""
        offer_sent = offer_val == "TRUE"

        name = _safe_get(row, col_map.get("name", 1))
        if not name:
            continue  # skip rows with no name

        client = {
            "name":           name,
            "phone":          _safe_get(row, col_map.get("phone", 2)),
            "notes":          _safe_get(row, col_map.get("notes", 3)),
            "arrival_date":   _safe_get(row, col_map.get("arrival_date", 4)),
            "departure_date": _safe_get(row, col_map.get("departure_date", 5)),
            "offer_sent":     offer_sent,
            "sheet_row":      row_idx + 1,  # convert to 1-indexed
        }
        clients.append(client)

    return clients


def find_client(query: str) -> list[dict]:
    """
    Search clients by name (case-insensitive partial match).
    Returns list of matching client dicts.
    """
    q = query.strip().lower()
    return [c for c in get_all_clients() if q in c["name"].lower()]


def mark_offer_sent(sheet_row: int) -> None:
    """Write TRUE to column A of the given sheet row (1-indexed)."""
    svc = _get_service()
    svc.spreadsheets().values().update(
        spreadsheetId=config.SPREADSHEET_ID,
        range=f"'{config.CLIENTS_SHEET}'!A{sheet_row}",
        valueInputOption="RAW",
        body={"values": [["TRUE"]]},
    ).execute()
    log.info("Marked offer_sent=TRUE for sheet row %d", sheet_row)


def load_templates() -> dict[str, str]:
    """
    Load message templates from the "message templates" sheet.

    Sheet layout:
      Row 2: headers (ignored)
      Row 3+: col B = template name (e.g. "Template A"), col C = message text

    Returns dict mapping code → text, e.g. {"A": "Hi there...", "B": "..."}
    Template code is extracted from the name by taking the last word:
      "Template A" → "A", "Template ABC" → "ABC"
    """
    svc = _get_service()
    result = svc.spreadsheets().values().get(
        spreadsheetId=config.SPREADSHEET_ID,
        range=f"'{config.TEMPLATES_SHEET}'!A:C",
    ).execute()
    rows = result.get("values", [])

    templates = {}
    for row in rows[2:]:  # skip rows 1 and 2 (empty + header)
        if len(row) < 3:
            continue
        name = row[1].strip()   # col B
        text = row[2].strip()   # col C
        if not name or not text:
            continue
        # Extract code: last word of name ("Template A" → "A")
        code = name.split()[-1].upper()
        templates[code] = text
        log.debug("Loaded template '%s' as code '%s'", name, code)

    return templates


def fill_template(template_text: str, client: dict) -> str:
    """
    Fill template variables with client data.

    Supported placeholders (add to template text as {name}, {phone}, etc.):
      {name}           → client full name
      {phone}          → client phone number
      {arrival_date}   → date of arrival
      {departure_date} → date of departure
      {notes}          → comment / context

    Unknown placeholders are left as-is (no crash).
    """
    variables = {
        "name":           client.get("name", ""),
        "phone":          client.get("phone", ""),
        "arrival_date":   client.get("arrival_date", ""),
        "departure_date": client.get("departure_date", ""),
        "notes":          client.get("notes", ""),
    }
    try:
        return template_text.format_map(_SafeDict(variables))
    except Exception as exc:
        log.warning("Template fill failed (%s) — returning raw template", exc)
        return template_text


class _SafeDict(dict):
    """Return the key as a placeholder if it's missing, instead of raising KeyError."""
    def __missing__(self, key):
        return f"{{{key}}}"
