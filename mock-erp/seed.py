import json
from pathlib import Path

from sqlalchemy import select
from config import SessionLocal
from models import Vendor,SKUMaster,PurchaseOrder,POLineItem

DATA_DIR=Path(__file__).parent/"seed-data"
def load_json(filename:str):
    """Load a JSON file from the data directory"""
    path=DATA_DIR/filename

    if not path.exists():
        raise FileNotFoundError(f"Seed file not found:{path}")
    with path.open ("r",encoding="utf-8")as file:
        return json.load(file)

def extract_records(data,*possible_keys):
    """Accept either a JSON list or a dictionary containing a list"""

    #  JSON data contains list directly
    if isinstance(data,list):
        return data

    #  JSON data contains dictionary with a list inside it
    if isinstance(data,dict):
        for key in possible_keys:
            records=data.get(key)
            if isinstance(records,list):
                return records
            raise ValueError(
                f"Expected a JSON list or a list under one of:{possible_keys}"
            )

def seed_model(db,model,records,key_field):
    """
    Insert records whose indetifying key is not already present.
    Return the number of records added.

    """
    inserted =0
    for record in records:
        key_value=record.get(key_field)

        if key_value is None:
            raise ValueError(
                f"Missing '{key_field}' in {model.__tablename__} record"
            )
        existing =db.scalar(
            select(getattr(model,key_field)).where(
                getattr(model,key_field)==key_value
            )
        )
        if existing is None:
            db.add(model(**record))
            inserted+=1
    db.flush()
    return inserted

def seed_erp_data():
    """Seed ERP tables in foreign key dependency order"""
    vendors=extract_records(
        load_json("vendors.json"),
        "vendors",
    )

    skus=extract_records(
        load_json("sku_master.json"),
        "sku_master",
        "skus",
    )
    po_data=extract_records(
        load_json("PO Records.json"),
        "purchase_orders",
        "pos",
    )

    purchase_orders = []
    line_items = []

    for po in po_data:
        po_number = po['po_number']
        vendor_id = po['vendor_id']
        items = po.get('line_items',[])

        total_amount = sum(
            float(item['qty']) * float(item['unit_price'])
            for  item in items
        )

        purchase_orders.append({
            "po_number": po_number,
            "vendor_id": vendor_id,
            "total_amount": total_amount,
            "po_date": None,
            "status": None,
        })

        for item in items:
            line_items.append({
                "po_number": po_number,
                "vendor_id": vendor_id,
                "item_code": item['item_code'],
                "description": item['description'],
                "qty": item['qty'],
                "unit_price": item['unit_price'],
                "currency": item['currency']
            })

    with SessionLocal() as db:
        try:
            vendor_count=seed_model(
                db,
                Vendor,
                vendors,
                "vendor_id"
            )
            sku_count=seed_model(
                db,
                SKUMaster,
                skus,
                "item_code",
            )
            po_count=seed_model(
                db,
                PurchaseOrder,
                purchase_orders,
                "po_number",
            )
            inserted_line_items = 0
            for item in line_items:
                existing = db.query(POLineItem).filter_by(
                    po_number=item['po_number'],
                    item_code=item['item_code']
                ).first()

                if existing is None:
                    db.add(POLineItem(**item))
                    inserted_line_items += 1


            db.commit()

            print(
                "ERP Seeding complete:"
                f"vendors={vendor_count},"
                f"skus={sku_count},"
                f"purchase_orders={po_count},"
                f"po_line_items={inserted_line_items}"

            )
        except Exception:
            db.rollback()
            raise
        



