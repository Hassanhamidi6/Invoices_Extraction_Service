"""English label vocabulary for the rule-based tier.

All labels for all fields are matched together on a line; overlapping matches are
resolved longest-first, so specific labels ("Due Date", "Total Tax", "Sub-total",
"P.O. Box") beat generic ones ("Date", "Tax", "Total", "PO"). Labels mapped to
``IGNORE`` exist only to block generic labels from claiming the wrong value.
"""
import re
from dataclasses import dataclass

from app.extraction.fields import FieldKind

IGNORE = "_ignore"
TAX_ID = "_tax_id"      # assigned to vendor/customer later
PHONE = "_phone"
EMAIL = "_email"

_PREFIX = r"(?<![\w])"
# Not followed by a letter (digits allowed: "Invoice#123") and not glued to a value token
# ("PO-7731" is a value, not the label "PO").
_SUFFIX = r"(?![^\W\d_]|[-/][^\W_])"


@dataclass(frozen=True)
class LabelSpec:
    field: str
    kind: FieldKind | None
    pattern: re.Pattern
    weight: float


# Words inside a segment are joined by one space and segments by three (see layout.py),
# so limiting intra-label whitespace to two characters keeps labels inside one column.
_WS = "[ \t]{0,2}"


def _compile(pattern: str) -> re.Pattern:
    return re.compile(_PREFIX + "(?:" + pattern.replace(r"\s*", _WS) + ")" + _SUFFIX, re.IGNORECASE)


def _specs(field: str, kind: FieldKind | None, weighted: list[tuple[str, float]]):
    return [LabelSpec(field, kind, _compile(p), w) for p, w in weighted]


LABEL_SPECS: list[LabelSpec] = []
_add = LABEL_SPECS.extend

