"""
Unit tests for pure functions in sheets.py.
No Google API calls — these test logic only.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from sheets import _build_col_map, _safe_get, fill_template, FIELD_ALIASES


# ---------------------------------------------------------------------------
# _build_col_map
# ---------------------------------------------------------------------------

class TestBuildColMap:
    def test_standard_headers(self):
        headers = ["", "Full name", "Phone number", "Comment / context", "Date of arrival", "Date of departure"]
        col_map = _build_col_map(headers)
        assert col_map["name"] == 1
        assert col_map["phone"] == 2
        assert col_map["notes"] == 3
        assert col_map["arrival_date"] == 4
        assert col_map["departure_date"] == 5

    def test_alias_headers(self):
        headers = ["", "Mobile", "Arrival date", "Departure date"]
        col_map = _build_col_map(headers)
        assert col_map["phone"] == 1
        assert col_map["arrival_date"] == 2
        assert col_map["departure_date"] == 3

    def test_case_insensitive(self):
        headers = ["", "FULL NAME", "PHONE NUMBER"]
        col_map = _build_col_map(headers)
        assert col_map["name"] == 1
        assert col_map["phone"] == 2

    def test_empty_column_skipped(self):
        headers = ["", "", "Full name"]
        col_map = _build_col_map(headers)
        assert col_map["name"] == 2
        assert "phone" not in col_map

    def test_unknown_header_ignored(self):
        headers = ["", "Full name", "Fax number"]
        col_map = _build_col_map(headers)
        assert col_map["name"] == 1
        assert len(col_map) == 1

    def test_whitespace_stripped(self):
        headers = ["", "  Full name  ", " Phone number "]
        col_map = _build_col_map(headers)
        assert col_map["name"] == 1
        assert col_map["phone"] == 2


# ---------------------------------------------------------------------------
# _safe_get
# ---------------------------------------------------------------------------

class TestSafeGet:
    def test_normal_access(self):
        row = ["a", "b", "c"]
        assert _safe_get(row, 0) == "a"
        assert _safe_get(row, 2) == "c"

    def test_out_of_range_returns_empty(self):
        row = ["a", "b"]
        assert _safe_get(row, 5) == ""

    def test_strips_whitespace(self):
        row = ["  hello  "]
        assert _safe_get(row, 0) == "hello"

    def test_empty_row(self):
        assert _safe_get([], 0) == ""


# ---------------------------------------------------------------------------
# fill_template
# ---------------------------------------------------------------------------

class TestFillTemplate:
    def _client(self, **kwargs):
        base = {
            "name": "Amy Bunny",
            "phone": "+48 123 456 789",
            "arrival_date": "2026-04-01",
            "departure_date": "2026-04-05",
            "notes": "Loves jazz",
        }
        base.update(kwargs)
        return base

    def test_basic_substitution(self):
        result = fill_template("Hi {name}!", self._client())
        assert result == "Hi Amy Bunny!"

    def test_multiple_placeholders(self):
        result = fill_template(
            "Hi {name}, arriving {arrival_date}, leaving {departure_date}.",
            self._client(),
        )
        assert result == "Hi Amy Bunny, arriving 2026-04-01, leaving 2026-04-05."

    def test_unknown_placeholder_preserved(self):
        result = fill_template("Hi {name}, ref: {booking_id}", self._client())
        assert result == "Hi Amy Bunny, ref: {booking_id}"

    def test_no_placeholders(self):
        result = fill_template("Hello there!", self._client())
        assert result == "Hello there!"

    def test_missing_client_field(self):
        client = self._client()
        del client["notes"]
        result = fill_template("Notes: {notes}", client)
        assert result == "Notes: "

    def test_all_fields(self):
        result = fill_template(
            "{name} | {phone} | {arrival_date} | {departure_date} | {notes}",
            self._client(),
        )
        assert result == "Amy Bunny | +48 123 456 789 | 2026-04-01 | 2026-04-05 | Loves jazz"
