"""Normalizers for free text, identifiers, tax IDs, emails and phone numbers."""
import re

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\(?\d[\d\s().\-/]{5,22}\d")
IDENTIFIER_RE = re.compile(r"(?<![\w])[A-Za-z0-9][A-Za-z0-9\-/_.]*[A-Za-z0-9]|(?<![\w])\d")
TAX_ID_RE = re.compile(r"(?<![\w])(?:[A-Z]{2}[ ]?)?[0-9A-Z][0-9A-Z .\-/]{3,20}[0-9A-Z]")
_EDGE = " \t\r\n:;,|-–—=*"
#: IBAN as printed: country code, check digits, then 11–30 characters, optionally in
#: groups separated by single spaces ("SA45 8000 0158 ...").
IBAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}(?![A-Za-z0-9])")
#: SWIFT/BIC: 4-letter bank, 2-letter country, 2 location chars, optional 3-char branch.
SWIFT_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?(?![A-Za-z0-9])")
#: Bank account number: digit groups separated by single spaces/dashes, with an optional
#: short letter prefix ("AC 1234-5678-90"). Stops before any following word.
ACCOUNT_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Z]{1,4}[ \-]?)?\d(?:[ \-]?\d){4,33}(?![A-Za-z0-9])")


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


def iban_checksum_ok(iban: str) -> bool:
    """ISO 13616 mod-97 check on a compact uppercase IBAN."""
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(c, 36)) for c in rearranged)
    return int(digits) % 97 == 1


def normalize_iban(value: str) -> tuple[str, bool] | None:
    """Return (compact IBAN, checksum_ok), or None if it does not look like an IBAN."""
    compact = re.sub(r"[\s\-]", "", value).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", compact):
        return None
    return compact, iban_checksum_ok(compact)


def normalize_swift(value: str) -> str | None:
    compact = re.sub(r"\s", "", value).upper()
    return compact if re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", compact) else None


def normalize_account_number(value: str) -> str | None:
    compact = re.sub(r"\s", "", clean_text(value)).upper()
    if not 5 <= len(compact) <= 34 or sum(c.isdigit() for c in compact) < 5:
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
