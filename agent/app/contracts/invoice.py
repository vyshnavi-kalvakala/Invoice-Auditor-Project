from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator

from app.contracts.base import ContractModel


class InvoiceLineItem(ContractModel):
    line_number: int | None = Field(default=None, ge=1)
    item_code: str | None = Field(default=None, max_length=64)
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None


class StructuredInvoice(ContractModel):
    invoice_number: str | None = Field(default=None, max_length=64)
    invoice_date: date | str | None = None
    due_date: date | str | None = None
    vendor_name: str | None = Field(default=None, max_length=255)
    vendor_id: str | None = Field(default=None, max_length=64)
    tax_id: str | None = Field(default=None, max_length=128)
    vendor_address: str | None = None
    bill_to: str | None = None
    po_number: str | None = Field(default=None, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    subtotal: Decimal | None = None
    tax_rate: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    payment_terms: str | None = None
    line_items: list[InvoiceLineItem] = Field(default_factory=list)
    raw_fields: dict[str, str | None] = Field(default_factory=dict)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else None
