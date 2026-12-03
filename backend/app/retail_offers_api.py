"""Routes for the retail till: shop offers and weighing-scale barcodes."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import models as m
from app import retail_offers as svc
from app import retail_scale as scale_svc
from app.db import get_db
from app.schemas import LineItem, UuidIdValue
from app.security import require_permission

router = APIRouter(prefix="/pos/offers", tags=["retail-offers"])
scale_router = APIRouter(prefix="/pos/scale", tags=["retail-scale"])


def _env(data=None, message: str = "Operation completed successfully"):
    return {"success": True, "data": data, "message": message}


def _retail(action: str):
    async def dep(claims: dict = Depends(require_permission("pos", action))) -> dict:
        from app.industry_dashboard import assert_gift_cards_for_industry

        assert_gift_cards_for_industry(claims)  # the retail shop desk, the same rule as gift cards
        return claims

    return dep


class OfferItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UuidIdValue
    quantity: int = Field(default=1, ge=1, le=100)


class OfferBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UuidIdValue | None = None
    name: str = Field(min_length=2, max_length=60)
    type: Literal["buy_get", "bundle"]
    active: bool = True
    starts: str | None = Field(default=None, max_length=10)
    ends: str | None = Field(default=None, max_length=10)
    product_id: UuidIdValue | None = None
    buy: int | None = Field(default=None, ge=1, le=100)
    free: int | None = Field(default=None, ge=1, le=100)
    price: float | None = Field(default=None, gt=0, le=1_000_000, allow_inf_nan=False)
    items: list[OfferItem] = Field(default_factory=list, max_length=10)


class OffersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offers: list[OfferBody] = Field(max_length=100)


class QuoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    party_id: UuidIdValue | None = None
    items: list[LineItem] = Field(min_length=1, max_length=200)


@router.get("")
async def offers_list(claims=Depends(_retail("read")), db: AsyncSession = Depends(get_db)):
    return _env(await svc.list_offers(db, claims["tenant_id"]))


@router.put("")
async def offers_save(payload: OffersBody, claims=Depends(_retail("approve")), db: AsyncSession = Depends(get_db)):
    body = await svc.save_offers(db, claims["tenant_id"], [o.model_dump() for o in payload.offers])
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims.get("sub"), module="pos", action="retail_offers_saved",
        entity="tenant", entity_id=claims["tenant_id"], details={"offers": len(payload.offers)},
    )
    await db.commit()
    return _env(body, "Offers saved")


@router.post("/quote")
async def offers_quote(payload: QuoteBody, claims=Depends(_retail("read")), db: AsyncSession = Depends(get_db)):
    found = await svc.sale_savings(
        db, claims["tenant_id"], [i.model_dump() for i in payload.items], customer_id=payload.party_id
    )
    lines = [{"index": i, "discount": saving, "offer": name} for i, (saving, name) in sorted(found.items())]
    return _env({"lines": lines, "saved": round(sum(x["discount"] for x in lines), 2)})


class ScaleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    prefixes: list[str] = Field(min_length=1, max_length=10)
    item_digits: int = Field(ge=4, le=6)
    decimals: int = Field(ge=0, le=3)


@scale_router.get("")
async def scale_settings(claims=Depends(_retail("read")), db: AsyncSession = Depends(get_db)):
    return _env(scale_svc.settings_of(await db.get(m.Tenant, claims["tenant_id"])))


@scale_router.put("")
async def scale_save(payload: ScaleBody, claims=Depends(_retail("approve")), db: AsyncSession = Depends(get_db)):
    body = await scale_svc.save_settings(db, claims["tenant_id"], **payload.model_dump())
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims.get("sub"), module="pos", action="retail_scale_saved",
        entity="tenant", entity_id=claims["tenant_id"], details=body,
    )
    await db.commit()
    return _env(body, "Scale settings saved")


@scale_router.get("/read")
async def scale_read(
    code: Annotated[str, Query(min_length=8, max_length=20)],
    claims=Depends(_retail("read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await scale_svc.read_label(db, claims["tenant_id"], code))
