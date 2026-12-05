"""Infer document-level number/date conventions from unambiguous evidence."""
from collections.abc import Iterable

from app.extraction.normalization.amounts import AMOUNT_RE
from app.extraction.normalization.currency import detect_currencies
from app.extraction.normalization.dates import numeric_date_order_votes
from app.schemas.invoice import FormatHints

_MDY_CURRENCIES = {"USD"}


def infer_format_hints(texts: Iterable[str]) -> FormatHints:
    text = "\n".join(texts)
    decimal_votes = {".": 0, ",": 0}
    for match in AMOUNT_RE.finditer(text):
        num = match.group("num")
        if "." in num and "," in num:
            decimal_votes["." if num.rfind(".") > num.rfind(",") else ","] += 1
        else:
            for sep in ".,":
                if num.count(sep) == 1 and 1 <= len(num.rsplit(sep, 1)[1]) <= 2:
                    decimal_votes[sep] += 1
    decimal = None
    if decimal_votes["."] != decimal_votes[","]:
        decimal = max(decimal_votes, key=decimal_votes.get)

    date_votes = numeric_date_order_votes(text)
    order, confidence = None, 0.0
    total = date_votes["DMY"] + date_votes["MDY"]
    if total:
        winner = max(date_votes, key=date_votes.get)
        share = date_votes[winner] / total
        if share > 0.5:
            order, confidence = winner, round(min(0.95, 0.6 + 0.35 * share), 3)
    if order is None:
        codes = {m.code for m in detect_currencies(text)}
        if codes and codes <= _MDY_CURRENCIES:
            order, confidence = "MDY", 0.6
        elif codes:
            order, confidence = "DMY", 0.55
    return FormatHints(decimal_separator=decimal, date_order=order,
                       date_order_confidence=confidence,
                       evidence={"decimal_votes": decimal_votes, "date_votes": date_votes})
