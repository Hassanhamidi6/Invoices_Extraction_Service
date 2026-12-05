"""Regression tests for a bilingual (English/Arabic) GCC-style tax invoice layout.

Modelled on a real Microsoft Reporting Services invoice whose Arabic font has no proper
ToUnicode map, so its Arabic labels extract as Greek/Coptic "mojibake". Covered here:
right-aligned letterhead vendor, "Invoice:" / "Dated" with values on the next row,
"Printed Date" ignored, "Supplier's Ref" / "Terms of Delivery" not mistaken for fields,
"Mode of Payment", "Taxable Value", an "SR" serial column with a centred Description
header, currency written in words, and "for <vendor> ... Authorised Signatory".
"""
from datetime import date
from decimal import Decimal

from app.extraction.layout import clean_word
from app.extraction.normalization.currency import detect_currency_words
from tests.invoice_factory import InvoiceLayout, Text


def gcc_invoice(*, letterhead: bool = True) -> InvoiceLayout:
    layout = InvoiceLayout()
    if letterhead:
        layout.add(
            Text(556, 25, "CCTV GATE", 13, right=True),
            Text(556, 55, "Jeddah Khalid bin AL waleed", 9.5, right=True),
            Text(556, 68, "+966548250065", 8, right=True),
            Text(556, 81, "VAT No : 311217389400003", 8, right=True),
        )
    layout.add(
        Text(257, 98, "TAX INVOICE", 16),
        Text(37, 112, "Customer : ADDRESS OF TECHNOLOGY", 9), Text(221, 112, "Invoice:", 9),
        Text(412, 112, "Dated", 9),
        Text(37, 121, "Address :", 9), Text(221, 121, "SNV-261101000027", 9),
        Text(412, 121, "25/11/2026", 9),
        Text(37, 130, "Country : Saudi Arabia", 9),
        Text(37, 139, "VAT No : 300870568100003", 9),
        Text(221, 148, "Supplier's Ref", 9), Text(412, 148, "Other Reference(s)", 9),
        Text(221, 175, "Terms of Delivery", 9),
        Text(412, 184, "Mode of Payment", 9),
        Text(412, 193, "Cash Invoice", 9),
        # Line-item table: narrow "SR" column, Description header centred over a wide column.
        Text(41, 210, "SR", 9), Text(212, 210, "Description", 9), Text(416, 210, "Quantity", 9),
        Text(456, 210, "UNIT PRICE", 9), Text(514, 210, "Amount", 9),
    )
    rows = [("Western Digital 16TB Ultrastar Hard Drive", "22", "2700.00", "59400.00"),
            ("WD Hard disk 10TB", "118", "1750.00", "206500.00")]
    y = 232
    for n, (desc, qty, price, amount) in enumerate(rows, start=1):
        layout.add(Text(44, y, str(n), 9), Text(60, y, desc, 9), Text(437, y, qty, 9, right=True),
                   Text(493, y, price, 9, right=True), Text(554, y, amount, 9, right=True))
        y += 13
    layout.add(
        Text(37, 548, "VAT Amount (in words)", 8), Text(313, 548, "Taxable Value", 9),
        Text(554, 548, "265900.00", 9, right=True),
        Text(37, 557, "THIRTY NINE THOUSAND EIGHT HUNDRED EIGHTY FIVE IN SAUDI ARABIA RIYAL ONLY", 7),
        Text(313, 568, "Discount", 9), Text(554, 568, "0.00", 9, right=True),
        Text(313, 584, "Value Added Tax", 9), Text(554, 584, "39885.00", 9, right=True),
        Text(313, 604, "Invoice Total", 9), Text(554, 604, "305785.00", 9, right=True),
        # Bank block: labels with values to the right, an empty "Branch" and the
        # signature line ("for CCTV GATE") directly below it.
        Text(409, 624, "Bank Details", 9),
        Text(313, 643, "Bank Name", 9), Text(385, 643, "Al-Rajhi Bank", 9),
        Text(313, 659, "Account No", 9), Text(385, 659, "158608010353639", 9),
        Text(313, 675, "IBAN", 9), Text(385, 675, "SA4580000158608010353639", 9),
        Text(313, 691, "Branch", 9),
        Text(101, 705, "Customer's Seal and Signature", 10), Text(314, 705, "for CCTV GATE", 10),
        Text(471, 735, "Authorised Signatory", 10),
        Text(39, 772, "Printed Date : 05-12-2026", 10), Text(300, 772, "Invoiced By : Ali Raza", 10),
    )
    return layout


