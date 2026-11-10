import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from transfers import parse_day, parse_transfer


def test_basic_types_and_time():
    assert parse_transfer("wylot 10:30") == {'type': 'wylot', 'time': '10:30', 'cost': None}
    assert parse_transfer("Przylot 7:05") == {'type': 'przylot', 'time': '07:05', 'cost': None}
    assert parse_transfer("AB 6.15") == {'type': 'AB', 'time': '06:15', 'cost': None}
    assert parse_transfer("ab hp 7:15")['type'] == 'AB HP'
    assert parse_transfer("SM HP 13:00")['type'] == 'SM HP'
    assert parse_transfer("sm 13:00")['type'] == 'SM'


def test_cost_variants():
    for text in ["przylot 10:20, koszt 5 PLN", "przylot 10:20 koszt 5PLN", "przylot 10:20 koszt 5zł",
                 "przylot 10:20 koszt 5 zł", "przylot 10:20 koszt 5zl", "przylot 10:20 koszt: 5",
                 "przylot 10:20, koszty 5 pln"]:
        assert parse_transfer(text) == {'type': 'przylot', 'time': '10:20', 'cost': '5'}, text
    assert parse_transfer("wylot 10.30 koszt 5,50 zł") == {'type': 'wylot', 'time': '10:30', 'cost': '5.50'}


def test_amount_without_koszt_is_not_a_cost():
    # a future "napiwek 20 zł" must never become a cost
    assert parse_transfer("przylot 10:20, napiwek 20 zł")['cost'] is None


def test_not_a_transfer():
    assert parse_transfer("hello") is None
    assert parse_transfer("wylot") is None          # no time
    assert parse_transfer("wylot 25:00") is None    # invalid time
    assert parse_transfer("przylotek 10:00") is None


def test_parse_day():
    today = date(2026, 11, 10)
    assert parse_day("09.11", today) == date(2026, 11, 9)
    assert parse_day("9.11", today) == date(2026, 11, 9)
    assert parse_day("30.12", today) == date(2025, 12, 30)   # future → last year
    assert parse_day("09.11.2026", today) == date(2026, 11, 9)
    assert parse_day("31.02", today) is None
    assert parse_day("jutro", today) is None
