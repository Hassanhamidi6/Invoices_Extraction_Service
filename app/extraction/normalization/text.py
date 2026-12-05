"""Normalizers for free text, identifiers, tax IDs, emails and phone numbers."""
import re

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\(?\d[\d\s().\-/]{5,22}\d")
IDENTIFIER_RE = re.compile(r"(?<![\w])[A-Za-z0-9][A-Za-z0-9\-/_.]*[A-Za-z0-9]|(?<![\w])\d")
TAX_ID_RE = re.compile(r"(?<![\w])(?:[A-Z]{2}[ ]?)?[0-9A-Z][0-9A-Z .\-/]{3,20}[0-9A-Z]")
_EDGE = " \t\r\n:;,|-–—=*"


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(_EDGE)


def normalize_identifier(value: str) -> str | None:
    text = clean_text(value).lstrip("#").strip()
    if not text or len(text) > 64 or not re.search(r"[A-Za-z0-9]", text):
        return None
    return text


def normalize_tax_id(value: str) -> str | None:
    compact = re.sub(r"[^0-9A-Za-z]", "", value).upper()
    if not 5 <= len(compact) <= 20 or sum(c.isdigit() for c in compact) < 4:
        return None
    return compact


def normalize_email(value: str) -> str | None:
    match = EMAIL_RE.search(value)
    return match.group(0).lower().rstrip(".") if match else None


def normalize_phone(value: str) -> str | None:
    match = PHONE_RE.search(value)
    if not match:
        return None
    raw = match.group(0)
    digits = re.sub(r"\D", "", raw)
    if not 7 <= len(digits) <= 15:
        return None
    return ("+" if raw.lstrip().startswith("+") else "") + digits


def comparable_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()
