from datetime import date
from decimal import Decimal

import pytest

from app.extraction.fields import FieldKind
from app.extraction.normalization import (find_amounts, infer_format_hints, normalize,
                                          normalize_currency, parse_amount, parse_date,
                                          parse_percentage, parse_quantity)
from app.extraction.normalization.text import (normalize_email, normalize_identifier,
                                               normalize_phone, normalize_tax_id)
from app.schemas.invoice import FormatHints


@pytest.mark.parametrize("text,value,currency", [
    ("1,234.56", "1234.56", None),
    ("1.234,56 €", "1234.56", "EUR"),
    ("1 234,56", "1234.56", None),
    ("1 234,56 €", "1234.56", "EUR"),
    ("CHF 1'234.50", "1234.50", "CHF"),
    ("$1,200.00", "1200.00", "USD"),
    ("US$ 99.95", "99.95", "USD"),
    ("£3,750.00", "3750.00", "GBP"),
    ("EUR 1.234.567,89", "1234567.89", "EUR"),
    ("₹1,23,456.00", "123456.00", "INR"),
    ("12,50", "12.50", None),
    ("(123.45)", "-123.45", None),
    ("-$50.00", "-50.00", "USD"),
    ("100.00-", "-100.00", None),
    ("250 zł", "250", "PLN"),
])
def test_parse_amount_formats(text, value, currency):
    parsed = parse_amount(text)
    assert parsed is not None
    assert parsed.value == Decimal(value)
    assert parsed.currency == currency
    assert not parsed.ambiguous


@pytest.mark.parametrize("text", ["20%", "INV-2024-001", "15.03.2024", "2024-03-15", "abc"])
def test_non_amounts_are_not_parsed(text):
    assert find_amounts(text) == []


def test_ambiguous_thousands_separator_uses_hint():
    assert parse_amount("1,234").ambiguous is True
    assert parse_amount("1,234").value == Decimal("1234")
    assert parse_amount("1,234", decimal_hint=",").value == Decimal("1.234")
    assert parse_amount("1,234", decimal_hint=".").value == Decimal("1234")
    assert parse_amount("1,234", decimal_hint=".").ambiguous is False


def test_rightmost_amount_is_selected():
    assert parse_amount("Tax (20%) on 1,000.00: 200.00").value == Decimal("200.00")


@pytest.mark.parametrize("text,expected,ambiguous", [
    ("2024-03-15", date(2024, 3, 15), False),
    ("2024/12/01", date(2024, 12, 1), False),
    ("15.03.2024", date(2024, 3, 15), False),
    ("13/04/2024", date(2024, 4, 13), False),
    ("04/13/24", date(2024, 4, 13), False),
    ("03/04/2024", date(2024, 4, 3), True),
    ("05/05/2024", date(2024, 5, 5), False),
    ("15 March 2024", date(2024, 3, 15), False),
    ("March 15, 2024", date(2024, 3, 15), False),
    ("Mar 5th 2024", date(2024, 3, 5), False),
    ("15-Mar-2024", date(2024, 3, 15), False),
    ("15. März 2024", date(2024, 3, 15), False),
    ("1er janvier 2025", date(2025, 1, 1), False),
    ("15 de marzo de 2024", date(2024, 3, 15), False),
    ("7 maggio 2024", date(2024, 5, 7), False),
    ("12 oktober 2024", date(2024, 10, 12), False),
])
def test_parse_dates(text, expected, ambiguous):
    parsed = parse_date(text)
    assert parsed is not None
    assert parsed.value == expected
    assert parsed.ambiguous is ambiguous


def test_ambiguous_numeric_date_uses_order_hint():
    assert parse_date("03/04/2024", "MDY").value == date(2024, 3, 4)
    assert parse_date("03/04/2024", "DMY").value == date(2024, 4, 3)
    assert parse_date("03/04/2024", "MDY").ambiguous is False


@pytest.mark.parametrize("text", ["31/31/2024", "2024-02-30", "today", "1/2", "Q3 2024", "1850-01-01"])
def test_invalid_or_fuzzy_dates_return_none(text):
    assert parse_date(text) is None


def test_currency_normalization():
    assert normalize_currency("€") == ("EUR", 0.95)
    assert normalize_currency("usd")[0] == "USD"
    assert normalize_currency("$")[0] == "USD" and normalize_currency("$")[1] < 0.8
    assert normalize_currency("Total in GBP")[0] == "GBP"
    assert normalize_currency("XYZ") == (None, 0.0)


def test_percent_quantity_and_text_normalizers():
    assert parse_percentage("VAT 7,5 %") == Decimal("7.5")
    assert parse_percentage("19") == Decimal("19")
    assert parse_percentage("250%") is None
    assert parse_quantity("2.5 h")[0] == Decimal("2.5")
    assert normalize_identifier(" #INV-001 ") == "INV-001"
    assert normalize_tax_id("DE 123 456 789") == "DE123456789"
    assert normalize_tax_id("ABC") is None
    assert normalize_email("Mail: Billing@Example.COM.") == "billing@example.com"
    assert normalize_phone("Tel.: +49 (89) 123-4567") == "+49891234567"
    assert normalize_phone("12") is None


def test_normalize_reports_issue_codes_instead_of_guessing():
    hints = FormatHints()
    assert normalize(FieldKind.DATE, "next Tuesday", hints).value is None
    assert normalize(FieldKind.DATE, "next Tuesday", hints).issues == ["UNPARSEABLE_DATE"]
    ambiguous = normalize(FieldKind.DATE, "03/04/2024", hints)
    assert ambiguous.value == date(2024, 4, 3) and "AMBIGUOUS_DATE_ORDER" in ambiguous.issues
    assert ambiguous.confidence < 1
    assert normalize(FieldKind.AMOUNT, "n/a", hints).issues == ["UNPARSEABLE_AMOUNT"]


def test_prenormalized_values_are_revalidated():
    hints = FormatHints()
    assert normalize(FieldKind.DATE, "", hints, "2024-01-31").value == date(2024, 1, 31)
    assert normalize(FieldKind.AMOUNT, "", hints, "12.30").value == Decimal("12.30")
    assert normalize(FieldKind.DATE, "garbage", hints, "not-a-date").value is None


def test_infer_format_hints():
    german = infer_format_hints(["Summe 1.234,56 €", "Datum 15.03.2024", "MwSt 19,00"])
    assert german.decimal_separator == "," and german.date_order == "DMY"
    us = infer_format_hints(["Total $1,234.56", "Date 04/13/2024"])
    assert us.decimal_separator == "." and us.date_order == "MDY"
    unknown = infer_format_hints(["no numbers here"])
    assert unknown.decimal_separator is None and unknown.date_order is None
