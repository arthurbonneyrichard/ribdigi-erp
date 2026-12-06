"""The feature registry: every part of the product a subscription package can switch off.

Routes are code, so which routes belong to a feature is declared here. Which packages include a
feature has a default here and can be changed by the platform owner (``package_features``).
Anything not listed is part of every package.

``tiers`` gives the lowest built-in package that includes the feature, by desk or industry:
``retail`` (also pharmacy and wholesale unless listed), ``restaurant`` and ``other`` (hotel,
bakery, FMCG, gym, HRM). ``None`` means the desk does not offer it at all.

``mode`` says what a locked feature refuses:
* ``block``    - everything, including reading (analytics, reports, add-on modules);
* ``readonly`` - new use only. Reading and deleting what the company already made still works.

``exempt`` rules are never refused: they finish something the company has already promised to
its own customers or staff (an open layaway, a paid order, a cheque already received).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STARTER, PRO, ENT = "starter", "professional", "enterprise"
RETAIL_DESK = frozenset({"retail", "pharmacy", "wholesale", "hospital"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def desk_of(industry: str | None) -> str:
    value = (industry or "").strip().lower()
    if value in RETAIL_DESK:
        return "retail"
    if value == "restaurant":
        return "restaurant"
    return "other"


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    tiers: dict
    mode: str = "readonly"
    routes: tuple[str, ...] = ()
    exempt: tuple[str, ...] = ()
    # Whole modules that leave the company's module list while this feature is locked.
    modules: tuple[str, ...] = ()
    # Screens (frontend paths) that belong to the feature.
    nav: tuple[str, ...] = ()
    # The feature is only part of its screen: say so there, but keep the screen and its menu entry.
    partial: bool = False
    _routes: tuple = field(default=(), compare=False)
    _exempt: tuple = field(default=(), compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_routes", tuple(_compile(r) for r in self.routes))
        object.__setattr__(self, "_exempt", tuple(_compile(r) for r in self.exempt))

    @property
    def page(self) -> str:
        """How the app treats the screens: ``locked``, ``banner`` (view only) or ``partial``."""
        if self.partial:
            return "partial"
        return "locked" if self.mode == "block" else "banner"

    def tier_for(self, industry: str | None) -> str | None:
        value = (industry or "").strip().lower()
        if value in self.tiers:
            return self.tiers[value]
        return self.tiers.get(desk_of(value))

    def covers(self, method: str, path: str) -> bool:
        """Whether this route template belongs to the feature (exempt routes do not)."""
        if any(_hit(rule, method, path) for rule in self._exempt):
            return False
        return any(_hit(rule, method, path) for rule in self._routes)

    def refuses(self, method: str) -> bool:
        """Whether a locked company is refused this method on one of the feature's routes."""
        method = method.upper()
        if method == "OPTIONS":
            return False
        if self.mode == "block":
            return True
        return method not in SAFE_METHODS and method != "DELETE"


def _compile(rule: str):
    methods, pattern = rule.split(" ", 1)
    return (None if methods == "*" else frozenset(methods.split("|")), re.compile(pattern))


def _hit(rule, method: str, path: str) -> bool:
    methods, pattern = rule
    if methods is not None and method.upper() not in methods:
        return False
    return pattern.fullmatch(path) is not None


def _tiers(retail: str | None, restaurant: str | None, other: str | None, **industries) -> dict:
    return {"retail": retail, "restaurant": restaurant, "other": other, **industries}


