"""Deterministic multilingual date parsing (EN/DE/FR/ES/IT/NL/PT).

Numeric dates whose day/month order cannot be determined (``03/04/2024``) are
resolved with a document-level order hint and flagged ``ambiguous`` otherwise.
No relative or fuzzy dates are produced ("today", "next week" are ignored).
"""
import re
from dataclasses import dataclass
from datetime import date

MONTHS: dict[str, int] = {}
_MONTH_NAMES = {
    1: "january jan januar jänner jaenner janvier janv enero ene gennaio gen januari janeiro",
    2: "february feb febr februar février fevrier févr fevr febrero febbraio februari fevereiro fev",
    3: "march mar märz maerz mars marzo maart mrt março marco",
    4: "april apr avril avr abril abr aprile",
    5: "may mai mayo maggio mag mei maio",
    6: "june jun juni juin junio giugno giu junho",
    7: "july jul juli juillet juil julio luglio lug julho",
    8: "august aug août aout agosto ago augustus",
    9: "september sep sept septembre septiembre setiembre settembre set setembro",
    10: "october oct oktober okt octobre octubre ottobre ott outubro out",
    11: "november nov novembre noviembre novembro",
    12: "december dec dezember dez décembre decembre déc diciembre dic dicembre dezembro",
}
for _num, _names in _MONTH_NAMES.items():
    for _name in _names.split():
        MONTHS[_name] = _num

_MONTH_ALT = "|".join(re.escape(m) for m in sorted(MONTHS, key=len, reverse=True))
_NOT_LETTER = r"(?![^\W\d_])"

_YMD = re.compile(r"(?<![\d.,/-])(?P<y>\d{4})(?P<s>[-/.])(?P<m>\d{1,2})(?P=s)(?P<d>\d{1,2})(?![\d])")
_XYZ = re.compile(r"(?<![\d.,/-])(?P<a>\d{1,2})(?P<s>[-/.])(?P<b>\d{1,2})(?P=s)(?P<y>\d{4}|\d{2})(?![\d]|[.,]\d)")
_TEXT_DMY = re.compile(
    rf"(?<!\w)(?P<d>\d{{1,2}})(?:st|nd|rd|th|er|º|°)?\.?\s*(?:de\s+)?[-/ ]?\s*"
    rf"(?P<mon>{_MONTH_ALT}){_NOT_LETTER}\.?\s*(?:de\s+)?[-/ ,]?\s*(?P<y>\d{{4}}|\d{{2}})(?!\d)",
    re.IGNORECASE)
_TEXT_MDY = re.compile(
    rf"(?<!\w)(?P<mon>{_MONTH_ALT}){_NOT_LETTER}\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>\d{{4}})(?!\d)",
    re.IGNORECASE)

MIN_YEAR, MAX_YEAR = 1990, 2100


@dataclass(frozen=True)
class ParsedDate:
    value: date
    ambiguous: bool
    raw: str
    start: int
    end: int
    order: str
    used_hint: bool = False


def _year(raw: str) -> int:
    year = int(raw)
    if len(raw) == 2:
        year += 2000 if year < 70 else 1900
    return year


def _make(y: int, m: int, d: int) -> date | None:
    if not MIN_YEAR <= y <= MAX_YEAR:
        return None
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _resolve_numeric(a: int, b: int, y: int, sep: str, order_hint: str | None):
    """Return ((date, order) | None, ambiguous, used_hint)."""
    dmy, mdy = _make(y, b, a), _make(y, a, b)
    if dmy and mdy and dmy != mdy:
        if order_hint in ("DMY", "MDY"):
            return ((dmy, "DMY") if order_hint == "DMY" else (mdy, "MDY")), False, True
        if sep == ".":  # dotted numeric dates are day-first in practically all locales
            return (dmy, "DMY"), False, False
        return (dmy, "DMY"), True, False
    if dmy:
        return (dmy, "DMY"), False, False
    if mdy:
        return (mdy, "MDY"), False, False
    return None, False, False


def find_dates(text: str, order_hint: str | None = None) -> list[ParsedDate]:
    found: list[ParsedDate] = []
    for m in _YMD.finditer(text):
        value = _make(int(m["y"]), int(m["m"]), int(m["d"]))
        if value:
            found.append(ParsedDate(value, False, m.group(0), m.start(), m.end(), "YMD"))
    for m in _XYZ.finditer(text):
        resolved, ambiguous, used_hint = _resolve_numeric(
            int(m["a"]), int(m["b"]), _year(m["y"]), m["s"], order_hint)
        if resolved:
            found.append(ParsedDate(resolved[0], ambiguous, m.group(0), m.start(),
                                    m.end(), resolved[1], used_hint))
    for regex, order in ((_TEXT_DMY, "DMY"), (_TEXT_MDY, "MDY")):
        for m in regex.finditer(text):
            value = _make(_year(m["y"]), MONTHS[m["mon"].lower()], int(m["d"]))
            if value:
                found.append(ParsedDate(value, False, m.group(0).strip(), m.start(),
                                        m.end(), order))
    found.sort(key=lambda p: (p.start, -(p.end - p.start)))
    result, last_end = [], -1
    for parsed in found:
        if parsed.start >= last_end:
            result.append(parsed)
            last_end = parsed.end
    return result


def parse_date(text: str, order_hint: str | None = None) -> ParsedDate | None:
    found = find_dates(text, order_hint)
    return found[0] if found else None


def numeric_date_order_votes(text: str) -> dict[str, float]:
    """Votes for document date order based on unambiguous numeric dates."""
    votes = {"DMY": 0.0, "MDY": 0.0}
    for m in _XYZ.finditer(text):
        a, b = int(m["a"]), int(m["b"])
        if a > 12 >= b:
            votes["DMY"] += 1
        elif b > 12 >= a:
            votes["MDY"] += 1
        elif m["s"] == ".":
            votes["DMY"] += 0.5
    return votes