_add(_specs("invoice_number", FieldKind.IDENTIFIER, [
    (r"invoice\s*(?:number|no|nr|num)\.?|invoice\s*(?:#|n[°º])|invoice\s*id", 0.95),
    (r"inv\.?\s*(?:no|nr|#)\.?|bill\s*(?:no|number|#)\.?", 0.85),
    (r"receipt\s*(?:no|number|#)\.?", 0.85),
    (r"document\s*(?:no|number)\.?", 0.6),
    (r"invoice(?=\s*:)", 0.9),  # "Invoice: SNV-123" / "Invoice:" with the number below
    (r"invoice", 0.6),
]))
_add(_specs("purchase_order_number", FieldKind.IDENTIFIER, [
    (r"purchase\s*order\s*(?:number|no|nr|#)?\.?|customer\s*p\.?\s*o\.?(?:\s*(?:no|#))?", 0.9),
    (r"p\.?\s*o\.?\s*(?:number|num|no|nr|#)\.?|p\.?o\.|po", 0.8),
]))
_add(_specs("invoice_date", FieldKind.DATE, [
    (r"invoice\s*date|date\s*of\s*(?:invoice|issue)|issue\s*date|billing\s*date|invoice\s*dated|issued\s*(?:on|date)?", 0.95),
    (r"dated", 0.9),
    (r"date", 0.8),
]))
_add(_specs("due_date", FieldKind.DATE, [
    (r"due\s*date|payment\s*due(?:\s*date)?|due\s*(?:by|on)|pay(?:able)?\s*by|date\s*due", 0.95),
    (r"due", 0.7),
]))
_add(_specs("payment_terms", FieldKind.TEXT, [
    (r"payment\s*terms|terms\s*of\s*payment", 0.9),
    (r"mode\s*of\s*payment|payment\s*(?:mode|method)|method\s*of\s*payment", 0.85),
    (r"terms", 0.6),
]))
_add(_specs("currency", FieldKind.CURRENCY, [
    (r"currency", 0.9),
]))
_add(_specs("subtotal", FieldKind.AMOUNT, [
    (r"sub\s*-?\s*total|net\s*(?:amount|total)|total\s*net|(?:total\s*)?taxable\s*(?:amount|value)", 0.95),
    (r"total\s*(?:excl\.?|excluding|before\s*tax|ex\.?\s*(?:vat|tax|gst))(?:\s*(?:vat|tax|gst))?", 0.95),
    (r"amount\s*(?:before|excl\.?|excluding)\s*(?:tax|vat)", 0.95),
    (r"net\s*order(?:\s*amount)?|merchandise\s*total|goods\s*total", 0.8),
]))
_add(_specs("tax_total", FieldKind.AMOUNT, [
    (r"total\s*(?:tax|vat|gst)|(?:tax|vat|gst)\s*(?:amount|total)|sales\s*tax", 0.95),
    (r"tax|vat|gst|hst|pst|qst", 0.9),
]))
_add(_specs("tax_rate", FieldKind.PERCENT, [
    (r"(?:tax|vat|gst)\s*(?:rate|%)", 0.9),
]))
_add(_specs("discount_total", FieldKind.AMOUNT, [
    (r"(?:total\s*|less\s*)?discount", 0.9),
]))
_add(_specs("shipping_total", FieldKind.AMOUNT, [
    (r"shipping(?:\s*(?:&|and)\s*handling)?|freight|delivery\s*(?:charges?|fee)|postage|carriage", 0.85),
]))
_add(_specs("total_amount", FieldKind.AMOUNT, [
    (r"total\s*invoice\s*amount|invoice\s*amount|order\s*total|total\s*order\s*amount", 0.9),
    (r"grand\s*total|invoice\s*total|total\s*invoice|total\s*amount|total\s*(?:incl\.?|including|inc\.?)\s*(?:vat|tax|gst)|total\s*payable", 0.95),
    (r"total", 0.75),
]))
_add(_specs("amount_due", FieldKind.AMOUNT, [
    (r"amount\s*due|balance\s*due|total\s*due|amount\s*payable|please\s*pay|pay\s*this\s*amount", 0.9),
    (r"balance", 0.7),
]))
_add(_specs("amount_paid", FieldKind.AMOUNT, [
    (r"amount\s*paid|paid\s*to\s*date|payments?\s*received|less\s*payments?|paid|deposit", 0.85),
]))
_add(_specs(TAX_ID, FieldKind.TAX_ID, [
    (r"(?:tax|vat|gst)\s*(?:id|identification|reg(?:istration)?|no|number|code)\.?(?:\s*(?:no|number|#)\.?)?", 0.9),
    (r"gstin|abn|trn|ein\s*(?:no|#|number)?|employer\s*id\w*", 0.85),
]))
_add(_specs(PHONE, FieldKind.PHONE, [
    (r"phone|tel\.?|telephone|mobile|mob\.?", 0.85),
]))
_add(_specs(EMAIL, FieldKind.EMAIL, [(r"e\s*-?\s*mail", 0.85)]))
# --- Bank details ----------------------------------------------------------------------
_add(_specs("bank_details.bank_name", FieldKind.TEXT, [
    (r"bank\s*name|name\s*of\s*(?:the\s*)?bank|beneficiary\s*bank|bankers?(?=\s*:)|bank(?=\s*:)", 0.9),
]))
_add(_specs("bank_details.account_name", FieldKind.TEXT, [
    (r"account\s*(?:name|holder(?:\s*name)?|title)|a\s*/\s*c\s*name|beneficiary(?:\s*name)?", 0.85),
]))
_add(_specs("bank_details.account_number", FieldKind.ACCOUNT_NUMBER, [
    (r"(?:bank\s*)?(?:account|acct|a\s*/\s*c)\.?\s*(?:no|number|num|#)\.?|bank\s*account", 0.85),
]))
_add(_specs("bank_details.iban", FieldKind.IBAN, [
    (r"iban(?:\s*(?:no|number|#))?\.?", 0.95),
]))
_add(_specs("bank_details.swift_code", FieldKind.SWIFT, [
    (r"swift(?:\s*/\s*bic)?(?:\s*code)?|bic(?:\s*/\s*swift)?(?:\s*code)?", 0.95),
]))
_add(_specs("bank_details.branch", FieldKind.TEXT, [
    (r"(?:bank\s*)?branch(?:\s*(?:name|address))?", 0.8),
]))
_add(_specs(IGNORE, None, [
    (r"(?:order|delivery|ship(?:ping|ment)?|service|supply|print(?:ed|ing)?)\s*(?:date|on)"
     r"|date\s*of\s*(?:supply|service|delivery|order|printing)", 0),
    (r"(?:customer|client)\s*(?:(?:account|acct|a\s*/\s*c)\.?\s*)?(?:no|number|id|#)\.?", 0),
    (r"(?:sales\s*)?order\s*(?:no|number|#)\.?|reference|ref\.?|page|sort\s*code|routing\s*(?:no|number)", 0),
    (r"total\s*(?:weight|volume|qty|quantity|units|items|pieces|pcs|cartons|cases|packages|boxes|pallets|hours|pages)"
     r"|(?:gross|net)\s*weight|weight|volume|cbm|cbf|lbs|kgs?|misc(?:ellaneous)?\.?\s*(?:charges?|chrg)", 0),
    # Column/page totals rows inside tables are not the grand total.
    (r"totals|page\s*total|carried\s*forward|brought\s*forward|report", 0),
    (r"continued(?:\s*on)?(?:\s*page)?", 0),
    (r"terms\s*of\s*(?:delivery|sale|trade|shipment)|delivery\s*terms|incoterms?", 0),
    (r"p\.?\s*o\.?\s*box|period|tax\s*invoice|qty|quantity|unit\s*price|rate", 0),
    (r"sales\s*rep(?:resentative)?\.?|salesrep\.?|sales\s*person|salesman|ship\s*via", 0),
]))

