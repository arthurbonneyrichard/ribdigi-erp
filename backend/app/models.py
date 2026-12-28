import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


def uid() -> str:
    return str(uuid.uuid4())


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC timestamp: ``timestamptz`` on Postgres, always an aware UTC datetime in Python.

    Accepts naive values as UTC (the rest of the schema stores naive UTC), so callers cannot mix
    the two by accident. SQLite has no zone type: it stores the UTC wall time and reads it back aware.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(timezone.utc)
        return value if dialect.name == "postgresql" else value.replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    company_name: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str] = mapped_column(String(50), default="retail")
    currency: Mapped[str] = mapped_column(String(10), default="GHS")
    tax_jurisdiction: Mapped[str] = mapped_column(String(10), default="GH")
    tax_registration_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tax_filing_period: Mapped[str] = mapped_column(String(20), default="monthly")
    status: Mapped[str] = mapped_column(String(20), default="trial")
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    # BR-2.1 / BR-20.1 company legal + contact + address book
    legal_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    registration_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    contact_person: Mapped[str | None] = mapped_column(String(150), nullable=True)
    billing_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    shipping_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Africa/Accra")
    fiscal_year_start: Mapped[str] = mapped_column(String(5), default="01-01")
    # BR-20.2 regional display preferences
    date_format: Mapped[str] = mapped_column(String(20), default="DD/MM/YYYY")
    decimal_separator: Mapped[str] = mapped_column(String(1), default=".")
    thousand_separator: Mapped[str] = mapped_column(String(1), default=",")
    time_format: Mapped[str] = mapped_column(String(5), default="24h")
    # BR-19.3 client idle auto-logout (minutes; clamped 5–480 in update_profile)
    inactivity_timeout_minutes: Mapped[int] = mapped_column(Integer, default=30)
    # Inclusive calendar date through which books are closed (BR-10.2 period close)
    books_closed_through: Mapped[date | None] = mapped_column(Date, nullable=True)
    expense_approval_threshold: Mapped[float] = mapped_column(Numeric(14, 2), default=100)
    expense_l2_threshold: Mapped[float] = mapped_column(Numeric(14, 2), default=1000)
    # Optional N-level approval matrix: {"levels": [{step, min_amount, roles, label}, ...]}
    expense_approval_matrix: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # PR role-chain matrix: {"levels": [{step, roles, label}, ...]} (no amount thresholds)
    purchase_approval_matrix: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # e.g. 2/10 net 30 → pct=2, days=10 (0 disables)
    early_pay_discount_pct: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    early_pay_discount_days: Mapped[int] = mapped_column(Integer, default=0)
    # Sales invoice numbers: {prefix}{YYYY}{NNNN} (series resets each calendar year)
    sales_invoice_number_prefix: Mapped[str] = mapped_column(String(20), default="INV")
    sales_invoice_number_next: Mapped[int] = mapped_column(Integer, default=1)
    sales_invoice_number_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # PO / GRN / quotation (and future docs): {kind: {prefix, next, year}}
    document_numbering: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Print templates: {header_text, footer_text, default_invoice_template, default_receipt_paper}
    print_branding: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # SMTP overrides: {host, port, username, password_enc, from_email, from_name, use_tls, use_ssl}
    email_settings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Twilio overrides: {account_sid, auth_token_enc, from_number}
    sms_settings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # When true, scheduled FX job refreshes this tenant's exchange rates from the live feed.
    fx_auto_refresh: Mapped[bool] = mapped_column(Boolean, default=True)
    # When true, store/warehouse stock-outs only consume batches tagged to that warehouse (no NULL fallback).
    fefo_strict_warehouse: Mapped[bool] = mapped_column(Boolean, default=False)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    grace_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trial_notices: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    onboarding_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Software-owner commercial package + term (BR-1 plan / editions)
    package_code: Mapped[str] = mapped_column(String(40), default="trial", index=True)
    subscription_term_unit: Mapped[str | None] = mapped_column(String(10), nullable=True)  # months|years
    subscription_term_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subscription_starts_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    subscription_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    package_assigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Optional override list of module keys; null → package default
    enabled_modules: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Subscription store quotas (Company == Tenant): null override/limit → package / full entitlement
    max_stores_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    store_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Offline POS auth window in hours (default 168 = 7 days, aligned with refresh-token policy).
    # Configurable 1–168; not hardcoded in the POS client.
    offline_auth_hours: Mapped[int] = mapped_column(Integer, default=168, server_default="168")
    # Per-feature say of the software owner on top of the package (app.entitlements):
    # {feature: {"effect": "grant"|"deny", "source": "owner"|"grandfathered", "package", "note", "at", "expires_at"}}
    feature_overrides: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Branch(Base):
    """Tenant branch / region for org structure and record scopes (BR-2.2 / BR-3.3)."""

    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    manager_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Department(Base):
    """Tenant department; optional branch linkage for org structure (BR-2.4 / BR-3.3)."""

    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("branches.id"), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    head_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    # Optional sign-in name for the User sign-in. Unique across every company and desk.
    username: Mapped[str | None] = mapped_column(String(60), nullable=True, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(50), default="cashier")
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("branches.id"), nullable=True, index=True)
    department_id: Mapped[str | None] = mapped_column(ForeignKey("departments.id"), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    permissions: Mapped[dict] = mapped_column(JSON, default=dict)
    # Sign-in lockout (app/auth_guard.py). Times are timezone-aware UTC. failed_login_attempts counts wrong tries in a
    # row; lockout_count is the step on the lockout ladder (15, 30, 60, 120 min), reset by a good sign-in.
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_failed_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    lockout_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    totp_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_pending_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UserStoreMembership(Base):
    """User ↔ Store assignment for store-scoped RBAC (commercial MVP).

    Privileged roles (company_admin / platform) bypass membership and see all stores.
    Other roles: when at least one active membership exists, access is limited to those
    stores; when none exist, all active stores are allowed (grandfather existing tenants).
    """

    __tablename__ = "user_store_memberships"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "store_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CustomRole(Base):
    __tablename__ = "custom_roles"
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    key: Mapped[str] = mapped_column(String(50))
    label: Mapped[str] = mapped_column(String(120))
    base_role: Mapped[str | None] = mapped_column(String(50), nullable=True)
    permissions: Mapped[dict] = mapped_column(JSON, default=dict)
    record_scope: Mapped[str] = mapped_column(String(20), default="own")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    jti: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Set when a till on this browser is opened with a passcode. Until someone signs in fully with
    # a password, the session reaches the till and Sales only (pos_lock.till_only_path_allowed).
    till_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class AuthToken(Base):
    """One-time tokens for email verification and password reset."""

    __tablename__ = "auth_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(40), index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    code: Mapped[str] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    manager_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("branches.id"), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Weekly hours: {mon:{open,close,closed}, ... sun:...}
    operating_hours: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Cash drawer: none|mock|network|browser_bridge
    drawer_mode: Mapped[str] = mapped_column(String(30), default="none")
    drawer_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drawer_port: Mapped[int] = mapped_column(Integer, default=9100)
    drawer_open_on_cash: Mapped[bool] = mapped_column(Boolean, default=True)


class Warehouse(Base):
    __tablename__ = "warehouses"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(150))
    code: Mapped[str] = mapped_column(String(50))
    # retail | bulk | cold_storage | other
    warehouse_type: Mapped[str] = mapped_column(String(32), default="retail", server_default="retail")
    manager_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    capacity: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class WarehouseStock(Base):
    """Per-warehouse quantity; product.stock_qty remains the consolidated total."""

    __tablename__ = "warehouse_stocks"
    __table_args__ = (UniqueConstraint("tenant_id", "warehouse_id", "product_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    minimum_stock: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    reorder_level: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    reorder_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)


class ProductCategory(Base):
    __tablename__ = "product_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("product_categories.id"), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    tax_rate_id: Mapped[str | None] = mapped_column(ForeignKey("tax_rates.id"), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Optional restaurant prep routing: kitchen | bar | null (retail unused)
    prep_station: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UnitOfMeasure(Base):
    __tablename__ = "units_of_measure"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(80))
    # 1 of this unit = conversion_ratio × base_unit (root when base_unit_id is null)
    base_unit_id: Mapped[str | None] = mapped_column(
        ForeignKey("units_of_measure.id"), nullable=True, index=True
    )
    conversion_ratio: Mapped[float] = mapped_column(Numeric(18, 8), default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("tenant_id", "sku"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    sku: Mapped[str] = mapped_column(String(100), index=True)
    barcode: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(100), default="General")
    category_id: Mapped[str | None] = mapped_column(ForeignKey("product_categories.id"), nullable=True, index=True)
    brand_id: Mapped[str | None] = mapped_column(ForeignKey("brands.id"), nullable=True, index=True)
    unit_id: Mapped[str | None] = mapped_column(ForeignKey("units_of_measure.id"), nullable=True, index=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cost_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    selling_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Optional physical attributes (weight kg; L/W/H cm)
    weight: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    length: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    width: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    height: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    stock_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    reorder_level: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    minimum_stock: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    tax_rate_id: Mapped[str | None] = mapped_column(ForeignKey("tax_rates.id"), nullable=True)
    tax_exempt: Mapped[bool] = mapped_column(Boolean, default=False)
    # standard | zero_rated | exempt (tax_exempt kept in sync with exempt)
    tax_supply_class: Mapped[str] = mapped_column(String(20), default="standard")
    tracks_batches: Mapped[bool] = mapped_column(Boolean, default=False)
    # Each unit has its own serial number (phones, appliances): received and sold one by one.
    tracks_serials: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Pharmacy catalog extras (unused by mart/retail/hotel UI).
    dosage_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    rx_only: Mapped[bool] = mapped_column(Boolean, default=False)
    # Wholesale MOQ in stockkeeping qty; 0 = no minimum (retail POS ignores it).
    min_order_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    # Optional restaurant prep routing; overrides category when set
    prep_station: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ProductPriceTier(Base):
    """Qty break (and optional customer-group) wholesale unit price."""

    __tablename__ = "product_price_tiers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    customer_group_id: Mapped[str | None] = mapped_column(
        ForeignKey("customer_groups.id"), nullable=True, index=True
    )
    min_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=1)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Optional season: the tier applies from valid_from through the end of valid_to's day.
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Off by default: a tier is a wholesale price unless it is explicitly shared with the retail till.
    applies_to_retail: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (UniqueConstraint("tenant_id", "sku"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(100), index=True)
    barcode: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    size: Mapped[str | None] = mapped_column(String(80), nullable=True)
    color: Mapped[str | None] = mapped_column(String(80), nullable=True)
    flavor: Mapped[str | None] = mapped_column(String(80), nullable=True)
    dosage: Mapped[str | None] = mapped_column(String(80), nullable=True)
    cost_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    selling_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    stock_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductImage(Base):
    """Gallery images for a product; one may be marked primary (synced to products.image_url)."""

    __tablename__ = "product_images"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    storage_key: Mapped[str] = mapped_column(String(500))
    content_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductBatch(Base):
    __tablename__ = "product_batches"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", "batch_number", "variant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True, index=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True)
    batch_number: Mapped[str] = mapped_column(String(80), index=True)
    manufacturing_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expiry_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StockMovement(Base):
    __tablename__ = "stock_movements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True, index=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("product_batches.id"), nullable=True, index=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True)
    movement_type: Mapped[str] = mapped_column(String(30), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    quantity_before: Mapped[float] = mapped_column(Numeric(14, 3))
    quantity_after: Mapped[float] = mapped_column(Numeric(14, 3))
    reference_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    reference_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CustomerGroup(Base):
    """Tenant customer segment with default list-price discount (BR-7.1)."""

    __tablename__ = "customer_groups"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Party(Base):
    __tablename__ = "parties"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str] = mapped_column(String(180))
    # customers: walk_in | registered; suppliers: registered | trade | manufacturer | service | other
    profile_type: Mapped[str] = mapped_column(String(32), default="registered", server_default="registered")
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", server_default="active")
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    credit_limit: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    customer_group_id: Mapped[str | None] = mapped_column(
        ForeignKey("customer_groups.id"), nullable=True, index=True
    )
    # 1 point = 1 currency unit. Earned on POS sales; spent as a loyalty tender.
    loyalty_points: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")


class PartyContact(Base):
    """Additional named contacts on a customer/supplier party (BR-6.1)."""

    __tablename__ = "party_contacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    party_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    designation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("tenant_id", "client_request_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    tx_type: Mapped[str] = mapped_column(String(30), index=True)
    reference: Mapped[str] = mapped_column(String(80), index=True)
    party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("pos_sessions.id"), nullable=True, index=True)
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(30), default="draft")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ExpenseCategory(Base):
    __tablename__ = "expense_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    budget_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    account_id: Mapped[str | None] = mapped_column(
        ForeignKey("accounts.id"), nullable=True, index=True
    )


