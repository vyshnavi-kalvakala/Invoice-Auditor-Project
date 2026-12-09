from sqlalchemy import(
    Column,
    Integer,
    String,
    Numeric,
    Date,
    ForeignKey

)
from sqlalchemy.orm import relationship
from config import Base

class Vendor(Base):
    __tablename__="vendors"
    __table_args__={"schema":"erp"}
    vendor_id=Column(String(64),primary_key=True)
    vendor_name=Column(String(255),nullable=False,unique=True)
    country=Column(String(64))
    currency=Column(String(3))

    purchase_orders = relationship(
        "PurchaseOrder",
        back_populates="vendor"
    )

    

class SKUMaster(Base):

    __tablename__="sku_master"
    __table_args__={"schema":"erp"}

    item_code=Column(String(64),primary_key=True)
    category=Column(String(64))
    uom=Column(String(32))
    gst_rate=Column(Numeric(5,2))

    po_line_items = relationship(
        "POLineItem",
        back_populates="sku"
    )

class PurchaseOrder(Base):
     
     __tablename__="purchase_orders"
     __table_args__={"schema":"erp"}

     po_number=Column(String(64),primary_key=True)
     vendor_id=Column(
         String(64),
         ForeignKey("erp.vendors.vendor_id")
     )
     po_date=Column(Date)
     total_amount=Column(Numeric(14,2),nullable=False)
     status=Column(String(32))
     vendor = relationship(
         "Vendor",
         back_populates="purchase_orders"
     )
     line_items=relationship(
        "POLineItem",
        back_populates="purchase_order"
     )
         
class POLineItem(Base):
    __tablename__="po_line_items"
    __table_args__={"schema":"erp"}
    id=Column(Integer,primary_key=True,autoincrement=True)
    po_number=Column(
        String(64),
        ForeignKey("erp.purchase_orders.po_number"),
        nullable=False,
        index=True
    )
    vendor_id=Column(
        String(64),
        nullable=False,
        index=True
    )
    item_code=Column(
        String(64),
        ForeignKey("erp.sku_master.item_code")
    )
    description=Column(String)
    qty=Column(Numeric(12,3),nullable=False)
    unit_price=Column(Numeric(14,4),nullable=False)
    currency=Column(String(3),nullable=False)
    purchase_order=relationship(
        "PurchaseOrder",
        back_populates="line_items"
    )

    sku=relationship(
        "SKUMaster",
        back_populates="po_line_items"
    )


