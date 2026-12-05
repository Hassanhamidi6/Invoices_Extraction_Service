"""Catalog of extractable invoice fields. Extractors emit candidates using these paths."""
from dataclasses import dataclass
from enum import Enum


class FieldKind(str, Enum):
    TEXT = "text"
    IDENTIFIER = "identifier"
    DATE = "date"
    AMOUNT = "amount"
    QUANTITY = "quantity"
    PERCENT = "percent"
    CURRENCY = "currency"
    EMAIL = "email"
    PHONE = "phone"
    TAX_ID = "tax_id"


@dataclass(frozen=True)
class FieldSpec:
    path: str
    kind: FieldKind


_SPECS = [
    FieldSpec("invoice_number", FieldKind.IDENTIFIER),
    FieldSpec("purchase_order_number", FieldKind.IDENTIFIER),
    FieldSpec("invoice_date", FieldKind.DATE),
    FieldSpec("due_date", FieldKind.DATE),
    FieldSpec("payment_terms", FieldKind.TEXT),
    FieldSpec("currency", FieldKind.CURRENCY),
    FieldSpec("subtotal", FieldKind.AMOUNT),
    FieldSpec("discount_total", FieldKind.AMOUNT),
    FieldSpec("tax_total", FieldKind.AMOUNT),
    FieldSpec("tax_rate", FieldKind.PERCENT),
    FieldSpec("shipping_total", FieldKind.AMOUNT),
    FieldSpec("total_amount", FieldKind.AMOUNT),
    FieldSpec("amount_paid", FieldKind.AMOUNT),
    FieldSpec("amount_due", FieldKind.AMOUNT),
]
for _party in ("vendor", "customer"):
    _SPECS += [
        FieldSpec(f"{_party}.name", FieldKind.TEXT),
        FieldSpec(f"{_party}.address", FieldKind.TEXT),
        FieldSpec(f"{_party}.tax_id", FieldKind.TAX_ID),
        FieldSpec(f"{_party}.email", FieldKind.EMAIL),
        FieldSpec(f"{_party}.phone", FieldKind.PHONE),
    ]

FIELD_SPECS: dict[str, FieldSpec] = {spec.path: spec for spec in _SPECS}

LINE_ITEM_CELLS: dict[str, FieldKind] = {
    "description": FieldKind.TEXT,
    "quantity": FieldKind.QUANTITY,
    "unit_price": FieldKind.AMOUNT,
    "tax_rate": FieldKind.PERCENT,
    "amount": FieldKind.AMOUNT,
}

AMOUNT_FIELDS = tuple(p for p, s in FIELD_SPECS.items() if s.kind == FieldKind.AMOUNT)

# Fields whose absence or low confidence makes a result unusable without review.
CRITICAL_FIELDS = ("invoice_number", "invoice_date", "total_amount", "vendor.name")
