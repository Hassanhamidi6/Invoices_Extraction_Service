"""Locale-tolerant parsing of monetary amounts, quantities and percentages.

Handles ``1,234.56``, ``1.234,56``, ``1 234,56``, ``1'234.56``, Indian grouping
``1,23,456.00``, currency prefixes/suffixes, ``(123.45)``/``-123.45``/``123.45-``.
A single separator followed by exactly three digits (``1,234``) is ambiguous;
it is resolved with the document's decimal-separator hint, else treated as a
thousands separator and flagged ``ambiguous``.
"""
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.extraction.normalization.currency import (CURRENCY_TOKEN,
                                                   SUFFIX_CURRENCY_TOKEN,
                                                   normalize_currency)

_GROUPED = r"\d{1,3}(?:(?P<grp>[,.'’   ])\d{3})(?:(?P=grp)\d{3})*(?:[.,]\d{1,4})?"
_INDIAN = r"\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d{1,2})?"
_PLAIN = r"\d+(?:[.,]\d{1,4})?"

AMOUNT_RE = re.compile(
    rf"""(?<![\w.,/\-])
    (?P<open>\()?
    (?P<sign>[-−–]\s?)?
    (?:(?P<cur1>{CURRENCY_TOKEN})\s?)?
    (?P<sign2>[-−–]\s?)?
    (?P<num>{_INDIAN}|{_GROUPED}|{_PLAIN})
    (?![.,\-/]?\d)(?!\s?%)
    (?:\s?(?P<cur2>{SUFFIX_CURRENCY_TOKEN}))?
    (?P<close>\))?
    (?P<trail>-(?![\d\w]))?
    """,
    re.VERBOSE,
)
PERCENT_RE = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,]\d{1,4})?)\s?%")
_QTY_RE = re.compile(r"(?<![\w.,])-?\d+(?:[.,'’]\d+)*")


@dataclass(frozen=True)
class ParsedAmount:
    value: Decimal
    currency: str | None
    ambiguous: bool
    raw: str
    start: int = 0
    end: int = 0


def parse_number(num: str, decimal_hint: str | None = None) -> tuple[Decimal, bool] | None:
    """Parse a bare number string. Returns (value, ambiguous) or None."""
    s = (num.replace(" ", "").replace(" ", "").replace(" ", "")
         .replace("'", "").replace("’", ""))
    if not s or not re.fullmatch(r"-?[\d.,]+", s):
        return None
    negative = s.startswith("-")
    s = s.lstrip("-")
    ambiguous = False
    has_dot, has_comma = "." in s, "," in s
    if has_dot and has_comma:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thou = "," if dec == "." else "."
        int_part, frac = s.rsplit(dec, 1)
        int_part = int_part.replace(thou, "")
        if dec in int_part:
            return None
        s = f"{int_part}.{frac}"
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = s.split(sep)
        if len(parts) > 2:
            if any(len(p) not in (2, 3) for p in parts[1:]) or len(parts[-1]) != 3:
                return None
            s = "".join(parts)
        else:
            int_part, frac = parts
            if not int_part or not frac:
                return None
            if len(frac) == 3 and int_part != "0":
                if decimal_hint == sep:
                    s = f"{int_part}.{frac}"
                elif decimal_hint:
                    s = int_part + frac
                else:
                    s, ambiguous = int_part + frac, True
            else:
                s = f"{int_part}.{frac}"
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    return (-value if negative else value), ambiguous


def find_amounts(text: str, decimal_hint: str | None = None) -> list[ParsedAmount]:
    results = []
    for match in AMOUNT_RE.finditer(text):
        parsed = parse_number(match.group("num"), decimal_hint)
        if parsed is None:
            continue
        value, ambiguous = parsed
        negative = bool((match.group("open") and match.group("close"))
                        or match.group("sign") or match.group("sign2")
                        or match.group("trail"))
        currency, _ = normalize_currency(match.group("cur1") or match.group("cur2"))
        raw = match.group(0).strip()
        start = match.start() + (len(match.group(0)) - len(match.group(0).lstrip()))
        results.append(ParsedAmount(-abs(value) if negative else value, currency,
                                    ambiguous, raw, start, start + len(raw)))
    return results


def parse_amount(text: str, decimal_hint: str | None = None) -> ParsedAmount | None:
    """Parse the (rightmost) amount contained in ``text``."""
    found = find_amounts(text, decimal_hint)
    return found[-1] if found else None


def parse_quantity(text: str, decimal_hint: str | None = None) -> tuple[Decimal, bool] | None:
    match = _QTY_RE.search(text)
    if not match:
        return None
    return parse_number(match.group(0), decimal_hint)


def parse_percentage(text: str) -> Decimal | None:
    """Parse ``19%``, ``7,5 %`` or a bare ``19`` (as found in a VAT % column)."""
    match = PERCENT_RE.search(text)
    raw = match.group(1) if match else text.strip()
    if not re.fullmatch(r"\d{1,3}(?:[.,]\d{1,4})?", raw):
        return None
    value = Decimal(raw.replace(",", "."))
    return value if Decimal(0) <= value <= Decimal(100) else None


def find_percentages(text: str) -> list[tuple[Decimal, int, int]]:
    out = []
    for match in PERCENT_RE.finditer(text):
        value = Decimal(match.group(1).replace(",", "."))
        if value <= 100:
            out.append((value, match.start(), match.end()))
    return out
