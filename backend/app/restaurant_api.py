"""Restaurant HTTP routes. Permission and industry gates stay in require_permission."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import restaurant as restaurant_svc
from app import restaurant_combos as combos_svc
from app import restaurant_tips
from app import restaurant_report as report_svc
from app import restaurant_till as till_svc
from app.db import get_db
from app.idempotency import idempotent
from app.honesty import money_json
from app.schemas import AddressValue, E164PhoneValue, IsoDateQueryValue, NonNegativeMoneyValue, PositiveMoneyValue, PartyNameValue, PositiveQtyValue, StockOutNotesValue, UuidIdValue, WebsiteHostnameValue
from app.security import current_claims, require_permission

# Restaurant staff roles do one job each. Reads stay open to the module; writes are
# limited per role (a waiter cannot take payment, the kitchen cannot ring up orders,
# only a manager refunds or changes the menu, tables and settings). Other roles are
# unchanged: their module grants decide.
_WAITER_WRITES = (
    r"POST /tables/[^/]+/(hold|release)",
    r"POST /orders",
    r"PATCH /orders/[^/]+",
    r"POST /orders/[^/]+/(send|cancel|split|move-table|merge|guest|rider|dispatch|delivered)",
    r"POST /feedback",
    r"POST /bookings",
    r"PATCH /bookings/[^/]+",
    r"POST /bookings/[^/]+/(seat|finish|cancel)",
    r"POST /clock/(in|out)",
    r"POST /print-queue/[^/]+/printed",
)
_RESTAURANT_ROLE_WRITES: dict[str, tuple[str, ...]] = {
    "restaurant_waiter": _WAITER_WRITES,
    "restaurant_cashier": _WAITER_WRITES
    + (
        r"POST /orders/[^/]+/complete",
        r"POST /till/offline/sync",
        r"POST /till/momo(/[^/]+/otp)?",
        r"POST /till/shift/open",
        r"POST /till/shift/[^/]+/(cash|close)",
        r"POST /gift-cards",
        r"PUT /sold-out",
    ),
    "restaurant_kitchen": (
        r"POST /print-queue/[^/]+/printed",
        r"POST /kitchen/lines/[^/]+/(start|ready)",
        r"PUT /sold-out",
        r"POST /waste",
        r"POST /clock/(in|out)",
    ),
}
_RESTAURANT_JOB_WORDS = {
    "restaurant_waiter": "A waiter takes orders and seats guests. Payment, refunds and menu changes need a cashier or manager. Discounts and comps need a manager.",
    "restaurant_cashier": "A cashier takes orders and payment. Discounts, comps, refunds, menu and settings changes need a manager.",
    "restaurant_kitchen": "The kitchen prepares orders, marks dishes sold out and records waste. Orders and payment are taken at the till.",
}


async def _restaurant_job_gate(request: Request, claims: dict = Depends(current_claims)) -> None:
    allowed = _RESTAURANT_ROLE_WRITES.get(str(claims.get("role") or ""))
    if allowed is None or request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    path = request.url.path.split("/restaurant", 1)[-1] or "/"
    action = f"{request.method} {path.rstrip('/') or '/'}"
    if any(re.fullmatch(rule, action) for rule in allowed):
        return
    raise HTTPException(
        status_code=403,
        detail={"code": "RESTAURANT_ROLE_JOB", "message": _RESTAURANT_JOB_WORDS[str(claims.get("role"))]},
    )


router = APIRouter(prefix="/restaurant", tags=["restaurant"], dependencies=[Depends(_restaurant_job_gate)])


def _allergy_value(value):
    if value is None:
        return None
    text = str(value).strip()
    if (
        len(text) < 2
        or len(text) > 80
        or "://" in text
        or "@" in text
        or "]" in text
        or "\n" in text
        or not re.search(r"[A-Za-z0-9]", text)
    ):
        raise ValueError("Allergy must be a plain note.")
    return text


AllergyValue = Annotated[str, BeforeValidator(_allergy_value)]


def _spice_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"mild", "medium", "hot"}:
        raise ValueError("Spice must be mild, medium, or hot.")
    return text


SpiceValue = Annotated[str, BeforeValidator(_spice_value)]


def _doneness_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"rare", "medium", "well"}:
        raise ValueError("Doneness must be rare, medium, or well.")
    return text


DonenessValue = Annotated[str, BeforeValidator(_doneness_value)]


def _occasion_value(value):
    if value is None:
        return None
    text = str(value).strip()
    if (
        len(text) < 2
        or len(text) > 80
        or "://" in text
        or "@" in text
        or "]" in text
        or "\n" in text
        or not re.search(r"[A-Za-z0-9]", text)
    ):
        raise ValueError("Occasion must be a plain note.")
    return text


OccasionValue = Annotated[str, BeforeValidator(_occasion_value)]


def _item_note_value(value):
    if value is None:
        return None
    text = str(value).strip()
    if (
        len(text) < 2
        or len(text) > 80
        or "://" in text
        or "@" in text
        or "]" in text
        or "\n" in text
        or not re.search(r"[A-Za-z0-9]", text)
    ):
        raise ValueError("Item note must be a plain note.")
    return text


ItemNoteValue = Annotated[str, BeforeValidator(_item_note_value)]


def _ready_by_value(value):
    if value is None:
        return None
    text = str(value).strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text):
        raise ValueError("Ready by must be a clock time.")
    return text


ReadyByValue = Annotated[str, BeforeValidator(_ready_by_value)]


def _fire_at_value(value):
    if value is None:
        return None
    text = str(value).strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text):
        raise ValueError("Fire at must be a clock time.")
    return text


FireAtValue = Annotated[str, BeforeValidator(_fire_at_value)]


def _turn_value(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Turn must be 1 hour, 90 minutes, or 2 hours.")
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("Turn must be 1 hour, 90 minutes, or 2 hours.") from None
    if number not in {60, 90, 120}:
        raise ValueError("Turn must be 1 hour, 90 minutes, or 2 hours.")
    return number


TurnValue = Annotated[int, BeforeValidator(_turn_value)]


def _packaging_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"bag", "box"}:
        raise ValueError("Packaging must be a bag or a box.")
    return text


PackagingValue = Annotated[str, BeforeValidator(_packaging_value)]


def _diet_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"vegetarian", "vegan", "halal"}:
        raise ValueError("Diet must be vegetarian, vegan, or halal.")
    return text


DietValue = Annotated[str, BeforeValidator(_diet_value)]


def _allergen_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"nuts", "gluten", "dairy", "shellfish"}:
        raise ValueError("Allergen must be nuts, gluten, dairy, or shellfish.")
    return text


AllergenValue = Annotated[str, BeforeValidator(_allergen_value)]


def _handoff_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"hand", "door"}:
        raise ValueError("Handoff must be hand to the guest or leave at the door.")
    return text


HandoffValue = Annotated[str, BeforeValidator(_handoff_value)]


def _receipt_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"print", "email", "declined"}:
        raise ValueError("Receipt must be print, email, or declined.")
    return text


ReceiptValue = Annotated[str, BeforeValidator(_receipt_value)]


def _guest_source_value(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in {"walk_in", "phone", "booking"}:
        raise ValueError("Source must be walk-in, phone, or booking.")
    return text


GuestSourceValue = Annotated[str, BeforeValidator(_guest_source_value)]


def _vehicle_value(value):
    if value is None:
        return None
    text = str(value).strip()
    if (
        len(text) < 2
        or len(text) > 80
        or "://" in text
        or "@" in text
        or "]" in text
        or "\n" in text
        or not re.search(r"[A-Za-z0-9]", text)
    ):
        raise ValueError("Vehicle must be a plain note.")
    return text


VehicleValue = Annotated[str, BeforeValidator(_vehicle_value)]


def _room_value(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Room must be dining, patio, or private.")
    text = str(value).strip().lower()
    if text not in {"dining", "patio", "private"}:
        raise ValueError("Room must be dining, patio, or private.")
    return text


RoomValue = Annotated[str, BeforeValidator(_room_value)]


def _cook_time_value(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Cook time must be from 1 to 180 minutes.")
    try:
        minutes = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("Cook time must be from 1 to 180 minutes.")
    if minutes < 1 or minutes > 180:
        raise ValueError("Cook time must be from 1 to 180 minutes.")
    return minutes


CookTimeValue = Annotated[int, BeforeValidator(_cook_time_value)]


def _servings_value(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Servings must be from 1 to 40.")
    try:
        count = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("Servings must be from 1 to 40.")
    if count < 1 or count > 40:
        raise ValueError("Servings must be from 1 to 40.")
    return count


ServingsValue = Annotated[int, BeforeValidator(_servings_value)]


class TableBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    seats: int = 2
    store_id: str | None = None
    room: RoomValue | None = None


class TableUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, min_length=1, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    seats: int | None = None
    store_id: UuidIdValue | None = None
    room: RoomValue | None = None


class ModifierGroupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)


class ModifierGroupUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)


class ModifierBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    price: Decimal = Decimal("0")


class ModifierUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    price: NonNegativeMoneyValue | None = None


class RecipeLineBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ingredient_id: str
    quantity: Decimal


class RecipeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    name: str = Field(min_length=1, max_length=160)
    lines: list[RecipeLineBody] = Field(default_factory=list)
    cook_time: CookTimeValue | None = None
    servings: ServingsValue | None = None


class RecipeUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    lines: list[RecipeLineBody] | None = None
    cook_time: CookTimeValue | None = None
    servings: ServingsValue | None = None


class OrderLineBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    quantity: Decimal
    # Where this dish is made, when staff pick it on the till; otherwise the menu item decides.
    station: Literal["kitchen", "bar"] | None = None
    unit_price: Decimal | None = None
    modifier_ids: list[str] = Field(default_factory=list)
    course: Literal["starter", "main", "dessert", "drink"] | None = None
    note: ItemNoteValue | None = None
    hold: bool | None = None
    seat: int | None = Field(default=None, ge=1, le=40)
    spice: SpiceValue | None = None
    doneness: DonenessValue | None = None


class OrderLineCourseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    course: Literal["starter", "main", "dessert", "drink"]


class OrderLineNoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    note: ItemNoteValue | None


class OrderLineHoldBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    hold: bool


class OrderLineSeatBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    seat: int | None = Field(ge=1, le=40)


class OrderLineSpiceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    spice: SpiceValue | None


class OrderLineDonenessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    doneness: DonenessValue | None


class OrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_mode: str
    payment_method: str = "cash"
    store_id: str | None = None
    table_id: str | None = None
    customer_name: str | None = None
    delivery_address: AddressValue | None = None
    delivery_zone: str | None = None
    notes: str | None = None
    covers: int | None = Field(default=None, ge=1, le=40)
    allergy: AllergyValue | None = None
    allergen: AllergenValue | None = None
    occasion: OccasionValue | None = None
    phone: E164PhoneValue | None = None
    pager: int | None = Field(default=None, ge=1, le=999)
    ready_by: ReadyByValue | None = None
    quoted_wait: int | None = Field(default=None, ge=5, le=180)
    fire_at: FireAtValue | None = None
    packaging: PackagingValue | None = None
    rush: bool | None = None
    bill_asked: bool | None = None
    guest_arrived: bool | None = None
    cutlery: bool | None = None
    high_chair: bool | None = None
    diet: DietValue | None = None
    guest_source: GuestSourceValue | None = None
    vehicle: VehicleValue | None = None
    bay: int | None = Field(default=None, ge=1, le=40)
    handoff: HandoffValue | None = None
    guest_email: EmailStr | None = None
    receipt: ReceiptValue | None = None
    lines: list[OrderLineBody]


class OrderLineModifiersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    modifier_ids: list[UuidIdValue] = Field(default_factory=list)


class OrderLineQuantityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    quantity: PositiveQtyValue


class OrderLinePriceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    unit_price: NonNegativeMoneyValue


class OrderLineStationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: UuidIdValue
    station: Literal["kitchen", "bar"]


class OrderUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_name: str | None = None
    store_id: UuidIdValue | None = None
    notes: str | None = None
    delivery_address: AddressValue | None = None
    delivery_zone: str | None = None
    covers: int | None = Field(default=None, ge=1, le=40)
    allergy: AllergyValue | None = None
    allergen: AllergenValue | None = None
    occasion: OccasionValue | None = None
    phone: E164PhoneValue | None = None
    pager: int | None = Field(default=None, ge=1, le=999)
    ready_by: ReadyByValue | None = None
    quoted_wait: int | None = Field(default=None, ge=5, le=180)
    fire_at: FireAtValue | None = None
    packaging: PackagingValue | None = None
    rush: bool | None = None
    bill_asked: bool | None = None
    guest_arrived: bool | None = None
    cutlery: bool | None = None
    high_chair: bool | None = None
    diet: DietValue | None = None
    guest_source: GuestSourceValue | None = None
    vehicle: VehicleValue | None = None
    bay: int | None = Field(default=None, ge=1, le=40)
    handoff: HandoffValue | None = None
    guest_email: EmailStr | None = None
    receipt: ReceiptValue | None = None
    payment_method: Literal["cash", "card", "wallet", "mobile_money"] | None = None
    service_mode: Literal["dine_in", "takeaway", "delivery"] | None = None
    table_id: UuidIdValue | None = None
    lines: list[OrderLineBody] = Field(default_factory=list)
    remove_line_ids: list[UuidIdValue] = Field(default_factory=list)
    line_quantities: list[OrderLineQuantityBody] = Field(default_factory=list)
    line_prices: list[OrderLinePriceBody] = Field(default_factory=list)
    line_stations: list[OrderLineStationBody] = Field(default_factory=list)
    line_courses: list[OrderLineCourseBody] = Field(default_factory=list)
    line_notes: list[OrderLineNoteBody] = Field(default_factory=list)
    line_holds: list[OrderLineHoldBody] = Field(default_factory=list)
    line_seats: list[OrderLineSeatBody] = Field(default_factory=list)
    line_spices: list[OrderLineSpiceBody] = Field(default_factory=list)
    line_doneness: list[OrderLineDonenessBody] = Field(default_factory=list)
    line_modifiers: list[OrderLineModifiersBody] = Field(default_factory=list)


def _env(data, message: str = "OK"):
    from app.api import env

    return env(data, message)


@router.get("/summary")
async def restaurant_summary(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.summary(db, claims["tenant_id"], user_id=claims.get("sub")))


@router.get("/tables/qr")
async def restaurant_table_qr_codes(
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_site as site_svc

    restaurant_tips.require_manager(claims)
    return _env(await site_svc.table_qr_codes(db, claims["tenant_id"], user_id=claims.get("sub")))


@router.get("/tables")
async def restaurant_tables(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await restaurant_svc.list_tables(db, claims["tenant_id"], user_id=claims.get("sub"))
    rooms = await restaurant_svc.table_rooms(db, claims["tenant_id"])
    return _env([restaurant_svc.serialize_table(row, room=rooms.get(row.id)) for row in rows])


@router.post("/tables")
async def restaurant_create_table(
    payload: TableBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.create_table(db, claims["tenant_id"], payload, user_id=claims.get("sub"))
    await db.commit()
    rooms = await restaurant_svc.table_rooms(db, claims["tenant_id"])
    return _env(restaurant_svc.serialize_table(row, room=rooms.get(row.id)), "Table saved")


class TableHoldBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/tables/{table_id}/hold")
async def restaurant_hold_table(
    table_id: UuidIdValue,
    payload: TableHoldBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    row = await restaurant_svc.hold_table(
        db, claims["tenant_id"], table_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_table(row), "Table held")


@router.post("/tables/{table_id}/release")
async def restaurant_release_table(
    table_id: UuidIdValue,
    payload: TableHoldBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    row = await restaurant_svc.release_table(
        db, claims["tenant_id"], table_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_table(row), "Table released")


@router.patch("/tables/{table_id}")
async def restaurant_update_table(
    table_id: UuidIdValue,
    payload: TableUpdateBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.update_table(
        db, claims["tenant_id"], table_id, payload, user_id=claims.get("sub")
    )
    await db.commit()
    rooms = await restaurant_svc.table_rooms(db, claims["tenant_id"])
    return _env(restaurant_svc.serialize_table(row, room=rooms.get(row.id)), "Table saved")


@router.post("/tables/{table_id}/retire")
async def restaurant_retire_table(
    table_id: UuidIdValue,
    payload: TableHoldBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    row = await restaurant_svc.retire_table(
        db, claims["tenant_id"], table_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_table(row), "Table retired")


@router.get("/modifiers")
async def restaurant_modifiers(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_modifier_groups(db, claims["tenant_id"]))


@router.post("/modifier-groups")
async def restaurant_modifier_group(
    payload: ModifierGroupBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.create_modifier_group(db, claims["tenant_id"], payload.name)
    await db.commit()
    return _env({"id": row.id, "name": row.name}, "Modifier group saved")


@router.patch("/modifier-groups/{group_id}")
async def restaurant_update_modifier_group(
    group_id: UuidIdValue,
    payload: ModifierGroupUpdateBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.update_modifier_group(
        db, claims["tenant_id"], group_id, payload, user_id=claims.get("sub")
    )
    await db.commit()
    return _env({"id": row.id, "name": row.name}, "Extra group saved")


@router.post("/modifier-groups/{group_id}/retire")
async def restaurant_retire_modifier_group(
    group_id: UuidIdValue,
    payload: TableHoldBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    row = await restaurant_svc.retire_modifier_group(
        db, claims["tenant_id"], group_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env({"id": row.id, "name": row.name, "is_active": row.is_active}, "Extra group retired")


@router.post("/modifier-groups/{group_id}/modifiers")
async def restaurant_modifier(
    group_id: str,
    payload: ModifierBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.add_modifier(
        db, claims["tenant_id"], group_id, name=payload.name, price=payload.price
    )
    await db.commit()
    return _env({"id": row.id, "name": row.name, "price": float(row.price or 0)}, "Modifier saved")


@router.patch("/modifiers/{modifier_id}")
async def restaurant_update_modifier(
    modifier_id: UuidIdValue,
    payload: ModifierUpdateBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.update_modifier(
        db, claims["tenant_id"], modifier_id, payload, user_id=claims.get("sub")
    )
    await db.commit()
    return _env({"id": row.id, "name": row.name, "price": money_json(row.price or 0)}, "Extra saved")


@router.post("/modifiers/{modifier_id}/retire")
async def restaurant_retire_modifier(
    modifier_id: UuidIdValue,
    payload: TableHoldBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    row = await restaurant_svc.retire_modifier(
        db, claims["tenant_id"], modifier_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env({"id": row.id, "name": row.name, "is_active": row.is_active}, "Extra retired")


@router.get("/recipes")
async def restaurant_recipes(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_recipes(db, claims["tenant_id"]))


@router.post("/recipes")
async def restaurant_recipe(
    payload: RecipeBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.create_recipe(db, claims["tenant_id"], payload, user_id=claims.get("sub"))
    await db.commit()
    listed = await restaurant_svc.list_recipes(db, claims["tenant_id"])
    saved = next((item for item in listed if item["id"] == row.id), None)
    return _env(
        {
            "id": row.id,
            "product_id": row.product_id,
            "name": row.name,
            "cook_time": None if saved is None else saved.get("cook_time"),
            "servings": None if saved is None else saved.get("servings"),
        },
        "Recipe saved",
    )


@router.patch("/recipes/{recipe_id}")
async def restaurant_update_recipe(
    recipe_id: UuidIdValue,
    payload: RecipeUpdateBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.update_recipe(
        db, claims["tenant_id"], recipe_id, payload, user_id=claims.get("sub")
    )
    await db.commit()
    listed = await restaurant_svc.list_recipes(db, claims["tenant_id"])
    saved = next((item for item in listed if item["id"] == row.id), None)
    return _env(
        {
            "id": row.id,
            "product_id": row.product_id,
            "name": row.name,
            "cook_time": None if saved is None else saved.get("cook_time"),
            "servings": None if saved is None else saved.get("servings"),
        },
        "Recipe saved",
    )


@router.post("/recipes/{recipe_id}/retire")
async def restaurant_retire_recipe(
    recipe_id: UuidIdValue,
    payload: TableHoldBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    row = await restaurant_svc.retire_recipe(
        db, claims["tenant_id"], recipe_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env({"id": row.id, "name": row.name, "is_active": row.is_active}, "Recipe retired")


class DeliveryZonesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    names: list[str] = Field(default_factory=list, max_length=20)


@router.get("/delivery-zones")
async def restaurant_delivery_zones(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_delivery_zones(db, claims["tenant_id"]))


@router.put("/delivery-zones")
async def restaurant_save_delivery_zones(
    payload: DeliveryZonesBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    names = await restaurant_svc.replace_delivery_zones(db, claims["tenant_id"], payload.names)
    await db.commit()
    return _env(names, "Delivery zones saved")


@router.get("/orders")
async def restaurant_orders(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await restaurant_svc.list_orders(db, claims["tenant_id"], user_id=claims.get("sub"))
    return _env(await restaurant_svc.present_orders(db, claims["tenant_id"], rows))


@router.post("/orders")
async def restaurant_create_order(
    payload: OrderBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.create_order(db, claims["tenant_id"], payload, user_id=claims.get("sub"))
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order saved")


@router.patch("/orders/{order_id}")
async def restaurant_update_order(
    order_id: UuidIdValue,
    payload: OrderUpdateBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.update_order(
        db, claims["tenant_id"], order_id, payload, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order saved")


@router.post("/orders/{order_id}/send")
async def restaurant_send(
    order_id: str,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.send_to_kitchen(db, claims["tenant_id"], order_id, user_id=claims.get("sub"))
    await db.commit()
    # Drinks go to the bar, so say where this order's tickets are instead of always "kitchen".
    stations = await restaurant_svc.order_stations(db, claims["tenant_id"], row.id)
    where = "the kitchen and the bar" if len(stations) > 1 else f"the {stations[0] if stations else 'kitchen'}"
    return _env({**restaurant_svc.serialize_order(row), "stations": stations}, f"Sent to {where}")


class RestaurantTenderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: Literal["cash", "card", "wallet", "mobile_money", "gift_card", "loyalty"]
    amount: PositiveMoneyValue
    # A Mobile Money prompt's reference (from /restaurant/till/momo), checked as paid before it counts.
    # For a gift card it is the card code. Loyalty points need the guest on the bill (1 point = 1 currency unit).
    reference: Annotated[str, Field(min_length=4, max_length=100)] | None = None


class RestaurantCompleteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A tip on top of the bill; held for staff, never sales.
    tip: Annotated[float, Field(ge=0, le=100000, allow_inf_nan=False)] = 0
    # Paid more than one way: the parts must add up to the bill.
    payments: list[RestaurantTenderBody] | None = Field(default=None, max_length=6)


class RestaurantSplitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_ids: list[UuidIdValue] = Field(min_length=1, max_length=200)


@router.post("/orders/{order_id}/complete")
async def restaurant_complete(
    order_id: str,
    payload: RestaurantCompleteBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.complete_order(
        db, claims["tenant_id"], order_id, user_id=claims.get("sub"), device_id=claims.get("pos_device_id"),
        tip=payload.tip if payload else None,
        payments=payload.payments if payload else None,
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order completed")


class HappyHourRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=60)]
    percent: Annotated[float, Field(ge=1, le=90, allow_inf_nan=False)]
    days: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] = Field(min_length=1, max_length=7)
    start: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    end: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    product_ids: list[UuidIdValue] = Field(default_factory=list, max_length=300)
    active: bool = True


class HappyHoursBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[HappyHourRule] = Field(default_factory=list, max_length=20)


@router.get("/orders/version")
async def restaurant_orders_version(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env({"version": await restaurant_svc.orders_version(db, claims["tenant_id"], claims.get("sub"))})


class ComboDishBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UuidIdValue
    quantity: int = Field(default=1, ge=1, le=20)


class ComboBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UuidIdValue | None = None
    name: Annotated[str, Field(min_length=2, max_length=60)]
    price: Annotated[float, Field(gt=0, le=100000, allow_inf_nan=False)]
    active: bool = True
    items: list[ComboDishBody] = Field(min_length=1, max_length=12)


class CombosBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    combos: list[ComboBody] = Field(max_length=100)


@router.get("/combos")
async def restaurant_combos(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await combos_svc.list_combos(db, claims["tenant_id"]))


@router.put("/combos")
async def restaurant_combos_save(
    payload: CombosBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    # A set price is a menu price, so a manager sets it.
    restaurant_tips.require_manager(claims)
    body = await combos_svc.save_combos(db, claims["tenant_id"], [c.model_dump() for c in payload.combos])
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims.get("sub"), module="restaurant",
        action="restaurant_combos_saved", entity="tenant", entity_id=claims["tenant_id"],
        details={"sets": len(payload.combos)},
    )
    await db.commit()
    return _env(body, "Set meals saved")


@router.get("/happy-hours")
async def restaurant_happy_hours(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_happy_hours(db, claims["tenant_id"]))


@router.put("/happy-hours")
async def restaurant_happy_hours_save(
    payload: HappyHoursBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.save_happy_hours(db, claims["tenant_id"], [r.model_dump() for r in payload.rules])
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims.get("sub"), module="restaurant",
        action="restaurant_happy_hours_saved", entity="tenant", entity_id=claims["tenant_id"],
        details={"rules": len(payload.rules)},
    )
    await db.commit()
    return _env(body, "Happy hours saved")


class TicketDeliveryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["screen", "printer", "both"]


@router.get("/ticket-delivery")
async def restaurant_ticket_delivery(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.ticket_delivery(db, claims["tenant_id"]))


@router.put("/ticket-delivery")
async def restaurant_ticket_delivery_save(
    payload: TicketDeliveryBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.save_ticket_delivery(db, claims["tenant_id"], payload.mode)
    await audit_svc.record_event(
        db, tenant_id=claims["tenant_id"], user_id=claims.get("sub"), module="restaurant",
        action="restaurant_ticket_delivery_saved", entity="tenant", entity_id=claims["tenant_id"],
        details={"mode": payload.mode},
    )
    await db.commit()
    return _env(body, "Kitchen and bar delivery saved")


@router.post("/orders/{order_id}/split")
async def restaurant_split(
    order_id: str,
    payload: RestaurantSplitBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    first, second = await restaurant_svc.split_order(
        db, claims["tenant_id"], order_id, line_ids=list(payload.line_ids), user_id=claims.get("sub")
    )
    await db.commit()
    return _env(
        {"order": restaurant_svc.serialize_order(first), "new_order": restaurant_svc.serialize_order(second)},
        f"Bill split: {second.order_number} is the new bill",
    )


class RestaurantMoveTableBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table_id: UuidIdValue


class RestaurantMergeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    into_order_id: UuidIdValue


@router.post("/orders/{order_id}/move-table")
async def restaurant_move_table(
    order_id: str,
    payload: RestaurantMoveTableBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.move_order_table(
        db, claims["tenant_id"], order_id, table_id=payload.table_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Bill moved to the new table")


@router.post("/orders/{order_id}/merge")
async def restaurant_merge(
    order_id: str,
    payload: RestaurantMergeBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.merge_orders(
        db, claims["tenant_id"], order_id, into_order_id=payload.into_order_id, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), f"Bills merged into {row.order_number}")


class RestaurantDiscountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["percent", "amount", "comp", "clear"]
    value: Annotated[float, Field(ge=0, le=1000000, allow_inf_nan=False)] = 0
    reason: Annotated[str, Field(max_length=200)] | None = None


class RestaurantGuestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: Annotated[str, Field(min_length=6, max_length=30)]
    name: Annotated[str, Field(max_length=180)] | None = None


class RestaurantRiderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=2, max_length=120)]
    phone: Annotated[str, Field(max_length=30)] | None = None


class RestaurantGiftCardBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: PositiveMoneyValue
    method: Literal["cash", "card", "mobile_money", "wallet"]
    buyer: Annotated[str, Field(max_length=120)] | None = None


class RestaurantFeedbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Annotated[int, Field(ge=1, le=5)]
    comment: Annotated[str, Field(max_length=1000)] | None = None
    guest_name: Annotated[str, Field(max_length=180)] | None = None
    order_number: Annotated[str, Field(max_length=40)] | None = None


class SiteFeedbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Annotated[int, Field(ge=1, le=5)]
    comment: Annotated[str, Field(max_length=1000)] | None = None


@router.post("/orders/{order_id}/discount")
async def restaurant_discount(
    order_id: UuidIdValue,
    payload: RestaurantDiscountBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    row = await extras.set_discount(
        db, claims["tenant_id"], order_id, kind=payload.kind, value=payload.value, reason=payload.reason,
        user_id=claims.get("sub"),
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Discount taken off the bill" if payload.kind == "clear" else "Discount applied")


@router.post("/orders/{order_id}/guest")
async def restaurant_attach_guest(
    order_id: UuidIdValue,
    payload: RestaurantGuestBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    data = await extras.attach_guest(
        db, claims["tenant_id"], order_id, phone=payload.phone, name=payload.name, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(data, "Guest added to the bill")


@router.get("/orders/{order_id}/guest")
async def restaurant_order_guest(
    order_id: UuidIdValue,
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    return _env(await extras.guest_for_order(db, claims["tenant_id"], order_id, claims.get("sub")))


@router.post("/orders/{order_id}/rider")
async def restaurant_assign_rider(
    order_id: UuidIdValue,
    payload: RestaurantRiderBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    row = await extras.assign_rider(
        db, claims["tenant_id"], order_id, name=payload.name, phone=payload.phone, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Rider assigned")


@router.post("/orders/{order_id}/dispatch")
async def restaurant_dispatch(
    order_id: UuidIdValue,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    row = await extras.dispatch_order(db, claims["tenant_id"], order_id, user_id=claims.get("sub"))
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order is out for delivery")


@router.post("/orders/{order_id}/delivered")
async def restaurant_delivered(
    order_id: UuidIdValue,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    row = await extras.deliver_order(db, claims["tenant_id"], order_id, user_id=claims.get("sub"))
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order delivered")


@router.get("/gift-cards")
async def restaurant_gift_cards(
    claims=Depends(require_permission("restaurant", "read")), db: AsyncSession = Depends(get_db)
):
    from app import restaurant_extras as extras

    return _env(await extras.list_gift_cards(db, claims["tenant_id"]))


@router.get("/gift-cards/{code}")
async def restaurant_gift_card(
    code: Annotated[str, Field(min_length=3, max_length=32)],
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    return _env(await extras.check_gift_card(db, claims["tenant_id"], code))


@router.post("/gift-cards")
async def restaurant_sell_gift_card(
    payload: RestaurantGiftCardBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    row = await extras.sell_gift_card(
        db, claims["tenant_id"], amount=payload.amount, method=payload.method, buyer=payload.buyer,
        user_id=claims.get("sub"),
    )
    await db.commit()
    return _env(extras.serialize_card(row), f"Gift card {row.code} sold")


@router.get("/feedback")
async def restaurant_feedback_board(
    claims=Depends(require_permission("restaurant", "read")), db: AsyncSession = Depends(get_db)
):
    from app import restaurant_extras as extras

    return _env(await extras.feedback_board(db, claims["tenant_id"]))


@router.post("/feedback")
async def restaurant_add_feedback(
    payload: RestaurantFeedbackBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_extras as extras

    row = await extras.add_feedback(
        db, claims["tenant_id"], rating=payload.rating, comment=payload.comment, guest_name=payload.guest_name,
        order_id=None, order_number=payload.order_number, source="staff", user_id=claims.get("sub"),
    )
    await db.commit()
    return _env(extras.serialize_feedback(row), "Feedback saved")


@router.post("/orders/{order_id}/cancel")
async def restaurant_cancel(
    order_id: str,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.cancel_order(
        db, claims["tenant_id"], order_id, user_id=claims.get("sub"), void=False
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order cancelled")


@router.post("/orders/{order_id}/void")
async def restaurant_void(
    order_id: str,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.cancel_order(
        db, claims["tenant_id"], order_id, user_id=claims.get("sub"), void=True
    )
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order voided")


@router.post("/orders/{order_id}/refund")
@idempotent("restaurant:/orders/{id}/refund")
async def restaurant_refund(
    order_id: str,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.refund_order(db, claims["tenant_id"], order_id, user_id=claims.get("sub"))
    await db.commit()
    return _env(restaurant_svc.serialize_order(row), "Order refunded")


class TillShiftOpenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opening_cash: NonNegativeMoneyValue = 0
    store_id: UuidIdValue | None = None


class TillCashMoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    movement_type: Literal["cash_in", "cash_out"]
    amount: PositiveMoneyValue
    reason: Annotated[str, Field(min_length=3, max_length=200)]


class TillShiftCloseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    counted_cash: NonNegativeMoneyValue
    notes: Annotated[str, Field(max_length=500)] | None = None


class OfflineSaleLineBody(BaseModel):
    """One dish on a sale rung offline. The price is today's menu price, not the device's."""

    model_config = ConfigDict(extra="forbid")

    product_id: UuidIdValue
    quantity: PositiveQtyValue
    modifier_ids: list[UuidIdValue] = Field(default_factory=list, max_length=20)
    note: ItemNoteValue | None = None
    unit_price: None = None


class OfflineSaleBody(BaseModel):
    """A paid till sale the device kept while the internet was down."""

    model_config = ConfigDict(extra="forbid")

    offline_ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
    created_at: datetime
    service_mode: Literal["takeaway", "dine_in", "delivery"] = "takeaway"
    payment_method: Literal["cash", "card", "mobile_money", "wallet"] = "cash"
    store_id: UuidIdValue | None = None
    table_id: UuidIdValue | None = None
    shift_id: UuidIdValue | None = None
    customer_name: str | None = Field(default=None, max_length=180)
    delivery_address: AddressValue | None = None
    notes: str | None = Field(default=None, max_length=500)
    charged_total: NonNegativeMoneyValue | None = None
    lines: list[OfflineSaleLineBody] = Field(min_length=1, max_length=80)


class OfflineSyncBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{4,64}$")] | None = None
    sales: list[OfflineSaleBody] = Field(min_length=1, max_length=100)


@router.get("/till/offline/prices")
async def restaurant_till_offline_prices(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Tax and service rates the till keeps so an offline bill totals like the server's."""
    from app import restaurant_offline as offline_svc

    return _env(await offline_svc.price_sheet(db, claims["tenant_id"]))


