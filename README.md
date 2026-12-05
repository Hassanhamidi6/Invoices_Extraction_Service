# Intelligent Invoice Extraction API — Phases 1–3

Self-hosted service that turns PDF invoices into a standardized, validated JSON document.

| Phase | Scope | Status |
|---|---|---|
| 1–2 | PDF validation, page classification, native text, rendering, OCR (PaddleOCR or Tesseract) | done |
| **3** | **Invoice schema, tiered extractor interface, rule-based extractor, normalization, validation, confidence, provenance, conflicts, review flags** | **done** |
| 4 | Layout/table model — tier 2 (the PaddleOCR engine upgrade is done) | planned |
| 5 | Self-hosted vision-language model (GPU) — tier 3 | planned |

No LLM and no remote or paid AI/document API is used. OCR runs locally: PaddleOCR (small
deep-learning text detection/recognition models, CPU) or Tesseract. All normalization (dates,
numbers, currencies) is deterministic, in-house code.

## Windows setup

1. Install Python 3.11 or 3.12 (64-bit).
2. `pip install -r requirements.txt` installs **PaddleOCR**, the default OCR engine for
   scanned pages and phone photos. Its two models (~20 MB) download once on the first OCR
   request into `%USERPROFILE%\.paddlex\official_models`; after that it works offline.
   Expect roughly 15–30 s per scanned page on a 6-core CPU. Digital PDFs need no OCR.
   - `paddlepaddle` is pinned to 3.2.2: 3.3.x fails on Windows CPUs (oneDNN error).
   - Use only `opencv-contrib-python`; installing `opencv-python(-headless)` next to it
     breaks `cv2`.
3. Optional fallback: Tesseract OCR for Windows with English data. It is found on PATH or in
   the default install folders (`C:\Program Files\Tesseract-OCR`, …); set `TESSERACT_CMD`
   otherwise. With `OCR_ENGINE=auto`, Tesseract is used only when PaddleOCR is not installed.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
pytest -q
uvicorn app.main:app --reload
```

If PowerShell blocks activation:
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

API docs: http://127.0.0.1:8000/docs · Health: http://127.0.0.1:8000/health

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/invoices/extract` | **Phase 3**: upload a PDF, get the structured invoice JSON. `?include_document=true` also embeds the raw Phase 1/2 representation. |
| GET | `/api/v1/invoices/{document_id}` | Retrieve a stored extraction result (400 for malformed ids, 404 if unknown). |
| GET | `/api/v1/invoices/schema` | JSON Schema of the versioned result contract. |
| POST | `/api/v1/documents/process` | Phase 1/2 raw text/word extraction (unchanged). |
| GET | `/health` | Liveness, active OCR engine, PaddleOCR / Tesseract availability. |

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/invoices/extract" `
  -F "file=@C:\path\to\invoice.pdf"
```

Endpoints are synchronous in this phase. Before SaaS production, move processing to isolated
background workers and return HTTP 202 with a durable job ID.

## Output contract (schema `1.1.0`)

```jsonc
{
  "schema_version": "1.1.0",
  "document_id": "doc_…", "filename": "invoice.pdf",
  "status": "completed",                 // or "needs_review"
  "overall_confidence": 0.9,
  "invoice": {
    "invoice_number": {
      "value": "INV-2024-0042",           // normalized value, or null if unknown
      "raw_value": "INV-2024-0042",       // exactly as found
      "confidence": 0.95, "status": "extracted",   // extracted|derived|conflict|invalid|missing
      "method": "rule", "extractor": "rule_based@1.0.0",
      "evidence": [{ "page_number": 1, "bbox": {"x0": 380, "y0": 86, "x1": 452, "y1": 98},
                     "coordinate_space": "pdf_points", "text": "INV-2024-0042",
                     "text_source": "native_pdf", "ocr_confidence": null,
                     "label": "Invoice Number" }],
      "alternatives": [], "issues": []
    },
    "invoice_date": {"value": "2024-03-15", …},  "due_date": …, "payment_terms": …,
    "purchase_order_number": …, "currency": {"value": "USD", …},
    "vendor":   {"name": …, "address": …, "tax_id": …, "email": …, "phone": …},
    "customer": {…},
    "line_items": [{"line_number": 1, "description": …, "quantity": …, "unit_price": …,
                    "tax_rate": …, "amount": …, "confidence": 0.92, "evidence": […], "issues": []}],
    "subtotal": {"value": "1250.00", …}, "discount_total": …, "tax_total": …, "tax_rate": …,
    "shipping_total": …, "total_amount": …, "amount_paid": …, "amount_due": …,
    "bank_details": {"bank_name": …, "account_name": …, "account_number": …,
                     "iban": {"value": "SA4580000158608010353639", …}, "swift_code": …, "branch": …}
  },
  "validation": {"passed": true, "issues": […], "checks": [{"code": "TOTAL_RECONCILIATION", "passed": true, …}]},
  "conflicts": [],
  "review": {"required": false, "reasons": []},
  "provenance": {"pipeline_version": "3.0.0", "extractors": […], "format_hints": {…},
                 "escalation": {"recommended": false, "tiers_executed": [1], …}, …},
  "warnings": []
}
```

Conventions:
- **Unknown values are `null`.** Nothing is invented. The only computed value is
  `total_amount` when only "Amount Due" is printed and nothing was paid; it is marked
  `status: "derived"` with issue `DERIVED_FROM_AMOUNT_DUE`.
- **Money is a decimal string** (`"1250.00"`) to avoid float rounding. Dates are ISO-8601.
- **Bank details** (added in 1.1.0): IBANs are returned compact and uppercase and are checked
  with the ISO 13616 mod-97 checksum. An IBAN without a label is still found when its checksum
  is valid. `account_number`, `account_name` and `branch` are only taken near bank wording
  ("Bank", "IBAN", "SWIFT", "Beneficiary" …), so a customer account number is not mistaken
  for a bank account.
  Currency is ISO 4217. Percentages are numbers (`"19"` means 19 %).
- `discount_total` is a positive magnitude that is subtracted from the subtotal.
- Evidence keeps its native coordinate space: PDF points for native text, rendered pixels
  for OCR. Do not mix the two.
- Printed values are never "corrected". If the math does not add up, the values are kept and
  the problem is reported in `validation` and `review`.

## Phase 3 architecture

```
API (app/api/v1/invoices.py)
  └─ InvoiceExtractionService (app/services/invoice_service.py)
       ├─ Phase 1/2 processing_service → DocumentRepresentation (unchanged)
       ├─ InvoiceExtractionPipeline (app/extraction/pipeline.py)
       │    for tier in 1 → 2 → 3:                     ← escalate only while review is needed
       │       FieldExtractor.extract(context) → candidates + evidence
       │    normalize → consolidate (agreement / conflicts) → validate
       │    → confidence adjustments → review decision → provenance
       └─ InvoiceResultRepository (app/repositories/…)  ← JSON files now, PostgreSQL later
