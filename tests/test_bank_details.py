"""Bank / payment details: labels, IBAN checksum, SWIFT, and context rules."""
import pytest

from app.extraction.fields import FieldKind
from app.extraction.normalization import normalize
from app.extraction.normalization.text import (iban_checksum_ok, normalize_account_number,
                                               normalize_iban, normalize_swift)
from app.schemas.invoice import FormatHints
from tests import invoice_factory as factory
from tests.invoice_factory import Text


def _with(*extra: Text):
    layout = factory.us_invoice()
    layout.add(*extra)
    return layout


def test_stacked_bank_block_with_colons(extract):
    bank = extract(_with(
        Text(50, 640, "Payment Details", 10),
        Text(50, 655, "Bank: First National Bank"),
        Text(50, 668, "Account Name: Northwind Digital LLC"),
        Text(50, 681, "Account Number: 0012-3456-7890"),
        Text(50, 694, "SWIFT/BIC: FNBAUS33XXX"),
        Text(50, 707, "Branch: Market Street, San Francisco"),
    )).invoice.bank_details
    assert bank.bank_name.value == "First National Bank"
    assert bank.account_name.value == "Northwind Digital LLC"
    assert bank.account_number.value == "0012-3456-7890"
    assert bank.swift_code.value == "FNBAUS33XXX"
    assert bank.branch.value == "Market Street, San Francisco"
    assert bank.iban.value is None


def test_customer_account_number_is_not_a_bank_account(extract):
    bank = extract(_with(Text(380, 151, "Customer Account No: 88213"))).invoice.bank_details
    assert bank.account_number.value is None


def test_account_number_far_from_any_bank_wording_is_ignored(extract):
    bank = extract(_with(Text(380, 151, "Account No: 7781234"))).invoice.bank_details
    assert bank.account_number.value is None


def test_unlabeled_iban_found_by_checksum(extract):
    bank = extract(_with(Text(50, 700, "Please transfer to GB82 WEST 1234 5698 7654 32"))).invoice.bank_details
    assert bank.iban.value == "GB82WEST12345698765432"


def test_iban_with_bad_checksum_is_kept_but_flagged(extract):
    r = extract(_with(Text(50, 700, "IBAN: GB82 WEST 1234 5698 7654 33")))
    iban = r.invoice.bank_details.iban
    assert iban.value == "GB82WEST12345698765433"
    assert "IBAN_CHECKSUM_FAILED" in iban.issues
    assert iban.confidence < 0.8 and r.review.required


@pytest.mark.parametrize("iban,ok", [
    ("GB82WEST12345698765432", True),
    ("SA4580000158608010353639", True),
    ("DE89370400440532013000", True),
    ("GB82WEST12345698765433", False),
])
def test_iban_checksum(iban, ok):
    assert iban_checksum_ok(iban) is ok


def test_bank_normalizers():
    assert normalize_iban("sa45 8000 0158 6080 1035 3639") == ("SA4580000158608010353639", True)
    assert normalize_iban("12345") is None
    assert normalize_swift("RJHI SARI") == "RJHISARI"
    assert normalize_swift("RJHISA") is None
    assert normalize_account_number("1586 0801 0353 639") == "158608010353639"
    assert normalize_account_number("1234") is None
    assert normalize(FieldKind.IBAN, "GB82 WEST 1234 5698 7654 32", FormatHints()).value == \
        "GB82WEST12345698765432"
