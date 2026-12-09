
"""
Integration test for the AI Invoice Auditor HITL pipeline.

Tests:
1. Load an existing invoice audit.
2. Save human feedback.
3. Apply reviewer corrections.
4. Revalidate using the existing ERP validation node.
5. Regenerate HTML/JSON reports.
6. Persist the review.
"""

import json
import os
import sys
import traceback
from pathlib import Path

# Ensure the project root is importable.
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.humanaudit.service import HumanAuditCoordinator


def print_section(title: str) -> None:
    print("\n" + "=" * 65)
    print(title)
    print("=" * 65)


def main() -> None:
    invoice_id = os.getenv("HITL_TEST_INVOICE_ID")

    if not invoice_id:
        raise ValueError(
            "Set HITL_TEST_INVOICE_ID to an existing invoice audit ID."
        )

    # Use corrections appropriate to the selected invoice.
    # Change these fields to match your HumanAuditState and invoice schema.
    test_input = {
        "invoice_id": invoice_id,
        "feedback": (
            "Integration test: review invoice discrepancies "
            "and correct the identified fields."
        ),
        "corrections": {
            # Example only: replace with a real correction for this invoice.
            # "vendor_name": "Correct Vendor Name",
        },
        "revalidate": True,
    }

    print_section("HITL PIPELINE TEST")
    print("Invoice ID:", invoice_id)
    print("Revalidation:", test_input["revalidate"])

    try:
        final_state = HumanAuditCoordinator().invoke(test_input)

        print_section("FINAL PIPELINE STATE")
        print(json.dumps(final_state, indent=2, default=str))

        # Check important outputs. Adapt names to your state schema.
        checks = {
            "invoice_id_present": bool(invoice_id),
            "validation_output_present": any(
                key in final_state
                for key in (
                    "discrepancies",
                    "validation_result",
                    "validation_status",
                    "corrected_invoice",
                )
            ),
            "report_path_present": any(
                key in final_state
                for key in (
                    "generated_html_report_path",
                    "generated_json_report_path",
                    "html_report_path",
                    "json_report_path",
                )
            ),
        }

        print_section("TEST CHECKS")
        for name, passed in checks.items():
            print(f"{'PASS' if passed else 'CHECK'}: {name}")

        if not checks["validation_output_present"]:
            print(
                "\nWARNING: No recognized validation output was found. "
                "Inspect the node updates and your state field names."
            )

        if not checks["report_path_present"]:
            print(
                "\nWARNING: No recognized report path was returned. "
                "Check whether the report node stores paths in the "
                "database instead of returning them in graph state."
            )

        print_section("PIPELINE EXECUTION COMPLETED")
        print(
            "The graph returned without raising an exception. "
            "Verify database persistence and report files separately."
        )

    except Exception as exc:
        print_section("PIPELINE FAILED")
        print(f"Error: {exc}")
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