```

| Module | Responsibility |
|---|---|
| `schemas/invoice.py` | Versioned public contract (`INVOICE_SCHEMA_VERSION`) |
| `extraction/base.py` | `FieldExtractor` interface, `ExtractionTier`, candidate models, `ExtractionContext` (incl. page images for OCR/VLM tiers) |
| `extraction/registry.py` | Name → factory registry; engines are chosen with `INVOICE_EXTRACTORS` |
| `extraction/layout.py` | Words → lines → segments (columns); glyph cleanup; de-duplication of overprinted text and of OCR text on hybrid pages |
| `extraction/rules/` | Tier 1: English labels, label→value search (same line or row below), party blocks, line-item tables, receipt fallback |
| `extraction/normalization/` | Amounts (all common separator styles), dates (numeric + English month names), currency (codes, symbols, names in words), IDs, document-level format hints |
| `extraction/consolidation.py` | Candidate scoring, agreement (capped noisy-OR), conflict detection |
| `extraction/validation.py` | Pluggable rules: required fields, qty × price, line sum, subtotal − discount + tax + shipping = total, tax rate, amount due, dates, sign |
| `extraction/confidence.py` | Cross-validation boosts and penalties, overall confidence |
| `extraction/review.py` | Review policy and escalation policy |

**Adding an engine (e.g. the Phase 5 VLM):** subclass `FieldExtractor` with
`tier = ExtractionTier.VLM`, return `FieldCandidate`/`LineItemCandidate`s (pre-normalized
`value`s are allowed and are re-validated), register it in `build_default_registry()`, and
add its name to `INVOICE_EXTRACTORS`. Normalization, conflict handling, validation, scoring
and the output contract stay the same. `supports()` can return `False` (for example when no
GPU is available); the extractor is then recorded as `skipped`.

### Confidence

`confidence = extractor confidence × OCR word confidence × normalization certainty × trust`,
then adjusted:
- Independent agreement raises confidence, by at most +0.10.
- A competing value lowers it.
- A passed arithmetic cross-check moves the field halfway towards 0.99.
- A failed check multiplies it by 0.75.

The maximum is 0.99. These are **heuristic, uncalibrated** scores; calibrate them against a
labeled evaluation set before using thresholds for automation.

### Review

`review.required` is true when any of these hold:
- A critical field (`invoice_number`, `invoice_date`, `total_amount`, `vendor.name`) is
  missing or below `REVIEW_CONFIDENCE_THRESHOLD`.
- A conflict is unresolved (the competing scores are within 85 %).
- A validation check of severity `error` fails.
- An IBAN fails its checksum (`INVALID_IBAN`); paying a misread IBAN would send money to the
  wrong account.
- No text was found.

`provenance.escalation.recommended` signals that a higher tier, or a human, should look.

## Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `INVOICE_EXTRACTORS` | `rule_based` | Comma-separated registered extractors |
| `REVIEW_CONFIDENCE_THRESHOLD` | `0.80` | Minimum confidence for critical fields |
| `VALIDATION_TOLERANCE` | `0.02` | Absolute money tolerance for reconciliation checks |
| `ESCALATION_ENABLED` | `true` | Run higher tiers only while review is needed |
| `PERSIST_INVOICE_RESULTS` | `true` | Store results in `storage/results/{document_id}.json` |

| `OCR_ENGINE` | `auto` | `auto` (PaddleOCR if installed, else Tesseract), `paddleocr` or `tesseract` |
| `PADDLE_DET_MODEL` / `PADDLE_REC_MODEL` | `PP-OCRv5_mobile_det` / `en_PP-OCRv5_mobile_rec` | PaddleOCR models |
| `PADDLE_MAX_SIDE` | `1280` | Longest image side for text detection (higher = slower, finer) |
| `PADDLE_CPU_THREADS` | `0` | CPU threads (0 = all cores, max 8) |
| `PADDLE_DOC_UNWARPING` | `false` | Flatten curved pages first (scanned pages only); can tilt table rows, so off by default |

The Phase 1/2 settings (`MAX_FILE_SIZE_MB`, `PDF_RENDER_DPI`, `OCR_LANGUAGES`, …) are unchanged.

## Tests

```powershell
pytest -q
```

144 tests, no network, no paid services, no OCR engine required:
- **Synthetic invoices as real PDFs** (`tests/invoice_factory.py`):
  - US invoice with tax, discount and shipping
  - English invoice from an EU supplier (`1.234,56 €`, `dd.mm.yyyy`, VAT)
  - English invoice with space thousands separators (`1 234,56`) and month names
  - Bilingual English/Arabic GCC tax invoice (garbled Arabic font text, signature-line vendor)
  - Stacked header labels
  - Multi-page table
  - Header-less receipt
  - Distributor invoice with real-world quirks: overprinted text, "Continued Page" footers,
    "Totals" rows, "Total Weight", header-row labels
- **Simulated scanned and hybrid documents** (OCR words in pixel coordinates with
  confidences) to test the OCR path, OCR-confidence propagation and duplicate suppression.
- **Phone-photo layouts** (`tests/test_photo_ocr.py`): faked PaddleOCR results (word merging,
  slanted line polygons), a curved table whose price column drifts half a row, split header
  rows, unlabeled row-number columns, US date/currency hints.
- Unit tests for normalization, consolidation and conflicts, validation, review, tier
  escalation (with a fake VLM extractor), failure isolation, the registry, the repositories
  (including path-traversal rejection) and the API (including Phase 1/2 compatibility).

The tests need a TrueType font (Arial on Windows, DejaVu on Linux) to render non-ASCII text.
Without one, the three tests that need it are skipped.

## Known limitations (rule-based tier)

- **Labels and layout matter.** Fields are found through label vocabulary and geometry.
  Unusual wording (e.g. "Bill ID:" instead of "Bill To:") or label-less layouts produce
  `null` values and a review flag, not guesses. Tiers 2 and 3 are designed to close this gap.
- **Vendor without a label** is inferred from the most prominent text at the top of page 1.
  This is deliberately low-confidence unless corroborated by a legal form (GmbH, Ltd, Inc …)
  or the e-mail domain.
- **Tables** need a recognizable header row. Without one, only arithmetically consistent
  `<text> <qty> <price> <amount>` rows are accepted. Multi-rate tax breakdowns, per-line
  discounts and nested tables are not modeled yet.
- **Ambiguous numeric dates** (`03/04/2024`) and amounts (`1,234`) are resolved from
  document-level evidence (other dates, separators, currency), or flagged as ambiguous with
  reduced confidence.
- **English only.** Labels, month names and currency words are English. Bilingual invoices
  (e.g. English/Arabic) work through their English text; text from fonts without a proper
  Unicode mapping is discarded as garbage. Number formats (`1,234.56`, `1.234,56`,
  `1 234,56`, Indian grouping) are still supported.
- **Phone photos of paper invoices** are supported with PaddleOCR: word positions follow
  slanted text lines, and table rows are re-aligned to the description column when a curled
  page makes prices drift up to half a row. Very blurred, dark or strongly folded photos still
  produce misreads; flatbed scans remain more reliable. Tesseract handles photos poorly.
- **OCR misreads are not corrected** (e.g. `INVOISE`). OCR confidence lowers field
  confidence, and arithmetic checks (qty × price, line sum vs. total) catch many errors.
- **Confidence is not calibrated** yet; see above.
- **Results are stored as JSON files** with atomic writes. There is no retention policy,
  multi-instance locking or database yet.

## Production hardening still required

- API authentication, tenant quotas, rate limits and TLS
- Isolated worker processes with CPU, RAM and wall-clock limits for untrusted PDFs
- Malware scanning, retention and deletion policies (uploads and results are kept on disk)
- Durable queue, PostgreSQL persistence, idempotency and object storage
- Monitoring, structured logs and dependency/security scanning
- Labeled evaluation set and confidence calibration
- PyMuPDF is AGPL-licensed: buy a commercial license or replace it before offering this as a
  closed-source SaaS
- `requirements.txt` pins `pymupdf==2.0.0`, while the development venv has 2.2; align the pin
  after verifying the version