class Expense(Base):
    __tablename__ = "expenses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    category_id: Mapped[str | None] = mapped_column(ForeignKey("expense_categories.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    expense_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    payment_method: Mapped[str] = mapped_column(String(40), default="cash")
    liquid_account_id: Mapped[str | None] = mapped_column(
        ForeignKey("accounts.id"), nullable=True, index=True
    )
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payee: Mapped[str | None] = mapped_column(String(150), nullable=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("branches.id"), nullable=True, index=True)
    department_id: Mapped[str | None] = mapped_column(
        ForeignKey("departments.id"), nullable=True, index=True
    )
    cost_centre_id: Mapped[str | None] = mapped_column(
        ForeignKey("cost_centres.id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    attachment_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_step: Mapped[int] = mapped_column(Integer, default=1)
    approval_steps_required: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ExpenseApprovalAction(Base):
    __tablename__ = "expense_approval_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    expense_id: Mapped[str] = mapped_column(ForeignKey("expenses.id"), index=True)
    step: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(20))  # approve | reject | auto_approve
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RecurringExpense(Base):
    __tablename__ = "recurring_expenses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    category_id: Mapped[str | None] = mapped_column(ForeignKey("expense_categories.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    frequency: Mapped[str] = mapped_column(String(20), default="monthly")
    payment_method: Mapped[str] = mapped_column(String(40), default="bank_transfer")
    payee: Mapped[str | None] = mapped_column(String(150), nullable=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("branches.id"), nullable=True)
    department_id: Mapped[str | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    start_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    end_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(150))
    account_type: Mapped[str] = mapped_column(String(30))
    balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    opening_balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    is_cash_account: Mapped[bool] = mapped_column(Boolean, default=False)
    is_bank_account: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    account_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    bank_branch: Mapped[str | None] = mapped_column(String(120), nullable=True)


class BankAccountConnection(Base):
    """Live bank feed link for a liquid GL account (API connector)."""

    __tablename__ = "bank_account_connections"
    __table_args__ = (UniqueConstraint("tenant_id", "account_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40), default="mock")  # mock|http_json
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    external_account_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    feed_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    credentials_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_sync: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_match_after_sync: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_lookback_days: Mapped[int] = mapped_column(Integer, default=30)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    last_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_statement_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BankStatement(Base):
    __tablename__ = "bank_statements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    statement_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    opening_balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    closing_balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|in_progress|reconciled
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BankClearingGroup(Base):
    """Groups N bank lines against M journal lines when totals match."""

    __tablename__ = "bank_clearing_groups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    statement_id: Mapped[str] = mapped_column(ForeignKey("bank_statements.id"), index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BankClearingBookLink(Base):
    __tablename__ = "bank_clearing_book_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("bank_clearing_groups.id"), index=True)
    journal_line_id: Mapped[str] = mapped_column(
        ForeignKey("journal_entry_lines.id"), unique=True, index=True
    )


class BankStatementLine(Base):
    __tablename__ = "bank_statement_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    statement_id: Mapped[str] = mapped_column(ForeignKey("bank_statements.id"), index=True)
    txn_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))  # + deposit / - withdrawal
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="unmatched")  # unmatched|matched|ignored
    matched_journal_line_id: Mapped[str | None] = mapped_column(
        ForeignKey("journal_entry_lines.id"), nullable=True, index=True
    )
    clearing_group_id: Mapped[str | None] = mapped_column(
        ForeignKey("bank_clearing_groups.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ExchangeRate(Base):
    """Foreign currency → tenant base currency (1 unit foreign = rate_to_base base)."""

    __tablename__ = "exchange_rates"
    __table_args__ = (UniqueConstraint("tenant_id", "currency_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    currency_code: Mapped[str] = mapped_column(String(10), index=True)
    rate_to_base: Mapped[float] = mapped_column(Numeric(18, 8))
    # manual | open_er_api | frankfurter | …
    source: Mapped[str] = mapped_column(String(40), default="manual")
    provider_fetched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TaxRate(Base):
    __tablename__ = "tax_rates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    rate: Mapped[float] = mapped_column(Numeric(7, 4))
    tax_type: Mapped[str] = mapped_column(String(30), default="vat")
    pricing_mode: Mapped[str] = mapped_column(String(20), default="exclusive")
    # Optional compound legs: [{code, name, rate, basis: net|compound}]
    components: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Buyer self-assesses; seller does not charge tax on the document total.
    is_reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(40), default="system", index=True)
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="unread", index=True)
    entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    preferences: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ErrorReport(Base):
    """One problem in a company's error log; repeats of it are counted on the same open row."""

    __tablename__ = "error_reports"
    __table_args__ = (
        Index("ix_error_reports_tenant_seen", "tenant_id", "last_seen_at"),
        Index("ix_error_reports_tenant_fingerprint", "tenant_id", "fingerprint"),
        Index("ix_error_reports_tenant_reference", "tenant_id", "reference"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"))
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(10))
    category: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(120))
    message: Mapped[str] = mapped_column(String(600), default="")
    module: Mapped[str] = mapped_column(String(40), default="")
    method: Mapped[str] = mapped_column(String(8), default="")
    path: Mapped[str] = mapped_column(String(300), default="")
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    diagnostic: Mapped[str | None] = mapped_column(String(200), nullable=True)
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class AuditLog(Base):
    """Append-only activity log with optional hash chaining for tamper evidence."""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    module: Mapped[str] = mapped_column(String(40), default="system", index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity: Mapped[str] = mapped_column(String(100), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    integrity_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class AuditColdArchive(Base):
    """Checksummed JSONL cold-archive manifest for aged audit rows (BR-17.2)."""

    __tablename__ = "audit_cold_archives"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    storage_key: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    from_created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    to_created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    byte_size: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseRequest(Base):
    __tablename__ = "purchase_requests"
    __table_args__ = (UniqueConstraint("tenant_id", "request_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    request_number: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft")
    # draft -> pending -> approved | rejected -> converted
    preferred_supplier_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True)
    required_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    rejected_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_step: Mapped[int] = mapped_column(Integer, default=1)
    approval_steps_required: Mapped[int] = mapped_column(Integer, default=1)
    converted_po_id: Mapped[str | None] = mapped_column(ForeignKey("purchase_orders.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseRequestApprovalAction(Base):
    __tablename__ = "purchase_request_approval_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    purchase_request_id: Mapped[str] = mapped_column(ForeignKey("purchase_requests.id"), index=True)
    step: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(20))  # approve | reject
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseRequestItem(Base):
    __tablename__ = "purchase_request_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    purchase_request_id: Mapped[str] = mapped_column(ForeignKey("purchase_requests.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "po_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    po_number: Mapped[str] = mapped_column(String(50), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="draft")
    # draft -> sent -> partially_received -> received | cancelled
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paid_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    due_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    emailed_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    revision_no: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    purchase_order_id: Mapped[str] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    received_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    unit_id: Mapped[str | None] = mapped_column(ForeignKey("units_of_measure.id"), nullable=True, index=True)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class PurchaseOrderAmendment(Base):
    __tablename__ = "purchase_order_amendments"
    __table_args__ = (UniqueConstraint("purchase_order_id", "revision_no"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    purchase_order_id: Mapped[str] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    revision_no: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    changes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    notified_supplier: Mapped[bool] = mapped_column(Boolean, default=False)
    emailed_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"
    __table_args__ = (UniqueConstraint("tenant_id", "grn_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    grn_number: Mapped[str] = mapped_column(String(50), index=True)
    purchase_order_id: Mapped[str] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="posted")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GoodsReceiptItem(Base):
    __tablename__ = "goods_receipt_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    goods_receipt_id: Mapped[str] = mapped_column(ForeignKey("goods_receipts.id"), index=True)
    po_item_id: Mapped[str] = mapped_column(ForeignKey("purchase_order_items.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    unit_id: Mapped[str | None] = mapped_column(ForeignKey("units_of_measure.id"), nullable=True, index=True)
    received_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    accepted_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    rejected_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class SalesInvoice(Base):
    __tablename__ = "sales_invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "invoice_number"),)

    # Reporting tag for the revenue and cost-of-sales lines; never changes the amounts.
    cost_centre_id: Mapped[str | None] = mapped_column(ForeignKey("cost_centres.id"), nullable=True)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(50), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft")
    # draft -> posted/sent/partial/overdue/paid | cancelled
    # posted = approved/open; sent = emailed while unpaid; overdue = past due with balance
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Memo tax under reverse charge (not charged to customer / not seller output).
    reverse_charge_tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Header override: force reverse-charge memo for all lines (purchase parity).
    is_reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_type: Mapped[str] = mapped_column(String(16), default="fixed")
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paid_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Document currency; exchange_rate converts 1 doc unit → base (locked at create).
    currency: Mapped[str] = mapped_column(String(10), default="")
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), default=1)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    due_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    quotation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    sales_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    coupon_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    sales_channel: Mapped[str] = mapped_column(String(20), default="retail")
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    emailed_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Hybrid DBs (other-tree migrate) may already have this NOT NULL without a default.
    credit_limit_overridden: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )


class SalesInvoiceItem(Base):
    __tablename__ = "sales_invoice_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sales_invoice_id: Mapped[str] = mapped_column(ForeignKey("sales_invoices.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_id: Mapped[str | None] = mapped_column(ForeignKey("units_of_measure.id"), nullable=True, index=True)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    tax_supply_class: Mapped[str] = mapped_column(String(20), default="standard")
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_type: Mapped[str] = mapped_column(String(16), default="fixed")
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    line_subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    is_reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False)
    tax_components: Mapped[list | None] = mapped_column(JSON, nullable=True)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class CustomerPayment(Base):
    __tablename__ = "customer_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "payment_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    payment_number: Mapped[str] = mapped_column(String(50), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    sales_invoice_id: Mapped[str | None] = mapped_column(ForeignKey("sales_invoices.id"), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    payment_method: Mapped[str] = mapped_column(String(40), default="cash")
    early_payment_discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    currency: Mapped[str] = mapped_column(String(10), default="")
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), default=1)
    fx_gain_loss: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    liquid_account_id: Mapped[str | None] = mapped_column(
        ForeignKey("accounts.id"), nullable=True, index=True
    )
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SupplierPayment(Base):
    __tablename__ = "supplier_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "payment_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    payment_number: Mapped[str] = mapped_column(String(50), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    purchase_order_id: Mapped[str | None] = mapped_column(ForeignKey("purchase_orders.id"), nullable=True)
    purchase_invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("purchase_invoices.id"), nullable=True, index=True
    )
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    payment_method: Mapped[str] = mapped_column(String(40), default="bank_transfer")
    early_payment_discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    currency: Mapped[str] = mapped_column(String(10), default="")
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), default=1)
    fx_gain_loss: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    liquid_account_id: Mapped[str | None] = mapped_column(
        ForeignKey("accounts.id"), nullable=True, index=True
    )
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Cheque(Base):
    """Customer (received) or supplier (issued) cheque lifecycle."""

    __tablename__ = "cheques"
    __table_args__ = (UniqueConstraint("tenant_id", "cheque_number", "direction"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    # received (customer) | issued (supplier/expense)
    direction: Mapped[str] = mapped_column(String(20), index=True)
    # pending -> deposited (received) -> cleared | bounced | cancelled
    # pending -> cleared | bounced | cancelled (issued)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    cheque_number: Mapped[str] = mapped_column(String(50), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cheque_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    customer_payment_id: Mapped[str | None] = mapped_column(
        ForeignKey("customer_payments.id"), nullable=True, index=True
    )
    supplier_payment_id: Mapped[str | None] = mapped_column(
        ForeignKey("supplier_payments.id"), nullable=True, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    deposited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    bounced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PosSession(Base):
    """Cashier shift / POS session with cash reconciliation."""

    __tablename__ = "pos_sessions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "session_number"),
        # One open shift per cashier (two start-up requests used to open two).
        Index(
            "uq_pos_sessions_one_open_per_user",
            "tenant_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
            sqlite_where=text("status = 'open'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    session_number: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    opening_cash: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    expected_cash: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    actual_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    cash_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cash_in: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cash_out: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    card_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    other_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    sale_count: Mapped[int] = mapped_column(Integer, default=0)
    variance: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PosCashMovement(Base):
    """Cash in / cash out against an open POS shift (drops, pickups, paid-outs)."""

    __tablename__ = "pos_cash_movements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("pos_sessions.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    movement_type: Mapped[str] = mapped_column(String(20), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PosPayment(Base):
    """Tender line for a POS sale (supports split payments)."""

    __tablename__ = "pos_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sale_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"), index=True)
    payment_method: Mapped[str] = mapped_column(String(40), default="cash")
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    liquid_account_id: Mapped[str | None] = mapped_column(
        ForeignKey("accounts.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PosDevice(Base):
    """POS terminal last-seen heartbeat (application monitoring; not OS MDM)."""

    __tablename__ = "pos_devices"
    __table_args__ = (UniqueConstraint("tenant_id", "device_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    app_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pending_queue_count: Mapped[int] = mapped_column(Integer, default=0)
    offline_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    # Last POS selling pill: True while the cashier's browser is online.
    selling_online: Mapped[bool] = mapped_column(Boolean, default=True)
    # Set when selling_online flips to false; cleared on the next online heartbeat.
    offline_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OfflineGrant(Base):
    """Server-issued, device-bound offline POS authorization.

    Sales created on the device between ``issued_at`` and ``valid_until`` (or
    ``revoked_at`` when earlier) may sync later. Expiry blocks new offline sales
    on the device; it never invalidates sales recorded inside the window.
    """

    __tablename__ = "offline_grants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(40), nullable=True)
    allowed_actions: Mapped[list | None] = mapped_column(JSON, nullable=True)
    can_override_allocation: Mapped[bool] = mapped_column(Boolean, default=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    valid_until: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OfflineStockAllocation(Base):
    """Per-device stock slice for offline selling under one grant."""

    __tablename__ = "offline_stock_allocations"
    __table_args__ = (UniqueConstraint("grant_id", "product_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey("offline_grants.id"), index=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    allocated_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    sold_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OfflineSyncEvent(Base):
    """Audit trail for offline POS sync (created_at, user, device, result, conflict).

    Does not hold funds. Payment rows on the sale remain details-only.
    """

    __tablename__ = "offline_sync_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    sale_id: Mapped[str | None] = mapped_column(ForeignKey("transactions.id"), nullable=True, index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    offline_created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    result: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    conflict_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class JournalEntry(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (UniqueConstraint("tenant_id", "entry_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    entry_number: Mapped[str] = mapped_column(String(50), index=True)
    entry_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    total_debit: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_credit: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="posted")
    attachment_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class JournalEntryLine(Base):
    __tablename__ = "journal_entry_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    journal_entry_id: Mapped[str] = mapped_column(ForeignKey("journal_entries.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    debit: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    credit: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional tag for cost/profit-centre reporting. Never changes the books themselves.
    cost_centre_id: Mapped[str | None] = mapped_column(ForeignKey("cost_centres.id"), nullable=True, index=True)


class CostCentre(Base):
    """A part of the business whose income and costs are reported on their own."""

    __tablename__ = "cost_centres"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(10), default="cost")  # cost | profit
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AccountBudget(Base):
    """A year's monthly budget for one income/expense account, optionally for one cost centre.
    No cost centre means the whole company."""

    __tablename__ = "account_budgets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    year: Mapped[int] = mapped_column(Integer, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    cost_centre_id: Mapped[str | None] = mapped_column(ForeignKey("cost_centres.id"), nullable=True, index=True)
    monthly: Mapped[list] = mapped_column(JSON, default=list)  # 12 amounts, January first
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CashTransfer(Base):
    """Cash/bank movement: transfer between liquid accounts, or deposit/withdrawal (BR-10.3)."""

    __tablename__ = "cash_transfers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="transfer")  # transfer|deposit|withdrawal
    from_account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), nullable=True, index=True)
    to_account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), nullable=True, index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(ForeignKey("journal_entries.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StockTransfer(Base):
    __tablename__ = "stock_transfers"
    __table_args__ = (UniqueConstraint("tenant_id", "transfer_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    transfer_number: Mapped[str] = mapped_column(String(50), index=True)
    from_store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    to_store_id: Mapped[str] = mapped_column(ForeignKey("stores.id"), index=True)
    from_warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    to_warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Dual approval: step 1 source manager → step 2 dest manager (BR-13.2)
    approval_step: Mapped[int] = mapped_column(Integer, default=0)
    approval_steps_required: Mapped[int] = mapped_column(Integer, default=2)
    source_approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dest_approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    dest_approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rejected_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    shipped_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    received_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StockTransferItem(Base):
    __tablename__ = "stock_transfer_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    transfer_id: Mapped[str] = mapped_column(ForeignKey("stock_transfers.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    shipped_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    received_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)


class StockCount(Base):
    """Physical inventory count session for a warehouse."""

    __tablename__ = "stock_counts"
    __table_args__ = (UniqueConstraint("tenant_id", "count_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    count_number: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    completed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StockCountItem(Base):
    __tablename__ = "stock_count_items"
    __table_args__ = (UniqueConstraint("tenant_id", "stock_count_id", "product_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    stock_count_id: Mapped[str] = mapped_column(ForeignKey("stock_counts.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    expected_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    counted_qty: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)



class BackupJob(Base):
    __tablename__ = "backup_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    filename: Mapped[str] = mapped_column(String(255), default="")
    storage_path: Mapped[str] = mapped_column(Text, default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    checksum_sha256: Mapped[str] = mapped_column(String(64), default="")
    encrypted: Mapped[bool] = mapped_column(Boolean, default=True)
    record_counts: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BackupSettings(Base):
    __tablename__ = "backup_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), unique=True, index=True)
    # Daily backups are on unless the company admin turns them off.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    frequency: Mapped[str] = mapped_column(String(20), default="daily")
    retention_count: Mapped[int] = mapped_column(Integer, default=30)
    hour_utc: Mapped[int] = mapped_column(Integer, default=2)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReportSchedule(Base):
    """Tenant-configured scheduled report email delivery."""

    __tablename__ = "report_schedules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    report_type: Mapped[str] = mapped_column(String(60), index=True)
    format: Mapped[str] = mapped_column(String(10), default="xlsx")
    frequency: Mapped[str] = mapped_column(String(20), default="daily")
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0=Mon .. 6=Sun for weekly
    hour_utc: Mapped[int] = mapped_column(Integer, default=6)
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TwoFactorBackupCode(Base):
    __tablename__ = "two_factor_backup_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(128), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WebAuthnCredential(Base):
    __tablename__ = "webauthn_credentials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    credential_id: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    public_key: Mapped[str] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    transports: Mapped[list | None] = mapped_column(JSON, nullable=True)
    device_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    backed_up: Mapped[bool] = mapped_column(Boolean, default=False)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class WebAuthnChallenge(Base):
    __tablename__ = "webauthn_challenges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(20), index=True)
    challenge: Mapped[str] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesQuotation(Base):
    __tablename__ = "sales_quotations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "quotation_number"),
        UniqueConstraint("tenant_id", "client_request_id", name="uq_sales_quotations_tenant_client_request"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    quotation_number: Mapped[str] = mapped_column(String(50), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_type: Mapped[str] = mapped_column(String(16), default="fixed")
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    converted_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    converted_invoice_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    emailed_to: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sales_channel: Mapped[str] = mapped_column(String(20), default="wholesale")
    client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesQuotationItem(Base):
    __tablename__ = "sales_quotation_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    quotation_id: Mapped[str] = mapped_column(ForeignKey("sales_quotations.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_id: Mapped[str | None] = mapped_column(ForeignKey("units_of_measure.id"), nullable=True, index=True)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_type: Mapped[str] = mapped_column(String(16), default="fixed")
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class SalesOrder(Base):
    __tablename__ = "sales_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_number: Mapped[str] = mapped_column(String(50), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    quotation_id: Mapped[str | None] = mapped_column(ForeignKey("sales_quotations.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    delivery_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_type: Mapped[str] = mapped_column(String(16), default="fixed")
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    converted_invoice_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    processing_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_note_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    sales_channel: Mapped[str] = mapped_column(String(20), default="wholesale")
    # Who is taking the goods out, shown on the delivery note.
    driver_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    vehicle_number: Mapped[str | None] = mapped_column(String(30), nullable=True)
    dispatch_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Proof of delivery: who signed for the goods. Recorded once, after delivery.
    pod_received_by: Mapped[str | None] = mapped_column(String(150), nullable=True)
    pod_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    pod_recorded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StockReservation(Base):
    """Soft allocation against warehouse stock for confirmed sales orders."""

    __tablename__ = "stock_reservations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sales_order_id: Mapped[str] = mapped_column(ForeignKey("sales_orders.id"), index=True)
    sales_order_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("sales_order_items.id"), nullable=True, index=True
    )
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # active | released | consumed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SalesOrderItem(Base):
    __tablename__ = "sales_order_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sales_order_id: Mapped[str] = mapped_column(ForeignKey("sales_orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    qty_fulfilled: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    unit_id: Mapped[str | None] = mapped_column(ForeignKey("units_of_measure.id"), nullable=True, index=True)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_type: Mapped[str] = mapped_column(String(16), default="fixed")
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class SalesReturn(Base):
    __tablename__ = "sales_returns"
    __table_args__ = (
        UniqueConstraint("tenant_id", "return_number"),
        UniqueConstraint("tenant_id", "credit_note_number", name="uq_sales_returns_tenant_credit_note"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    return_number: Mapped[str] = mapped_column(String(50), index=True)
    # A return comes from a sales invoice, or from a till receipt (transaction_id);
    # a walk-in till receipt has no customer.
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    sales_invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("sales_invoices.id"), nullable=True, index=True
    )
    transaction_id: Mapped[str | None] = mapped_column(
        ForeignKey("transactions.id"), nullable=True, index=True
    )
    session_id: Mapped[str | None] = mapped_column(ForeignKey("pos_sessions.id"), nullable=True, index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # draft -> posted | cancelled
    reason: Mapped[str] = mapped_column(String(80), default="other")
    restock: Mapped[bool] = mapped_column(Boolean, default=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    credit_note_number: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    settlement_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # adjust = leave as customer credit; refund = cash/bank payout for excess over open AR
    refund_payment_method: Mapped[str | None] = mapped_column(String(30), nullable=True)
    refund_liquid_account_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    refunded_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesReturnItem(Base):
    __tablename__ = "sales_return_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sales_return_id: Mapped[str] = mapped_column(ForeignKey("sales_returns.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    condition: Mapped[str] = mapped_column(String(40), default="sellable")


class PurchaseReturn(Base):
    __tablename__ = "purchase_returns"
    __table_args__ = (
        UniqueConstraint("tenant_id", "return_number"),
        UniqueConstraint("tenant_id", "debit_note_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    return_number: Mapped[str] = mapped_column(String(50), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    purchase_order_id: Mapped[str] = mapped_column(ForeignKey("purchase_orders.id"), index=True)
    goods_receipt_id: Mapped[str] = mapped_column(ForeignKey("goods_receipts.id"), index=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # draft -> posted | cancelled
    reason: Mapped[str] = mapped_column(String(80), default="other")
    debit_note_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseReturnItem(Base):
    __tablename__ = "purchase_return_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    purchase_return_id: Mapped[str] = mapped_column(ForeignKey("purchase_returns.id"), index=True)
    goods_receipt_item_id: Mapped[str] = mapped_column(ForeignKey("goods_receipt_items.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class PurchaseInvoice(Base):
    __tablename__ = "purchase_invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "invoice_number"),)

    # Reporting tag on the stock-bought (inventory) line; shown as "purchases" in a centre's summary.
    cost_centre_id: Mapped[str | None] = mapped_column(ForeignKey("cost_centres.id"), nullable=True)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(50), index=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    purchase_order_id: Mapped[str | None] = mapped_column(ForeignKey("purchase_orders.id"), nullable=True, index=True)
    goods_receipt_id: Mapped[str | None] = mapped_column(ForeignKey("goods_receipts.id"), nullable=True, index=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True, index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    supplier_invoice_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # draft -> unpaid -> partial/paid | cancelled; overdue derived when past due
    invoice_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    due_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Buyer self-assessed VAT (not charged by supplier / not in AP total).
    reverse_charge_tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    is_reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paid_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    currency: Mapped[str] = mapped_column(String(10), default="")
    exchange_rate: Mapped[float] = mapped_column(Numeric(18, 8), default=1)
    # True when approve posted AP (manual invoices). False when GRN already recognized AP.
    ap_posted: Mapped[bool] = mapped_column(Boolean, default=False)
    attachment_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PurchaseInvoiceItem(Base):
    __tablename__ = "purchase_invoice_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    purchase_invoice_id: Mapped[str] = mapped_column(ForeignKey("purchase_invoices.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    line_no: Mapped[int] = mapped_column(Integer, default=0)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_rate: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_components: Mapped[list | None] = mapped_column(JSON, nullable=True)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class ApiKey(Base):
    """Tenant integration API keys (BR-18.1). Secret stored hashed only."""

    __tablename__ = "api_keys"
    __table_args__ = (UniqueConstraint("tenant_id", "key_prefix"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    key_prefix: Mapped[str] = mapped_column(String(24), index=True)
    key_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    permissions: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    request_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WebhookEndpoint(Base):
    """Outbound webhook subscription (BR-18.6)."""

    __tablename__ = "webhook_endpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    events: Mapped[list] = mapped_column(JSON, default=list)
    secret_enc: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_delivery_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failure_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WebhookDelivery(Base):
    """Delivery attempt log for webhook fan-out."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    webhook_id: Mapped[str] = mapped_column(ForeignKey("webhook_endpoints.id"), index=True)
    event: Mapped[str] = mapped_column(String(80), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AiQuery(Base):
    """Tenant-scoped AI interaction log (no raw prompts / secrets)."""

    __tablename__ = "ai_queries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    endpoint: Mapped[str] = mapped_column(String(40), index=True)  # chat | insights | status
    status: Mapped[str] = mapped_column(String(40), index=True)
    prompt_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    prompt_preview: Mapped[str | None] = mapped_column(String(120), nullable=True)
    message_length: Mapped[int] = mapped_column(Integer, default=0)
    blocked_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    insight_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class AiSecurityAlert(Base):
    """Rule-based AI Security Monitor alerts (BR-21.10)."""

    __tablename__ = "ai_security_alerts"
    __table_args__ = (UniqueConstraint("tenant_id", "fingerprint"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(60), index=True)
    risk_score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(255))
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class AiReportTemplate(Base):
    """Saved NL/structured intents for AI report generator (BR-21.7)."""

    __tablename__ = "ai_report_templates"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    prompt: Mapped[str] = mapped_column(Text)
    report_type: Mapped[str] = mapped_column(String(60), index=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    format: Mapped[str] = mapped_column(String(10), default="csv")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelRoom(Base):
    """Guest room inventory for the Hotel module."""

    __tablename__ = "hotel_rooms"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    room_type: Mapped[str] = mapped_column(String(40), default="standard")
    floor: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bed_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_occupancy: Mapped[int] = mapped_column(Integer, default=2)
    rate_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    weekend_rate: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    extra_person_charge: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    amenities: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="available", index=True)
    housekeeping_status: Mapped[str] = mapped_column(
        String(20), default="clean", server_default="clean", index=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelGuest(Base):
    """Hotel guest profile (separate from retail customers for MVP)."""

    __tablename__ = "hotel_guests"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(150))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    nationality: Mapped[str | None] = mapped_column(String(80), nullable=True)
    id_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    id_document: Mapped[str | None] = mapped_column(String(80), nullable=True)
    emergency_contact: Mapped[str | None] = mapped_column(String(200), nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    preferences: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    consent_marketing: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    travel_agent: Mapped[str | None] = mapped_column(String(150), nullable=True)
    loyalty_tier: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelSettings(Base):
    """Per-tenant hotel property defaults (times, fees, tax)."""

    __tablename__ = "hotel_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), unique=True, index=True)
    property_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    check_in_time: Mapped[str] = mapped_column(String(8), default="14:00", server_default="14:00")
    check_out_time: Mapped[str] = mapped_column(String(8), default="11:00", server_default="11:00")
    cancellation_hours: Mapped[int] = mapped_column(Integer, default=24, server_default="24")
    no_show_fee_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=100)
    early_checkin_fee: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    late_checkout_fee: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    room_rates_include_tax: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    service_charge_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelReservationGroup(Base):
    """Multi-room / group / corporate reservation header."""

    __tablename__ = "hotel_reservation_groups"
    __table_args__ = (UniqueConstraint("tenant_id", "group_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    group_number: Mapped[str] = mapped_column(String(40), index=True)
    guest_id: Mapped[str] = mapped_column(ForeignKey("hotel_guests.id"), index=True)
    name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    booking_source: Mapped[str] = mapped_column(String(40), default="corporate", server_default="corporate")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelReservation(Base):
    """Room reservation with check-in / check-out lifecycle."""

    __tablename__ = "hotel_reservations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    reservation_number: Mapped[str] = mapped_column(String(40), index=True)
    room_id: Mapped[str] = mapped_column(ForeignKey("hotel_rooms.id"), index=True)
    guest_id: Mapped[str] = mapped_column(ForeignKey("hotel_guests.id"), index=True)
    check_in_date: Mapped[date] = mapped_column(Date, index=True)
    check_out_date: Mapped[date] = mapped_column(Date, index=True)
    adults: Mapped[int] = mapped_column(Integer, default=1)
    children: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="booked", index=True)
    booking_source: Mapped[str] = mapped_column(String(40), default="direct", server_default="direct")
    special_requests: Mapped[str | None] = mapped_column(Text, nullable=True)
    nightly_rate: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    deposit_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    deposit_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    checked_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    no_show_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    group_id: Mapped[str | None] = mapped_column(
        ForeignKey("hotel_reservation_groups.id"), nullable=True, index=True
    )
    rate_plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    discount_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0, server_default="0")
    discount_authorized_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # City ledger: the company that pays this stay. Its invoice goes to that customer, not the guest.
    bill_to_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    # A stay that came in from a booking site's calendar (iCal), and its event id there.
    channel_feed_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    channel_uid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelFolio(Base):
    """Guest folio opened at check-in (Payment Model 1 — record only)."""

    __tablename__ = "hotel_folios"
    __table_args__ = (UniqueConstraint("tenant_id", "folio_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    reservation_id: Mapped[str] = mapped_column(ForeignKey("hotel_reservations.id"), index=True)
    guest_id: Mapped[str] = mapped_column(ForeignKey("hotel_guests.id"), index=True)
    folio_number: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    sales_invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("sales_invoices.id"), nullable=True, index=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelChannelFeed(Base):
    """One room's calendar link with a booking site (Booking.com, Expedia, Airbnb) over iCal.

    We publish our bookings at `export_token` so the site closes those dates, and read the
    site's calendar at `import_url` so its bookings close the room here.
    """

    __tablename__ = "hotel_channel_feeds"
    __table_args__ = (UniqueConstraint("export_token", name="uq_hotel_channel_feeds_export_token"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    room_id: Mapped[str] = mapped_column(ForeignKey("hotel_rooms.id"), index=True)
    channel: Mapped[str] = mapped_column(String(30), default="other")
    import_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    export_token: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelFolioCharge(Base):
    """Posted folio charge — never silently deleted once posted."""

    __tablename__ = "hotel_folio_charges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    folio_id: Mapped[str] = mapped_column(ForeignKey("hotel_folios.id"), index=True)
    charge_type: Mapped[str] = mapped_column(String(40), default="room", index=True)
    description: Mapped[str] = mapped_column(String(255))
    quantity: Mapped[float] = mapped_column(Numeric(14, 2), default=1)
    unit_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    is_void: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    void_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelFolioPayment(Base):
    """Payment information recorded on a folio (not a payment gateway)."""

    __tablename__ = "hotel_folio_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    folio_id: Mapped[str] = mapped_column(ForeignKey("hotel_folios.id"), index=True)
    method: Mapped[str] = mapped_column(String(20), default="cash")
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    refund_of_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelHousekeepingTask(Base):
    """Housekeeping task for a room."""

    __tablename__ = "hotel_housekeeping_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    room_id: Mapped[str] = mapped_column(ForeignKey("hotel_rooms.id"), index=True)
    task_type: Mapped[str] = mapped_column(String(40), default="cleaning")
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    assigned_to: Mapped[str | None] = mapped_column(String(150), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelMaintenanceTicket(Base):
    """Maintenance / out-of-order ticket for a room."""

    __tablename__ = "hotel_maintenance_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    room_id: Mapped[str] = mapped_column(ForeignKey("hotel_rooms.id"), index=True)
    title: Mapped[str] = mapped_column(String(150))
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    block_room: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    ooo_starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ooo_ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    assigned_to: Mapped[str | None] = mapped_column(String(150), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelService(Base):
    """Billable hotel extras (restaurant, laundry, transport, spa) posted to folios."""

    __tablename__ = "hotel_services"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    category: Mapped[str] = mapped_column(String(40), default="extra", index=True)
    unit_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_percent: Mapped[float] = mapped_column(Numeric(7, 4), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelRatePlan(Base):
    """Configurable room rate plan (seasonal / weekday / promotional)."""

    __tablename__ = "hotel_rate_plans"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    room_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    weekday_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    weekend_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    min_nights: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelGuestRequest(Base):
    """Front-desk guest request (wake-up, service, note)."""

    __tablename__ = "hotel_guest_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    reservation_id: Mapped[str | None] = mapped_column(
        ForeignKey("hotel_reservations.id"), nullable=True, index=True
    )
    room_id: Mapped[str | None] = mapped_column(ForeignKey("hotel_rooms.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(40), default="service", index=True)
    title: Mapped[str] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelLostFound(Base):
    """Lost-and-found / room damage record."""

    __tablename__ = "hotel_lost_found"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    room_id: Mapped[str | None] = mapped_column(ForeignKey("hotel_rooms.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), default="lost", index=True)
    description: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelCashierShift(Base):
    """Cashier shift open/close — payment information totals only."""

    __tablename__ = "hotel_cashier_shifts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    opened_by: Mapped[str] = mapped_column(String(36), index=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    opening_float: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    closed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closing_float: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    payments_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cash_total: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)


class HotelNightAudit(Base):
    """End-of-day snapshot and business-date close."""

    __tablename__ = "hotel_night_audits"
    __table_args__ = (UniqueConstraint("tenant_id", "business_date"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    business_date: Mapped[date] = mapped_column(Date, index=True)
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelEvent(Base):
    """Banquet / event booking. Optional room_id blocks that room for the dates."""

    __tablename__ = "hotel_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    title: Mapped[str] = mapped_column(String(150))
    space_name: Mapped[str] = mapped_column(String(120))
    starts_on: Mapped[date] = mapped_column(Date, index=True)
    ends_on: Mapped[date] = mapped_column(Date, index=True)
    expected_guests: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    status: Mapped[str] = mapped_column(String(20), default="inquiry", index=True)
    room_id: Mapped[str | None] = mapped_column(ForeignKey("hotel_rooms.id"), nullable=True, index=True)
    guest_id: Mapped[str | None] = mapped_column(ForeignKey("hotel_guests.id"), nullable=True, index=True)
    deposit_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgTradeScheme(Base):
    """Trade promotion / scheme for FMCG distributors (percent, fixed, BXGY)."""

    __tablename__ = "fmcg_trade_schemes"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    scheme_type: Mapped[str] = mapped_column(String(20), default="percent")
    value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    buy_qty: Mapped[int] = mapped_column(Integer, default=0)
    get_qty: Mapped[int] = mapped_column(Integer, default=0)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    category_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Promotion controls: approval, budget, limits (migration 0217f).
    status: Mapped[str] = mapped_column(String(20), default="approved", server_default="approved", index=True)
    budget: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_qty: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgSchemeTarget(Base):
    """Who a promotion is for. A scheme with no targets is open to every outlet."""

    __tablename__ = "fmcg_scheme_targets"
    __table_args__ = (UniqueConstraint("tenant_id", "scheme_id", "kind", "ref_id", name="uq_fmcg_scheme_target"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    scheme_id: Mapped[str] = mapped_column(ForeignKey("fmcg_trade_schemes.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    ref_id: Mapped[str] = mapped_column(String(36), index=True)


class FmcgRoute(Base):
    """Distribution / van sales route for FMCG field ops."""

    __tablename__ = "fmcg_routes"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    driver_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    vehicle: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgRouteStop(Base):
    """Ordered customer stop on an FMCG distribution route."""

    __tablename__ = "fmcg_route_stops"
    __table_args__ = (UniqueConstraint("tenant_id", "route_id", "customer_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("fmcg_routes.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=1)
    visit_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    delivery_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fail_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgDispatch(Base):
    """Daily dispatch note for an FMCG delivery route."""

    __tablename__ = "fmcg_dispatches"
    __table_args__ = (UniqueConstraint("tenant_id", "dispatch_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("fmcg_routes.id"), index=True)
    dispatch_number: Mapped[str] = mapped_column(String(40), index=True)
    dispatch_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    driver_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    vehicle: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expected_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    counted_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    vehicle_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_vehicles.id"), nullable=True, index=True)


class FmcgTerritory(Base):
    """A sales area: a set of routes and the reps who work it."""

    __tablename__ = "fmcg_territories"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_fmcg_territory_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Visits each rep should make in a working day (0 = no target).
    daily_visit_target: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgTerritoryRoute(Base):
    __tablename__ = "fmcg_territory_routes"
    # A route belongs to one territory.
    __table_args__ = (UniqueConstraint("tenant_id", "route_id", name="uq_fmcg_territory_route"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    territory_id: Mapped[str] = mapped_column(ForeignKey("fmcg_territories.id"), index=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("fmcg_routes.id"), index=True)


class FmcgTerritoryRep(Base):
    __tablename__ = "fmcg_territory_reps"
    __table_args__ = (UniqueConstraint("territory_id", "user_id", name="uq_fmcg_territory_rep"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    territory_id: Mapped[str] = mapped_column(ForeignKey("fmcg_territories.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)


class FmcgVisit(Base):
    """A rep's call at an outlet, with where their phone was at check-in and check-out."""

    __tablename__ = "fmcg_visits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    outlet_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    route_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    territory_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    in_latitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    in_longitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    in_accuracy_m: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    # Metres from the outlet's saved location at check-in (NULL when either is unknown).
    distance_m: Mapped[float | None] = mapped_column(Numeric(10, 1), nullable=True)
    checked_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    out_latitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    out_longitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    out_accuracy_m: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    # order | no_order | closed | not_found
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    no_order_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Why a manager should look: far, rough_gps, no_gps, outlet_unmapped.
    flags: Mapped[list | None] = mapped_column(JSON, nullable=True)
    set_outlet_location: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    device: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgCustomerAssignment(Base):
    """Customer → route / salesperson assignment for FMCG distribution."""

    __tablename__ = "fmcg_customer_assignments"
    __table_args__ = (UniqueConstraint("tenant_id", "customer_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    route_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_routes.id"), nullable=True, index=True)
    salesperson_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PrintAgent(Base):
    """Paired till-side print agent (secret stored hashed; never returned after pair)."""

    __tablename__ = "print_agents"
    __table_args__ = (UniqueConstraint("tenant_id", "label", "store_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    label: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    pairing_code_hash: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    pairing_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Printer(Base):
    """Tenant printer destination (browser dialog, paired agent, or allowlisted network)."""

    __tablename__ = "printers"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("print_agents.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    # browser_dialog | print_agent | network
    connection_type: Mapped[str] = mapped_column(String(30), default="browser_dialog")
    paper: Mapped[str] = mapped_column(String(20), default="80mm")
    purposes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    copies: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Network ESC/POS: host/port set only via printers:write; never from POS/browser
    host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    port: Mapped[int] = mapped_column(Integer, default=9100, server_default="9100")
    status: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PrintJob(Base):
    """Queued print work. Queued is not Printed. Retry does not create a new sale."""

    __tablename__ = "print_jobs"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    printer_id: Mapped[str] = mapped_column(ForeignKey("printers.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    # pos_sale | sales_invoice | test | barcode
    source_type: Mapped[str] = mapped_column(String(40), index=True)
    source_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # customer_receipt | invoice | kitchen | bar | barcode
    purpose: Mapped[str] = mapped_column(String(40), index=True)
    # queued | claimed | printing | printed | failed | cancelled | browser_pending
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    copies: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    idempotency_key: Mapped[str] = mapped_column(String(180), index=True)
    reprint_of_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    claimed_by_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    printed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesCoupon(Base):
    __tablename__ = "sales_coupons"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(120))
    discount_type: Mapped[str] = mapped_column(String(16), default="percent")
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    min_spend: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    max_redemptions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    per_customer_limit: Mapped[int] = mapped_column(Integer, default=0)
    eligible_product_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    eligible_category_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesCouponRedemption(Base):
    __tablename__ = "sales_coupon_redemptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    coupon_id: Mapped[str] = mapped_column(ForeignKey("sales_coupons.id"), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    source_type: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[str] = mapped_column(String(36), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class OtherIncome(Base):
    __tablename__ = "other_incomes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    income_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    payment_method: Mapped[str] = mapped_column(String(40), default="cash")
    liquid_account_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)
    payer: Mapped[str | None] = mapped_column(String(150), nullable=True)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="posted")
    journal_entry_id: Mapped[str | None] = mapped_column(ForeignKey("journal_entries.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Prescription(Base):
    """Pharmacy Rx record with counter statuses — not a clinic/HIS diagnosis module."""

    __tablename__ = "prescriptions"
    __table_args__ = (UniqueConstraint("tenant_id", "rx_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    rx_number: Mapped[str] = mapped_column(String(50), index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    sale_id: Mapped[str | None] = mapped_column(ForeignKey("sales_invoices.id"), nullable=True, index=True)
    prescriber_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="received")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dispensed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Repeat fills the prescriber allowed. Each refill reopens the prescription once.
    refills_allowed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    refills_used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_refill_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PrescriptionItem(Base):
    __tablename__ = "prescription_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    prescription_id: Mapped[str] = mapped_column(ForeignKey("prescriptions.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    qty_dispensed: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    dosage_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class WarehouseBin(Base):
    """A shelf/rack position inside one warehouse."""

    __tablename__ = "warehouse_bins"
    __table_args__ = (UniqueConstraint("tenant_id", "warehouse_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WarehouseBinStock(Base):
    """How much of a product sits in a bin. Warehouse stock stays the source of truth."""

    __tablename__ = "warehouse_bin_stocks"
    __table_args__ = (UniqueConstraint("tenant_id", "bin_id", "product_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    bin_id: Mapped[str] = mapped_column(ForeignKey("warehouse_bins.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)


class UserDashboardPref(Base):
    """Which dashboard widgets a person wants, and in what order."""

    __tablename__ = "user_dashboard_prefs"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    widgets: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CrmLead(Base):
    """A possible customer being followed up. Won leads become a customer (Party)."""

    __tablename__ = "crm_leads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    company_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="other")
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)  # new contacted qualified proposal won lost
    expected_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    next_follow_up: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    lost_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CrmInteraction(Base):
    """A call, visit, message or note about a lead or an existing customer."""

    __tablename__ = "crm_interactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[str | None] = mapped_column(ForeignKey("crm_leads.id"), nullable=True, index=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(12))
    summary: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class AutomationRule(Base):
    """A company-defined alert: when a condition holds, notify these roles (with a cooldown)."""

    __tablename__ = "automation_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    trigger: Mapped[str] = mapped_column(String(40), index=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    recipient_roles: Mapped[list] = mapped_column(JSON, default=list)
    cooldown_hours: Mapped[int] = mapped_column(Integer, default=24)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AutomationRun(Base):
    """One evaluation of a rule: what it found, what it did, or why it failed."""

    __tablename__ = "automation_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    rule_id: Mapped[str] = mapped_column(ForeignKey("automation_rules.id"), index=True)
    source: Mapped[str] = mapped_column(String(12))  # schedule | manual | preview
    status: Mapped[str] = mapped_column(String(12), index=True)  # notified | unchanged | nothing | failed | preview
    matched_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class IdempotencyRecord(Base):
    """A client retry key and the answer it got, so one action is never booked twice."""

    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_idempotency_tenant_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    key: Mapped[str] = mapped_column(String(64))
    route: Mapped[str] = mapped_column(String(80))
    request_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | done | unconfirmed
    response: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ControlSetting(Base):
    """A company's review thresholds and approval limits."""

    __tablename__ = "control_settings"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_control_settings_tenant"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ControlAlert(Base):
    """Activity worth a second look. A prompt for review, not a finding of wrongdoing."""

    __tablename__ = "control_alerts"
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key", name="uq_control_alert_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    rule: Mapped[str] = mapped_column(String(40), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(160))
    severity: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | reviewing | closed
    outcome: Mapped[str | None] = mapped_column(String(24), nullable=True)
    title: Mapped[str] = mapped_column(String(160))
    detail: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    subject_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ControlAlertDecision(Base):
    """One review step on an alert. Rows are only ever added."""

    __tablename__ = "control_alert_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    alert_id: Mapped[str] = mapped_column(ForeignKey("control_alerts.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(24))
    note: Mapped[str] = mapped_column(Text)
    # True when the only possible reviewer was the person named on the alert.
    self_review: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PharmacyMedicineProfile(Base):
    """Medicine master data for one product (generic/active ingredient/strength, control class)."""

    __tablename__ = "pharmacy_medicine_profiles"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    generic_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    brand_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    active_ingredient: Mapped[str | None] = mapped_column(String(150), nullable=True, index=True)
    dosage_form: Mapped[str | None] = mapped_column(String(60), nullable=True)
    strength: Mapped[str | None] = mapped_column(String(60), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(150), nullable=True)
    storage_requirements: Mapped[str | None] = mapped_column(String(200), nullable=True)
    control_class: Mapped[str] = mapped_column(String(20), default="none")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PharmacyControlledEntry(Base):
    """Append-only register line: every dispense of a controlled medicine."""

    __tablename__ = "pharmacy_controlled_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    prescription_id: Mapped[str] = mapped_column(ForeignKey("prescriptions.id"), index=True)
    rx_number: Mapped[str] = mapped_column(String(50))
    prescriber_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    dispensed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BatchHold(Base):
    """Quarantine/recall hold on a lot — pharmacy counter, not a regulator recall feed."""

    __tablename__ = "batch_holds"
    __table_args__ = (UniqueConstraint("tenant_id", "batch_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("product_batches.id"), index=True)
    hold_type: Mapped[str] = mapped_column(String(20), default="quarantine")
    status: Mapped[str] = mapped_column(String(20), default="open")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PrescriptionAttachment(Base):
    __tablename__ = "prescription_attachments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    prescription_id: Mapped[str] = mapped_column(ForeignKey("prescriptions.id"), index=True)
    storage_key: Mapped[str] = mapped_column(String(500))
    content_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GiftCard(Base):
    """Stored-value card. Balance is tenant-scoped and never shared."""

    __tablename__ = "gift_cards"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(32), index=True)
    balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="active")
    issued_to_party_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HospitalPatient(Base):
    __tablename__ = "hospital_patients"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HospitalEncounter(Base):
    """A visit. Not a diagnosis coder, insurer, or operating-theatre record."""

    __tablename__ = "hospital_encounters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("hospital_patients.id"), index=True)
    reason: Mapped[str] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(String(20), default="open")
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CheckoutPaymentNotice(Base):
    """Recorded payment information. No card capture and no fabricated subscription revenue."""

    __tablename__ = "checkout_payment_notices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    method: Mapped[str] = mapped_column(String(40))
    reference: Mapped[str] = mapped_column(String(100))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    funds_captured: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PrintJobAttempt(Base):
    __tablename__ = "print_job_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("print_jobs.id"), index=True)
    status: Mapped[str] = mapped_column(String(30))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SubscriptionPackage(Base):
    """A package the owner added, or the owner's new name for a built-in one (main database)."""

    __tablename__ = "subscription_packages"

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The built-in package it starts from (starter, professional or enterprise).
    base_code: Mapped[str] = mapped_column(String(40), default="starter")
    max_stores: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PackageFeature(Base):
    """The owner's change to what a package includes. No row means the built-in default."""

    __tablename__ = "package_features"
    __table_args__ = (UniqueConstraint("package_code", "industry", "feature_key", name="uq_package_feature"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    package_code: Mapped[str] = mapped_column(String(40), index=True)
    industry: Mapped[str] = mapped_column(String(40), default="*", server_default="*")
    feature_key: Mapped[str] = mapped_column(String(60))
    enabled: Mapped[bool] = mapped_column(Boolean)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PlatformBillingPlan(Base):
    """Software-owner price for an ERP package. Not a customer sale."""

    __tablename__ = "platform_billing_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    package_code: Mapped[str] = mapped_column(String(40), index=True)
    # NULL = price for every industry; a value (hotel, restaurant, ...) = that industry's price.
    industry: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    interval: Mapped[str] = mapped_column(String(16))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="GHS")
    trial_days: Mapped[int] = mapped_column(Integer, default=14)
    grace_days: Mapped[int] = mapped_column(Integer, default=7)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TenantBillingAccount(Base):
    """One SaaS billing profile per tenant. Stores gateway references, never card data."""

    __tablename__ = "tenant_billing_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), unique=True, index=True)
    plan_id: Mapped[str | None] = mapped_column(
        ForeignKey("platform_billing_plans.id"), nullable=True
    )
    billing_status: Mapped[str] = mapped_column(String(32), default="trialing")
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    consent_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consent_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    consent_plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    consent_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    consent_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    price_override_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    price_override_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    # The currency this company is billed in (GHS or USD). Prices are never taken from the other.
    billing_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    consent_interval: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # VAT rate (percent) already inside consent_amount when consent was recorded.
    consent_tax_rate: Mapped[float | None] = mapped_column(Numeric(6, 3), nullable=True)
    gateway_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gateway_customer_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    gateway_authorization_ref: Mapped[str | None] = mapped_column(String(160), nullable=True)
    paid_through: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_renewal_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    grace_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_notice_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TenantBillingInvoice(Base):
    __tablename__ = "tenant_billing_invoices"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_tenant_billing_invoice_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("tenant_billing_accounts.id"), index=True)
    plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(160))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3))
    # Software-owner VAT on this invoice. amount = net_amount + tax_amount.
    net_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    tax_amount: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    tax_rate: Mapped[float | None] = mapped_column(Numeric(6, 3), nullable=True)
    tax_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    period_start: Mapped[datetime] = mapped_column(DateTime)
    period_end: Mapped[datetime] = mapped_column(DateTime)
    gateway_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TenantBillingAttempt(Base):
    __tablename__ = "tenant_billing_attempts"
    __table_args__ = (
        UniqueConstraint("invoice_id", "attempt_number", name="uq_tenant_billing_attempt"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("tenant_billing_invoices.id"), index=True)
    attempt_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    failure_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    gateway_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PlatformTenantDeletion(Base):
    """Minimal record that a company was deleted. No tenant foreign key.

    The column is ``deleted_tenant_id`` so the tenant-scoped purge, which
    deletes every table that has ``tenant_id``, leaves this row in place.
    Do not store the company name, user names, or payment tokens here.
    """

    __tablename__ = "platform_tenant_deletions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    deleted_tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    actor_user_id: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TenantBillingEvent(Base):
    """Processed gateway webhook id. Raw card payloads are not stored."""

    __tablename__ = "tenant_billing_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    provider: Mapped[str] = mapped_column(String(32))
    gateway_event_id: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    tenant_id: Mapped[str | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    invoice_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    event_type: Mapped[str] = mapped_column(String(80))
    outcome: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PlatformBillingTax(Base):
    """The software owner's VAT on subscription invoices (one row, id "default")."""

    __tablename__ = "platform_billing_tax"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    rate: Mapped[float] = mapped_column(Numeric(6, 3), default=0)
    label: Mapped[str] = mapped_column(String(40), default="VAT")
    registration_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # True: plan prices already include VAT. False: VAT is added on top.
    prices_include_tax: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PlatformBillingGateway(Base):
    """One platform-wide subscription gateway. Secrets are ciphertext only."""

    __tablename__ = "platform_billing_gateways"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), default="mock")
    mode: Mapped[str] = mapped_column(String(16), default="sandbox")
    api_base_url: Mapped[str | None] = mapped_column(String(200), nullable=True)
    secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    last_test_ok: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_message: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_webhook_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_webhook_outcome: Mapped[str | None] = mapped_column(String(40), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantTable(Base):
    __tablename__ = "restaurant_tables"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_restaurant_table_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    seats: Mapped[int] = mapped_column(Integer, default=2)
    status: Mapped[str] = mapped_column(String(20), default="available")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantModifierGroup(Base):
    __tablename__ = "restaurant_modifier_groups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantModifier(Base):
    __tablename__ = "restaurant_modifiers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("restaurant_modifier_groups.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class RestaurantRecipe(Base):
    __tablename__ = "restaurant_recipes"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", name="uq_restaurant_recipe_product"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantRecipeLine(Base):
    __tablename__ = "restaurant_recipe_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    recipe_id: Mapped[str] = mapped_column(ForeignKey("restaurant_recipes.id"), index=True)
    ingredient_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))


class RestaurantOrder(Base):
    __tablename__ = "restaurant_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "order_number", name="uq_restaurant_order_number"),
        # A sale rung offline books once, however many times the till sends it.
        UniqueConstraint("tenant_id", "offline_ref", name="uq_restaurant_order_offline_ref"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    order_number: Mapped[str] = mapped_column(String(40))
    service_mode: Mapped[str] = mapped_column(String(20))
    table_id: Mapped[str | None] = mapped_column(ForeignKey("restaurant_tables.id"), nullable=True)
    customer_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open")
    payment_method: Mapped[str] = mapped_column(String(32), default="cash")
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    till_shift_id: Mapped[str | None] = mapped_column(
        ForeignKey("restaurant_till_shifts.id"), nullable=True, index=True
    )
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Who took the money and on which till (the waiter who opened the bill stays in created_by).
    completed_by: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    completed_device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Key the till gave a sale it rang while offline (NULL for live orders).
    offline_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Tip the guest left on top of the bill. Owed to staff (2187), never sales.
    tip_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # The tip share-out that took this tip (NULL until shared).
    tip_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # The guest on the bill (a customer, found or made by phone): earns and spends loyalty points.
    party_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # A manager's discount or comp. percent|amount; a comp is 100 percent. discount_amount is what it came to.
    discount_kind: Mapped[str | None] = mapped_column(String(10), nullable=True)
    discount_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    discount_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    discount_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    discount_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Delivery: who rides it and how far along it is (assigned | out | delivered).
    rider_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    rider_phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    delivery_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RestaurantOrderLine(Base):
    __tablename__ = "restaurant_order_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("restaurant_orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    station: Mapped[str] = mapped_column(String(20), default="kitchen")
    prep_status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")


class RestaurantOrderModifier(Base):
    __tablename__ = "restaurant_order_modifiers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    line_id: Mapped[str] = mapped_column(ForeignKey("restaurant_order_lines.id"), index=True)
    modifier_id: Mapped[str] = mapped_column(ForeignKey("restaurant_modifiers.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class RestaurantKitchenTicket(Base):
    __tablename__ = "restaurant_kitchen_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("restaurant_orders.id"), index=True)
    station: Mapped[str] = mapped_column(String(20), default="kitchen")
    status: Mapped[str] = mapped_column(String(20), default="queued")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantFeedback(Base):
    """A guest's rating of a visit or an order, taken by staff or left on the website."""

    __tablename__ = "restaurant_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    order_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    guest_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(12), default="staff")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgTrackState(Base):
    """FMCG staff location sharing, one row per person: whether HR switched it on, whether they accepted
    the notice, and the last position (so the live map is one cheap query). No foreign key to users: the
    row can sit on a desk database."""

    __tablename__ = "fmcg_track_state"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_fmcg_track_state_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    enabled_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notice_ack_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    last_longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    last_accuracy_m: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    last_speed_kmh: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    last_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FmcgTrackPing(Base):
    """One position of one person, kept 30 days. Only accepted while the person is clocked in."""

    __tablename__ = "fmcg_track_pings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "captured_at", name="uq_fmcg_track_ping"),
        Index("ix_fmcg_track_pings_user_time", "tenant_id", "user_id", "captured_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    latitude: Mapped[float] = mapped_column(Numeric(9, 6))
    longitude: Mapped[float] = mapped_column(Numeric(9, 6))
    accuracy_m: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    speed_kmh: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SupportTicketSequence(Base):
    """Per-year counter for RIB-YYYY-NNNNNN references. No tenant_id (global)."""

    __tablename__ = "support_ticket_sequences"

    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    next_number: Mapped[int] = mapped_column(Integer, default=0)


class SupportNotificationRecipient(Base):
    """Software-owner support inbox. No tenant_id so company purge cannot delete it."""

    __tablename__ = "support_notification_recipients"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_test_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        UniqueConstraint("reference", name="uq_support_tickets_reference"),
        Index("ix_support_tickets_tenant_status", "tenant_id", "status"),
        Index("ix_support_tickets_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    reference: Mapped[str] = mapped_column(String(20), nullable=False)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), index=True)
    priority: Mapped[str] = mapped_column(String(20), default="normal", index=True)
    status: Mapped[str] = mapped_column(String(32), default="new", index=True)
    assignee_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Ribdigi House CRM (app/house_crm_*.py): where the ticket came from, whom it is about, deadlines.
    source: Mapped[str] = mapped_column(String(20), default="erp", server_default="erp")
    contact_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    response_due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution_due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sla_alerted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    satisfaction_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SupportTicketMessage(Base):
    __tablename__ = "support_ticket_messages"
    __table_args__ = (Index("ix_support_messages_ticket", "ticket_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id"), index=True)
    author_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    visibility: Mapped[str] = mapped_column(String(20), default="public")  # public | internal
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SupportTicketAttachment(Base):
    __tablename__ = "support_ticket_attachments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id"), index=True)
    message_id: Mapped[str | None] = mapped_column(ForeignKey("support_ticket_messages.id"), nullable=True)
    storage_key: Mapped[str] = mapped_column(String(500))
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)
    uploaded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SupportTicketEvent(Base):
    __tablename__ = "support_ticket_events"
    __table_args__ = (Index("ix_support_events_ticket", "ticket_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("support_tickets.id"), index=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SupportEmailOutbox(Base):
    __tablename__ = "support_email_outbox"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_support_email_outbox_idempotency"),
        Index("ix_support_email_outbox_status", "status"),
        Index("ix_support_email_outbox_recipient", "recipient_email"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    ticket_id: Mapped[str | None] = mapped_column(ForeignKey("support_tickets.id"), nullable=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(220))
    event_type: Mapped[str] = mapped_column(String(40))
    recipient_email: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(200))
    body_text: Mapped[str] = mapped_column(Text)
    link_url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | sending | sent | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EcommerceStorefront(Base):
    """One built-in storefront per tenant. Catalog publish stays opt-in."""

    __tablename__ = "ecommerce_storefronts"
    __table_args__ = (UniqueConstraint("tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    tagline: Mapped[str | None] = mapped_column(String(200), nullable=True)
    announcement: Mapped[str | None] = mapped_column(String(500), nullable=True)
    support_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    support_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fulfillment_warehouse_id: Mapped[str | None] = mapped_column(
        ForeignKey("warehouses.id"), nullable=True, index=True
    )
    fulfillment_store_id: Mapped[str | None] = mapped_column(
        ForeignKey("stores.id"), nullable=True, index=True
    )
    allow_delivery: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_pickup: Mapped[bool] = mapped_column(Boolean, default=True)
    pickup_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy_shipping: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy_returns: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy_privacy: Mapped[str | None] = mapped_column(Text, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    banner_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    favicon_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    site_design: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reservation_minutes: Mapped[int] = mapped_column(Integer, default=30)
    preview_token: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommerceDomain(Base):
    """Verified custom hostname. Host headers are never trusted without this row."""

    __tablename__ = "ecommerce_domains"
    __table_args__ = (
        UniqueConstraint("hostname", name="uq_ecommerce_domains_hostname"),
        Index("ix_ecommerce_domains_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    hostname: Mapped[str] = mapped_column(String(253))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending | verified
    https_ready: Mapped[bool] = mapped_column(Boolean, default=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    redirect_to_id: Mapped[str | None] = mapped_column(
        ForeignKey("ecommerce_domains.id"), nullable=True
    )
    verification_token: Mapped[str] = mapped_column(String(80))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommerceListing(Base):
    """Opt-in catalog publication. Products are unpublished until a row is created."""

    __tablename__ = "ecommerce_listings"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    online_price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    stock_buffer: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    fulfillment_warehouse_id: Mapped[str | None] = mapped_column(
        ForeignKey("warehouses.id"), nullable=True, index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommerceShopper(Base):
    """Storefront customer. Separate from ERP staff User rows."""

    __tablename__ = "ecommerce_shoppers"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    email: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(180))
    party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True)
    # Credit-customer portal: set only by company staff after checking who the shopper is.
    # party_id above is matched by email at checkout and must never grant access to account data.
    portal_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True)
    session_token: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True, index=True)
    session_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Storefront sign-in lockout, same ladder as staff (app/auth_guard.py).
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_failed_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    lockout_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommerceCart(Base):
    __tablename__ = "ecommerce_carts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    token: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommerceCartItem(Base):
    __tablename__ = "ecommerce_cart_items"
    __table_args__ = (UniqueConstraint("cart_id", "product_id", "variant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    cart_id: Mapped[str] = mapped_column(ForeignKey("ecommerce_carts.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=1)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class EcommerceOrder(Base):
    __tablename__ = "ecommerce_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "order_number"),
        UniqueConstraint("tenant_id", "tracking_token"),
        UniqueConstraint("tenant_id", "external_id"),
        Index("ix_ecommerce_orders_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_number: Mapped[str] = mapped_column(String(40), index=True)
    tracking_token: Mapped[str] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(30), default="awaiting_payment", index=True)
    # awaiting_payment | paid | fulfilled | cancelled | expired
    fulfillment: Mapped[str] = mapped_column(String(20), default="delivery")
    guest_name: Mapped[str] = mapped_column(String(180))
    guest_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    guest_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    delivery_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    currency: Mapped[str] = mapped_column(String(10), default="GHS")
    party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True)
    sales_invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("sales_invoices.id"), nullable=True, index=True
    )
    payment_reference: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    payment_provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reserved_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    external_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    warehouse_id: Mapped[str | None] = mapped_column(ForeignKey("warehouses.id"), nullable=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True)
    shopper_id: Mapped[str | None] = mapped_column(ForeignKey("ecommerce_shoppers.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommerceOrderItem(Base):
    __tablename__ = "ecommerce_order_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("ecommerce_orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class EcommerceReservation(Base):
    """Online hold that POS available_qty also subtracts."""

    __tablename__ = "ecommerce_reservations"
    __table_args__ = (Index("ix_ecommerce_reservations_active", "tenant_id", "status", "warehouse_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("ecommerce_orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # active | released | consumed
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EcommerceGateway(Base):
    """Tenant storefront processor. Separate from Ribdigi subscription billing."""

    __tablename__ = "ecommerce_gateways"
    __table_args__ = (UniqueConstraint("tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40), default="mock")
    mode: Mapped[str] = mapped_column(String(10), default="test")
    secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    public_key_hint: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_test_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommercePaymentEvent(Base):
    __tablename__ = "ecommerce_payment_events"
    __table_args__ = (UniqueConstraint("tenant_id", "provider", "event_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    event_id: Mapped[str] = mapped_column(String(120))
    order_id: Mapped[str | None] = mapped_column(ForeignKey("ecommerce_orders.id"), nullable=True)
    payload_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PortalInvoicePayment(Base):
    """A shopper's online payment of one sales invoice. Money is booked only by a signed gateway webhook."""

    __tablename__ = "portal_invoice_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    shopper_id: Mapped[str] = mapped_column(ForeignKey("ecommerce_shoppers.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("sales_invoices.id"), index=True)
    reference: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | paid | void
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EcommerceConnector(Base):
    __tablename__ = "ecommerce_connectors"
    __table_args__ = (UniqueConstraint("tenant_id", "platform"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    platform: Mapped[str] = mapped_column(String(40))
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    store_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    credentials_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EcommerceSyncJob(Base):
    __tablename__ = "ecommerce_sync_jobs"
    __table_args__ = (Index("ix_ecommerce_sync_jobs_tenant", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    connector_id: Mapped[str] = mapped_column(ForeignKey("ecommerce_connectors.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # queued | running | succeeded | failed
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelBookingLink(Base):
    """Hostname the hotel wants guests to use for online stay requests.

    Saving the host records an existing website or a new domain. It does not
    verify DNS or issue a certificate. A request is a tentative reservation.
    It holds the room and does not take a payment.
    """

    __tablename__ = "hotel_booking_links"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_hotel_booking_link_tenant"),
        UniqueConstraint("hostname", name="uq_hotel_booking_link_hostname"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    hostname: Mapped[str] = mapped_column(String(253))
    link_kind: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantBookingLink(Base):
    """Hostname the restaurant wants guests to use for online booking.

    Saving the host records an existing website or a new domain. It does not
    verify DNS or issue a certificate.
    """

    __tablename__ = "restaurant_booking_links"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_restaurant_booking_link_tenant"),
        UniqueConstraint("hostname", name="uq_restaurant_booking_link_hostname"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    hostname: Mapped[str] = mapped_column(String(253))
    link_kind: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantBooking(Base):
    """Guest booking request. It is not an order and it does not take a payment."""

    __tablename__ = "restaurant_bookings"
    __table_args__ = (UniqueConstraint("tenant_id", "booking_number", name="uq_restaurant_booking_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    booking_number: Mapped[str] = mapped_column(String(40))
    guest_name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str] = mapped_column(String(20))
    party_size: Mapped[int] = mapped_column(Integer)
    booked_for: Mapped[datetime] = mapped_column(DateTime, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="requested")
    table_id: Mapped[str | None] = mapped_column(ForeignKey("restaurant_tables.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# Restaurant front of house: the restaurant till keeps its own shifts, receipts and returns.
# Retail POS (pos_sessions / transactions / sales_returns) is never written by a restaurant company.


class RestaurantTillShift(Base):
    """Restaurant till shift with cash reconciliation."""

    __tablename__ = "restaurant_till_shifts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "shift_number", name="uq_restaurant_till_shift_number"),
        Index(
            "uq_restaurant_till_shifts_one_open_per_user",
            "tenant_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
            sqlite_where=text("status = 'open'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    shift_number: Mapped[str] = mapped_column(String(50), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    opening_cash: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    expected_cash: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    actual_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    cash_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cash_in: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cash_out: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    card_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    other_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_sales: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    sale_count: Mapped[int] = mapped_column(Integer, default=0)
    variance: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RestaurantTipRun(Base):
    """A share-out of the tips taken over some days: who gets what, approved, then paid."""

    __tablename__ = "restaurant_tip_runs"
    __table_args__ = (UniqueConstraint("tenant_id", "run_number", name="uq_restaurant_tip_run_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    run_number: Mapped[str] = mapped_column(String(40))
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    # by_server: each bill's tip to whoever served it; equal: split evenly; hours: by hours clocked.
    method: Mapped[str] = mapped_column(String(20))
    # cash: paid out of the cash account; payroll: added to that month's payslips.
    pay_by: Mapped[str] = mapped_column(String(20), default="cash")
    period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tip_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    paid_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantTipShare(Base):
    """One person's part of a tip share-out."""

    __tablename__ = "restaurant_tip_shares"
    __table_args__ = (UniqueConstraint("run_id", "user_id", name="uq_restaurant_tip_share_person"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("restaurant_tip_runs.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    employee_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # Minutes worked (hours), tips served (by_server) or 1 (equal).
    basis: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    payroll_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")


class RestaurantTillCashMove(Base):
    """Cash in / cash out against an open restaurant till shift."""

    __tablename__ = "restaurant_till_cash_moves"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    shift_id: Mapped[str] = mapped_column(ForeignKey("restaurant_till_shifts.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    movement_type: Mapped[str] = mapped_column(String(20), index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HotelShopSale(Base):
    """A hotel shop sale (walk-up or charged to a guest's room). Hotel's own till; never retail transactions."""

    __tablename__ = "hotel_shop_sales"
    __table_args__ = (UniqueConstraint("tenant_id", "sale_number", name="uq_hotel_shop_sale_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sale_number: Mapped[str] = mapped_column(String(40), index=True)
    store_id: Mapped[str | None] = mapped_column(ForeignKey("stores.id"), nullable=True, index=True)
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("hotel_cashier_shifts.id"), nullable=True, index=True)
    folio_id: Mapped[str | None] = mapped_column(ForeignKey("hotel_folios.id"), nullable=True, index=True)
    folio_charge_id: Mapped[str | None] = mapped_column(ForeignKey("hotel_folio_charges.id"), nullable=True)
    customer_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    payment_method: Mapped[str] = mapped_column(String(20), default="cash")
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="completed", index=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HotelShopSaleLine(Base):
    __tablename__ = "hotel_shop_sale_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sale_id: Mapped[str] = mapped_column(ForeignKey("hotel_shop_sales.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class PosCashierPasscode(Base):
    """A staff member's personal till passcode.

    ``lookup_hash`` is a keyed HMAC, so a typed passcode finds its cashier in one indexed
    read and two active cashiers in a company cannot share a code. ``passcode_hash`` is
    bcrypt and is what proves the match. The passcode itself is never stored.
    """

    __tablename__ = "pos_cashier_passcodes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_pos_cashier_passcode_user"),
        Index(
            "uq_pos_cashier_passcode_active_lookup",
            "tenant_id",
            "lookup_hash",
            unique=True,
            postgresql_where=text("is_active"),
            sqlite_where=text("is_active = 1"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    lookup_hash: Mapped[str] = mapped_column(String(64))
    passcode_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PosOperatorSession(Base):
    """One cashier's stint on one till. A takeover ends this row and starts a new one."""

    __tablename__ = "pos_operator_sessions"
    __table_args__ = (
        Index(
            "uq_pos_operator_session_live",
            "tenant_id",
            "device_id",
            "surface",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    # retail | restaurant: each desk's till keeps its own sessions.
    surface: Mapped[str] = mapped_column(String(20), default="retail")
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # The account signed in on the browser; may differ from the cashier at the till.
    login_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    unlock_method: Mapped[str] = mapped_column(String(20), default="passcode")
    previous_session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)


class PosUnlockThrottle(Base):
    """Wrong-passcode counter for a till or a signed-in account."""

    __tablename__ = "pos_unlock_throttles"
    __table_args__ = (UniqueConstraint("tenant_id", "scope_key", name="uq_pos_unlock_throttle_scope"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    scope_key: Mapped[str] = mapped_column(String(120))
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    window_started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RestaurantMenuSettings(Base):
    """A restaurant's public digital menu: its private link and how the board looks."""

    __tablename__ = "restaurant_menu_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_restaurant_menu_settings_tenant"),
        UniqueConstraint("public_token", name="uq_restaurant_menu_public_token"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    public_token: Mapped[str] = mapped_column(String(48))
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    tagline: Mapped[str | None] = mapped_column(String(160), nullable=True)
    accent_color: Mapped[str] = mapped_column(String(7), default="#4AB012", server_default="#4AB012")
    # forest (dark) | mist (light)
    board_style: Mapped[str] = mapped_column(String(20), default="forest", server_default="forest")
    board_rotate_seconds: Mapped[int] = mapped_column(Integer, default=12, server_default="12")
    show_unavailable: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    primary_color: Mapped[str | None] = mapped_column(String(7), nullable=True)
    background_color: Mapped[str | None] = mapped_column(String(7), nullable=True)
    board_background_color: Mapped[str | None] = mapped_column(String(7), nullable=True)
    site_design: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    site_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # food | dots | none
    background_pattern: Mapped[str] = mapped_column(String(10), default="food", server_default="food")
    banner_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # top | footer
    banner_position: Mapped[str] = mapped_column(String(10), default="top", server_default="top")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantMenuCategory(Base):
    __tablename__ = "restaurant_menu_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_restaurant_menu_category_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RestaurantMenuItem(Base):
    """A dish on the digital menu. Name, price, description and photo stay on the dish itself,
    so the till and the menu can never show different prices."""

    __tablename__ = "restaurant_menu_items"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", name="uq_restaurant_menu_item_product"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("restaurant_menu_categories.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    promo_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakeryRecipe(Base):
    """What one batch of an item takes and makes."""

    __tablename__ = "bakery_recipes"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", name="uq_bakery_recipe_product"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    yield_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakeryRecipeLine(Base):
    __tablename__ = "bakery_recipe_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    recipe_id: Mapped[str] = mapped_column(ForeignKey("bakery_recipes.id"), index=True)
    ingredient_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))


class BakeryBatch(Base):
    """One bake: ingredients out, finished goods in, with what it cost."""

    __tablename__ = "bakery_batches"
    __table_args__ = (UniqueConstraint("tenant_id", "batch_number", name="uq_bakery_batch_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    batch_number: Mapped[str] = mapped_column(String(40))
    recipe_id: Mapped[str] = mapped_column(ForeignKey("bakery_recipes.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    batches: Mapped[float] = mapped_column(Numeric(14, 3))
    made_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Baked day + the item's shelf life. NULL when the item has no shelf life set.
    best_before: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryProductionOrder(Base):
    """A planned bake: what, how much, when, who. Completing it runs the real bake."""

    __tablename__ = "bakery_production_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_number", name="uq_bakery_prod_order_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_number: Mapped[str] = mapped_column(String(40))
    recipe_id: Mapped[str] = mapped_column(ForeignKey("bakery_recipes.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    planned_date: Mapped[date] = mapped_column(Date, index=True)
    planned_batches: Mapped[float] = mapped_column(Numeric(14, 3))
    planned_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    status: Mapped[str] = mapped_column(String(20), default="planned", index=True)
    assigned_to: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actual_qty: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    yield_pct: Mapped[float | None] = mapped_column(Numeric(7, 2), nullable=True)
    labour_minutes: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    labour_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    ingredient_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    qc_status: Mapped[str] = mapped_column(String(10), default="none")
    qc_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_batches.id"), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    oven: Mapped[str | None] = mapped_column(String(60), nullable=True)
    oven_start_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    oven_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)


class BakeryItemSettings(Base):
    """What a bakery knows about an item beyond price and stock: shelf life, day-old price,
    allergens and label text, the unit it is bought in, and how many to keep on the shelf."""

    __tablename__ = "bakery_item_settings"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", name="uq_bakery_item_settings_product"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    shelf_life_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    day_old_discount_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    allergens: Mapped[list | None] = mapped_column(JSON, nullable=True)
    ingredients_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    net_weight: Mapped[str | None] = mapped_column(String(40), nullable=True)
    storage_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    stock_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    purchase_unit: Mapped[str | None] = mapped_column(String(30), nullable=True)
    units_per_purchase: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    par_level: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    # Choices a customer makes when ordering (size, flavour, filling): [{name, required, choices:[{label, extra}]}].
    options: Mapped[list | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BakeryWaste(Base):
    __tablename__ = "bakery_waste"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    reason: Mapped[str] = mapped_column(String(20))
    unit_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryTillShift(Base):
    __tablename__ = "bakery_till_shifts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    # "till" for the counter; "driver" for the cash a driver carries on the road.
    kind: Mapped[str] = mapped_column(String(20), default="till", server_default="till", index=True)
    # Which counter: a bakery may run more than one till at once.
    till_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    opening_cash: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    counted_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    opened_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The journal that booked cash over or short at the count.
    variance_journal_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class BakeryOrder(Base):
    """A pre-order: a cake for Saturday, with a deposit held until collection."""

    __tablename__ = "bakery_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_number", name="uq_bakery_order_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_number: Mapped[str] = mapped_column(String(40))
    customer_name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="booked", index=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    deposit: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    deposit_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    deposit_journal_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Where the deposit was booked: 2168 now, NULL for deposits booked to 1100 before.
    deposit_account: Mapped[str | None] = mapped_column(String(10), nullable=True)
    deposit_outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    driver_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    delivery_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    delivery_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakeryOrderLine(Base):
    __tablename__ = "bakery_order_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("bakery_orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)


class BakerySale(Base):
    """A counter sale, or an order handed over. Never a retail transaction."""

    __tablename__ = "bakery_sales"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sale_number", name="uq_bakery_sale_number"),
        # A sale rung offline books once, however many times the till sends it.
        UniqueConstraint("tenant_id", "offline_ref", name="uq_bakery_sale_offline_ref"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sale_number: Mapped[str] = mapped_column(String(40))
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_till_shifts.id"), nullable=True, index=True)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_orders.id"), nullable=True, index=True)
    customer_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    payment_method: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="completed", index=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_of_goods: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    discount_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    refunded_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    refund_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Key the till gave a sale it rang while offline (NULL for live sales).
    offline_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakerySaleLine(Base):
    __tablename__ = "bakery_sale_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sale_id: Mapped[str] = mapped_column(ForeignKey("bakery_sales.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    unit_cost: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    refunded_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0, server_default="0")


class BakeryRefund(Base):
    """Money given back on a sale, whole or part, dated the day it happened."""

    __tablename__ = "bakery_refunds"
    __table_args__ = (UniqueConstraint("tenant_id", "refund_number", name="uq_bakery_refund_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    refund_number: Mapped[str] = mapped_column(String(40))
    sale_id: Mapped[str] = mapped_column(ForeignKey("bakery_sales.id"), index=True)
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_till_shifts.id"), nullable=True)
    method: Mapped[str] = mapped_column(String(20))
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_back: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    restock: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryRefundLine(Base):
    __tablename__ = "bakery_refund_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    refund_id: Mapped[str] = mapped_column(ForeignKey("bakery_refunds.id"), index=True)
    sale_line_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_sale_lines.id"), nullable=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class BakeryStockCount(Base):
    """A stocktake: what the shelf really holds, and the value gained or lost."""

    __tablename__ = "bakery_stock_counts"
    __table_args__ = (UniqueConstraint("tenant_id", "count_number", name="uq_bakery_count_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    count_number: Mapped[str] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_change: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryStockCountLine(Base):
    __tablename__ = "bakery_stock_count_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    count_id: Mapped[str] = mapped_column(ForeignKey("bakery_stock_counts.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(200))
    expected_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    counted_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    value_change: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class BakeryPayment(Base):
    """Every movement of money, in or out, so the drawer is one sum."""

    __tablename__ = "bakery_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    shift_id: Mapped[str] = mapped_column(ForeignKey("bakery_till_shifts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(20))
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    sale_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_sales.id"), nullable=True, index=True)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_orders.id"), nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgOrder(Base):
    """An outlet's order. Revenue and stock only move when it is delivered."""

    __tablename__ = "fmcg_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_number", name="uq_fmcg_order_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_number: Mapped[str] = mapped_column(String(40))
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    route_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_routes.id"), nullable=True, index=True)
    dispatch_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_dispatches.id"), nullable=True, index=True)
    rep_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    terms: Mapped[str] = mapped_column(String(20), default="credit")
    status: Mapped[str] = mapped_column(String(20), default="booked", index=True)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paid: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    returned: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_of_goods: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    failed_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgOrderLine(Base):
    __tablename__ = "fmcg_order_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("fmcg_orders.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    returned_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    discount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    scheme_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class FmcgPayment(Base):
    """Money from an outlet. Cash taken on a dispatch is what the driver must hand in."""

    __tablename__ = "fmcg_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "payment_number", name="uq_fmcg_payment_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    payment_number: Mapped[str] = mapped_column(String(40))
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_orders.id"), nullable=True, index=True)
    dispatch_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_dispatches.id"), nullable=True, index=True)
    method: Mapped[str] = mapped_column(String(20))
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgReturn(Base):
    __tablename__ = "fmcg_returns"
    __table_args__ = (UniqueConstraint("tenant_id", "return_number", name="uq_fmcg_return_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    return_number: Mapped[str] = mapped_column(String(40))
    order_id: Mapped[str] = mapped_column(ForeignKey("fmcg_orders.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    reason: Mapped[str] = mapped_column(String(20))
    resaleable: Mapped[bool] = mapped_column(Boolean, default=False)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_of_goods: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgReturnLine(Base):
    __tablename__ = "fmcg_return_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    return_id: Mapped[str] = mapped_column(ForeignKey("fmcg_returns.id"), index=True)
    order_line_id: Mapped[str] = mapped_column(ForeignKey("fmcg_order_lines.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)


class FmcgLineBatch(Base):
    """Which batches a delivered order line took stock from (FEFO). Recall tracing reads this."""

    __tablename__ = "fmcg_line_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("fmcg_orders.id"), index=True)
    order_line_id: Mapped[str] = mapped_column(ForeignKey("fmcg_order_lines.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("product_batches.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    returned_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgRecall(Base):
    __tablename__ = "fmcg_recalls"
    __table_args__ = (UniqueConstraint("tenant_id", "recall_number", name="uq_fmcg_recall_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    recall_number: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FmcgRecallBatch(Base):
    __tablename__ = "fmcg_recall_batches"
    __table_args__ = (UniqueConstraint("tenant_id", "recall_id", "batch_id", name="uq_fmcg_recall_batch"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    recall_id: Mapped[str] = mapped_column(ForeignKey("fmcg_recalls.id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("product_batches.id"), index=True)
    quantity_in_stock: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    quantity_delivered: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    recovered_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)


class FmcgVanLoad(Base):
    """Stock set aside on a van for one dispatch. Reconciled at close."""

    __tablename__ = "fmcg_van_loads"
    __table_args__ = (UniqueConstraint("tenant_id", "dispatch_id", "product_id", name="uq_fmcg_van_load"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    dispatch_id: Mapped[str] = mapped_column(ForeignKey("fmcg_dispatches.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    loaded_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    sold_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    damaged_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    sample_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    counted_qty: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    variance_qty: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)


class FmcgVanExpense(Base):
    __tablename__ = "fmcg_van_expenses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    dispatch_id: Mapped[str] = mapped_column(ForeignKey("fmcg_dispatches.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgVanClosing(Base):
    __tablename__ = "fmcg_van_closings"
    __table_args__ = (UniqueConstraint("tenant_id", "dispatch_id", name="uq_fmcg_van_closing"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    dispatch_id: Mapped[str] = mapped_column(ForeignKey("fmcg_dispatches.id"), index=True)
    stock_variance_value: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cash_variance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgProofOfDelivery(Base):
    """Who received a delivered order: name, signature, optional photo and where the phone was."""

    __tablename__ = "fmcg_proofs_of_delivery"
    __table_args__ = (UniqueConstraint("tenant_id", "order_id", name="uq_fmcg_pod_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("fmcg_orders.id"), index=True)
    recipient_name: Mapped[str] = mapped_column(String(150))
    signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    photo: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    captured_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgQcInspection(Base):
    __tablename__ = "fmcg_qc_inspections"
    __table_args__ = (UniqueConstraint("tenant_id", "inspection_number", name="uq_fmcg_qc_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    inspection_number: Mapped[str] = mapped_column(String(40))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("product_batches.id"), nullable=True, index=True)
    supplier_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    sample_size: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    packaging_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    label_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    expiry_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    temperature_c: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    certificate_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    rejected_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    placed_hold: Mapped[bool] = mapped_column(Boolean, default=False)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgComplaint(Base):
    __tablename__ = "fmcg_complaints"
    __table_args__ = (UniqueConstraint("tenant_id", "complaint_number", name="uq_fmcg_complaint_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    complaint_number: Mapped[str] = mapped_column(String(40))
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_orders.id"), nullable=True, index=True)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("product_batches.id"), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FmcgLocation(Base):
    """A zone (a named area of a warehouse) or a bin (a shelf or pallet slot inside a zone)."""

    __tablename__ = "fmcg_locations"
    __table_args__ = (UniqueConstraint("tenant_id", "warehouse_id", "code", name="uq_fmcg_location_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_locations.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(8))
    code: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    zone_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    capacity: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    pick_order: Mapped[int] = mapped_column(Integer, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgBinStock(Base):
    """What sits in a bin. A location layer over consolidated stock: it never changes stock totals."""

    __tablename__ = "fmcg_bin_stock"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    bin_id: Mapped[str] = mapped_column(ForeignKey("fmcg_locations.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("product_batches.id"), nullable=True, index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgBinCount(Base):
    __tablename__ = "fmcg_bin_counts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    bin_id: Mapped[str] = mapped_column(ForeignKey("fmcg_locations.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    expected_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    counted_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    variance_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    counted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    counted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgVehicle(Base):
    __tablename__ = "fmcg_vehicles"
    __table_args__ = (UniqueConstraint("tenant_id", "plate", name="uq_fmcg_vehicle_plate"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    plate: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12), default="van")
    make_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    driver_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(12), default="active", index=True)
    odometer_km: Mapped[float] = mapped_column(Numeric(12, 1), default=0)
    insurance_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    roadworthy_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    licence_expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    service_every_km: Mapped[float | None] = mapped_column(Numeric(12, 1), nullable=True)
    last_service_km: Mapped[float | None] = mapped_column(Numeric(12, 1), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgVehicleLog(Base):
    """Fuel, service, repair, tyre and accident records for a vehicle."""

    __tablename__ = "fmcg_vehicle_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    vehicle_id: Mapped[str] = mapped_column(ForeignKey("fmcg_vehicles.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    log_date: Mapped[date] = mapped_column(Date, index=True)
    odometer_km: Mapped[float | None] = mapped_column(Numeric(12, 1), nullable=True)
    litres: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    vendor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    dispatch_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_dispatches.id"), nullable=True, index=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgMustStock(Base):
    """A product every outlet should have on its shelf, and the fewest facings that count as present."""

    __tablename__ = "fmcg_must_stock"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", name="uq_fmcg_must_stock"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    min_facings: Mapped[int] = mapped_column(Integer, default=1)


class FmcgShelfAudit(Base):
    __tablename__ = "fmcg_shelf_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    outlet_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    visit_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_visits.id"), nullable=True, index=True)
    auditor_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    display_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    required: Mapped[int] = mapped_column(Integer, default=0)
    available: Mapped[int] = mapped_column(Integer, default=0)
    compliant: Mapped[int] = mapped_column(Integer, default=0)
    score_pct: Mapped[float | None] = mapped_column(Numeric(5, 1), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    photo: Mapped[str | None] = mapped_column(Text, nullable=True)
    audited_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgShelfAuditLine(Base):
    __tablename__ = "fmcg_shelf_audit_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    audit_id: Mapped[str] = mapped_column(ForeignKey("fmcg_shelf_audits.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    present: Mapped[bool] = mapped_column(Boolean, default=False)
    facings: Mapped[int] = mapped_column(Integer, default=0)
    shelf_price: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    must_stock: Mapped[bool] = mapped_column(Boolean, default=False)
    min_facings: Mapped[int] = mapped_column(Integer, default=0)


class FmcgCompetitorPrice(Base):
    __tablename__ = "fmcg_competitor_prices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    outlet_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    competitor_brand: Mapped[str] = mapped_column(String(120))
    competitor_product: Mapped[str] = mapped_column(String(160))
    price: Mapped[float] = mapped_column(Numeric(14, 2))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    observed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgShipment(Base):
    """An import consignment whose freight, duty and clearing costs are added to the cost of the goods."""

    __tablename__ = "fmcg_shipments"
    __table_args__ = (UniqueConstraint("tenant_id", "shipment_number", name="uq_fmcg_shipment_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    shipment_number: Mapped[str] = mapped_column(String(40))
    reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    container_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    supplier_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    grn_id: Mapped[str | None] = mapped_column(ForeignKey("goods_receipts.id"), nullable=True, index=True)
    eta: Mapped[date | None] = mapped_column(Date, nullable=True)
    basis: Mapped[str] = mapped_column(String(10), default="value")
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    total_costs: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    allocated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FmcgShipmentLine(Base):
    __tablename__ = "fmcg_shipment_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    shipment_id: Mapped[str] = mapped_column(ForeignKey("fmcg_shipments.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    goods_value: Mapped[float] = mapped_column(Numeric(14, 2))
    allocated: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    capitalised: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    cost_before: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    cost_after: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)


class FmcgShipmentCost(Base):
    __tablename__ = "fmcg_shipment_costs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    shipment_id: Mapped[str] = mapped_column(ForeignKey("fmcg_shipments.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    vendor: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pay_method: Mapped[str] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgBom(Base):
    """A recipe: what goes into one batch of a finished product."""

    __tablename__ = "fmcg_boms"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    output_qty: Mapped[float] = mapped_column(Numeric(14, 3), default=1)
    shelf_life_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgBomLine(Base):
    __tablename__ = "fmcg_bom_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    bom_id: Mapped[str] = mapped_column(ForeignKey("fmcg_boms.id"), index=True)
    component_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 4))
    wastage_pct: Mapped[float] = mapped_column(Numeric(5, 2), default=0)


class FmcgProductionOrder(Base):
    __tablename__ = "fmcg_production_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_number", name="uq_fmcg_production_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_number: Mapped[str] = mapped_column(String(40))
    bom_id: Mapped[str] = mapped_column(ForeignKey("fmcg_boms.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    planned_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    produced_qty: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    status: Mapped[str] = mapped_column(String(14), default="planned", index=True)
    planned_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    batch_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    held_for_qc: Mapped[bool] = mapped_column(Boolean, default=False)
    material_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    overhead_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    unit_cost: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class FmcgProductionMaterial(Base):
    __tablename__ = "fmcg_production_materials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("fmcg_production_orders.id"), index=True)
    component_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    standard_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    actual_qty: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_cost: Mapped[float] = mapped_column(Numeric(14, 4))


class FmcgProductionTrace(Base):
    """Which batches of each material went into a production order, for recall tracing."""

    __tablename__ = "fmcg_production_trace"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("fmcg_production_orders.id"), index=True)
    component_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("product_batches.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))


class FmcgProductionOverhead(Base):
    __tablename__ = "fmcg_production_overheads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("fmcg_production_orders.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    pay_method: Mapped[str] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)


class FmcgDistributor(Base):
    """Trade terms for an outlet that buys in volume: its tier, price discount and monthly target."""

    __tablename__ = "fmcg_distributors"
    __table_args__ = (UniqueConstraint("tenant_id", "customer_id", name="uq_fmcg_distributor_customer"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), index=True)
    kind: Mapped[str] = mapped_column(String(14), default="distributor")
    price_discount_pct: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    monthly_target: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    territory_id: Mapped[str | None] = mapped_column(ForeignKey("fmcg_territories.id"), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class FmcgAlertLog(Base):
    """An alert already sent for one band of one batch or vehicle document, so it is never sent twice."""

    __tablename__ = "fmcg_alert_log"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "ref_id", "band", name="uq_fmcg_alert_band"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    ref_id: Mapped[str] = mapped_column(String(80))
    band: Mapped[int] = mapped_column(Integer)
    summary: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class FmcgOfflineRef(Base):
    """An action sent from a device. The reference is the device's own, so a retry never saves it twice."""

    __tablename__ = "fmcg_offline_refs"
    __table_args__ = (UniqueConstraint("tenant_id", "ref", name="uq_fmcg_offline_ref"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    ref: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(20))
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(10))
    result_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    message: Mapped[str | None] = mapped_column(String(300), nullable=True)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class GymPlan(Base):
    __tablename__ = "gym_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    duration_days: Mapped[int] = mapped_column(Integer, default=30)
    visit_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    access_start: Mapped[str | None] = mapped_column(String(5), nullable=True)  # "HH:MM" local, with access_end
    access_end: Mapped[str | None] = mapped_column(String(5), nullable=True)
    access_days: Mapped[str | None] = mapped_column(String(20), nullable=True)  # "1,2,3" Monday=1; empty = every day
    branch_scope: Mapped[str] = mapped_column(String(10), default="all", server_default="all")  # all | home
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymBranch(Base):
    __tablename__ = "gym_branches"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_gym_branch_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(150))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymMember(Base):
    """A gym's own member list. Not the shared customer table."""

    __tablename__ = "gym_members"
    __table_args__ = (UniqueConstraint("tenant_id", "member_number", name="uq_gym_member_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_number: Mapped[str] = mapped_column(String(40))
    full_name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    emergency_contact: Mapped[str | None] = mapped_column(String(180), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    joined_on: Mapped[date] = mapped_column(Date, index=True)
    home_branch_id: Mapped[str | None] = mapped_column(ForeignKey("gym_branches.id"), nullable=True, index=True)
    marketing_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymMembership(Base):
    __tablename__ = "gym_memberships"
    __table_args__ = (UniqueConstraint("tenant_id", "membership_number", name="uq_gym_membership_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    membership_number: Mapped[str] = mapped_column(String(40))
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("gym_plans.id"), index=True)
    starts_on: Mapped[date] = mapped_column(Date, index=True)
    ends_on: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    frozen_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    visits_used: Mapped[int] = mapped_column(Integer, default=0)
    is_renewal: Mapped[bool] = mapped_column(Boolean, default=False)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    refunded: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    refund_tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cancel_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class GymTillShift(Base):
    __tablename__ = "gym_till_shifts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    opening_cash: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    counted_cash: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    opened_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GymPayment(Base):
    __tablename__ = "gym_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    shift_id: Mapped[str] = mapped_column(ForeignKey("gym_till_shifts.id"), index=True)
    membership_id: Mapped[str | None] = mapped_column(ForeignKey("gym_memberships.id"), nullable=True, index=True)
    member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(20))
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class GymCheckIn(Base):
    """Every try at the door, including refusals."""

    __tablename__ = "gym_check_ins"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    membership_id: Mapped[str | None] = mapped_column(ForeignKey("gym_memberships.id"), nullable=True, index=True)
    allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    refused_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("gym_branches.id"), nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class GymClass(Base):
    __tablename__ = "gym_classes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    trainer_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    series_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    capacity: Mapped[int] = mapped_column(Integer, default=15)
    status: Mapped[str] = mapped_column(String(20), default="scheduled", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymClassBooking(Base):
    __tablename__ = "gym_class_bookings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    class_id: Mapped[str] = mapped_column(ForeignKey("gym_classes.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="booked")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymTrainer(Base):
    __tablename__ = "gym_trainers"
    __table_args__ = (UniqueConstraint("tenant_id", "full_name", name="uq_gym_trainer_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    specialization: Mapped[str | None] = mapped_column(String(150), nullable=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)  # the login this trainer uses
    commission_pct: Mapped[float] = mapped_column(Numeric(5, 2), default=0, server_default="0")
    session_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymTrainingSession(Base):
    """A one-to-one session. A trainer cannot hold two live sessions that overlap."""

    __tablename__ = "gym_training_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    trainer_id: Mapped[str] = mapped_column(ForeignKey("gym_trainers.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="booked", index=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymLocker(Base):
    __tablename__ = "gym_lockers"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_gym_locker_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="free", index=True)
    member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    assigned_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    rented_until: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymEquipment(Base):
    __tablename__ = "gym_equipment"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    serial_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_cost: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    useful_life_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warranty_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="available", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymMaintenance(Base):
    __tablename__ = "gym_maintenance"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    equipment_id: Mapped[str] = mapped_column(ForeignKey("gym_equipment.id"), index=True)
    fault: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    resolution: Mapped[str | None] = mapped_column(String(500), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GymGuestVisit(Base):
    __tablename__ = "gym_guest_visits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    guest_name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    host_member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    fee: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    visited_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    left_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class GymExercise(Base):
    __tablename__ = "gym_exercises"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_gym_exercise_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    muscle_group: Mapped[str | None] = mapped_column(String(80), nullable=True)
    equipment: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymProgramme(Base):
    __tablename__ = "gym_programmes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    trainer_id: Mapped[str | None] = mapped_column(ForeignKey("gym_trainers.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    goal: Mapped[str | None] = mapped_column(String(300), nullable=True)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymProgrammeLine(Base):
    __tablename__ = "gym_programme_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    programme_id: Mapped[str] = mapped_column(ForeignKey("gym_programmes.id"), index=True)
    exercise_id: Mapped[str] = mapped_column(ForeignKey("gym_exercises.id"), index=True)
    day_of_week: Mapped[int] = mapped_column(Integer, default=1)
    position: Mapped[int] = mapped_column(Integer, default=0)
    sets: Mapped[int] = mapped_column(Integer, default=3)
    reps: Mapped[int] = mapped_column(Integer, default=10)
    weight_kg: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    rest_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)


class GymWorkoutLog(Base):
    __tablename__ = "gym_workout_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    programme_id: Mapped[str] = mapped_column(ForeignKey("gym_programmes.id"), index=True)
    line_id: Mapped[str] = mapped_column(ForeignKey("gym_programme_lines.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    done_on: Mapped[date] = mapped_column(Date, index=True)
    sets_done: Mapped[int] = mapped_column(Integer, default=0)
    reps_done: Mapped[int] = mapped_column(Integer, default=0)
    weight_kg: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymMeasurement(Base):
    """Body measurements for one member on one day. Fitness tracking only, not a medical record."""

    __tablename__ = "gym_measurements"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    measured_on: Mapped[date] = mapped_column(Date, index=True)
    weight_kg: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    height_cm: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    body_fat_pct: Mapped[float | None] = mapped_column(Numeric(5, 1), nullable=True)
    waist_cm: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    chest_cm: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    hips_cm: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    arms_cm: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    thighs_cm: Mapped[float | None] = mapped_column(Numeric(6, 1), nullable=True)
    resting_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymNutritionPlan(Base):
    """A member's eating targets and meals. Guidance from staff, not medical advice."""

    __tablename__ = "gym_nutrition_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    calories: Mapped[int | None] = mapped_column(Integer, nullable=True)
    protein_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    carbs_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fat_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    water_ml: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allergies: Mapped[str | None] = mapped_column(String(300), nullable=True)
    preferences: Mapped[str | None] = mapped_column(String(300), nullable=True)
    meals: Mapped[str | None] = mapped_column(Text, nullable=True)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymNutritionLog(Base):
    __tablename__ = "gym_nutrition_logs"
    __table_args__ = (UniqueConstraint("plan_id", "logged_on", name="uq_gym_nutrition_log_day"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("gym_nutrition_plans.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    logged_on: Mapped[date] = mapped_column(Date, index=True)
    calories: Mapped[int | None] = mapped_column(Integer, nullable=True)
    protein_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    carbs_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fat_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    water_ml: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymCredential(Base):
    """What a member shows at the door. Only a hash of the token is kept; the token is shown once."""

    __tablename__ = "gym_credentials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="qr")
    label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GymDevice(Base):
    """A door reader or turnstile. `verified` stays false until it has been tested on real hardware."""

    __tablename__ = "gym_devices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("gym_branches.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="qr_scanner")
    verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymDoorEvent(Base):
    """One scan sent by a device. The device's own event id makes a retry harmless."""

    __tablename__ = "gym_door_events"
    __table_args__ = (UniqueConstraint("tenant_id", "event_id", name="uq_gym_door_event"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    event_id: Mapped[str] = mapped_column(String(64))
    device_id: Mapped[str | None] = mapped_column(ForeignKey("gym_devices.id"), nullable=True, index=True)
    member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    outcome: Mapped[str] = mapped_column(String(20), index=True)  # allowed | refused | unknown | too_old
    message: Mapped[str | None] = mapped_column(String(200), nullable=True)
    needs_attention: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymLead(Base):
    __tablename__ = "gym_leads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(String(30), default="walk_in", index=True)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)  # new contacted trial converted lost
    assigned_to: Mapped[str | None] = mapped_column(String(36), nullable=True)
    next_follow_up: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    trial_ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    marketing_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    referred_by_member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymCampaign(Base):
    __tablename__ = "gym_campaigns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    channel: Mapped[str] = mapped_column(String(10))  # sms | email
    audience: Mapped[str] = mapped_column(String(20))  # active expiring lapsed leads
    kind: Mapped[str] = mapped_column(String(10), default="marketing")  # marketing | service
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True)
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GymCampaignRecipient(Base):
    __tablename__ = "gym_campaign_recipients"
    __table_args__ = (UniqueConstraint("campaign_id", "address", name="uq_gym_campaign_address"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("gym_campaigns.id"), index=True)
    member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    lead_id: Mapped[str | None] = mapped_column(ForeignKey("gym_leads.id"), nullable=True, index=True)
    address: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # sent failed skipped
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GymPortalLink(Base):
    """A member's private link to their own portal. Only a hash is kept; it expires and can be cancelled."""

    __tablename__ = "gym_portal_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymFeedback(Base):
    """A complaint, a comment or a trainer rating from a member."""

    __tablename__ = "gym_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    trainer_id: Mapped[str | None] = mapped_column(ForeignKey("gym_trainers.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # complaint | feedback | rating
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    resolution: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymSettings(Base):
    """One row per gym: switches a manager controls."""

    __tablename__ = "gym_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), unique=True, index=True)
    insights_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    reminder_channels: Mapped[str] = mapped_column(String(10), default="", server_default="")  # "", sms, email, both
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymMemberFile(Base):
    """A member's photo, ID, signed waiver or progress photo. The bytes live in tenant media storage."""

    __tablename__ = "gym_member_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # photo id_document waiver progress_photo
    storage_key: Mapped[str] = mapped_column(String(500))
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymFacility(Base):
    """Something members book by the slot: sauna, pool lane, studio, court."""

    __tablename__ = "gym_facilities"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_gym_facility_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    branch_id: Mapped[str | None] = mapped_column(ForeignKey("gym_branches.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="other")
    capacity: Mapped[int] = mapped_column(Integer, default=1)
    open_time: Mapped[str] = mapped_column(String(5), default="06:00")
    close_time: Mapped[str] = mapped_column(String(5), default="22:00")
    max_minutes: Mapped[int] = mapped_column(Integer, default=60)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymFacilityBooking(Base):
    __tablename__ = "gym_facility_bookings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    facility_id: Mapped[str] = mapped_column(ForeignKey("gym_facilities.id"), index=True)
    member_id: Mapped[str] = mapped_column(ForeignKey("gym_members.id"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="booked", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymCommission(Base):
    """What a trainer earns on one completed session: the listed session price times their percent."""

    __tablename__ = "gym_commissions"
    __table_args__ = (UniqueConstraint("session_id", name="uq_gym_commission_session"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    trainer_id: Mapped[str] = mapped_column(ForeignKey("gym_trainers.id"), index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("gym_training_sessions.id"), index=True)
    session_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    percent: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    earned_on: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(10), default="accrued", index=True)  # accrued | paid
    paid_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    pay_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymProduct(Base):
    """Something the gym shop sells (water, protein, gloves). Its own stock, not the retail catalogue."""

    __tablename__ = "gym_products"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_gym_product_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    sku: Mapped[str | None] = mapped_column(String(60), nullable=True)
    price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost: Mapped[float] = mapped_column(Numeric(14, 4), default=0)
    stock_qty: Mapped[int] = mapped_column(Integer, default=0)
    reorder_level: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class GymShopSale(Base):
    __tablename__ = "gym_shop_sales"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sale_number: Mapped[str] = mapped_column(String(40))
    member_id: Mapped[str | None] = mapped_column(ForeignKey("gym_members.id"), nullable=True, index=True)
    method: Mapped[str] = mapped_column(String(20))
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class GymShopSaleLine(Base):
    __tablename__ = "gym_shop_sale_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    sale_id: Mapped[str] = mapped_column(ForeignKey("gym_shop_sales.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("gym_products.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2))
    unit_cost: Mapped[float] = mapped_column(Numeric(14, 4), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2))
    refunded_qty: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class GymSupplierBill(Base):
    """Stock bought on credit. Owed (account 2000) until paid from the till."""

    __tablename__ = "gym_supplier_bills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    bill_number: Mapped[str] = mapped_column(String(40))
    supplier_name: Mapped[str] = mapped_column(String(150))
    product_id: Mapped[str] = mapped_column(ForeignKey("gym_products.id"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | paid
    paid_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    pay_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmSettings(Base):
    """Leave and payroll rates. Each company keeps its own, starting from the Ghana defaults."""

    __tablename__ = "hrm_settings"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_hrm_settings_tenant"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    annual_leave_days: Mapped[int] = mapped_column(Integer, default=15)
    working_days_per_month: Mapped[int] = mapped_column(Integer, default=22)
    ssnit_employee_percent: Mapped[float] = mapped_column(Numeric(6, 2), default=5.5)
    ssnit_employer_percent: Mapped[float] = mapped_column(Numeric(6, 2), default=13)
    paye_bands: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # When on, the person who drew up a payroll cannot also approve it.
    two_person_payroll: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # When on, a vacancy proposed by anyone but an HR manager waits for approval.
    vacancy_approval: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # upfront: the year's annual leave is there from January (less the months before someone started).
    # monthly: it builds up a twelfth each month.
    leave_accrual: Mapped[str] = mapped_column(String(16), default="upfront", server_default="upfront")
    # Unused annual leave that may roll into the next year (0 = none).
    carry_over_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Leave still with a manager after this many working days is flagged to HR (0 = off).
    escalate_after_days: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    # Weekly / fortnightly part-payments suggest this percent of the period's basic.
    part_pay_percent: Mapped[float] = mapped_column(Numeric(6, 2), default=80, server_default="80")
    # Time and overtime. An hour of overtime pays basic / (working days x hours a day) x the rate.
    hours_per_day: Mapped[float] = mapped_column(Numeric(5, 2), default=8, server_default="8")
    overtime_rate: Mapped[float] = mapped_column(Numeric(5, 2), default=1.5, server_default="1.5")
    # When on, a clock-in from a phone must be at a work site (GPS within its radius, or its QR code).
    clock_needs_site: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class HrmHoliday(Base):
    """A public holiday. Leave and unpaid days do not count it as a working day."""

    __tablename__ = "hrm_holidays"
    __table_args__ = (UniqueConstraint("tenant_id", "day", name="uq_hrm_holiday_day"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    name: Mapped[str] = mapped_column(String(120))
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmLoan(Base):
    """A staff loan or salary advance: asked for, decided by someone else, paid out once,
    then repaid from payroll (or in cash) until the balance is nil."""

    __tablename__ = "hrm_loans"
    __table_args__ = (UniqueConstraint("tenant_id", "loan_number", name="uq_hrm_loan_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    loan_number: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(16))  # loan | advance
    principal: Mapped[float] = mapped_column(Numeric(14, 2))
    monthly_deduction: Mapped[float] = mapped_column(Numeric(14, 2))
    balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    first_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paid_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paid_out_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmLoanRepayment(Base):
    __tablename__ = "hrm_loan_repayments"
    __table_args__ = (UniqueConstraint("loan_id", "payslip_id", name="uq_hrm_loan_repayment_slip"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    loan_id: Mapped[str] = mapped_column(ForeignKey("hrm_loans.id"), index=True)
    payslip_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    source: Mapped[str] = mapped_column(String(16))  # payroll | cash
    method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmSalaryChange(Base):
    """A person's basic and allowances from a date. Payroll uses the row in force on the
    month's first day; a change dated before an approved month raises back pay instead."""

    __tablename__ = "hrm_salary_changes"
    __table_args__ = (UniqueConstraint("employee_id", "effective_from", name="uq_hrm_salary_change_from"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    effective_from: Mapped[date] = mapped_column(Date, index=True)
    basic_salary: Mapped[float] = mapped_column(Numeric(14, 2))
    allowances: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reason: Mapped[str] = mapped_column(String(255))
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmPayrollAdjustment(Base):
    """A correction to pay already approved, paid in a later payroll. Approved runs never change.

    kind arrears: back pay of basic (SSNIT and PAYE apply). kind correction: any other
    earning put right, positive or negative (PAYE applies, no SSNIT)."""

    __tablename__ = "hrm_payroll_adjustments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    for_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    reason: Mapped[str] = mapped_column(String(255))
    # pending -> in_run (on a draft) -> applied (run approved); cancelled.
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    salary_change_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmVacancy(Base):
    """An open job. Candidates apply to it and move through the stages to hired."""

    __tablename__ = "hrm_vacancies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    openings: Mapped[int] = mapped_column(Integer, default=1)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    closes_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # pending -> open | rejected. A vacancy proposed by anyone but an HR manager waits for one.
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class HrmCandidate(Base):
    __tablename__ = "hrm_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    vacancy_id: Mapped[str] = mapped_column(ForeignKey("hrm_vacancies.id"), index=True)
    full_name: Mapped[str] = mapped_column(String(180))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # applied -> screening -> interview -> offer -> hired; rejected or withdrawn at any point.
    stage: Mapped[str] = mapped_column(String(16), default="applied", index=True)
    interview_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    offered_basic: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    employee_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmReview(Base):
    """A performance review: weighted goals scored 1-5, the person's own view, then the reviewer's."""

    __tablename__ = "hrm_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    cycle: Mapped[str] = mapped_column(String(60))
    goals: Mapped[list] = mapped_column(JSON)
    # open -> self_done -> done
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    self_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    overall: Mapped[float | None] = mapped_column(Numeric(4, 2), nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmFeedback(Base):
    """360 feedback: one colleague's answer on someone's review. Shown without the colleague's name."""

    __tablename__ = "hrm_feedback"
    __table_args__ = (UniqueConstraint("review_id", "from_employee_id", name="uq_hrm_feedback_once"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    review_id: Mapped[str] = mapped_column(ForeignKey("hrm_reviews.id"), index=True)
    from_employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="asked")  # asked | given
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    strengths: Mapped[str | None] = mapped_column(Text, nullable=True)
    improve: Mapped[str | None] = mapped_column(Text, nullable=True)
    asked_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    given_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmTraining(Base):
    __tablename__ = "hrm_trainings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    provider: Mapped[str | None] = mapped_column(String(160), nullable=True)
    mandatory: Mapped[bool] = mapped_column(Boolean, default=False)
    # Months a completion stays valid; NULL = does not expire.
    valid_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmTrainingRecord(Base):
    __tablename__ = "hrm_training_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    training_id: Mapped[str] = mapped_column(ForeignKey("hrm_trainings.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    completed_on: Mapped[date] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    result: Mapped[str | None] = mapped_column(String(120), nullable=True)
    certificate_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    cost: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmTrainingBudget(Base):
    """What the company plans to spend on training in a calendar year."""

    __tablename__ = "hrm_training_budgets"
    __table_args__ = (UniqueConstraint("tenant_id", "year", name="uq_hrm_training_budget_year"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    year: Mapped[int] = mapped_column(Integer)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmInterview(Base):
    """One interview of a candidate, with the staff on the panel who each score it."""

    __tablename__ = "hrm_interviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    candidate_id: Mapped[str] = mapped_column(ForeignKey("hrm_candidates.id"), index=True)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    panel: Mapped[list] = mapped_column(JSON)  # employee ids
    status: Mapped[str] = mapped_column(String(16), default="scheduled", index=True)  # scheduled | done | cancelled
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmInterviewScore(Base):
    __tablename__ = "hrm_interview_scores"
    __table_args__ = (UniqueConstraint("interview_id", "employee_id", name="uq_hrm_interview_score"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    interview_id: Mapped[str] = mapped_column(ForeignKey("hrm_interviews.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    score: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmContract(Base):
    __tablename__ = "hrm_contracts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # permanent | fixed_term | casual | probation
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    probation_ends_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    confirmed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmCase(Base):
    """A disciplinary case or a grievance. Confidential: only HR managers see them."""

    __tablename__ = "hrm_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_number", name="uq_hrm_case_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    case_number: Mapped[str] = mapped_column(String(40))
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # disciplinary | grievance
    subject: Mapped[str] = mapped_column(String(160))
    details: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    hearing_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # none | verbal_warning | written_warning | final_warning | suspension | dismissal | upheld | not_upheld
    outcome: Mapped[str | None] = mapped_column(String(24), nullable=True)
    outcome_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    employee_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    raised_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmAsset(Base):
    """Company property held by a member of staff: laptop, phone, uniform, vehicle."""

    __tablename__ = "hrm_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    item: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(24), default="other")
    serial: Mapped[str | None] = mapped_column(String(120), nullable=True)
    issued_on: Mapped[date] = mapped_column(Date)
    condition_out: Mapped[str | None] = mapped_column(String(120), nullable=True)
    returned_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    condition_back: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmClaim(Base):
    """Money a member of staff spent for the company, paid back once approved (not through payroll)."""

    __tablename__ = "hrm_claims"
    __table_args__ = (UniqueConstraint("tenant_id", "claim_number", name="uq_hrm_claim_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    claim_number: Mapped[str] = mapped_column(String(40))
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    spent_on: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(String(255))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    receipt_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    decision_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paid_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmNotice(Base):
    """An announcement or an HR policy staff can read under My pay and leave."""

    __tablename__ = "hrm_notices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # announcement | policy
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmShift(Base):
    """A named working pattern: start and end (local time), unpaid break, grace before 'late'."""

    __tablename__ = "hrm_shifts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    starts_at: Mapped[str] = mapped_column(String(5))  # HH:MM
    ends_at: Mapped[str] = mapped_column(String(5))  # HH:MM; earlier than start = ends next day
    break_minutes: Mapped[int] = mapped_column(Integer, default=0)
    grace_minutes: Mapped[int] = mapped_column(Integer, default=10)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmRoster(Base):
    """Who works which shift on which day."""

    __tablename__ = "hrm_roster"
    __table_args__ = (UniqueConstraint("employee_id", "day", name="uq_hrm_roster_day"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    shift_id: Mapped[str] = mapped_column(ForeignKey("hrm_shifts.id"), index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class HrmSite(Base):
    """A place staff clock in: a GPS point with a radius, and a QR code that changes every few minutes."""

    __tablename__ = "hrm_sites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    radius_m: Mapped[int] = mapped_column(Integer, default=150)
    # Stripped from backups; a restored site gets a fresh one (its QR codes simply change).
    qr_secret: Mapped[str] = mapped_column(String(64), default=lambda: __import__("secrets").token_hex(24))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmClockEvent(Base):
    """One clock-in or clock-out, kept as it happened. Corrections are new rows, never edits."""

    __tablename__ = "hrm_clock_events"
    # A punch read from a terminal or BioTime is stored once, however often it is sent.
    __table_args__ = (UniqueConstraint("tenant_id", "external_ref", name="uq_hrm_clock_external"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))  # in | out
    at: Mapped[datetime] = mapped_column(DateTime, index=True)  # UTC
    # self (own phone) | qr | hr (entered by HR) | correction (approved request) | biometric
    source: Mapped[str] = mapped_column(String(16))
    external_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    accuracy_m: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    distance_m: Mapped[float | None] = mapped_column(Numeric(10, 1), nullable=True)
    device: Mapped[str | None] = mapped_column(String(160), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    voided: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmBiometricLink(Base):
    """A ZKTeco link: a BioTime server the ERP reads punches from, or a terminal that pushes
    punches here (ZKTeco push / ADMS protocol, found by its serial number)."""

    __tablename__ = "hrm_biometric_links"
    __table_args__ = (UniqueConstraint("device_serial", name="uq_hrm_biometric_serial"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # biotime | device
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    username: Mapped[str | None] = mapped_column(String(120), nullable=True)
    password_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    device_serial: Mapped[str | None] = mapped_column(String(64), nullable=True)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_result: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Terminal PINs that punched but match no staff record: {pin: {"count": n, "last": iso}} (kept small).
    unknown_pins: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmClockCorrection(Base):
    """A member of staff asks for a missed or wrong clock time to be put right."""

    __tablename__ = "hrm_clock_corrections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    in_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # UTC
    out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # UTC
    reason: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    decision_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmOvertime(Base):
    """A month's overtime for one person, approved by HR and paid on that month's payroll."""

    __tablename__ = "hrm_overtime"
    __table_args__ = (UniqueConstraint("employee_id", "period", name="uq_hrm_overtime_month"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)
    minutes: Mapped[int] = mapped_column(Integer)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    hourly_rate: Mapped[float] = mapped_column(Numeric(14, 4))
    rate: Mapped[float] = mapped_column(Numeric(5, 2))
    status: Mapped[str] = mapped_column(String(16), default="approved", index=True)  # approved | paid
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmCommission(Base):
    """A month's sales commission for one person, approved by HR and paid on that month's payroll."""

    __tablename__ = "hrm_commissions"
    __table_args__ = (UniqueConstraint("employee_id", "period", name="uq_hrm_commission_month"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)
    net_sales: Mapped[float] = mapped_column(Numeric(14, 2))
    percent: Mapped[float] = mapped_column(Numeric(6, 3))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    status: Mapped[str] = mapped_column(String(16), default="approved", index=True)  # approved | paid
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmLeaveEncashment(Base):
    """Unused annual leave paid as money on a month's payroll; the days come off that year's leave."""

    __tablename__ = "hrm_leave_encashments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    year: Mapped[int] = mapped_column(Integer)
    days: Mapped[int] = mapped_column(Integer)
    day_rate: Mapped[float] = mapped_column(Numeric(14, 2))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    period: Mapped[str] = mapped_column(String(7), index=True)
    status: Mapped[str] = mapped_column(String(16), default="approved", index=True)  # approved | paid | cancelled
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmDocument(Base):
    """A file on one person's staff record, or (employee_id NULL) a company policy for everyone."""

    __tablename__ = "hrm_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str | None] = mapped_column(ForeignKey("hrm_employees.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="other")
    storage_key: Mapped[str] = mapped_column(String(500))
    content_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    size: Mapped[int] = mapped_column(Integer, default=0)
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    needs_ack: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    confidential: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    uploaded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmDocumentAck(Base):
    """A person read and accepted a document, confirmed by typing their full name."""

    __tablename__ = "hrm_document_acks"
    __table_args__ = (UniqueConstraint("document_id", "employee_id", name="uq_hrm_document_ack"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("hrm_documents.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    typed_name: Mapped[str] = mapped_column(String(150))
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)


class HrmHeadcountPlan(Base):
    """How many people a department should have (headcount plan)."""

    __tablename__ = "hrm_headcount_plans"
    __table_args__ = (UniqueConstraint("tenant_id", "department", name="uq_hrm_headcount_department"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    department: Mapped[str] = mapped_column(String(120))
    planned: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmDelegation(Base):
    """Cover: while a manager is away, a colleague decides their team's leave at the manager step."""

    __tablename__ = "hrm_delegations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    from_employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    to_employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmStatutoryRate(Base):
    """PAYE bands and SSNIT / pension rules from a date onwards. A payroll month uses the
    newest row starting on or before the month's first day. Rows an approved payroll used
    cannot be changed or removed; a new rule is a new row."""

    __tablename__ = "hrm_statutory_rates"
    __table_args__ = (UniqueConstraint("tenant_id", "effective_from", name="uq_hrm_statutory_from"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    effective_from: Mapped[date] = mapped_column(Date, index=True)
    employee_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=5.5)
    employer_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=13)
    # Share of insurable pay that goes to the Tier 2 trustee (0 = all to SSNIT).
    tier2_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=0)
    # Monthly maximum insurable earnings for SSNIT; NULL = no cap.
    insurable_cap: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    tier3_relief_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=16.5)
    paye_bands: Mapped[list] = mapped_column(JSON)
    rounding: Mapped[str] = mapped_column(String(16), default="half_up")
    # Junior-staff overtime tax: on for staff whose earned basic is at or under this a month (NULL = off).
    overtime_junior_cap: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    overtime_low_rate: Mapped[float] = mapped_column(Numeric(6, 3), default=5, server_default="5")
    overtime_high_rate: Mapped[float] = mapped_column(Numeric(6, 3), default=10, server_default="10")
    overtime_low_share_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=50, server_default="50")
    # National daily minimum wage; a daily rate under it is flagged and blocks approval (NULL = no check).
    minimum_daily_wage: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Bonus: a final bonus_rate on bonus up to bonus_cap_percent of annual basic; the rest on the bands.
    bonus_rate: Mapped[float] = mapped_column(Numeric(6, 3), default=5, server_default="5")
    bonus_cap_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=15, server_default="15")
    source_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmEmployee(Base):
    __tablename__ = "hrm_employees"
    __table_args__ = (UniqueConstraint("tenant_id", "employee_number", name="uq_hrm_employee_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_number: Mapped[str] = mapped_column(String(40))
    full_name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    hired_on: Mapped[date] = mapped_column(Date)
    left_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    left_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    basic_salary: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    allowances: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    ssnit_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tin: Mapped[str | None] = mapped_column(String(40), nullable=True)
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    bank_account: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ghana_card: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mobile_money: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The person's ID on the fingerprint / face terminal (ZKTeco "PIN" / BioTime "emp_code").
    biometric_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    # Who this person reports to; that person decides their leave first.
    manager_id: Mapped[str | None] = mapped_column(ForeignKey("hrm_employees.id"), nullable=True, index=True)
    # Voluntary Tier 3 pension, percent of earned basic.
    tier3_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=0, server_default="0")
    # Sales commission, percent of the person's net sales in a month (0 = none).
    commission_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=0, server_default="0")
    # monthly | weekly | fortnightly. Weekly and fortnightly staff get part-payments during the month.
    pay_frequency: Mapped[str] = mapped_column(String(16), default="monthly", server_default="monthly")
    # Non-resident for tax (GRA: flat 25%, bonus and overtime 20%).
    non_resident: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Not in SSNIT (an expatriate whose home scheme SSNIT has accepted); no SSNIT deducted.
    ssnit_exempt: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Senior staff: never get the junior overtime tax concession.
    senior_staff: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmLeaveRequest(Base):
    __tablename__ = "hrm_leave_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    leave_type: Mapped[str] = mapped_column(String(20))
    starts_on: Mapped[date] = mapped_column(Date, index=True)
    ends_on: Mapped[date] = mapped_column(Date, index=True)
    days: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # manager: waiting for the person they report to; hr: waiting for HR.
    stage: Mapped[str] = mapped_column(String(16), default="hr", server_default="hr")
    manager_decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    manager_decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    manager_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # When HR was told this request has waited too long at the manager step.
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmAttendance(Base):
    __tablename__ = "hrm_attendance"
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "day", name="uq_hrm_attendance_day"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="present")
    marked_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class HrmPayrollRun(Base):
    __tablename__ = "hrm_payroll_runs"
    __table_args__ = (UniqueConstraint("tenant_id", "period", name="uq_hrm_payroll_period"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    run_number: Mapped[str] = mapped_column(String(40))
    period: Mapped[str] = mapped_column(String(7), index=True)
    # Reporting tag for the wage and employer-SSNIT cost lines; never changes amounts.
    cost_centre_id: Mapped[str | None] = mapped_column(ForeignKey("cost_centres.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    gross: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    net: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paye: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    ssnit_employee: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    ssnit_employer: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    other_deductions: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tier2: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    tier3: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    loan_deductions: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    tips: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    statutory_rate_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    staff_paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paye_paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ssnit_paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tier2_paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tier3_paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmPayslip(Base):
    __tablename__ = "hrm_payslips"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("hrm_payroll_runs.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    basic: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    allowances: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    bonus: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    unpaid_days: Mapped[int] = mapped_column(Integer, default=0)
    unpaid_deduction: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    gross: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    ssnit_employee: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    taxable: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paye: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    other_deductions: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    net: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    ssnit_employer: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tier3_percent: Mapped[float] = mapped_column(Numeric(6, 3), default=0, server_default="0")
    tier1: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    tier2: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    tier3: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    tier3_relief: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Loan and advance repayments taken this month (booked on approval).
    loan_deduction: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Back pay of basic and other corrections carried in from approved months.
    arrears_basic: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    adjustment: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Approved overtime paid this month (taxable earnings, no SSNIT).
    overtime: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Approved sales commission paid this month (taxable earnings, no SSNIT).
    commission: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Restaurant tips shared to this person and paid on this payroll (held in 2187, not a wage cost).
    tips: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Unused annual leave paid out this month (taxable earnings, no SSNIT).
    leave_pay: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Weekly / fortnightly part-payments made during the month (taken back inside loan_deduction).
    part_paid: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Tax on overtime under the junior-staff rule (already inside paye).
    overtime_tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Final 5% bonus tax (already inside paye), the bonus it covered, and the year's 15%
    # allowance still unused when this payroll was drawn up.
    bonus_tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    bonus_concessional: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    bonus_relief_left: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    # Taxed as a non-resident this month (copied from the staff record).
    non_resident: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    ssnit_exempt: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    senior_staff: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # When this payslip was emailed to the person (None = not sent).
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Checks the slip failed, e.g. ["below_minimum_wage"].
    warnings: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # The rates this slip was worked out with, kept so it can be explained later.
    rates_used: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)


class BakeryStockReceipt(Base):
    """Ingredients or items bought in: stock up, and money out or owed to the supplier."""

    __tablename__ = "bakery_stock_receipts"
    __table_args__ = (UniqueConstraint("tenant_id", "receipt_number", name="uq_bakery_receipt_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    receipt_number: Mapped[str] = mapped_column(String(40))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_cost: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Input VAT on the supplier's bill, claimable on the VAT return.
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    paid_with: Mapped[str] = mapped_column(String(20))
    supplier: Mapped[str | None] = mapped_column(String(180), nullable=True)
    supplier_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_suppliers.id"), nullable=True)
    bill_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakerySupplier(Base):
    __tablename__ = "bakery_suppliers"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_bakery_supplier_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    terms_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakerySupplierPayment(Base):
    __tablename__ = "bakery_supplier_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "payment_number", name="uq_bakery_supplier_payment_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    payment_number: Mapped[str] = mapped_column(String(40))
    supplier_id: Mapped[str] = mapped_column(ForeignKey("bakery_suppliers.id"), index=True)
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_till_shifts.id"), nullable=True)
    method: Mapped[str] = mapped_column(String(20))
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryCustomer(Base):
    """A trade customer: a shop, hotel or school the bakery supplies on account."""

    __tablename__ = "bakery_customers"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_bakery_customer_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    credit_limit: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    # Trade price: this much off the shop price on every invoice line.
    trade_discount_pct: Mapped[float] = mapped_column(Numeric(5, 2), default=0, server_default="0")
    terms_days: Mapped[int] = mapped_column(Integer, default=7, server_default="7")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakeryStandingOrder(Base):
    """The same delivery on set days: 40 loaves to the corner shop every weekday."""

    __tablename__ = "bakery_standing_orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("bakery_customers.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    days: Mapped[str] = mapped_column(String(7), default="1111111", server_default="1111111")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakeryInvoice(Base):
    __tablename__ = "bakery_invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "invoice_number", name="uq_bakery_invoice_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(40))
    customer_id: Mapped[str] = mapped_column(ForeignKey("bakery_customers.id"), index=True)
    invoice_date: Mapped[date] = mapped_column(Date, index=True)
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    from_standing: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paid: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    cost_of_goods: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    void_restocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryInvoiceLine(Base):
    __tablename__ = "bakery_invoice_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("bakery_invoices.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[float] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    line_total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    unit_cost: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)


class BakeryCustomerPayment(Base):
    __tablename__ = "bakery_customer_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "payment_number", name="uq_bakery_customer_payment_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    payment_number: Mapped[str] = mapped_column(String(40))
    customer_id: Mapped[str] = mapped_column(ForeignKey("bakery_customers.id"), index=True)
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_till_shifts.id"), nullable=True)
    method: Mapped[str] = mapped_column(String(20))
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryExpense(Base):
    """Rent, gas, wages and the rest, so the report can show what the bakery really kept."""

    __tablename__ = "bakery_expenses"
    __table_args__ = (UniqueConstraint("tenant_id", "expense_number", name="uq_bakery_expense_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    expense_number: Mapped[str] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(String(255))
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    # Input VAT inside the amount, claimable on the VAT return.
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    paid_with: Mapped[str] = mapped_column(String(20))
    spent_on: Mapped[date] = mapped_column(Date, index=True)
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("bakery_till_shifts.id"), nullable=True, index=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakeryRegular(Base):
    """What the bakery knows about a regular, found by phone number: birthday and whether they
    agreed to texts. Order counts and spend come from the orders themselves."""

    __tablename__ = "bakery_regulars"
    __table_args__ = (UniqueConstraint("tenant_id", "phone", name="uq_bakery_regular_phone"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    phone: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    birth_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    birth_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    texts_ok: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    last_text_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakerySafetyPoint(Base):
    """A fridge, freezer, oven or display whose temperature is checked and written down."""

    __tablename__ = "bakery_safety_points"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_bakery_safety_point_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20), default="fridge")
    min_c: Mapped[float] = mapped_column(Numeric(6, 1))
    max_c: Mapped[float] = mapped_column(Numeric(6, 1))
    checks_per_day: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BakerySafetyReading(Base):
    """One temperature reading. A reading outside the point's range must say what was done."""

    __tablename__ = "bakery_safety_readings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    point_id: Mapped[str] = mapped_column(ForeignKey("bakery_safety_points.id"), index=True)
    reading_c: Mapped[float] = mapped_column(Numeric(6, 1))
    in_range: Mapped[bool] = mapped_column(Boolean, default=True)
    action_taken: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BakerySafetyCheck(Base):
    """A signed opening, closing, cleaning or delivery checklist for one day."""

    __tablename__ = "bakery_safety_checks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    check_date: Mapped[date] = mapped_column(Date, index=True)
    items: Mapped[list] = mapped_column(JSON)
    all_done: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    signed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class RestaurantOrderPayment(Base):
    """One tender on a restaurant bill paid more than one way (cash + card + Mobile Money)."""

    __tablename__ = "restaurant_order_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("restaurant_orders.id"), index=True)
    method: Mapped[str] = mapped_column(String(32), default="cash")
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PosHeldSale(Base):
    """A cart parked at the till (customer stepped away) to finish later."""

    __tablename__ = "pos_held_sales"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    store_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    label: Mapped[str] = mapped_column(String(120))
    cart: Mapped[dict] = mapped_column(JSON, default=dict)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PosLayaway(Base):
    """Goods set aside for a customer who pays in parts and collects when paid in full."""

    __tablename__ = "pos_layaways"
    __table_args__ = (UniqueConstraint("tenant_id", "layaway_number", name="uq_pos_layaway_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    layaway_number: Mapped[str] = mapped_column(String(40))
    store_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(180))
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    items: Mapped[list] = mapped_column(JSON, default=list)
    subtotal: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    tax: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    paid: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PosLayawayPayment(Base):
    __tablename__ = "pos_layaway_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    layaway_id: Mapped[str] = mapped_column(ForeignKey("pos_layaways.id"), index=True)
    method: Mapped[str] = mapped_column(String(32), default="cash")
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    journal_entry_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProductSerial(Base):
    """One serial-numbered unit: in stock, sold (on which sale), or back from a return."""

    __tablename__ = "product_serials"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", "serial", name="uq_product_serial"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), index=True)
    serial: Mapped[str] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(20), default="in_stock", index=True)
    warehouse_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    received_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sold_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sold_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TillPaymentIntent(Base):
    """A Mobile Money prompt sent through the company's own Paystack account from a till."""

    __tablename__ = "till_payment_intents"
    __table_args__ = (UniqueConstraint("reference", name="uq_till_payment_reference"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    reference: Mapped[str] = mapped_column(String(64))
    desk: Mapped[str] = mapped_column(String(20), default="retail")
    amount: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    currency: Mapped[str] = mapped_column(String(3), default="GHS")
    phone_hint: Mapped[str | None] = mapped_column(String(20), nullable=True)
    provider: Mapped[str] = mapped_column(String(10), default="mtn")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    used_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EmailSuppression(Base):
    """An address that asked to stop Ribdigi House marketing email (platform-wide, main database).

    Service notices about an account still go out; only mail marked marketing is held back.
    """

    __tablename__ = "email_suppressions"
    __table_args__ = (UniqueConstraint("email", "scope", name="uq_email_suppressions_email_scope"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="marketing")
    source: Mapped[str] = mapped_column(String(30), nullable=False, default="link")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DataDeletionRequest(Base):
    """A request to delete one person's account or a whole company, reviewed by Ribdigi House."""

    __tablename__ = "data_deletion_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False, index=True)
    # my_account: the requester's own sign-in and personal details. company: the whole company.
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    requested_by: Mapped[str] = mapped_column(String(36), nullable=False)
    requester_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requester_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # pending -> approved -> completed, or pending -> rejected / cancelled.
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LegalDocumentVersion(Base):
    """One saved version of a public legal page (privacy, terms, refunds, cookies), main database.

    Every save is a new row, so the history of what the page said and who changed it is kept.
    The public page shows the newest published version; with none, the built-in text is shown.
    """

    __tablename__ = "legal_document_versions"
    __table_args__ = (UniqueConstraint("slug", "version", name="uq_legal_document_versions_slug_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    slug: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # draft: saved but not shown. published: the public page shows the newest one.
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)



# --- HRM lifecycle: onboarding/offboarding, exit, benefits, career, objectives, custom fields, succession ---


class HrmChecklistTask(Base):
    """One step of a person's onboarding or offboarding (clearance) list."""

    __tablename__ = "hrm_checklist_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)  # onboarding | offboarding
    title: Mapped[str] = mapped_column(String(200))
    sort: Mapped[int] = mapped_column(Integer, default=0)
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # offboarding: asset to recover
    done_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    done_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmExitInterview(Base):
    __tablename__ = "hrm_exit_interviews"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_hrm_exit_interview_person"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    held_on: Mapped[date] = mapped_column(Date)
    reason_category: Mapped[str] = mapped_column(String(24))
    would_return: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    held_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmBenefit(Base):
    """Insurance, pension scheme, welfare or other benefit a person is enrolled in."""

    __tablename__ = "hrm_benefits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # insurance | pension | welfare | other
    name: Mapped[str] = mapped_column(String(160))
    provider: Mapped[str | None] = mapped_column(String(160), nullable=True)
    policy_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmCareerEvent(Base):
    """Promotion, transfer or confirmation. Never holds pay; salary changes have their own record."""

    __tablename__ = "hrm_career_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # promotion | transfer | confirmation | other
    effective_on: Mapped[date] = mapped_column(Date)
    from_job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    to_job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    from_department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    to_department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmObjective(Base):
    """An OKR: an objective (company, department or person) or a measurable key result under one."""

    __tablename__ = "hrm_objectives"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(12), default="objective")  # objective | key_result
    level: Mapped[str] = mapped_column(String(12), default="employee")  # company | department | employee
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("hrm_objectives.id"), nullable=True, index=True)
    employee_id: Mapped[str | None] = mapped_column(ForeignKey("hrm_employees.id"), nullable=True, index=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    period: Mapped[str] = mapped_column(String(16), index=True)  # e.g. 2026-Q4 or 2026
    title: Mapped[str] = mapped_column(String(200))
    unit: Mapped[str | None] = mapped_column(String(24), nullable=True)
    target: Mapped[float | None] = mapped_column(Numeric(16, 2), nullable=True)
    current: Mapped[float] = mapped_column(Numeric(16, 2), default=0)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | done | dropped
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmCustomField(Base):
    __tablename__ = "hrm_custom_fields"
    __table_args__ = (UniqueConstraint("tenant_id", "label", name="uq_hrm_custom_field_label"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    label: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(8), default="text")  # text | number | date
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmCustomValue(Base):
    __tablename__ = "hrm_custom_values"
    __table_args__ = (UniqueConstraint("employee_id", "field_id", name="uq_hrm_custom_value"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    field_id: Mapped[str] = mapped_column(ForeignKey("hrm_custom_fields.id"), index=True)
    value: Mapped[str] = mapped_column(String(255))


class HrmSuccession(Base):
    """Who could take over a key position, and how soon."""

    __tablename__ = "hrm_succession"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    position: Mapped[str] = mapped_column(String(160))
    incumbent_id: Mapped[str | None] = mapped_column(ForeignKey("hrm_employees.id"), nullable=True)
    successor_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    readiness: Mapped[str] = mapped_column(String(20))  # ready_now | one_two_years | three_plus
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmCaseEvent(Base):
    """A step in a case file: investigation note, evidence, suspension, appeal, appeal decision."""

    __tablename__ = "hrm_case_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("hrm_cases.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # investigation | evidence | suspension | appeal | appeal_decision
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(12), nullable=True)  # appeal_decision: upheld | rejected
    starts_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmFieldStaff(Base):
    """An FMCG staff member's field job and monthly sales target (HR side; visits and orders stay in FMCG)."""

    __tablename__ = "hrm_field_staff"
    __table_args__ = (UniqueConstraint("employee_id", name="uq_hrm_field_staff_person"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    field_role: Mapped[str] = mapped_column(String(16))  # rep | van_sales | merchandiser | delivery | warehouse | supervisor
    monthly_sales_target: Mapped[float | None] = mapped_column(Numeric(16, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmRfidReader(Base):
    """A card reader that posts taps to the ERP with its own token (only a hash is kept)."""

    __tablename__ = "hrm_rfid_readers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HrmRfidCard(Base):
    """A staff card. One live card per person; a card number belongs to one person in a company."""

    __tablename__ = "hrm_rfid_cards"
    __table_args__ = (UniqueConstraint("tenant_id", "card_uid", name="uq_hrm_rfid_card"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hrm_employees.id"), index=True)
    card_uid: Mapped[str] = mapped_column(String(40))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# Ribdigi House field marketing (app/field_*.py)
#
# Internal to the software owner: every row carries the platform workspace's tenant_id.
# Customer companies never read these tables. Links to users and to converted companies are
# plain ids (no foreign key): a company can live on a desk database, and removing a person's
# sign-in must not remove the business history.
# ---------------------------------------------------------------------------


class MktSettings(Base):
    """Working hours, location rules and retention for the field team (one row per workspace)."""

    __tablename__ = "mkt_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), unique=True, index=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Africa/Accra")
    work_start: Mapped[str] = mapped_column(String(5), default="07:30")
    work_end: Mapped[str] = mapped_column(String(5), default="18:30")
    work_days: Mapped[list] = mapped_column(JSON, default=lambda: ["mon", "tue", "wed", "thu", "fri", "sat"])
    tracking_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    far_distance_m: Mapped[int] = mapped_column(Integer, default=200, server_default="200")
    rough_accuracy_m: Mapped[int] = mapped_column(Integer, default=100, server_default="100")
    short_visit_minutes: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    ping_retention_days: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    location_retention_days: Mapped[int] = mapped_column(Integer, default=365, server_default="365")
    report_required_before_check_in: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktMarketer(Base):
    """A field marketer's profile. The sign-in itself is a users row with role field_marketer."""

    __tablename__ = "mkt_marketers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_mkt_marketer_user"),
        UniqueConstraint("tenant_id", "code", name="uq_mkt_marketer_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    code: Mapped[str] = mapped_column(String(20))
    region: Mapped[str | None] = mapped_column(String(80), nullable=True)
    home_address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    emergency_contact: Mapped[str | None] = mapped_column(String(160), nullable=True)
    started_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    photo_key: Mapped[str | None] = mapped_column(String(400), nullable=True)
    # Consent: the notice the person read, and their own switch for live sharing while on duty.
    notice_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notice_accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sharing_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sharing_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    last_longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    last_accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    last_location_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktTerritory(Base):
    __tablename__ = "mkt_territories"
    __table_args__ = (UniqueConstraint("tenant_id", "name_key", name="uq_mkt_territory_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    name_key: Mapped[str] = mapped_column(String(120))
    regions: Mapped[list] = mapped_column(JSON, default=list)
    districts: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktTerritoryMember(Base):
    __tablename__ = "mkt_territory_members"
    __table_args__ = (UniqueConstraint("tenant_id", "territory_id", "user_id", name="uq_mkt_territory_member"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    territory_id: Mapped[str] = mapped_column(ForeignKey("mkt_territories.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)


class MktProspect(Base):
    """A business the field team registered or was given."""

    __tablename__ = "mkt_prospects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "phone_key", name="uq_mkt_prospect_phone"),
        UniqueConstraint("tenant_id", "email_key", name="uq_mkt_prospect_email"),
        UniqueConstraint("tenant_id", "reference", name="uq_mkt_prospect_ref"),
        Index("ix_mkt_prospects_assigned", "tenant_id", "assigned_to", "status"),
        Index("ix_mkt_prospects_status", "tenant_id", "status"),
        Index("ix_mkt_prospects_name", "tenant_id", "name_key"),
        Index("ix_mkt_prospects_created", "tenant_id", "created_at"),
        Index("ix_mkt_prospects_follow_up", "tenant_id", "next_follow_up_at"),
        Index("ix_mkt_prospects_geo", "tenant_id", "latitude", "longitude"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    reference: Mapped[str] = mapped_column(String(30))
    business_name: Mapped[str] = mapped_column(String(180))
    name_key: Mapped[str] = mapped_column(String(180))
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(40), nullable=True)
    business_size: Mapped[str | None] = mapped_column(String(20), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    digital_address: Mapped[str | None] = mapped_column(String(40), nullable=True)
    physical_address: Mapped[str | None] = mapped_column(String(400), nullable=True)
    region: Mapped[str | None] = mapped_column(String(80), nullable=True)
    district: Mapped[str | None] = mapped_column(String(120), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    contact_position: Mapped[str | None] = mapped_column(String(120), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    whatsapp: Mapped[str | None] = mapped_column(String(20), nullable=True)
    alt_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Duplicate keys. NULL when the business has no phone / email (NULLs do not collide).
    phone_key: Mapped[str | None] = mapped_column(String(20), nullable=True)
    email_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    social_links: Mapped[str | None] = mapped_column(String(500), nullable=True)
    interested_in: Mapped[str | None] = mapped_column(String(500), nullable=True)
    erp_interest: Mapped[str | None] = mapped_column(String(40), nullable=True)
    branch_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_software: Mapped[str | None] = mapped_column(String(200), nullable=True)
    challenges: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirements: Mapped[str | None] = mapped_column(Text, nullable=True)
    potential: Mapped[str | None] = mapped_column(String(20), nullable=True)
    potential_value: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    source: Mapped[str | None] = mapped_column(String(40), nullable=True)
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    status: Mapped[str] = mapped_column(String(30), default="new")
    status_changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    registered_by: Mapped[str] = mapped_column(String(36), index=True)
    assigned_to: Mapped[str | None] = mapped_column(String(36), nullable=True)
    territory_id: Mapped[str | None] = mapped_column(ForeignKey("mkt_territories.id"), nullable=True)
    last_interaction_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_follow_up_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktEvent(Base):
    """Timeline of one prospect: conversations, objections, status changes, assignments."""

    __tablename__ = "mkt_events"
    __table_args__ = (
        Index("ix_mkt_events_prospect", "tenant_id", "prospect_id", "at"),
        Index("ix_mkt_events_user", "tenant_id", "user_id", "at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    prospect_id: Mapped[str] = mapped_column(ForeignKey("mkt_prospects.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    # Who the work counts for (the assignee at the time), which may differ from the author.
    marketer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    kind: Mapped[str] = mapped_column(String(24))
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    from_value: Mapped[str | None] = mapped_column(String(60), nullable=True)
    to_value: Mapped[str | None] = mapped_column(String(60), nullable=True)
    important: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktTask(Base):
    """A follow-up, demonstration or meeting with a due time."""

    __tablename__ = "mkt_tasks"
    __table_args__ = (
        Index("ix_mkt_tasks_assignee", "tenant_id", "assigned_to", "status", "due_at"),
        Index("ix_mkt_tasks_due", "tenant_id", "status", "due_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    prospect_id: Mapped[str] = mapped_column(ForeignKey("mkt_prospects.id"), index=True)
    assigned_to: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(16), default="follow_up")
    due_at: Mapped[datetime] = mapped_column(DateTime)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="open")
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    overdue_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktAttendance(Base):
    """One period on duty: from work check-in to check-out."""

    __tablename__ = "mkt_attendance"
    __table_args__ = (
        Index("ix_mkt_attendance_user_day", "tenant_id", "user_id", "work_date"),
        Index("ix_mkt_attendance_day", "tenant_id", "work_date"),
        Index(
            "uq_mkt_attendance_open",
            "tenant_id",
            "user_id",
            unique=True,
            postgresql_where=text("checked_out_at IS NULL"),
            sqlite_where=text("checked_out_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    work_date: Mapped[date] = mapped_column(Date)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    in_latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    in_longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    in_accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    checked_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    out_latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    out_longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    out_accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    closed_by: Mapped[str | None] = mapped_column(String(12), nullable=True)  # self | system | admin
    flags: Mapped[list] = mapped_column(JSON, default=list)


class MktVisit(Base):
    """A visit to one business: arrival, departure, outcome and what the phone reported."""

    __tablename__ = "mkt_visits"
    __table_args__ = (
        Index("ix_mkt_visits_user_time", "tenant_id", "user_id", "checked_in_at"),
        Index("ix_mkt_visits_prospect", "tenant_id", "prospect_id", "checked_in_at"),
        Index("ix_mkt_visits_time", "tenant_id", "checked_in_at"),
        Index(
            "uq_mkt_visit_open",
            "tenant_id",
            "user_id",
            unique=True,
            postgresql_where=text("checked_out_at IS NULL"),
            sqlite_where=text("checked_out_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    prospect_id: Mapped[str] = mapped_column(ForeignKey("mkt_prospects.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    attendance_id: Mapped[str | None] = mapped_column(ForeignKey("mkt_attendance.id"), nullable=True)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    in_latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    in_longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    in_accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    distance_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checked_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    out_latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    out_longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    out_accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    out_distance_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(30), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    flags: Mapped[list] = mapped_column(JSON, default=list)


class MktPing(Base):
    """A shared position while on duty. Kept only for the configured number of days; never backed up."""

    __tablename__ = "mkt_pings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "captured_at", name="uq_mkt_ping"),
        Index("ix_mkt_pings_captured", "tenant_id", "captured_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    latitude: Mapped[float] = mapped_column(Numeric(9, 6))
    longitude: Mapped[float] = mapped_column(Numeric(9, 6))
    accuracy_m: Mapped[float | None] = mapped_column(Numeric(9, 1), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktPlannedVisit(Base):
    """A business allocated to a marketer for one day."""

    __tablename__ = "mkt_planned_visits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "prospect_id", "visit_date", name="uq_mkt_planned"),
        Index("ix_mkt_planned_day", "tenant_id", "visit_date", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    prospect_id: Mapped[str] = mapped_column(ForeignKey("mkt_prospects.id"), index=True)
    visit_date: Mapped[date] = mapped_column(Date)
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="planned")  # planned | done | missed
    visit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktReport(Base):
    """A marketer's daily activity report. Totals are counted by the server when it is sent."""

    __tablename__ = "mkt_reports"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "report_date", name="uq_mkt_report_day"),
        Index("ix_mkt_reports_status", "tenant_id", "status", "report_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    report_date: Mapped[date] = mapped_column(Date)
    totals: Mapped[dict] = mapped_column(JSON, default=dict)
    challenges: Mapped[str] = mapped_column(Text)
    feedback: Mapped[str] = mapped_column(Text)
    observations: Mapped[str] = mapped_column(Text)
    next_day_plan: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="submitted")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    late: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class MktReportEvent(Base):
    """History of a report: what was sent and decided, with the content as it stood."""

    __tablename__ = "mkt_report_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    report_id: Mapped[str] = mapped_column(ForeignKey("mkt_reports.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(24))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktAttachment(Base):
    __tablename__ = "mkt_attachments"
    __table_args__ = (Index("ix_mkt_attachments_owner", "tenant_id", "owner_type", "owner_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    owner_type: Mapped[str] = mapped_column(String(12))  # report | prospect | visit
    owner_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(20))
    storage_key: Mapped[str] = mapped_column(String(400))
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    caption: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktTarget(Base):
    __tablename__ = "mkt_targets"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "metric", "period", name="uq_mkt_target"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    metric: Mapped[str] = mapped_column(String(30))
    period: Mapped[str] = mapped_column(String(10))
    value: Mapped[float] = mapped_column(Numeric(14, 2))
    set_by: Mapped[str] = mapped_column(String(36))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktConversion(Base):
    """A prospect that became a paying customer, recorded by the software owner.

    Package and value are what was agreed on the day; nothing here changes a subscription,
    a price or a commission.
    """

    __tablename__ = "mkt_conversions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "prospect_id", name="uq_mkt_conversion_prospect"),
        UniqueConstraint("tenant_id", "customer_tenant_id", name="uq_mkt_conversion_company"),
        Index("ix_mkt_conversions_credit", "tenant_id", "converted_by", "converted_on"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    prospect_id: Mapped[str] = mapped_column(ForeignKey("mkt_prospects.id"), index=True)
    registered_by: Mapped[str] = mapped_column(String(36))
    converted_by: Mapped[str] = mapped_column(String(36))
    converted_on: Mapped[date] = mapped_column(Date)
    industry: Mapped[str] = mapped_column(String(40))
    package_code: Mapped[str] = mapped_column(String(40))
    billing_interval: Mapped[str] = mapped_column(String(10))
    value: Mapped[float] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="GHS")
    # The registered company, once it exists. No foreign key: it may sit on a desk database.
    customer_tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    customer_slug: Mapped[str | None] = mapped_column(String(80), nullable=True)
    customer_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(36))
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MktNoticeLog(Base):
    """One row per reminder already sent, so a scheduled scan never repeats itself."""

    __tablename__ = "mkt_notice_log"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_mkt_notice"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    key: Mapped[str] = mapped_column(String(160))
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# Ribdigi House CRM and WhatsApp (app/house_crm_*.py). Every row belongs to the platform workspace.
# Times are naive UTC.
# ---------------------------------------------------------------------------


class HcWhatsappNumber(Base):
    __tablename__ = "hc_whatsapp_numbers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    label: Mapped[str] = mapped_column(String(80))
    waba_id: Mapped[str] = mapped_column(String(40))
    phone_number_id: Mapped[str] = mapped_column(String(40), unique=True)
    display_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    verified_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    quality_rating: Mapped[str | None] = mapped_column(String(20), nullable=True)
    access_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_hint: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    status: Mapped[str] = mapped_column(String(16), default="connected")  # connected | error | disconnected
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_webhook_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HcContact(Base):
    __tablename__ = "hc_contacts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "phone_key", name="uq_hc_contacts_phone"),
        Index("ix_hc_contacts_name", "tenant_id", "name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(180))
    business_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Digits only, in international form: how an incoming WhatsApp number finds its record.
    phone_key: Mapped[str | None] = mapped_column(String(20), nullable=True)
    alt_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str | None] = mapped_column(String(400), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(60), nullable=True)
    category: Mapped[str] = mapped_column(String(20), default="prospect", index=True)  # prospect | house_customer | erp_tenant
    source: Mapped[str] = mapped_column(String(20), default="other")
    status: Mapped[str] = mapped_column(String(12), default="active", index=True)  # active | merged | archived
    linked_tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    linked_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"), nullable=True)
    linked_prospect_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    sales_owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    support_owner_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    marketing_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[list | None] = mapped_column(JSON, nullable=True)
    last_contact_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    merged_into_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HcConversation(Base):
    __tablename__ = "hc_conversations"
    __table_args__ = (
        UniqueConstraint("number_id", "contact_id", name="uq_hc_conversations_thread"),
        Index("ix_hc_conversations_list", "tenant_id", "last_message_at"),
        Index("ix_hc_conversations_changed", "tenant_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    number_id: Mapped[str] = mapped_column(String(36))
    contact_id: Mapped[str] = mapped_column(ForeignKey("hc_contacts.id"), index=True)
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | pending | resolved
    assignee_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    department: Mapped[str] = mapped_column(String(12), default="general")  # general | sales | support | technical
    topic: Mapped[str] = mapped_column(String(12), default="general")  # general | sales | support | complaint
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    unread_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    first_reply_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_preview: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HcMessage(Base):
    __tablename__ = "hc_messages"
    __table_args__ = (
        UniqueConstraint("wa_message_id", name="uq_hc_messages_wa"),
        UniqueConstraint("tenant_id", "client_ref", name="uq_hc_messages_client_ref"),
        Index("ix_hc_messages_thread", "conversation_id", "created_at"),
        Index("ix_hc_messages_period", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("hc_conversations.id"))
    direction: Mapped[str] = mapped_column(String(4))  # in | out | note
    kind: Mapped[str] = mapped_column(String(14), default="text")
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    wa_message_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    reply_to_wa_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="received")  # received | queued | sent | delivered | read | failed | note
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    media_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    media_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    media_mime: Mapped[str | None] = mapped_column(String(100), nullable=True)
    media_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    # From Meta's delivery receipt: whether the message is charged, and as what.
    billable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    pricing_category: Mapped[str | None] = mapped_column(String(24), nullable=True)
    template_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    client_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sent_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    status_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HcWebhookEvent(Base):
    __tablename__ = "hc_webhook_events"
    __table_args__ = (UniqueConstraint("body_sha256", name="uq_hc_webhook_events_body"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    body_sha256: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(8), default="pending", index=True)  # pending | done | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HcQuickReply(Base):
    __tablename__ = "hc_quick_replies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    title: Mapped[str] = mapped_column(String(80))
    body: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HcQuote(Base):
    """Ties an ERP quotation of Ribdigi House to the CRM contact and chat it was made for."""

    __tablename__ = "hc_quotes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    contact_id: Mapped[str] = mapped_column(ForeignKey("hc_contacts.id"), index=True)
    quotation_id: Mapped[str] = mapped_column(ForeignKey("sales_quotations.id"), unique=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sent_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class HcSupportAccess(Base):
    """A time-limited permission to run support actions on one company."""

    __tablename__ = "hc_support_access"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    # The company being helped. No foreign key: it may live in a desk database.
    company_id: Mapped[str] = mapped_column(String(36), index=True)
    company_name: Mapped[str] = mapped_column(String(200))
    requested_by: Mapped[str] = mapped_column(String(36), index=True)
    reason: Mapped[str] = mapped_column(String(500))
    ticket_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    minutes: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending | active | ended | expired | rejected
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class HcSupportAction(Base):
    __tablename__ = "hc_support_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    access_id: Mapped[str] = mapped_column(ForeignKey("hc_support_access.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HcTemplate(Base):
    """A WhatsApp template drafted here, and its state at Meta."""

    __tablename__ = "hc_templates"
    __table_args__ = (UniqueConstraint("tenant_id", "waba_id", "name", "language", name="uq_hc_template"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    waba_id: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(12))
    category: Mapped[str] = mapped_column(String(16))  # MARKETING | UTILITY
    header_format: Mapped[str | None] = mapped_column(String(12), nullable=True)  # TEXT | IMAGE | DOCUMENT | VIDEO
    header_text: Mapped[str | None] = mapped_column(String(60), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    footer: Mapped[str | None] = mapped_column(String(60), nullable=True)
    examples: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")
    meta_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HcCampaign(Base):
    __tablename__ = "hc_campaigns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(32))
    # No foreign key: numbers hold credentials and are left out of backups.
    number_id: Mapped[str] = mapped_column(String(36))
    template_name: Mapped[str] = mapped_column(String(120))
    template_language: Mapped[str] = mapped_column(String(12))
    params: Mapped[list] = mapped_column(JSON, default=list)
    media_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    media_mime: Mapped[str | None] = mapped_column(String(100), nullable=True)
    media_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    segment: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    unit_cost: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str] = mapped_column(String(36))
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class HcCampaignRecipient(Base):
    __tablename__ = "hc_campaign_recipients"
    __table_args__ = (
        UniqueConstraint("campaign_id", "contact_id", name="uq_hc_campaign_recipient"),
        Index("ix_hc_recipient_queue", "campaign_id", "status", "next_try_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("hc_campaigns.id"))
    contact_id: Mapped[str] = mapped_column(ForeignKey("hc_contacts.id"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | sending | sent | failed | skipped
    message_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HcAutomation(Base):
    __tablename__ = "hc_automations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    trigger: Mapped[str] = mapped_column(String(32))
    conditions: Mapped[dict] = mapped_column(JSON, default=dict)
    actions: Mapped[list] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_by: Mapped[str] = mapped_column(String(36))
    enabled_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class HcAutomationRun(Base):
    __tablename__ = "hc_automation_runs"
    __table_args__ = (UniqueConstraint("automation_id", "dedupe_key", name="uq_hc_automation_run"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    automation_id: Mapped[str] = mapped_column(ForeignKey("hc_automations.id"), index=True)
    subject_type: Mapped[str] = mapped_column(String(20))
    subject_id: Mapped[str] = mapped_column(String(36))
    dedupe_key: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending | running | done | failed | skipped | unmatched
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    done_actions: Mapped[int] = mapped_column(Integer, default=0)
    log: Mapped[list] = mapped_column(JSON, default=list)
    # Records the actions made, so that they never set off another rule.
    created_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PartyImportBatch(Base):
    """One committed customer or supplier import: what it created, and whether it was undone."""

    __tablename__ = "party_import_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    filename: Mapped[str] = mapped_column(String(200))
    file_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="committed")
    record_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    undone_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    undo_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class ApprovalRequest(Base):
    """An action above a company limit, waiting for someone other than its author to decide."""

    __tablename__ = "approval_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    requested_by: Mapped[str] = mapped_column(String(36))
    requested_login: Mapped[str | None] = mapped_column(String(36), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    store_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    amount: Mapped[float] = mapped_column(Numeric(18, 2))
    summary: Mapped[str] = mapped_column(String(300))
    request_note: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    result_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LicenceActivation(Base):
    """An activation code for the lifetime (own-machine) edition. Only a hash of the code is kept; it is shown once."""

    __tablename__ = "licence_activations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    code_hint: Mapped[str] = mapped_column(String(8))
    company: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80))
    admin_email: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str] = mapped_column(String(30), default="retail")
    status: Mapped[str] = mapped_column(String(12), default="issued", index=True)  # issued|activated|cancelled
    machine: Mapped[str | None] = mapped_column(String(24), nullable=True)
    licence_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Lifetime plan (starter|business) and extra branches bought. NULL plan = a licence from before plans: no limits.
    plan: Mapped[str | None] = mapped_column(String(12), nullable=True)
    extra_branches: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
class SecurityEvent(Base):
    """Platform-wide, append-only security event with a hash chain (Security Operations Centre).

    No foreign keys on purpose: an event must survive a deleted company and may have no company
    at all (an attacker probing the sign-in page).
    """

    __tablename__ = "security_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    severity: Mapped[str] = mapped_column(String(10), index=True)  # low|medium|high|critical
    reason: Mapped[str] = mapped_column(String(500))
    response: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    endpoint: Mapped[str | None] = mapped_column(String(300), nullable=True)
    method: Mapped[str | None] = mapped_column(String(10), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open|resolved
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    integrity_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class SecurityAlert(Base):
    """Durable alert queue: one row per alert, retried until delivered, de-duplicated by key."""

    __tablename__ = "security_alerts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    event_id: Mapped[str] = mapped_column(String(36), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), index=True)
    severity: Mapped[str] = mapped_column(String(10), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending|sent|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    suppressed_count: Mapped[int] = mapped_column(Integer, default=0)
    sent_channels: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class IpBlock(Base):
    """An IP address refused at the front door. Automatic blocks always expire."""

    __tablename__ = "ip_blocks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    ip_address: Mapped[str] = mapped_column(String(64), index=True)
    reason: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(10), default="auto")  # auto|manual
    status: Mapped[str] = mapped_column(String(10), default="active", index=True)  # active|lifted
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)  # None = until lifted
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    lifted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class SecuritySetting(Base):
    """Owner-set security options (alert recipients and levels). Secrets never live here."""

    __tablename__ = "security_settings"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
