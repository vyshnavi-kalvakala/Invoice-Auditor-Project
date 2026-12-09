
from pprint import pprint
from uuid import UUID

from app.connections.postgres_config import SessionLocal
from app.database.models import InvoiceAudit, HumanFeedback
from app.humanaudit.mcp_tool_server.tools.persist_review import persist_review_node


INVOICE_ID = "5aa7d3dc-b2c5-44a1-9caf-c3a8de243c14"


def test_persist_review():
    # Fetch feedback IDs created by the previous HITL test.
    with SessionLocal() as session:
        invoice = session.get(
            InvoiceAudit,
            UUID(INVOICE_ID),
        )

        if invoice is None:
            raise ValueError(f"Invoice not found: {INVOICE_ID}")

        feedback_ids = [
            row.id
            for row in session.query(HumanFeedback)
            .filter(
                HumanFeedback.invoice_id == UUID(INVOICE_ID),
                HumanFeedback.revalidated.is_(False),
            )
            .all()
        ]

        print("Invoice:", invoice.invoice_number)
        print("Current status:", invoice.validation_status)
        print("Feedback IDs:", feedback_ids)

    if not feedback_ids:
        raise ValueError(
            "No unvalidated feedback found. Run test_hitl.py first."
        )

    payload = {
        "invoice_id": INVOICE_ID,
        "corrected_by": "auditor_001",
        "feedback_ids": feedback_ids,

        # These values simulate a successful validation result.
        "validation_successful": True,
        "validation_status": "passed",
        "recommendation": "approve",
        "errors": [],
        "missing_fields": [],

        "corrected_invoice": {
            "invoice_number": "HITL-TEST-001",
            "vendor_name": "ABC Supplies",
            "po_number": "PO-HITL-001",
            "invoice_date": "2026-10-10",
            "currency": "INR",
            "subtotal": 5000,
            "tax_amount": 900,
            "total_amount": 5900,
            "line_items": [
                {
                    "line_item_id": 12,
                    "quantity": 10,
                    "unit_price": 500,
                    "line_total": 5000,
                },
                {
                    "line_item_id": 13,
                    "quantity": 1,
                    "unit_price": 500,
                    "line_total": 500,
                },
            ],
        },

        "discrepancies": [],

        # Use actual paths returned by your report node.
        "report_json_path": (
            "app/data/reports/test_hitl_invoice.report.json"
        ),
        "report_html_path": (
            "app/data/reports/test_hitl_invoice.report.html"
        ),
    }

    result = persist_review_node(payload)

    print("\n--- PERSIST REVIEW RESULT ---")
    pprint(result)

    assert result["review_persisted"] is True
    assert result["review_status"] == "validation_passed"

    # Verify database changes.
    with SessionLocal() as session:
        invoice = session.get(
            InvoiceAudit,
            UUID(INVOICE_ID),
        )

        print("\n--- DATABASE VERIFICATION ---")
        print("Vendor:", invoice.vendor_name)
        print("Subtotal:", invoice.subtotal)
        print("Tax:", invoice.tax_amount)
        print("Total:", invoice.total_amount)
        print("Validation status:", invoice.validation_status)
        print("Recommendation:", invoice.recommendation)
        print("JSON report:", invoice.generated_json_report_path)
        print("HTML report:", invoice.generated_html_report_path)

        unvalidated_feedback = (
            session.query(HumanFeedback)
            .filter(
                HumanFeedback.invoice_id == UUID(INVOICE_ID),
                HumanFeedback.id.in_(feedback_ids),
                HumanFeedback.revalidated.is_(False),
            )
            .count()
        )

        print("Unvalidated feedback remaining:", unvalidated_feedback)

        assert invoice.validation_status == "passed"
        assert invoice.recommendation == "approve"
        assert unvalidated_feedback == 0

    print("\nPersistence test passed.")


if __name__ == "__main__":
    test_persist_review()
