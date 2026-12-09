from contextlib import asynccontextmanager
from fastapi import FastAPI,Depends,HTTPException
from sqlalchemy.orm import Session,joinedload
from config import engine,SessionLocal,Base
from models import Vendor,SKUMaster,PurchaseOrder,POLineItem
from seed import seed_erp_data

@asynccontextmanager
async def lifespan(app:FastAPI):
    Base.metadata.create_all(
        bind=engine,
        tables=[
            Vendor.__table__,
            SKUMaster.__table__,
            PurchaseOrder.__table__,
            POLineItem.__table__

        ],
    )

    seed_erp_data()

    yield


app=FastAPI(
    title="Mock ERP API",
    description="API for retrieving vendors,purchase order and SKUs.",
    version="1.0.0",
    lifespan=lifespan,
)

def get_db():
    db=SessionLocal()
    try:
        yield db
    finally:
        db.close()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/vendor/{vendor_name}")
def get_vendor(
    vendor_name:str,
    db:Session=Depends(get_db),
):
    vendor = db.query(Vendor).filter(
        Vendor.vendor_name == vendor_name
    ).first()
    
    if vendor is None:
        raise HTTPException(
            status_code=404,
            detail=f"Vendor with name:'{vendor_name}' not found",
        )
    return {
        "vendor_id":vendor.vendor_id,
        "vendor_name":vendor_name,
        "country":vendor.country,
        "currency":vendor.currency,
    }

@app.get("/sku/{sku_code}")
def get_sku(
    sku_code:str,
    db:Session=Depends(get_db),
):
    sku=db.get(SKUMaster,sku_code)
    if sku is None:
        raise HTTPException(
            status_code=404,
            detail=f"SKU '{sku_code}' not found",
        )
    return {
        "item_code":sku.item_code,
        "category":sku.category,
        "uom":sku.uom,
        "gst_rate":sku.gst_rate,
    }

@app.get("/po/{po_number}")
def get_purchase_order(
    po_number:str,
    db:Session=Depends(get_db),
):
    po=(
        db.query(PurchaseOrder)
        .options(
            joinedload(PurchaseOrder.vendor),
            joinedload(PurchaseOrder.line_items).joinedload(
                POLineItem.sku
            ),
        )
        .filter(PurchaseOrder.po_number==po_number)
        .first()
    )
    if po is None:
        raise HTTPException(
            status_code=404,
            detail=f"Purchase order '{po_number}' not found",
        )
    return{
        "po_number":po.po_number,
        "po_date":po.po_date,
        "status":po.status,
        "total_amount":po.total_amount,
        "vendor":{
            "vendor_id":po.vendor.vendor_id,
            "vendor_name":po.vendor.vendor_name,
            "country":po.vendor.country,
            "currency":po.vendor.currency,
        },
        "line_items":[
            {
                "id":item.id,
                "item_code":item.item_code,
                "description":item.description,
                "qty":item.qty,
                "unit_price":item.unit_price,
                "currency":item.currency,
                "sku":{
                    "item_code":item.sku.item_code,
                    "category":item.sku.category,
                    "uom":item.sku.uom,
                    "gst_rate":item.sku.gst_rate,
                },

            }
            for item in po.line_items
        ],

    }

    

