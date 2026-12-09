import uuid 
from sqlalchemy import(
    Column,
    String,
    Text,
    Numeric,
    Date,
    Integer,
    Boolean,
    DateTime,
    ForeignKey,
    BigInteger,
    CHAR,
    Index,
)
from sqlalchemy.dialects.postgresql import UUID,JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.connections.postgres_config import Base

class InvoiceAudit(Base):
    __tablename__="invoice_audit"
    __table_args__=(
        Index("ix_invoice_audit_vendor_name","vendor_name"),
        Index("ix_invoice_audit_invoice_number","invoice_number"),
        Index("ix_invoice_audit_processed_at","processed_at"),
        {"schema":"audit"}, 
    )
    invoice_id=Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )
    file_path=Column(String(512))
    file_checksum=Column(String(64),unique=True,index=True)
    extraction_method=Column(String(32))

    raw_extracted_text=Column(Text)
    translated_text=Column(Text)
    source_language=Column(String(8))
    translation_confidence=Column(Numeric(4,3))

    invoice_number=Column(String(64))
    vendor_name=Column(String(255))
    po_number=Column(String(64))
    invoice_date=Column(Date)
    currency=Column(CHAR(3))
    subtotal=Column(Numeric(14,2))
    tax_amount=Column(Numeric(14,2))
    total_amount=Column(Numeric(14,2))

    validation_status=Column(String(32))
    recommendation=Column(String(32))

    generated_html_report_path=Column(String(512))
    generated_json_report_path=Column(String(512))

    extracted_raw=Column(JSONB)
    thread_id=Column(String(128))

    processed_at=Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    line_items=relationship(
        "InvoiceLineItem",
        back_populates="invoice",
        cascade="all,delete-orphan",

    )
    discrepancies=relationship(
        "Discrepancy",
        back_populates="invoice",
        cascade="all,delete-orphan",
    )

    feedback=relationship(
        "HumanFeedback",
        back_populates="invoice",
        cascade="all,delete-orphan",
    )

class InvoiceLineItem(Base):
    __tablename__="invoice_line_items"
    __table_args__={"schema":"audit"}

    id=Column(BigInteger,primary_key=True,autoincrement=True)

    invoice_id=Column(
        UUID(as_uuid=True),
        ForeignKey("audit.invoice_audit.invoice_id"),
        nullable=False,
    )

    line_number=Column(Integer)
    item_code=Column(String(64))
    description=Column(Text)
    quantity=Column(Numeric(12,3))
    unit_price=Column(Numeric(14,4))
    line_total=Column(Numeric(14,2))

    invoice=relationship(
        "InvoiceAudit",
        back_populates="line_items",
    )

class Discrepancy(Base):
    __tablename__="discrepancies"
    __table_args__={"schema":"audit"}

    id=Column(BigInteger,primary_key=True,autoincrement=True)

    invoice_id=Column(
        UUID(as_uuid=True),
        ForeignKey("audit.invoice_audit.invoice_id"),
        nullable=False,
    )

    field_name=Column(String(64))
    invoice_value=Column(Text)
    erp_value=Column(Text)
    deviation_pct=Column(Numeric(8,4))
    severity=Column(String(16))

    detected_at=Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    invoice=relationship(
        "InvoiceAudit",
        back_populates="discrepancies"
    )

class HumanFeedback(Base):
    __tablename__="human_feedback"
    __table_args__={"schema":"audit"}

    id=Column(BigInteger,primary_key=True,autoincrement=True)

    invoice_id=Column(
        UUID(as_uuid=True),
        ForeignKey("audit.invoice_audit.invoice_id"),
        nullable=False,
    )

    field_name=Column(String(64))
    original_value=Column(Text)
    corrected_value=Column(Text)
    corrected_by=Column(String(128))

    corrected_at=Column(
        DateTime(timezone=True),
        server_default=func.now()
    )


    revalidated=Column(
        Boolean,
        default=False,
        server_default="false",
    )

    invoice=relationship(
        "InvoiceAudit",
        back_populates="feedback"
    )



    





 