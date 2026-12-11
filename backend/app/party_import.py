"""Customer and supplier import from CSV or Excel: check, import all or nothing, history and undo.

Balances and loyalty points are never imported: money without a ledger entry would break receivables
and payables. Opening balances are posted in Accounting.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit as audit_svc
from app import models as m
from app.honesty import require_honest_narrative
from app.schemas import PartyCreate

MAX_ROWS = 2000
MAX_BYTES = 5 * 1024 * 1024
MAX_COLUMNS = 60

FIELDS = (
    "name", "code", "email", "phone", "address", "category", "profile_type", "status",
    "credit_limit", "payment_terms_days", "customer_group",
)
ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("name", "customer_name", "supplier_name", "company_name", "full_name"),
    "code": ("code", "customer_code", "supplier_code", "account_code"),
    "email": ("email", "e-mail", "email_address"),
    "phone": ("phone", "mobile", "tel", "telephone", "phone_number", "mobile_number", "contact_number"),
    "address": ("address", "location"),
    "category": ("category",),
    "profile_type": ("profile_type", "type"),
    "status": ("status",),
    "credit_limit": ("credit_limit",),
    "payment_terms_days": ("payment_terms_days", "payment_terms", "credit_days"),
    "customer_group": ("customer_group", "group"),
}
# Columns that hold a party id without a foreign key. test_party_import.py fails when one is missed.
LOOSE_PARTY_COLUMNS = (("gift_cards", "issued_to_party_id"), ("restaurant_orders", "party_id"))


def fields_for(kind: str) -> tuple[str, ...]:
    return FIELDS if kind == "customer" else tuple(f for f in FIELDS if f != "customer_group")


def _header(value: str) -> str:
    return re.sub(r"\s+", "_", (value or "").strip().lower())


def template(kind: str, fmt: str) -> bytes:
    headers = list(fields_for(kind))
    sample = {
        "name": "Sample Trading Ltd", "code": "C-001" if kind == "customer" else "S-001",
        "email": "accounts@example.com", "phone": "+233241234567", "address": "12 Market Road",
        "category": "Retailer", "profile_type": "registered", "status": "active",
        "credit_limit": "0", "payment_terms_days": "30", "customer_group": "",
    }
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        writer.writerow([sample[h] for h in headers])
        return buf.getvalue().encode("utf-8-sig")
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = f"{kind}s"
    sheet.append(headers)
    sheet.append([sample[h] for h in headers])
    # Text format keeps leading zeros and the + of phone numbers when people type into the sheet.
    for column in sheet.iter_cols(min_row=2, max_row=500, max_col=len(headers)):
        for cell in column:
            cell.number_format = "@"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_table(filename: str, raw: bytes) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """Headers and (sheet row number, cells) for every non-empty data row."""
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload")
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=400, detail="The file is larger than 5 MB")
    name = (filename or "").lower()
    table: list[tuple[int, list[str]]] = []
    if name.endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        from openpyxl import load_workbook

        try:
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            source = book.worksheets[0].iter_rows(values_only=True)
            for number, row in enumerate(source, start=1):
                cells = [_cell(v) for v in row[:MAX_COLUMNS]]
                if any(cells):
                    table.append((number, cells))
                if len(table) > MAX_ROWS + 1 or number > MAX_ROWS * 5:
                    break
        except Exception as exc:
            raise HTTPException(status_code=400, detail="The Excel file could not be read") from exc
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        try:
            for number, row in enumerate(csv.reader(io.StringIO(text)), start=1):
                cells = [v.strip() for v in row[:MAX_COLUMNS]]
                if any(cells):
                    table.append((number, cells))
                if len(table) > MAX_ROWS + 1:
                    break
        except csv.Error as exc:
            raise HTTPException(status_code=400, detail="The CSV file could not be read") from exc
    if len(table) < 2:
        raise HTTPException(status_code=400, detail="The file needs a header row and at least one record")
    if len(table) > MAX_ROWS + 1:
        raise HTTPException(status_code=400, detail=f"The file has more than {MAX_ROWS} records")
    return table[0][1], table[1:]


def map_columns(kind: str, headers: list[str], chosen: dict[str, str] | None) -> dict[str, int]:
    """field -> column index. An explicit choice wins; "" leaves a field out."""
    index: dict[str, int] = {}
    for position, header in enumerate(headers):
        index.setdefault(_header(header), position)
    mapping: dict[str, int] = {}
    for field in fields_for(kind):
        if chosen and field in chosen:
            wanted = _header(chosen[field])
            if not wanted:
                continue
            if wanted not in index:
                raise HTTPException(status_code=400, detail=f"There is no column called '{chosen[field]}'")
            mapping[field] = index[wanted]
            continue
        for alias in ALIASES[field]:
            if alias in index:
                mapping[field] = index[alias]
                break
    return mapping


def clean_phone(value: str, country_code: str | None) -> str:
    phone = re.sub(r"[\s\-().]", "", value)
    if phone.startswith("00"):
        return "+" + phone[2:]
    if country_code and phone.startswith("0"):
        return country_code + phone[1:]
    return phone


def _problems(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors():
        field = str(err["loc"][0]) if err["loc"] else "row"
        if field == "phone":
            out.append("phone: use the international form such as +233241234567, or give a default country code")
        else:
            out.append(f"{field}: {err['msg'].removeprefix('Value error, ')}")
    return out


async def check(
    db: AsyncSession,
    *,
    tenant_id: str,
    kind: str,
    headers: list[str],
    rows: list[tuple[int, list[str]]],
    chosen: dict[str, str] | None,
    country_code: str | None,
) -> dict:
    from app.api import _normalize_party_profile  # the rules a single add uses

    mapping = map_columns(kind, headers, chosen)
    parties = (
        await db.execute(
            select(m.Party.kind, m.Party.code, m.Party.name, m.Party.email, m.Party.phone).where(
                m.Party.tenant_id == tenant_id
            )
        )
    ).all()
    codes = {p.code.casefold() for p in parties if p.code}
    seen: dict[str, dict[str, str]] = {"name": {}, "email": {}, "phone": {}}
    for p in parties:
        if p.kind != kind:
            continue
        for key, value in (("name", p.name), ("email", p.email), ("phone", p.phone)):
            if value:
                seen[key][value.casefold()] = f"an existing {kind}"
    groups: dict[str, str] = {}
    if kind == "customer":
        for g in (
            await db.execute(
                select(m.CustomerGroup).where(
                    m.CustomerGroup.tenant_id == tenant_id, m.CustomerGroup.is_active.is_(True)
                )
            )
        ).scalars():
            groups[g.name.casefold()] = g.id
            if g.code:
                groups[g.code.casefold()] = g.id

    results = []
    file_codes: dict[str, int] = {}
    for number, cells in rows:
        values = {f: cells[i] if i < len(cells) else "" for f, i in mapping.items()}
        data: dict = {k: v for k, v in values.items() if v != "" and k != "customer_group"}
        errors: list[str] = []
        warnings: list[str] = []
        if "name" not in data:
            errors.append("name: missing" if "name" in mapping else "name: no name column was found")
        if "phone" in data:
            data["phone"] = clean_phone(data["phone"], country_code)
        for key in ("profile_type", "status"):
            if key in data:
                data[key] = data[key].lower()
        if "credit_limit" in data:
            data["credit_limit"] = data["credit_limit"].replace(",", "")
        group = values.get("customer_group", "")
        if group:
            if group.casefold() in groups:
                data["customer_group_id"] = groups[group.casefold()]
            else:
                errors.append(f"customer_group: no active group called '{group}'")
        record = None
        if "name" in data:
            try:
                record = _normalize_party_profile(PartyCreate.model_validate(data).model_dump(), kind=kind)
            except ValidationError as exc:
                errors.extend(_problems(exc))
            except HTTPException as exc:
                errors.append(str(exc.detail))
        if record:
            code = (record.get("code") or "").casefold()
            if code:
                if code in codes:
                    errors.append(f"code: '{record['code']}' is already used")
                elif code in file_codes:
                    errors.append(f"code: '{record['code']}' is also on row {file_codes[code]}")
                else:
                    file_codes[code] = number
            for key in ("name", "email", "phone"):
                value = str(record.get(key) or "").casefold()
                if not value:
                    continue
                if value in seen[key]:
                    warnings.append(f"same {key} as {seen[key][value]}")
                else:
                    seen[key][value] = f"row {number}"
        results.append({
            "row": number, "name": values.get("name", ""), "errors": errors, "warnings": warnings,
            "record": None if errors else record,
        })

    bad = sum(1 for r in results if r["errors"])
    possible = sum(1 for r in results if not r["errors"] and r["warnings"])
    return {
        "kind": kind,
        "headers": headers,
        "columns": {f: headers[i] for f, i in mapping.items()},
        "ignored_columns": [h for i, h in enumerate(headers) if h and i not in mapping.values()],
        "total": len(results),
        "with_errors": bad,
        "possible_duplicates": possible,
        "ready": len(results) - bad - possible,
        "can_import": bad == 0,
        "rows": results,
    }


def public_report(report: dict) -> dict:
    """The report without the prepared records."""
    return {**report, "rows": [{k: v for k, v in r.items() if k != "record"} for r in report["rows"]]}


def serialize_batch(batch: m.PartyImportBatch, names: dict[str, str]) -> dict:
    return {
        "id": batch.id, "kind": batch.kind, "filename": batch.filename, "status": batch.status,
        "created_count": batch.created_count, "skipped_count": batch.skipped_count,
        "created_at": batch.created_at.isoformat() if batch.created_at else None,
        "by": names.get(batch.created_by),
        "undone_at": batch.undone_at.isoformat() if batch.undone_at else None,
        "undone_by": names.get(batch.undone_by),
        "undo_reason": batch.undo_reason,
    }


async def _names(db: AsyncSession, tenant_id: str, ids: set[str | None]) -> dict[str, str]:
    wanted = [i for i in ids if i]
    if not wanted:
        return {}
    rows = await db.execute(
        select(m.User.id, m.User.full_name).where(m.User.tenant_id == tenant_id, m.User.id.in_(wanted))
    )
    return {r.id: r.full_name for r in rows}


async def list_batches(db: AsyncSession, tenant_id: str, kind: str) -> list[dict]:
    batches = (
        await db.execute(
            select(m.PartyImportBatch)
            .where(m.PartyImportBatch.tenant_id == tenant_id, m.PartyImportBatch.kind == kind)
            .order_by(m.PartyImportBatch.created_at.desc())
            .limit(50)
        )
    ).scalars().all()
    names = await _names(db, tenant_id, {b.created_by for b in batches} | {b.undone_by for b in batches})
    return [serialize_batch(b, names) for b in batches]


async def commit(
    db: AsyncSession,
    claims: dict,
    *,
    kind: str,
    filename: str,
    raw: bytes,
    chosen: dict[str, str] | None,
    country_code: str | None,
    include_duplicates: bool,
) -> dict:
    """All or nothing: any row with an error, or any failed insert, saves nothing."""
    tenant_id = claims["tenant_id"]
    headers, rows = read_table(filename, raw)
    # One import per company at a time, so two copies of one upload cannot both pass the checks.
    # Its own lock, not the company row: sales and journals lock that row and must not wait for an import.
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"party-import:{tenant_id}"})
    digest = hashlib.sha256(raw).hexdigest()
    earlier = (
        await db.execute(
            select(m.PartyImportBatch.id).where(
                m.PartyImportBatch.tenant_id == tenant_id, m.PartyImportBatch.kind == kind,
                m.PartyImportBatch.file_hash == digest, m.PartyImportBatch.status == "committed",
            ).limit(1)
        )
    ).first()
    if earlier:
        raise HTTPException(status_code=409, detail={
            "code": "IMPORT_ALREADY_DONE",
            "message": "This file has already been imported. Undo that import first, or change the file.",
        })
    report = await check(db, tenant_id=tenant_id, kind=kind, headers=headers, rows=rows,
                         chosen=chosen, country_code=country_code)
    if not report["can_import"]:
        raise HTTPException(status_code=400, detail={
            "code": "IMPORT_VALIDATION_FAILED", "message": "Fix the rows with errors before importing",
        })
    wanted = [r for r in report["rows"] if include_duplicates or not r["warnings"]]
    if not wanted:
        raise HTTPException(status_code=400, detail={
            "code": "IMPORT_NOTHING_NEW",
            "message": "Every row looks like a record you already have. Nothing was imported.",
        })
    created: list[str] = []
    try:
        for item in wanted:
            data = dict(item["record"])
            if kind == "customer":
                from app import customers as customers_svc

                party, _group = await customers_svc.create_customer(db, claims, data)
            else:
                data.pop("customer_group_id", None)
                party = m.Party(tenant_id=tenant_id, kind="supplier", **data)
                db.add(party)
                await db.flush()
            created.append(party.id)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A record clashed while saving. Nothing was imported.") from exc
    batch = m.PartyImportBatch(
        tenant_id=tenant_id, kind=kind, filename=(filename or "upload")[:200], file_hash=digest,
        status="committed", record_ids=created, created_count=len(created),
        skipped_count=report["total"] - len(created), created_by=claims["sub"],
    )
    db.add(batch)
    await db.flush()
    await audit_svc.record_event(
        db, tenant_id=tenant_id, user_id=claims["sub"],
        module="sales" if kind == "customer" else "purchasing", action="party_import_committed",
        entity="party_import", entity_id=batch.id,
        details={"kind": kind, "filename": batch.filename, "created": len(created),
                 "skipped": batch.skipped_count},
    )
    names = await _names(db, tenant_id, {batch.created_by})
    return serialize_batch(batch, names)


def party_references() -> list:
    """Every column that can point at a customer or supplier, except their own contact list."""
    columns = []
    for table in m.Base.metadata.sorted_tables:
        if table.name == "party_contacts":
            continue
        for column in table.columns:
            if any(fk.target_fullname == "parties.id" for fk in column.foreign_keys) or (
                (table.name, column.name) in LOOSE_PARTY_COLUMNS
            ):
                columns.append(column)
    return columns


async def undo(db: AsyncSession, claims: dict, *, kind: str, batch_id: str, reason: str) -> dict:
    """Delete what an import created, only when none of it has been used."""
    tenant_id = claims["tenant_id"]
    reason = require_honest_narrative(reason, label="undo reason", max_length=500)
    batch = (
        await db.execute(
            select(m.PartyImportBatch).where(
                m.PartyImportBatch.id == batch_id, m.PartyImportBatch.tenant_id == tenant_id,
                m.PartyImportBatch.kind == kind,
            ).with_for_update()
        )
    ).scalar_one_or_none()
    if not batch:
        raise HTTPException(status_code=404, detail="Import not found")
    if batch.status != "committed":
        raise HTTPException(status_code=409, detail="This import has already been undone")
    parties = (
        await db.execute(
            select(m.Party).where(m.Party.tenant_id == tenant_id, m.Party.id.in_(batch.record_ids))
        )
    ).scalars().all()
    ids = [p.id for p in parties]
    used: dict[str, set[str]] = {}
    for p in parties:
        if float(p.balance or 0) != 0:
            used.setdefault(p.id, set()).add("has a balance")
        if float(p.loyalty_points or 0) != 0:
            used.setdefault(p.id, set()).add("has loyalty points")
    if ids:
        for column in party_references():
            found = (await db.execute(select(column).where(column.in_(ids)).distinct())).scalars().all()
            for party_id in found:
                used.setdefault(party_id, set()).add(f"used in {column.table.name.replace('_', ' ')}")
    if used:
        names = {p.id: p.name for p in parties}
        raise HTTPException(status_code=409, detail={
            "code": "IMPORT_IN_USE",
            "message": f"{len(used)} of these records have been used, so the import cannot be undone. "
                       "Nothing was deleted.",
            "records": [{"name": names[i], "why": sorted(why)} for i, why in list(used.items())[:50]],
        })
    if ids:
        try:
            await db.execute(delete(m.PartyContact).where(
                m.PartyContact.tenant_id == tenant_id, m.PartyContact.party_id.in_(ids)))
            await db.execute(delete(m.Party).where(m.Party.tenant_id == tenant_id, m.Party.id.in_(ids)))
        except IntegrityError as exc:
            await db.rollback()
            raise HTTPException(status_code=409, detail="A record is in use. Nothing was deleted.") from exc
    batch.status = "undone"
    batch.undone_by = claims["sub"]
    batch.undone_at = datetime.utcnow()
    batch.undo_reason = reason
    await audit_svc.record_event(
        db, tenant_id=tenant_id, user_id=claims["sub"],
        module="sales" if kind == "customer" else "purchasing", action="party_import_undone",
        entity="party_import", entity_id=batch.id, details={"kind": kind, "deleted": len(ids), "reason": reason},
    )
    await db.flush()
    names = await _names(db, tenant_id, {batch.created_by, batch.undone_by})
    return serialize_batch(batch, names)
