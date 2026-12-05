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


# Currency names as written in "amount in words" lines ("... SAUDI ARABIA RIYAL ONLY").
# Ordered specific → generic; first match per position wins.
_WORD_CURRENCIES: list[tuple[re.Pattern, str, float]] = [
    (re.compile(p, re.IGNORECASE), code, conf) for p, code, conf in [
        (r"saudi(?:\s+arabia(?:n)?)?\s+riyals?", "SAR", 0.9),
        (r"qatar(?:i)?\s+riyals?", "QAR", 0.9),
        (r"omani?\s+rials?", "OMR", 0.9),
        (r"(?:uae|emirati?)\s+dirhams?", "AED", 0.9),
        (r"moroccan\s+dirhams?", "MAD", 0.9),
        (r"kuwait(?:i)?\s+dinars?", "KWD", 0.9),
        (r"bahrain(?:i)?\s+dinars?", "BHD", 0.9),
        (r"egyptian\s+pounds?", "EGP", 0.9),
        (r"pakistan(?:i)?\s+rupees?", "PKR", 0.9),
        (r"sri\s+lankan\s+rupees?", "LKR", 0.9),
        (r"indian\s+rupees?", "INR", 0.9),
        (r"(?:us|u\.s\.|united\s+states)\s+dollars?", "USD", 0.9),
        (r"canadian\s+dollars?", "CAD", 0.9),
        (r"australian\s+dollars?", "AUD", 0.9),
        (r"pounds?\s+sterling|british\s+pounds?", "GBP", 0.9),
        (r"euros?", "EUR", 0.8),
        (r"swiss\s+francs?", "CHF", 0.9),
        (r"ringgit", "MYR", 0.85),
        (r"riyals?", "SAR", 0.7),
        (r"dirhams?", "AED", 0.65),
        (r"rupees?", "INR", 0.6),
    ]
]
_WORD_BOUNDARY = r"(?<![A-Za-z]){}(?![A-Za-z])"


def detect_currency_words(text: str) -> list[CurrencyMention]:
    """Currency names spelled out in words, e.g. 'Saudi Riyal', 'Indian Rupees'."""
    mentions: list[CurrencyMention] = []
    taken: list[tuple[int, int]] = []
    for pattern, code, conf in _WORD_CURRENCIES:
        for m in re.finditer(_WORD_BOUNDARY.format(pattern.pattern), text, re.IGNORECASE):
            if any(m.start() < e and m.end() > s for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            mentions.append(CurrencyMention(code, conf, m.start(), m.end(), m.group(0)))
    return sorted(mentions, key=lambda m: m.start)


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