def test_gcc_invoice_header_parties_and_totals(extract):
    r = extract(gcc_invoice())
    inv = r.invoice
    assert inv.invoice_number.value == "SNV-261101000027"
    assert inv.invoice_date.value == date(2026, 11, 25)  # "Dated", not "Printed Date"
    assert inv.payment_terms.value == "Cash Invoice"  # "Mode of Payment", not "Terms of Delivery"
    assert inv.currency.value == "SAR"  # from "... SAUDI ARABIA RIYAL ONLY"
    assert inv.vendor.name.value == "CCTV GATE"  # letterhead, not "Ref" from "Supplier's Ref"
    assert inv.vendor.address.value == "Jeddah Khalid bin AL waleed"
    assert inv.vendor.tax_id.value == "311217389400003"
    assert inv.customer.name.value == "ADDRESS OF TECHNOLOGY"
    assert inv.customer.address.value == "Saudi Arabia"  # "Address :" / "Country :" prefixes dropped
    assert inv.customer.tax_id.value == "300870568100003"
    assert inv.subtotal.value == Decimal("265900.00")  # "Taxable Value"
    assert inv.tax_total.value == Decimal("39885.00")
    assert inv.total_amount.value == Decimal("305785.00")
    assert r.validation.passed
    assert r.review.required is False


def test_gcc_invoice_serial_column_not_in_description(extract):
    items = extract(gcc_invoice()).invoice.line_items
    assert [(i.description.value, i.quantity.value, i.amount.value) for i in items] == [
        ("Western Digital 16TB Ultrastar Hard Drive", Decimal("22"), Decimal("59400.00")),
        ("WD Hard disk 10TB", Decimal("118"), Decimal("206500.00")),
    ]


def test_gcc_invoice_bank_details(extract):
    bank = extract(gcc_invoice()).invoice.bank_details
    assert bank.bank_name.value == "Al-Rajhi Bank"
    assert bank.account_number.value == "158608010353639"
    assert bank.iban.value == "SA4580000158608010353639"
    assert bank.iban.confidence >= 0.9  # checksum verified
    # "Branch" has no value; the signature line below it is not the branch.
    assert bank.branch.value is None and bank.branch.status == "missing"
    assert bank.swift_code.value is None and bank.account_name.value is None


def test_vendor_from_signature_line_when_no_letterhead(extract):
    vendor = extract(gcc_invoice(letterhead=False)).invoice.vendor
    assert vendor.name.value == "CCTV GATE"


def test_clean_word_drops_font_mapping_garbage_but_keeps_real_text():
    for garbage in ["ΓέϭΗΎϔϟ΍", "ΦϳέΎΗΑ", "ϯέΧ΃", "௬̼̻͙͆", "ͱ௬̹"]:
        assert clean_word(garbage) == "", garbage
    assert clean_word("INVOICE͂") == "INVOICE"  # stray combining mark on a Latin letter
    for real in ["Müller", "Lumière", "Τιμολόγιο", "فاتورة", "Счёт", "10*10", "€", "12V-2AMP"]:
        assert clean_word(real) == real, real


def test_currency_written_in_words():
    assert [m.code for m in detect_currency_words("FOUR LAC IN SAUDI ARABIA RIYAL ONLY")] == ["SAR"]
    assert [m.code for m in detect_currency_words("Rupees Five Thousand Only")] == ["INR"]
    assert [m.code for m in detect_currency_words("Two hundred UAE Dirhams")] == ["AED"]
    assert detect_currency_words("Country : Saudi Arabia") == []