_ALL = (
    # --- Whole modules that only the other desks keep for Professional and up (unchanged there).
    Feature("purchasing", "Purchasing", _tiers(STARTER, STARTER, PRO), mode="block", modules=("purchasing",), nav=("/purchasing",)),
    Feature("tax_returns", "Tax", _tiers(STARTER, STARTER, PRO), mode="block", modules=("tax",), nav=("/tax",)),
    Feature("store_network", "Stores and branches", _tiers(STARTER, STARTER, PRO), mode="block", modules=("stores",), nav=("/stores",)),
    Feature("credit_module", "Customer and supplier credit", _tiers(STARTER, STARTER, PRO), mode="block", modules=("credit",)),
    # --- Features
    Feature(
        "customer_credit", "Credit ageing, statements and credit limits", _tiers(PRO, PRO, STARTER), mode="block",
        routes=(
            r"* /credit/(aging|customers|suppliers|invoices|purchase-invoices)(/.*)?",
            r"PATCH /customers/\{customer_id\}/credit-limit",
            r"* /suppliers/\{supplier_id\}/payment-schedule",
        ),
        nav=("/credit",), partial=True,
    ),
    Feature("audit_trail", "Audit trail", _tiers(PRO, PRO, PRO), mode="block", routes=(r"* /audit-logs(/.*)?",), nav=("/audit",)),
    Feature(
        "ai", "AI insights, predictions and report generator", _tiers(ENT, ENT, PRO), mode="block",
        routes=(r"* /ai(/.*)?",), nav=("/ai",),
    ),
    Feature(
        "online_store", "Online store", _tiers(ENT, None, None, wholesale=None),
        routes=(r"* /ecommerce(/.*)?",), exempt=(r"POST /ecommerce/orders/.*",), nav=("/ecommerce",),
    ),
    Feature(
        "restaurant_website", "Website, online ordering and online booking", _tiers(None, ENT, None),
        routes=(r"* /restaurant/(booking-link|online-orders)(/.*)?", r"* /restaurant/menu/site-(design|image)"),
        nav=("/restaurant?tab=booking",),
    ),
    Feature(
        "digital_menu", "Digital menu and display boards", _tiers(None, ENT, None),
        routes=(r"* /restaurant/menu(/(?!site-).*)?",), nav=("/restaurant/menu",),
    ),
    Feature(
        "order_alerts", "Order and booking alerts (email and WhatsApp)", _tiers(STARTER, PRO, STARTER),
        routes=(r"* /restaurant/alerts(/test)?", r"* /online-alerts(/test)?"),
    ),
    Feature(
        "delivery", "Delivery zones, riders and Mobile Money prompts", _tiers(None, PRO, None),
        routes=(
            r"* /restaurant/delivery-zones(/.*)?",
            r"POST /restaurant/orders/\{order_id\}/rider",
            r"POST /restaurant/till/momo(/.*)?",
        ),
    ),
    Feature(
        "guest_growth", "Gift cards, loyalty points, happy hours and tips share-out", _tiers(None, PRO, None),
        routes=(
            r"POST /restaurant/gift-cards",
            r"PUT /restaurant/happy-hours",
            r"POST /restaurant/orders/\{order_id\}/guest",
            r"POST|PUT|PATCH /restaurant/tips(/.*)?",
        ),
        exempt=(r"POST /restaurant/tips/runs/\{run_id\}/(approve|pay|cancel)",),
    ),
    Feature(
        "gift_loyalty", "Gift cards and loyalty points", _tiers(PRO, None, None),
        routes=(r"POST /gift-cards(/sell)?", r"POST /customers/\{party_id\}/loyalty"), nav=("/gift-cards",),
    ),
    Feature("momo_prompts", "Mobile Money prompts", _tiers(PRO, None, None), routes=(r"POST /pos/momo(/.*)?",)),
    # Open layaways can still take payments or be cancelled.
    Feature("layaway", "Layaway", _tiers(PRO, None, None), routes=(r"POST /pos/layaways",)),
    Feature("serials", "Serial-number tracking", _tiers(PRO, None, None)),
    Feature(
        "promotions", "Coupons and promotions", _tiers(PRO, PRO, STARTER),
        routes=(r"POST|PUT|PATCH /sales/coupons(/.*)?", r"PUT /pos/offers"),
    ),
    Feature(
        "barcode_labels", "Barcode generation, labels and weighing scales", _tiers(PRO, STARTER, STARTER), mode="block",
        routes=(r"* /products/.*/barcode/(generate|label)", r"PUT /pos/scale"),
    ),
    Feature(
        "multi_warehouse", "Extra warehouses and stock transfers", _tiers(PRO, STARTER, STARTER),
        routes=(r"POST /(inventory/stock-transfers|stores/transfers)(/.*)?",),
        exempt=(r"POST /(inventory/stock-transfers|stores/transfers)/\{transfer_id\}/(receive|reject|cancel)",),
    ),
    Feature(
        "price_tiers", "Quantity and customer-group price tiers", _tiers(PRO, STARTER, STARTER, wholesale=STARTER),
        routes=(r"POST|PUT|PATCH /products/\{product_id\}/price-tiers(/.*)?",),
    ),
    Feature(
        "warehouse_bins", "Warehouse bins", _tiers(ENT, ENT, STARTER), nav=("/inventory/bins",),
        routes=(r"* /inventory/bins(/.*)?",), exempt=(r"POST /inventory/bins/take-out",),
    ),
    Feature(
        "crm", "CRM leads and follow-ups", _tiers(PRO, STARTER, STARTER), routes=(r"* /crm(/.*)?",),
        nav=("/sales/crm",),
    ),
    Feature(
        "advanced_reports", "Detailed reports and Excel or PDF export", _tiers(PRO, PRO, STARTER), mode="block",
        routes=(
            r"* /reports/sales/(salesperson|customers|by-store|by-department)",
            r"* /(reports|accounting)/balance-sheet",
            r"* /reports/cash-flow",
        ),
        nav=tuple(f"/reports?tab={tab}" for tab in ("salesperson", "customers", "stores", "departments", "cashflow", "balancesheet")),
        partial=True,
    ),
    Feature("report_schedules", "Scheduled report emails", _tiers(PRO, PRO, STARTER), routes=(r"* /reports/schedules(/.*)?",)),
    # Manual backup and restore are in every package.
    Feature(
        "scheduled_backup", "Scheduled backups", _tiers(PRO, PRO, PRO), routes=(r"PATCH /backup/settings",),
        nav=("/backup",), partial=True,
    ),
    Feature(
        "bank_tools", "Bank reconciliation, cheques and budgets", _tiers(PRO, PRO, STARTER),
        routes=(
            r"* /accounting/(bank-connections|bank-statements|cheques|budgets|budget-vs-actual)(/.*)?",
            r"* /reports/expenses/budget-vs-actual",
        ),
        exempt=(r"POST /accounting/cheques/\{cheque_id\}/(deposit|clear|bounce|cancel)",),
    ),
    Feature(
        "cost_centres", "Cost centres", _tiers(ENT, ENT, STARTER), routes=(r"* /accounting/cost-centres(/.*)?",),
        nav=("/accounting/cost-centres",),
    ),
    Feature("custom_roles", "Custom roles", _tiers(PRO, PRO, STARTER), routes=(r"POST|PUT|PATCH /roles(/.*)?",)),
    Feature(
        "purchase_approvals", "Purchase requests, approvals and reorder suggestions", _tiers(PRO, PRO, STARTER),
        routes=(r"* /purchasing/(requests|suggestions)(/.*)?",),
        exempt=(r"POST /purchasing/requests/\{request_id\}/reject",),
    ),
    Feature(
        "hr_payroll", "Payroll and staff loans", _tiers(PRO, PRO, STARTER),
        routes=(r"* /hrm/(payroll|payslips|loans|part-pay|statutory-rates|leave-encashments)(/.*)?",),
    ),
    Feature(
        "hr_advanced", "Performance, recruitment, case work and attendance devices", _tiers(ENT, ENT, STARTER),
        routes=(r"* /hrm/(reviews|objectives|succession|vacancies|candidates|interviews|cases|biometric|rfid|insights|assistant|field-workforce)(/.*)?",),
    ),
    Feature("automation", "Automation rules", _tiers(ENT, ENT, STARTER), routes=(r"* /automation(/.*)?",), nav=("/company/automation",)),
    Feature(
        "api_access", "API keys and webhooks", _tiers(ENT, ENT, STARTER),
        routes=(r"* /(api-keys|webhooks)(/.*)?",), nav=("/integrations",),
    ),
)

FEATURES: dict[str, Feature] = {f.key: f for f in _ALL}


def matching(method: str, path: str) -> list[Feature]:
    return [f for f in _ALL if f.covers(method, path)]