@router.post("/till/offline/sync")
async def restaurant_till_offline_sync(
    payload: OfflineSyncBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Book till sales rung offline. Each offline_ref books once; a retry returns the booked order."""
    from app import restaurant_offline as offline_svc

    body = await offline_svc.sync_sales(
        db,
        claims["tenant_id"],
        payload.sales,
        user_id=claims.get("sub"),
        device_id=payload.device_id or claims.get("pos_device_id"),
    )
    await db.commit()
    booked = body["counts"].get("booked", 0)
    return _env(body, f"{booked} offline sale(s) booked")


@router.get("/till/dish-image/{product_id}")
async def restaurant_till_dish_image(
    product_id: UuidIdValue,
    request: Request,
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    """A dish photo for the till. The product list carries a storage key, not a link a browser can open."""
    from fastapi.responses import Response

    from app import logo_media as logo_media_svc
    from app import models as m
    from sqlalchemy import select

    product = (
        await db.execute(
            select(m.Product).where(m.Product.id == product_id, m.Product.tenant_id == claims["tenant_id"])
        )
    ).scalar_one_or_none()
    if product is None or not product.image_url:
        return Response(status_code=404)
    return logo_media_svc.keyed_media_response(
        product.image_url,
        tenant_id=claims["tenant_id"],
        request=request,
        cache_control="private, no-cache",
        vary="Authorization",
    )


@router.get("/till/shift")
async def restaurant_till_current_shift(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    row = await till_svc.open_shift_for_user(db, claims["tenant_id"], claims.get("sub"))
    return _env(await till_svc.present_shift(db, row, with_moves=True) if row else None)


@router.post("/till/shift/open")
async def restaurant_till_open_shift(
    payload: TillShiftOpenBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await till_svc.open_shift(
        db, claims["tenant_id"], user_id=claims["sub"],
        opening_cash=payload.opening_cash, store_id=payload.store_id,
    )
    await db.commit()
    return _env(await till_svc.present_shift(db, row, with_moves=True), "Shift opened")


@router.post("/till/shift/{shift_id}/cash")
async def restaurant_till_cash_move(
    shift_id: UuidIdValue,
    payload: TillCashMoveBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    await till_svc.move_cash(
        db, claims["tenant_id"], shift_id, user_id=claims["sub"],
        movement_type=payload.movement_type, amount=payload.amount, reason=payload.reason,
    )
    await db.commit()
    row = await till_svc._shift(db, claims["tenant_id"], shift_id)
    return _env(await till_svc.present_shift(db, row, with_moves=True), "Cash recorded")


@router.post("/till/shift/{shift_id}/close")
async def restaurant_till_close_shift(
    shift_id: UuidIdValue,
    payload: TillShiftCloseBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await till_svc.close_shift(
        db, claims["tenant_id"], shift_id, user_id=claims["sub"],
        counted_cash=payload.counted_cash, notes=payload.notes,
    )
    await db.commit()
    return _env(await till_svc.present_shift(db, row, with_moves=True), "Shift closed")


@router.get("/till/shifts")
async def restaurant_till_shifts(
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await till_svc.list_shifts(db, claims["tenant_id"], limit=limit)
    return _env([await till_svc.present_shift(db, row) for row in rows])


@router.get("/guests")
async def restaurant_guests(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_guests(db, claims["tenant_id"], user_id=claims.get("sub")))


class PrintedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["printed", "failed"] = "printed"


@router.get("/print-queue")
async def restaurant_print_queue(
    station: Literal["kitchen", "bar"],
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Kitchen or bar tickets waiting for a browser printer (the screen that prints them opens the dialog)."""
    from datetime import datetime, timedelta

    from sqlalchemy import select

    from app import models as m

    since = datetime.utcnow() - timedelta(hours=12)
    rows = (
        await db.execute(
            select(m.PrintJob)
            .where(
                m.PrintJob.tenant_id == claims["tenant_id"],
                m.PrintJob.source_type == "restaurant_order",
                m.PrintJob.purpose == station,
                m.PrintJob.status == "browser_pending",
                m.PrintJob.created_at >= since,
            )
            .order_by(m.PrintJob.created_at.asc())
            .limit(30)
        )
    ).scalars()
    return _env(
        [
            {
                "id": job.id,
                "station": job.purpose,
                "reference": (job.payload or {}).get("reference"),
                "text": (job.payload or {}).get("text") or "",
                "created_at": job.created_at.isoformat() if job.created_at else None,
            }
            for job in rows
        ]
    )


@router.post("/print-queue/{job_id}/printed")
async def restaurant_print_queue_done(
    job_id: UuidIdValue,
    payload: PrintedBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import models as m
    from app import printers as printers_svc

    job = await db.get(m.PrintJob, job_id)
    if job is None or job.tenant_id != claims["tenant_id"] or job.source_type != "restaurant_order":
        raise HTTPException(status_code=404, detail="Ticket not found")
    job = await printers_svc.ack_browser_job(
        db, tenant_id=claims["tenant_id"], job_id=job_id, status=payload.status, user_id=claims.get("sub")
    )
    await db.commit()
    return _env({"id": job.id, "status": job.status}, "Ticket printed" if payload.status == "printed" else "Ticket not printed")


@router.get("/kitchen")
async def restaurant_kitchen(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await restaurant_svc.list_kitchen(db, claims["tenant_id"], user_id=claims.get("sub"))
    return _env(await restaurant_svc.present_kitchen(db, claims["tenant_id"], rows))


class KitchenLineReadyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/kitchen/lines/{line_id}/start")
async def restaurant_line_start(
    line_id: UuidIdValue,
    payload: KitchenLineReadyBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    await restaurant_svc.start_line(
        db, claims["tenant_id"], line_id, user_id=claims.get("sub")
    )
    await db.commit()
    rows = await restaurant_svc.list_kitchen(db, claims["tenant_id"], user_id=claims.get("sub"))
    return _env(await restaurant_svc.present_kitchen(db, claims["tenant_id"], rows), "Item started")


@router.post("/kitchen/lines/{line_id}/ready")
async def restaurant_line_ready(
    line_id: UuidIdValue,
    payload: KitchenLineReadyBody | None = None,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    await restaurant_svc.mark_line_ready(
        db, claims["tenant_id"], line_id, user_id=claims.get("sub")
    )
    await db.commit()
    rows = await restaurant_svc.list_kitchen(db, claims["tenant_id"], user_id=claims.get("sub"))
    return _env(await restaurant_svc.present_kitchen(db, claims["tenant_id"], rows), "Item ready")


class WasteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UuidIdValue
    quantity: PositiveQtyValue
    reason: Literal["spoilage", "damage", "waste"]
    notes: StockOutNotesValue | None = None
    warehouse_id: UuidIdValue | None = None


@router.get("/waste")
async def restaurant_waste_list(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_waste(db, claims["tenant_id"], user_id=claims.get("sub")))


@router.post("/waste")
async def restaurant_waste(
    payload: WasteBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.record_waste(
        db,
        claims["tenant_id"],
        user_id=claims.get("sub"),
        product_id=payload.product_id,
        quantity=payload.quantity,
        reason=payload.reason,
        notes=payload.notes,
        warehouse_id=payload.warehouse_id,
    )
    await db.commit()
    return _env(row, "Waste recorded")


@router.get("/reports")
async def restaurant_reports(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.reports(db, claims["tenant_id"], user_id=claims.get("sub")))


@router.get("/reports/day")
async def restaurant_day_close(
    # date ∈ IsoDateQueryValue; omit → today; blank/garbage → **422**.
    date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.reports import parse_date

    return _env(
        await report_svc.day_close(db, claims["tenant_id"], user_id=claims.get("sub"), day=parse_date(date))
    )


@router.get("/reports/period")
async def restaurant_period_report(
    # Dates ∈ IsoDateQueryValue; omit → the last 7 days; blank/garbage → **422**.
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.reports import parse_date

    return _env(
        await report_svc.period_report(
            db,
            claims["tenant_id"],
            user_id=claims.get("sub"),
            from_date=parse_date(from_date),
            to_date=parse_date(to_date),
        )
    )


@router.get("/reports/cashiers")
async def restaurant_cashier_report(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    period: Annotated[Literal["day", "week", "month"], Query()] = "day",
    cashier_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cashier_reports
    from app import store_access
    from app.reports import parse_date

    scope = await store_access.report_store_kwargs(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=None
    )
    return _env(
        await cashier_reports.restaurant_performance(
            db,
            claims["tenant_id"],
            from_date=parse_date(from_date),
            to_date=parse_date(to_date, end_of_day=True),
            period=period,
            cashier_id=cashier_id,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@router.get("/reports/cashiers/transactions")
async def restaurant_cashier_transactions(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    cashier_id: Annotated[UuidIdValue | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cashier_reports
    from app import store_access
    from app.reports import parse_date

    scope = await store_access.report_store_kwargs(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=None
    )
    return _env(
        await cashier_reports.restaurant_transactions(
            db,
            claims["tenant_id"],
            from_date=parse_date(from_date),
            to_date=parse_date(to_date, end_of_day=True),
            cashier_id=cashier_id,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            limit=limit,
        )
    )


class BookingLinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hostname: WebsiteHostnameValue
    link_kind: Literal["existing", "new"]


class PublicBookingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guest_name: str = Field(min_length=1, max_length=180)
    phone: E164PhoneValue
    party_size: int = Field(ge=1, le=40)
    booked_for: str = Field(min_length=10, max_length=40)
    notes: str | None = None


class StaffBookingBody(PublicBookingBody):
    turn: TurnValue | None = None


class BookingUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guest_name: str | None = Field(default=None, min_length=1, max_length=180)
    phone: E164PhoneValue | None = None
    party_size: int | None = Field(default=None, ge=1, le=40)
    booked_for: str | None = Field(default=None, min_length=10, max_length=40)
    notes: str | None = None
    turn: TurnValue | None = None


class ServiceChargeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    percent: float | None = Field(default=None, ge=0, le=30)


@router.get("/service-charge")
async def restaurant_service_charge(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.get_service_charge(db, claims["tenant_id"]))


@router.put("/service-charge")
async def restaurant_save_service_charge(
    payload: ServiceChargeBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.save_service_charge(db, claims["tenant_id"], payload.percent)
    await db.commit()
    return _env(body, "Service charge saved")


@router.get("/booking-link")
async def restaurant_booking_link(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.get_booking_link(db, claims["tenant_id"]))


@router.put("/booking-link")
async def restaurant_save_booking_link(
    payload: BookingLinkBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.save_booking_link(
        db,
        claims["tenant_id"],
        hostname=payload.hostname,
        link_kind=payload.link_kind,
    )
    await db.commit()
    return _env(body, "Booking link saved")


@router.get("/bookings")
async def restaurant_bookings(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await restaurant_svc.list_bookings(db, claims["tenant_id"])
    return _env([restaurant_svc.serialize_booking(row) for row in rows])


@router.post("/bookings")
async def restaurant_create_booking(
    payload: StaffBookingBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.create_staff_booking(
        db,
        claims["tenant_id"],
        guest_name=payload.guest_name,
        phone=payload.phone,
        party_size=payload.party_size,
        booked_for=payload.booked_for,
        notes=payload.notes,
        turn=payload.turn,
    )
    await db.commit()
    return _env(restaurant_svc.serialize_booking(row), "Booking requested")


@router.patch("/bookings/{booking_id}")
async def restaurant_update_booking(
    booking_id: UuidIdValue,
    payload: BookingUpdateBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.update_booking(
        db, claims["tenant_id"], booking_id, payload, user_id=claims.get("sub")
    )
    await db.commit()
    return _env(restaurant_svc.serialize_booking(row), "Booking saved")


class SeatBookingBody(BaseModel):
    """Name the table when the party is seated. This does not open an order."""

    model_config = ConfigDict(extra="forbid")

    table_id: UuidIdValue | None = None


@router.post("/bookings/{booking_id}/seat")
async def restaurant_seat_booking(
    booking_id: str,
    payload: SeatBookingBody | None = Body(default=None),
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.set_booking_status(
        db,
        claims["tenant_id"],
        booking_id,
        "seated",
        table_id=payload.table_id if payload else None,
    )
    await db.commit()
    return _env(restaurant_svc.serialize_booking(row), "Guest seated")


class FinishBookingBody(BaseModel):
    """End a seated visit. This does not take a payment."""

    model_config = ConfigDict(extra="forbid")


@router.post("/bookings/{booking_id}/finish")
async def restaurant_finish_booking(
    booking_id: str,
    payload: FinishBookingBody | None = Body(default=None),
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    row = await restaurant_svc.finish_booking(db, claims["tenant_id"], booking_id)
    await db.commit()
    return _env(restaurant_svc.serialize_booking(row), "Visit finished")


@router.post("/bookings/{booking_id}/cancel")
async def restaurant_cancel_booking(
    booking_id: str,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.set_booking_status(db, claims["tenant_id"], booking_id, "cancelled")
    await db.commit()
    return _env(restaurant_svc.serialize_booking(row), "Booking cancelled")


class OnlineOrdersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open: bool


class AlertsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    emails: list[EmailStr] | None = Field(default=None, max_length=5)
    whatsapp: E164PhoneValue | None = None
    whatsapp_from: E164PhoneValue | None = None
    whatsapp_template: Annotated[str, Field(max_length=40)] | None = None
    orders: bool | None = None
    bookings: bool | None = None
    email_on: bool | None = None
    whatsapp_on: bool | None = None


@router.get("/alerts")
async def restaurant_alerts_get(
    claims=Depends(require_permission("restaurant", "read")), db: AsyncSession = Depends(get_db)
):
    from app import restaurant_alerts as alerts

    tenant = await restaurant_svc._restaurant_tenant(db, tenant_id=claims["tenant_id"])
    return _env(alerts.serialize(tenant))


@router.put("/alerts")
async def restaurant_alerts_put(
    payload: AlertsBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import restaurant_alerts as alerts

    data = await alerts.save_alerts(db, claims["tenant_id"], payload, user_id=claims.get("sub"))
    await db.commit()
    return _env(data, "Alerts saved")


@router.post("/alerts/test")
async def restaurant_alerts_test(
    claims=Depends(require_permission("restaurant", "write")), db: AsyncSession = Depends(get_db)
):
    from app import restaurant_alerts as alerts

    tenant = await restaurant_svc._restaurant_tenant(db, tenant_id=claims["tenant_id"])
    sample = {
        "id": None, "number": "R-TEST", "service": "pickup", "total": 45, "name": "Test Guest", "phone": "+233200000000",
        "items": "2× Jollof, 1× Sobolo", "address": None, "ready_by": None, "allergy": None, "notes": "This is a test.",
    }
    result = await alerts.deliver(tenant, "order", sample, only_test=True)
    return _env(result, "Test sent")


@router.get("/online-orders")
async def restaurant_online_orders(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.online_order_desk(db, claims["tenant_id"]))


@router.put("/online-orders")
async def restaurant_save_online_orders(
    payload: OnlineOrdersBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.set_online_orders(db, claims["tenant_id"], open_orders=payload.open)
    await db.commit()
    return _env(body, "Online food orders saved")


class OnlinePaymentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["test", "live"] = "test"
    secret: Annotated[str, Field(min_length=8, max_length=200, pattern=r"^[A-Za-z0-9_\-]+$")] | None = None
    remove: bool = False


async def _online_payment_view(db, tenant_id: str, slug: str) -> dict:
    from app import ecommerce_payments as pay
    from app.config import settings as cfg

    row = await pay.get_gateway(db, tenant_id)
    base = (cfg.FRONTEND_URL or "").rstrip("/")
    api = base  # the site proxies /api/v1 to this server
    return {
        **pay.serialize_gateway(row if row is not None and row.provider == "paystack" else None),
        "webhook_url": f"{api}/api/v1/public/restaurant-site/{slug}/paystack-webhook",
    }


@router.get("/online-payment")
async def restaurant_online_payment(
    claims=Depends(require_permission("restaurant", "read")), db: AsyncSession = Depends(get_db)
):
    from app import models as m

    tenant = await db.get(m.Tenant, claims["tenant_id"])
    return _env(await _online_payment_view(db, tenant.id, tenant.slug))


@router.put("/online-payment")
async def restaurant_save_online_payment(
    payload: OnlinePaymentBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    """The restaurant's own Paystack secret key: used for website payments and Mobile Money prompts at the till."""
    from app import ecommerce_payments as pay
    from app import models as m

    if claims.get("role") not in {"company_admin", "super_admin", "restaurant_manager"}:
        raise HTTPException(status_code=403, detail="Only the owner or a manager can change payment keys")
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    row = await pay.get_gateway(db, tenant.id)
    if payload.remove:
        if row is not None:
            row.secret_enc = None
            row.webhook_secret_enc = None
            row.last_test_ok = False
    else:
        if payload.secret is None and (row is None or not row.secret_enc):
            raise HTTPException(status_code=422, detail="Paste your Paystack secret key")
        await pay.upsert_gateway(
            db, tenant=tenant, provider="paystack", mode=payload.mode, secret=payload.secret,
            webhook_secret=None, public_key=None, online_shop=False,
        )
    await db.commit()
    return _env(await _online_payment_view(db, tenant.id, tenant.slug), "Online payment saved")


class FloorPlaceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table_id: UuidIdValue
    x: int = Field(ge=0, le=100)
    y: int = Field(ge=0, le=100)


class FloorPlacesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    places: list[FloorPlaceBody] = Field(default_factory=list, max_length=200)


@router.get("/floor-places")
async def restaurant_floor_places(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_floor_places(db, claims["tenant_id"], claims["sub"]))


@router.put("/floor-places")
async def restaurant_save_floor_places(
    payload: FloorPlacesBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.replace_floor_places(db, claims["tenant_id"], payload.places, claims["sub"])
    await db.commit()
    return _env(body, "Floor saved")


class KitchenSoundBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool


@router.get("/kitchen-sound")
async def restaurant_kitchen_sound(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.kitchen_sound(db, claims["tenant_id"]))


@router.put("/kitchen-sound")
async def restaurant_save_kitchen_sound(
    payload: KitchenSoundBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.set_kitchen_sound(db, claims["tenant_id"], on=payload.on)
    await db.commit()
    return _env(body, "Kitchen sound saved")


class ClockBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.get("/clock")
async def restaurant_clock(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_clock(db, claims["tenant_id"], claims.get("sub") or ""))


@router.post("/clock/in")
async def restaurant_clock_in(
    payload: ClockBody | None = Body(default=None),
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    body = await restaurant_svc.clock_in(db, claims["tenant_id"], claims.get("sub") or "")
    await db.commit()
    return _env(body, "Clocked in")


@router.post("/clock/out")
async def restaurant_clock_out(
    payload: ClockBody | None = Body(default=None),
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    del payload
    body = await restaurant_svc.clock_out(db, claims["tenant_id"], claims.get("sub") or "")
    await db.commit()
    return _env(body, "Clocked out")


class SoldOutBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_ids: list[UuidIdValue] = Field(default_factory=list)


@router.get("/sold-out")
async def restaurant_sold_out(
    claims=Depends(require_permission("restaurant", "read")),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.list_sold_out(db, claims["tenant_id"]))


@router.put("/sold-out")
async def restaurant_save_sold_out(
    payload: SoldOutBody,
    claims=Depends(require_permission("restaurant", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await restaurant_svc.replace_sold_out(db, claims["tenant_id"], payload.product_ids)
    await db.commit()
    return _env(body, "Sold out saved")


public_router = APIRouter(prefix="/public/restaurant-booking", tags=["restaurant-booking"])


@public_router.get("/by-host")
async def public_restaurant_booking_host(
    host: str = Query(min_length=1, max_length=253),
    db: AsyncSession = Depends(get_db),
):
    return _env(await restaurant_svc.booking_page_for_host(db, host))


@public_router.get("/{slug}")
async def public_restaurant_booking_page(slug: str, db: AsyncSession = Depends(get_db)):
    return _env(await restaurant_svc.booking_page(db, slug))


@public_router.post("/{slug}")
async def public_restaurant_booking_create(
    slug: str,
    payload: PublicBookingBody,
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.create_public_booking(
        db,
        slug,
        guest_name=payload.guest_name,
        phone=payload.phone,
        party_size=payload.party_size,
        booked_for=payload.booked_for,
        notes=payload.notes,
    )
    await db.commit()
    return _env(restaurant_svc.serialize_booking(row), "Booking requested")


class PublicOrderLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UuidIdValue
    quantity: float = Field(gt=0, le=40, allow_inf_nan=False)


class PublicOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_name: PartyNameValue
    notes: str | None = None
    lines: list[PublicOrderLine] = Field(min_length=1, max_length=8)


order_public_router = APIRouter(prefix="/public/restaurant-order", tags=["restaurant-order"])


@order_public_router.get("/{slug}")
async def public_restaurant_order_page(slug: str, db: AsyncSession = Depends(get_db)):
    return _env(await restaurant_svc.public_order_page(db, slug))


@order_public_router.post("/{slug}")
async def public_restaurant_order_create(
    slug: str,
    payload: PublicOrderBody,
    db: AsyncSession = Depends(get_db),
):
    row = await restaurant_svc.create_public_order(
        db,
        slug,
        customer_name=payload.customer_name,
        notes=payload.notes,
        lines=payload.lines,
    )
    await db.commit()
    body = restaurant_svc.serialize_order(row)
    body["pay_at_counter"] = True
    return _env(body, "Order received. Pay at the counter.")


class SiteLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UuidIdValue
    quantity: float = Field(gt=0, le=40, allow_inf_nan=False)


class SiteOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: Literal["pickup", "delivery", "table"]
    customer_name: PartyNameValue | None = None
    phone: E164PhoneValue | None = None
    # The code from the QR on a guest's table. With it, name and phone are not needed.
    table: Annotated[str, Field(min_length=10, max_length=80)] | None = None
    email: EmailStr | None = None
    pay_with: Literal["cash", "mobile_money", "card", "online"] = "cash"
    store_id: UuidIdValue | None = None
    ready_by: ReadyByValue | None = None
    delivery_address: AddressValue | None = None
    delivery_zone: Annotated[str, Field(max_length=80)] | None = None
    allergy: AllergyValue | None = None
    notes: Annotated[str, Field(max_length=300)] | None = None
    lines: list[SiteLine] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _who_or_where(self):
        if self.service == "table":
            if not self.table:
                raise ValueError("Scan the code on your table")
        else:
            self.table = None
            if not self.customer_name or not self.phone:
                raise ValueError("Add your name and a phone number")
        return self


class SiteBookingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guest_name: PartyNameValue
    phone: E164PhoneValue
    party_size: int = Field(ge=1, le=40)
    booked_for: str = Field(min_length=10, max_length=40)
    notes: Annotated[str, Field(max_length=300)] | None = None
    pre_order: list[SiteLine] = Field(default_factory=list, max_length=12)


# The restaurant's public website: menu, online orders and table bookings on one page.
site_public_router = APIRouter(prefix="/public/restaurant-site", tags=["restaurant-site"])


@site_public_router.get("/{slug}")
async def public_restaurant_site(slug: str, db: AsyncSession = Depends(get_db)):
    from app import restaurant_site as site_svc

    return _env(await site_svc.site_page(db, slug))


@site_public_router.get("/{slug}/favicon")
async def public_restaurant_site_favicon(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    from app import restaurant_site as site_svc
    from app import site_favicon

    tenant, _booking, _ordering = await site_svc._site_tenant(db, slug)
    return site_favicon.image_response(tenant, request, public=True)


@site_public_router.get("/{slug}/banner")
async def public_restaurant_site_banner(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    from app import logo_media as logo_media_svc
    from app import restaurant_site as site_svc

    tenant, key = await site_svc.site_banner_key(db, slug)
    return logo_media_svc.keyed_media_response(
        key, tenant_id=tenant.id, request=request, cache_control="public, no-cache", vary="Accept"
    )


@site_public_router.get("/{slug}/logo")
async def public_restaurant_site_logo(slug: str, request: Request, db: AsyncSession = Depends(get_db)):
    from app import logo_media as logo_media_svc
    from app import restaurant_site as site_svc

    tenant = await site_svc.site_logo_tenant(db, slug)
    return logo_media_svc.tenant_logo_response(tenant, request=request, requested_version=None)


@site_public_router.get("/{slug}/menu/{product_id}/image")
async def public_restaurant_site_menu_image(
    slug: str, product_id: UuidIdValue, request: Request, db: AsyncSession = Depends(get_db)
):
    from app import logo_media as logo_media_svc
    from app import restaurant_site as site_svc

    tenant, key = await site_svc.menu_image_key(db, slug, product_id)
    # Revalidate so a dish taken off the menu stops showing at once; 304 still skips the bytes.
    return logo_media_svc.keyed_media_response(
        key, tenant_id=tenant.id, request=request, cache_control="public, no-cache", vary="Accept"
    )


@site_public_router.post("/{slug}/order")
async def public_restaurant_site_order(
    slug: str, payload: SiteOrderBody, background: BackgroundTasks, db: AsyncSession = Depends(get_db)
):
    from app import restaurant_site as site_svc

    row = await site_svc.create_site_order(db, slug, payload)
    pay = None
    if row.payment_method == "online":
        from app import restaurant_site_pay as site_pay

        tenant0, _b0, _o0 = await site_svc._site_tenant(db, slug)
        pay = await site_pay.start(db, tenant=tenant0, order=row, email=payload.email)
    await db.commit()
    tracked = await site_svc.track_order(db, slug, row.id, verify=pay is None)
    if pay is not None:
        await db.commit()
        tracked = {**tracked, "pay_url": pay["pay_url"]}
    from app import restaurant_alerts as alerts

    tenant, _b, _o = await site_svc._site_tenant(db, slug)
    alerts.schedule(
        background, tenant, "order",
        alerts.order_info(row, tracked, name=row.customer_name, phone=payload.phone, payload=payload),
    )
    return _env(tracked, "Order received")


@site_public_router.post("/{slug}/order/{order_id}/pay")
async def public_restaurant_site_pay(slug: str, order_id: UuidIdValue, db: AsyncSession = Depends(get_db)):
    """Try the online payment again for an order still waiting for it."""
    from app import models as m
    from app import restaurant_site_pay as site_pay
    from app import restaurant_site as site_svc

    tenant, _booking, _ordering = await site_svc._site_tenant(db, slug)
    order = await db.get(m.RestaurantOrder, order_id)
    if order is None or order.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Order not found")
    pay = await site_pay.start(db, tenant=tenant, order=order, email=None)
    await db.commit()
    return _env({"pay_url": pay["pay_url"]})


@site_public_router.post("/{slug}/paystack-webhook")
async def public_restaurant_site_paystack_webhook(
    slug: str, request: Request, db: AsyncSession = Depends(get_db), x_paystack_signature: str | None = Header(default=None)
):
    from app import restaurant_site as site_svc
    from app import restaurant_site_pay as site_pay

    tenant, _booking, _ordering = await site_svc._site_tenant(db, slug, selling=False)
    result = await site_pay.handle_webhook(db, tenant, await request.body(), x_paystack_signature)
    await db.commit()
    return result


@site_public_router.get("/{slug}/table/{token}")
async def public_restaurant_site_table(slug: str, token: str, db: AsyncSession = Depends(get_db)):
    from app import restaurant_site as site_svc

    return _env(await site_svc.site_table(db, slug, token))


@site_public_router.get("/{slug}/order/{order_id}")
async def public_restaurant_site_track(slug: str, order_id: UuidIdValue, db: AsyncSession = Depends(get_db)):
    from app import restaurant_site as site_svc

    tracked = await site_svc.track_order(db, slug, order_id)
    await db.commit()  # asking Paystack may have recorded a payment
    return _env(tracked)


@site_public_router.post("/{slug}/order/{order_id}/feedback")
async def public_restaurant_site_feedback(
    slug: str, order_id: UuidIdValue, payload: SiteFeedbackBody, db: AsyncSession = Depends(get_db)
):
    from app import restaurant_extras as extras
    from app import restaurant_site as site_svc

    tenant, _booking, _ordering = await site_svc._site_tenant(db, slug, selling=False)
    await extras.site_feedback(db, tenant.id, order_id, rating=payload.rating, comment=payload.comment)
    await db.commit()
    return _env(await site_svc.track_order(db, slug, order_id), "Thank you for your feedback")


@site_public_router.post("/{slug}/book")
async def public_restaurant_site_book(
    slug: str, payload: SiteBookingBody, background: BackgroundTasks, db: AsyncSession = Depends(get_db)
):
    from app import restaurant_site as site_svc

    row = await site_svc.create_site_booking(db, slug, payload)
    await db.commit()
    from app import restaurant_alerts as alerts

    tenant, _b, _o = await site_svc._site_tenant(db, slug)
    alerts.schedule(background, tenant, "booking", alerts.booking_info(row))
    return _env(restaurant_svc.serialize_booking(row), "Booking requested")
