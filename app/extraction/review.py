"""Human-review policy and tier-escalation decision."""
from dataclasses import dataclass

from app.extraction.confidence import resolve_field
from app.extraction.fields import CRITICAL_FIELDS
from app.schemas.invoice import (FieldConflict, InvoiceData, ReviewDecision, ReviewReason,
                                 ValidationReport)


@dataclass
class ReviewPolicy:
    confidence_threshold: float = 0.80
    critical_fields: tuple[str, ...] = CRITICAL_FIELDS

    def decide(self, invoice: InvoiceData, validation: ValidationReport,
               conflicts: list[FieldConflict], warnings: list[str]) -> ReviewDecision:
        reasons: list[ReviewReason] = []
        for path in self.critical_fields:
            fld = resolve_field(invoice, path)
            if fld is None or fld.value is None:
                reasons.append(ReviewReason(code="MISSING_REQUIRED_FIELD", field=path,
                                            message=f"'{path}' could not be extracted."))
            elif fld.status == "conflict":
                continue  # reported below via the conflict itself
            elif fld.confidence < self.confidence_threshold:
                reasons.append(ReviewReason(
                    code="LOW_CONFIDENCE", field=path,
                    message=f"'{path}' confidence {fld.confidence:.2f} is below "
                            f"{self.confidence_threshold:.2f}."))
        iban = invoice.bank_details.iban
        if iban.value is not None and "IBAN_CHECKSUM_FAILED" in iban.issues:
            # Paying a misread IBAN sends money to the wrong account: always review.
            reasons.append(ReviewReason(
                code="INVALID_IBAN", field="bank_details.iban",
                message=f"IBAN '{iban.value}' fails its checksum; it was probably misread."))
        for conflict in conflicts:
            if not conflict.resolved:
                reasons.append(ReviewReason(code="FIELD_CONFLICT", field=conflict.field,
                                            message=conflict.message))
        for issue in validation.issues:
            if issue.severity == "error" and issue.code != "REQUIRED_FIELD":
                reasons.append(ReviewReason(code="VALIDATION_FAILED", field=",".join(issue.fields),
                                            message=f"{issue.code}: {issue.message}"))
        if any(w.startswith("NO_TEXT") for w in warnings):
            reasons.append(ReviewReason(code="NO_TEXT_EXTRACTED",
                                        message="No text could be extracted from the document."))
        return ReviewDecision(required=bool(reasons), reasons=reasons)


@dataclass
class EscalationPolicy:
    """Escalate to the next tier whenever the current result needs human review."""
    enabled: bool = True

    def should_escalate(self, review: ReviewDecision) -> bool:
        return self.enabled and review.required
