"""
Unit tests for pure functions in whatsapp.py.
No browser launched — these test logic only.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from whatsapp import _clean_phone


# ---------------------------------------------------------------------------
# _clean_phone
# ---------------------------------------------------------------------------

class TestCleanPhone:
    def test_international_format(self):
        assert _clean_phone("+48 696 079 591") == "48696079591"

    def test_dashes(self):
        assert _clean_phone("+49-172-273-4306") == "491722734306"

    def test_parentheses(self):
        assert _clean_phone("+1 (800) 123-4567") == "18001234567"

    def test_already_clean(self):
        assert _clean_phone("48696079591") == "48696079591"

    def test_empty_string(self):
        assert _clean_phone("") == ""

    def test_only_symbols(self):
        assert _clean_phone("+ - ()") == ""

    def test_spaces_only(self):
        assert _clean_phone("   ") == ""
