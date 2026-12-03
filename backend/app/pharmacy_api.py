"""Pharmacy medicine master data, substitutes and the controlled-medicine register."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import pharmacy as svc
from app import reports as reports_svc
from app.db import get_db
from app.schemas import IsoDateQueryValue, UuidIdValue
from app.security import require_permission

router = APIRouter(prefix="/pharmacy", tags=["pharmacy"])
Text = Annotated[str, Field(max_length=200)]


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


class MedicineProfileBody(BaseModel):
    """Omit a key to leave it unchanged; send null to clear a text field."""

    model_config = ConfigDict(extra="forbid")
    generic_name: Text | None = None
    brand_name: Text | None = None
    active_ingredient: Text | None = None
    dosage_form: Text | None = None
    strength: Text | None = None
    manufacturer: Text | None = None
    storage_requirements: Text | None = None
    control_class: Literal["none", "controlled"] | None = None


Read = Depends(require_permission("inventory", "read"))
Write = Depends(require_permission("inventory", "write"))


@router.get("/medicines/{product_id}")
async def get_medicine(product_id: UuidIdValue, claims=Read, db: AsyncSession = Depends(get_db)):
    svc.assert_pharmacy_industry(claims)
    return _env(await svc.get_profile(db, tenant_id=claims["tenant_id"], product_id=product_id))


@router.put("/medicines/{product_id}")
async def put_medicine(
    product_id: UuidIdValue,
    payload: MedicineProfileBody,
    claims=Write,
    db: AsyncSession = Depends(get_db),
):
    svc.assert_pharmacy_industry(claims)
    data = await svc.upsert_profile(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        changes=payload.model_dump(exclude_unset=True),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="medicine_profile_saved",
        entity="product",
        entity_id=product_id,
        details={"control_class": data["control_class"]},
    )
    await db.commit()
    return _env(data, "Medicine saved")


@router.get("/medicines/{product_id}/substitutes")
async def medicine_substitutes(product_id: UuidIdValue, claims=Read, db: AsyncSession = Depends(get_db)):
    svc.assert_pharmacy_industry(claims)
    return _env(await svc.list_substitutes(db, tenant_id=claims["tenant_id"], product_id=product_id))


@router.get("/controlled-register")
async def controlled_register(
    product_id: Annotated[UuidIdValue | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    svc.assert_pharmacy_industry(claims)
    return _env(
        await svc.controlled_register(
            db,
            tenant_id=claims["tenant_id"],
            product_id=product_id,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date),
        )
    )


@router.post("/prescriptions/{prescription_id}/refill")
async def refill_prescription(prescription_id: UuidIdValue, claims=Write, db: AsyncSession = Depends(get_db)):
    svc.assert_pharmacy_industry(claims)
    row = await svc.refill_prescription(
        db, tenant_id=claims["tenant_id"], prescription_id=prescription_id, user_id=claims["sub"]
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="prescription_refilled",
        entity="prescription",
        entity_id=row.id,
        details={"rx_number": row.rx_number, "refills_used": row.refills_used, "refills_allowed": row.refills_allowed},
    )
    await db.commit()
    data = await svc.get_prescription(db, tenant_id=claims["tenant_id"], prescription_id=row.id)
    return _env(data, "Refill opened")


@router.get("/expiry-report")
async def expiry_report(
    days: Annotated[int, Query(ge=1, le=365)] = 90,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    svc.assert_pharmacy_industry(claims)
    return _env(await svc.expiry_report(db, tenant_id=claims["tenant_id"], days=days))
