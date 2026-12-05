"""Currency detection and ISO 4217 normalization (deterministic, offline)."""
import re
from dataclasses import dataclass

ISO_CODES = frozenset("""
USD EUR GBP JPY CNY INR CHF CAD AUD NZD HKD SGD SEK NOK DKK PLN CZK HUF RON BGN
TRY RUB UAH ILS AED SAR QAR KWD BHD OMR EGP ZAR NGN KES MAD BRL MXN ARS CLP COP
PEN KRW TWD THB VND IDR MYR PHP PKR BDT LKR ISK
""".split())

# symbol -> (ISO code, confidence). Bare "$" and "¥" are ambiguous.
SYMBOLS: dict[str, tuple[str, float]] = {
    "US$": ("USD", 0.95), "CA$": ("CAD", 0.95), "C$": ("CAD", 0.9),
    "AU$": ("AUD", 0.95), "A$": ("AUD", 0.9), "NZ$": ("NZD", 0.95),
    "HK$": ("HKD", 0.95), "S$": ("SGD", 0.9), "R$": ("BRL", 0.95),
    "€": ("EUR", 0.95), "£": ("GBP", 0.9), "₹": ("INR", 0.95), "¥": ("JPY", 0.6),
    "₩": ("KRW", 0.95), "₽": ("RUB", 0.95), "₺": ("TRY", 0.95), "₪": ("ILS", 0.95),
    "฿": ("THB", 0.95), "₫": ("VND", 0.95), "₱": ("PHP", 0.95), "$": ("USD", 0.7),
    "zł": ("PLN", 0.9), "Kč": ("CZK", 0.9), "Ft": ("HUF", 0.8), "lei": ("RON", 0.8),
    "Fr.": ("CHF", 0.6),
}
ISO_CONFIDENCE = 0.95

_ISO_ALT = "|".join(sorted(ISO_CODES))
# Purely alphabetic local symbols (zł, Kč, Ft, lei, Fr.) are only accepted after a number.
_ALPHA_SYMBOL = re.compile(r"[^\W\d_.]+\.?")
_SYMBOL_ALT = "|".join(re.escape(s) for s in sorted(
    (s for s in SYMBOLS if not _ALPHA_SYMBOL.fullmatch(s)), key=len, reverse=True))
#: Currency token usable before an amount.
CURRENCY_TOKEN = rf"(?:{_SYMBOL_ALT}|(?<![A-Za-z])(?:{_ISO_ALT})(?![A-Za-z]))"
#: Currency token usable after an amount (adds alphabetic local symbols).
SUFFIX_CURRENCY_TOKEN = rf"(?:{CURRENCY_TOKEN}|zł|Kč|Ft(?![A-Za-z])|lei(?![A-Za-z])|Fr\.)"

_MENTION_RE = re.compile(CURRENCY_TOKEN)


@dataclass(frozen=True)
class CurrencyMention:
    code: str
    confidence: float
    start: int
    end: int
    raw: str


def normalize_currency(raw: str | None) -> tuple[str | None, float]:
    """Map a symbol/code/phrase to ISO 4217. Returns (code, confidence)."""
    if not raw:
        return None, 0.0
    text = raw.strip()
    upper = text.upper()
    if upper in ISO_CODES:
        return upper, ISO_CONFIDENCE
    if text in SYMBOLS:
        return SYMBOLS[text]
    mentions = detect_currencies(text)
    if mentions:
        best = max(mentions, key=lambda m: m.confidence)
        return best.code, best.confidence
    return None, 0.0


def detect_currencies(text: str) -> list[CurrencyMention]:
    mentions = []
    for match in _MENTION_RE.finditer(text):
        token = match.group(0)
        if token.upper() in ISO_CODES:
            code, conf = token.upper(), ISO_CONFIDENCE
        else:
            code, conf = SYMBOLS[token]
        mentions.append(CurrencyMention(code, conf, match.start(), match.end(), token))
    return mentions
