"""Send a PDF to the running API and print a readable summary of the extraction.

Usage:
    python scripts/try_invoice.py path/to/invoice.pdf [--url http://localhost:8001]

The full JSON response is saved next to the PDF as <name>.result.json.
"""
import argparse
import json
import sys
from pathlib import Path

import httpx

HEADER_FIELDS = ["invoice_number", "purchase_order_number", "invoice_date", "due_date",
                 "payment_terms", "currency"]
TOTAL_FIELDS = ["subtotal", "discount_total", "tax_total", "tax_rate", "shipping_total",
                "total_amount", "amount_paid", "amount_due"]


def _row(name: str, field: dict) -> str:
    value = field.get("value")
    shown = "-" if value is None else str(value)
    return f"  {name:<24} {shown[:45]:<46} {field.get('confidence', 0):>5.2f}  {field.get('status')}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--url", default="http://localhost:8001")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252

    with args.pdf.open("rb") as fh:
        resp = httpx.post(f"{args.url}/api/v1/invoices/extract",
                          files={"file": (args.pdf.name, fh, "application/pdf")}, timeout=300)
    if resp.status_code != 200:
        print(f"HTTP {resp.status_code}: {resp.text}")
        return 1
    data = resp.json()
    out = args.pdf.with_suffix(".result.json")
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")

    inv = data["invoice"]
    print(f"\nDocument {data['document_id']}  status={data['status']}  "
          f"overall_confidence={data['overall_confidence']}")
    print(f"  {'FIELD':<24} {'VALUE':<46} {'CONF':>5}  STATUS")
    for name in HEADER_FIELDS:
        print(_row(name, inv[name]))
    for party in ("vendor", "customer"):
        for key, field in inv[party].items():
            print(_row(f"{party}.{key}", field))
    for name in TOTAL_FIELDS:
        print(_row(name, inv[name]))

    items = inv["line_items"]
    print(f"\nLine items: {len(items)}")
    for item in items[:15]:
        val = lambda k: (item.get(k) or {}).get("value")  # noqa: E731
        print(f"  {item['line_number']:>3}. {str(val('description'))[:40]:<40} "
              f"qty={val('quantity')}  price={val('unit_price')}  amount={val('amount')}")
    if len(items) > 15:
        print(f"  ... {len(items) - 15} more")

    validation = data["validation"]
    failed = [c for c in validation["checks"] if not c["passed"]]
    print(f"\nValidation passed: {validation['passed']}  "
          f"({len(validation['checks'])} checks, {len(failed)} failed)")
    for issue in validation["issues"]:
        print(f"  ! {issue}")
    if data["conflicts"]:
        print(f"Conflicts: {data['conflicts']}")
    review = data["review"]
    print(f"Needs human review: {review['required']}")
    for reason in review["reasons"]:
        print(f"  - {reason}")
    print(f"\nFull JSON saved to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
