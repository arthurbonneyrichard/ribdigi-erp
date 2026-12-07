"""CRM routes for quotations and for helping ERP companies."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import house_crm_erp as erp
from app import house_crm_quotes as quotes
from app import models as m
from app.db import get_db
from app.house_crm_access import require_crm
from app.house_crm_api import Body, Line, Short, _commit, env
from app.schemas import UuidIdValue

router = APIRouter(prefix="/platform/crm", tags=["house-crm"])

ClientRef = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)]
Money = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]


class QuoteItemBody(Body):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    price: Money
    description: Line | None = None


class QuoteLine(Body):
    product_id: UuidIdValue
    quantity: Annotated[float, Field(gt=0, le=1e6, allow_inf_nan=False)]
    unit_price: Money | None = None
    tax_rate: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] | None = None
    discount: Money = 0


class QuoteBody(Body):
    contact_id: UuidIdValue
    conversation_id: UuidIdValue | None = None
    lines: list[QuoteLine] = Field(min_length=1, max_length=50)
    discount_amount: Money = 0
    valid_days: int = Field(14, ge=1, le=365)
    payment_terms: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class QuoteSend(Body):
    client_ref: ClientRef
    template_name: Short | None = None
    template_language: Annotated[str, StringConstraints(max_length=12)] | None = None
    template_params: list[Short] = Field(default_factory=list, max_length=10)


class QuoteDecision(Body):
    accept: bool
    reason: Line | None = None


@router.get("/quote-items")
async def quote_items(claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    return env(await quotes.items(db, claims["tenant_id"]))


@router.post("/quote-items")
async def quote_item_add(payload: QuoteItemBody, claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await quotes.add_item(db, claims, name=payload.name, price=payload.price, description=payload.description))


@router.get("/quote-templates")
async def quote_templates(claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    """Approved templates that carry a document, for sending a quotation after the 24-hour window."""
    rows = (
        await db.execute(
            select(m.HcTemplate)
            .where(m.HcTemplate.tenant_id == claims["tenant_id"], m.HcTemplate.status == "APPROVED", m.HcTemplate.header_format == "DOCUMENT")
            .order_by(m.HcTemplate.name)
        )
    ).scalars()
    return env([{"name": t.name, "language": t.language, "body": t.body} for t in rows])


@router.get("/quotations")
async def quotation_list(
    contact_id: UuidIdValue | None = None,
    status: Literal["draft", "sent", "accepted", "rejected", "expired"] | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    claims: dict = Depends(require_crm("quotes")),
    db: AsyncSession = Depends(get_db),
):
    return env(await quotes.search(db, claims, contact_id=contact_id, status=status, limit=limit, offset=offset))


@router.post("/quotations")
async def quotation_add(payload: QuoteBody, claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    data = payload.model_dump()
    data["lines"] = [{k: v for k, v in line.items() if v is not None} for line in data["lines"]]
    return await _commit(db, await quotes.create(db, claims, **data))


@router.get("/quotations/{quote_id}")
async def quotation_detail(quote_id: UuidIdValue, claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    return env(await quotes.detail(db, claims, quote_id))


@router.get("/quotations/{quote_id}/pdf")
async def quotation_pdf(quote_id: UuidIdValue, claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    data, name = await quotes.pdf(db, claims, quote_id)
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.post("/quotations/{quote_id}/send")
async def quotation_send(quote_id: UuidIdValue, payload: QuoteSend, claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await quotes.send(db, claims, quote_id, **payload.model_dump()))


@router.post("/quotations/{quote_id}/decision")
async def quotation_decision(quote_id: UuidIdValue, payload: QuoteDecision, claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await quotes.decide(db, claims, quote_id, accept=payload.accept, reason=payload.reason))


@router.post("/quotations/{quote_id}/order")
async def quotation_order(quote_id: UuidIdValue, claims: dict = Depends(require_crm("quotes")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await quotes.to_order(db, claims, quote_id))


# ------------------------------------------------------------------ ERP companies


class AccessRequest(Body):
    reason: Reason
    minutes: int = Field(60, ge=erp.MINUTES[0], le=erp.MINUTES[1])
    ticket_id: UuidIdValue | None = None


class AccessDecision(Body):
    approve: bool


@router.get("/companies")
async def company_search(q: str = Query(..., max_length=80), claims: dict = Depends(require_crm("erp_support")), db: AsyncSession = Depends(get_db)):
    return env(await erp.search(db, q))


@router.get("/companies/{company_id}")
async def company_profile(company_id: UuidIdValue, claims: dict = Depends(require_crm("erp_support")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await erp.profile(db, claims, company_id))


@router.get("/support-access")
async def access_list(company_id: UuidIdValue | None = None, claims: dict = Depends(require_crm("erp_support")), db: AsyncSession = Depends(get_db)):
    return env(await erp.grants(db, claims, company_id))


@router.post("/companies/{company_id}/support-access")
async def access_request(company_id: UuidIdValue, payload: AccessRequest, claims: dict = Depends(require_crm("elevate")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await erp.request_access(db, claims, company_id, **payload.model_dump()))


@router.post("/support-access/{access_id}/decision")
async def access_decide(access_id: UuidIdValue, payload: AccessDecision, claims: dict = Depends(require_crm("approve_access")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await erp.decide(db, claims, access_id, approve=payload.approve))


@router.post("/support-access/{access_id}/end")
async def access_end(access_id: UuidIdValue, claims: dict = Depends(require_crm("erp_support")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await erp.end(db, claims, access_id))


@router.get("/support-access/{access_id}/setup")
async def access_setup(access_id: UuidIdValue, claims: dict = Depends(require_crm("elevate")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await erp.view_setup(db, claims, access_id))


@router.get("/support-access/{access_id}/users")
async def access_users(access_id: UuidIdValue, claims: dict = Depends(require_crm("elevate")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await erp.view_users(db, claims, access_id))


@router.get("/support-access/{access_id}/users/{user_id}/sign-ins")
async def access_sign_ins(access_id: UuidIdValue, user_id: UuidIdValue, claims: dict = Depends(require_crm("elevate")), db: AsyncSession = Depends(get_db)):
    return await _commit(db, await erp.view_sign_ins(db, claims, access_id, user_id))


@router.post("/support-access/{access_id}/users/{user_id}/unlock")
async def access_unlock(access_id: UuidIdValue, user_id: UuidIdValue, request: Request, claims: dict = Depends(require_crm("elevate")), db: AsyncSession = Depends(get_db)):
    await erp.unlock_user(db, claims, access_id, user_id, request)
    return await _commit(db)
