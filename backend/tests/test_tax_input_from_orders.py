"""VAT claimed from supplier orders (used when no supplier bills are recorded) covers delivered goods only."""

import pytest

from app import models as m
from app import tax as tax_svc


async def _order(db, seeded, number, status, lines):
    tenant_id = seeded["t1"].id
    supplier = m.Party(tenant_id=tenant_id, name=f"Vendor {number}", kind="supplier", credit_limit=0)
    product = m.Product(tenant_id=tenant_id, name=f"Item {number}", sku=f"SKU-{number}")
    db.add_all([supplier, product])
    await db.flush()
    subtotal = sum(q * price for q, _got, price, _rate in lines)
    tax = sum(q * price * rate / 100 for q, _got, price, rate in lines)
    po = m.PurchaseOrder(
        tenant_id=tenant_id, po_number=number, supplier_id=supplier.id, status=status,
        subtotal=subtotal, tax_amount=tax, total_amount=subtotal + tax, created_by=seeded["admin1"].id,
    )
    db.add(po)
    await db.flush()
    for q, got, price, rate in lines:
        db.add(m.PurchaseOrderItem(
            tenant_id=tenant_id, purchase_order_id=po.id, product_id=product.id, quantity=q, received_qty=got,
            unit_price=price, tax_rate=rate, line_total=q * price,
        ))
    await db.commit()
    return po


@pytest.mark.asyncio
async def test_order_not_yet_delivered_claims_nothing(db_session, seeded):
    await _order(db_session, seeded, "PO-SENT", "sent", [(10, 0, 10, 15)])
    pack = await tax_svc.tax_filing_pack(db_session, seeded["t1"].id)
    assert pack["input_tax"] == 0
    assert pack["schedules"]["input"] == []


@pytest.mark.asyncio
async def test_part_delivery_claims_only_what_arrived(db_session, seeded):
    # Line A: 4 of 10 arrived, taxed at 15%. Line B: nothing arrived. Line C: all arrived, no tax.
    await _order(db_session, seeded, "PO-PART", "partially_received", [(10, 4, 10, 15), (5, 0, 20, 15), (2, 2, 50, 0)])
    pack = await tax_svc.tax_filing_pack(db_session, seeded["t1"].id)
    assert pack["input_tax"] == 6.0
    row = pack["schedules"]["input"][0]
    assert (row["net_amount"], row["tax_amount"], row["gross_amount"]) == (140.0, 6.0, 146.0)


@pytest.mark.asyncio
async def test_delivered_order_claims_in_full(db_session, seeded):
    await _order(db_session, seeded, "PO-DONE", "received", [(10, 10, 10, 15)])
    pack = await tax_svc.tax_filing_pack(db_session, seeded["t1"].id)
    assert pack["input_tax"] == 15.0
