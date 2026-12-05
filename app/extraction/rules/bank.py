"""Bank / payment details: context filtering and unlabeled IBAN detection.

Bank fields are found by the generic label rules (``Bank Name``, ``IBAN``, ``SWIFT``,
``Account No``, ``Branch`` ...). Two extra rules apply here:

* ``Account No`` / ``Account Name`` / ``Branch`` are ambiguous outside a payment
  section (a customer account number, a company branch), so those candidates are
  kept only near bank wording ("Bank", "IBAN", "SWIFT", "Beneficiary", "Wire" ...).
* An IBAN printed without a label is still recognized when its mod-97 checksum
  is valid (a random string passes with probability ~1%).
"""
import re

from app.extraction.base import FieldCandidate
from app.extraction.fields import BANK_CONTEXT_FIELDS
from app.extraction.layout import TextLine
from app.extraction.normalization.text import IBAN_RE, iban_checksum_ok

_BANK_CONTEXT_RE = re.compile(
    r"(?<![A-Za-z])(?:bank(?:ing|ers?)?|iban|swift|bic|beneficiary|wire|remit(?:tance)?)(?![A-Za-z])",
    re.IGNORECASE)
#: How far (in line heights) above/below a bank-context line a field may sit.
CONTEXT_ABOVE, CONTEXT_BELOW = 3, 12
UNLABELED_IBAN_CONFIDENCE = 0.8


def _context_lines(lines: list[TextLine]) -> list[TextLine]:
    return [ln for ln in lines if _BANK_CONTEXT_RE.search(ln.text)]


def _in_context(candidate: FieldCandidate, context: list[TextLine]) -> bool:
    for ev in candidate.evidence:
        if ev.bbox is None:
            continue
        for ln in context:
            if ln.page != ev.page_number or ln.coordinate_space != ev.coordinate_space:
                continue
            h = ln.height
            if ln.y0 - CONTEXT_ABOVE * h <= ev.bbox.y0 <= ln.y1 + CONTEXT_BELOW * h:
                return True
    return False


def filter_bank_candidates(candidates: list[FieldCandidate],
                           lines: list[TextLine]) -> list[FieldCandidate]:
    """Drop ambiguous bank-field candidates that are not near any bank wording."""
    context = _context_lines(lines)
    return [c for c in candidates
            if c.field not in BANK_CONTEXT_FIELDS or _in_context(c, context)]


def unlabeled_iban_candidates(lines: list[TextLine],
                              existing: list[FieldCandidate]) -> list[FieldCandidate]:
    if any(c.field == "bank_details.iban" for c in existing):
        return []
    out: list[FieldCandidate] = []
    for line in lines:
        for m in IBAN_RE.finditer(line.text):
            compact = re.sub(r"\s", "", m.group(0))
            if not iban_checksum_ok(compact):
                continue
            ev = line.evidence(m.start(), m.end())
            if ev:
                out.append(FieldCandidate(field="bank_details.iban", raw_value=m.group(0),
                                          confidence=UNLABELED_IBAN_CONFIDENCE, evidence=[ev],
                                          notes=["unlabeled IBAN with valid checksum"]))
    return out[:1]