# --- Block labels (parties) ---------------------------------------------------------
# "Supplier's Ref" / "Customer's Seal and Signature" are not party blocks.
_NOT_POSSESSIVE = r"(?!['’]s\b)"
# "Vendor No. L2307" / "Customer No. JER13" / "Client ID" are identifiers, not party blocks.
_NOT_IDENTIFIER = r"(?![ \t]*(?:no|nr|num|number|#|id|code|ref|account|acct)(?![^\W\d_]))"
CUSTOMER_BLOCK_RE = re.compile(_PREFIX + r"(?:bill(?:ed)?\s*to|invoice(?:d)?\s*to|sold\s*to|customer|client|buyer|purchaser"
                               r"|recipient)" + _SUFFIX + _NOT_POSSESSIVE + _NOT_IDENTIFIER + r"\s*:?",
                               re.IGNORECASE)
VENDOR_BLOCK_RE = re.compile(_PREFIX + r"(?:bill\s*from|from|vendor|supplier|seller|sold\s*by|remit\s*(?:payments?\s*)?to"
                             r"|pay\s*to|payee|issued\s*by)" + _SUFFIX + _NOT_POSSESSIVE + _NOT_IDENTIFIER
                             + r"\s*:?", re.IGNORECASE)
OTHER_BLOCK_RE = re.compile(_PREFIX + r"(?:ship\s*to|deliver\s*to|delivery\s*address|bank\s*details|payment\s*details|notes?)"
                            + _SUFFIX + r"\s*:?", re.IGNORECASE)
TITLE_RE = re.compile(_PREFIX + r"(?:tax\s*)?(?:invoice|bill|receipt)" + _SUFFIX, re.IGNORECASE)
# Company legal forms (not language vocabulary: English invoices come from companies worldwide).
LEGAL_SUFFIX_RE = re.compile(r"(?<![\w])(?:inc|llc|ltd|limited|gmbh|ag|kg|ug|sarl|sas|sa|s\.a|s\.l|sl|srl|s\.r\.l|spa|s\.p\.a"
                             r"|bv|b\.v|nv|n\.v|corp|corporation|co|company|plc|pty|oy|ab|as|aps|lda|ltda|pvt|wll|fze|fzco|est)\.?(?![\w])",
                             re.IGNORECASE)

# --- Line-item table header vocabulary ----------------------------------------------
COLUMN_PATTERNS: list[tuple[str, re.Pattern]] = [
    (col, _compile(p)) for col, p in [
        ("skip", r"sku|item\s*(?:no|#|code)\.?|code|no\.|#|ref\.?|upc|ean|gtin"
                 r"|s\.?\s*no\.?|sr\.?(?:\s*no\.?)?|sl\.?\s*no\.?|serial(?:\s*no\.?)?"
                 r"|unit|uom|u/m|pack|pk|b\.?\s*o\.?|weight|ean\s*code"
                 # Discount columns; carton counts and pack sizes ("Number of Ctns Shipped",
                 # "Dozen per Ctn.") are not the billed quantity.
                 r"|disc\.?\s*%|discount(?:\s*%)?"
                 r"|(?:number|no\.?)\s*of\s*(?:(?:ctns?|cartons?|cases|boxes|pkgs?|packages)(?:\s*shipped)?|shipped)"
                 r"|(?:dozen|doz|pcs|units|qty)\s*per\s*(?:ctns?|cartons?|cases?|box(?:es)?|packs?|pkgs?)\.?"),
        ("unit_price", r"unit\s*(?:price|cost)|price\s*per\s*unit|price|rate"),
        ("tax_rate", r"(?:tax|vat|gst)\s*(?:%|rate)|tax|vat|gst"),
        ("amount", r"line\s*total|net\s*amount|ext(?:ended)?\.?\s*(?:price|amount)|extension|amount|total"),
        ("quantity", r"(?:total\s*)?(?:dozen|doz|qty|quantity|units|pcs)\s*(?:shipped|ordered|delivered)"
                     r"|shipped|qty|quantity|units|hours|hrs\.?|pcs"),
        ("description", r"item\s*description|description(?:\s*of\s*(?:goods|services|items|work))?|goods|items?|products?(?:\s*name)?|services?|details|particulars|article"),
    ]
]
