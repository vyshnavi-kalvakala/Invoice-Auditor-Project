
from decimal import Decimal
from uuid import uuid4

from app.connections.postgres_config import SessionLocal
from app.database.models import InvoiceAudit, InvoiceLineItem


def seed_test_invoice():
    invoice_id = uuid4()

    with SessionLocal() as session:
        try:
            invoice = InvoiceAudit(
                invoice_id=invoice_id,
                file_path="test_hitl_invoice.pdf",
                file_checksum=f"hitl-test-{invoice_id.hex}",
                extraction_method="manual_test",

                raw_extracted_text=(
                    "Invoice: HITL-TEST-001\n"
                    "Vendor: ABC Supplies\n"
                    "PO: PO-HITL-001\n"
                    "Subtotal: 1500.00\n"
                    "Tax: 270.00\n"
                    "Total: 1770.00"
                ),
                translated_text=(
                    "Invoice: HITL-TEST-001\n"
                    "Vendor: ABC Supplies\n"
                    "PO: PO-HITL-001\n"
                    "Subtotal: 1500.00\n"
                    "Tax: 270.00\n"
                    "Total: 1770.00"
                ),

                source_language="en",
                invoice_number="HITL-TEST-001",
                vendor_name="ABC Supplies",
                po_number="PO-HITL-001",
                currency="INR",

                subtotal=Decimal("1500.00"),
                tax_amount=Decimal("270.00"),
                total_amount=Decimal("1770.00"),

                validation_status="pending",
                recommendation="manual_review",

                # New fields: paths to the invoice's reports.
                generated_html_report_path=(
                    "data/reports/test_hitl_invoice.report.html"
                ),
                generated_json_report_path=(
                    "data/reports/test_hitl_invoice.report.json"
                ),

                extracted_raw={
                    "invoice_number": "HITL-TEST-001",
                    "vendor_name": "ABC Supplies",
                    "po_number": "PO-HITL-001",
                    "currency": "INR",
                    "subtotal": "1500.00",
                    "tax_amount": "270.00",
                    "total_amount": "1770.00",
                    "line_items": [
                        {
                            "item_code": "SKU-HITL-001",
                            "description": "Test item A",
                            "quantity": "2",
                            "unit_price": "500.00",
                            "line_total": "1000.00",
                        },
                        {
                            "item_code": "SKU-HITL-002",
                            "description": "Test item B",
                            "quantity": "1",
                            "unit_price": "500.00",
                            "line_total": "500.00",
                        },
                    ],
                },
            )

            session.add(invoice)
            session.flush()

            line_a = InvoiceLineItem(
                invoice_id=invoice_id,
                line_number=1,
                item_code="SKU-HITL-001",
                description="Test item A",
                quantity=Decimal("2"),
                unit_price=Decimal("500.00"),
                line_total=Decimal("1000.00"),
            )

            line_b = InvoiceLineItem(
                invoice_id=invoice_id,
                line_number=2,
                item_code="SKU-HITL-002",
                description="Test item B",
                quantity=Decimal("1"),
                unit_price=Decimal("500.00"),
                line_total=Decimal("500.00"),
            )

            session.add_all([line_a, line_b])
            session.flush()

            print("Invoice ID:", invoice_id)
            print("Line item A ID:", line_a.id)
            print("Line item B ID:", line_b.id)
            print("HTML report path:", invoice.generated_html_report_path)
            print("JSON report path:", invoice.generated_json_report_path)

            session.commit()
            print("Test invoice inserted successfully.")

        except Exception:
            session.rollback()
            raise


if __name__ == "__main__":
    seed_test_invoice()
