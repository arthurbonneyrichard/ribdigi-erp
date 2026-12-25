from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path as FsPath

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, TypeAdapter, ValidationError as PydanticValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Annotated, Literal
import asyncio
import html as _html_lib
import logging

from app.email_design import EmailDesignPreview, EmailDesignUpdate

from app import models as m
from app.db import get_db
from app.idempotency import idempotent
from app.inventory import apply_line_items_stock, apply_stock_change
from app.rbac import (
    RECORD_SCOPE_KEY,
    VALID_ROLES,
    apply_created_by_scope,
    assert_record_access,
    has_explicit_permission,
    list_role_catalog,
    normalize_record_scope,
    permissions_for_role,
    record_scope_from_permissions,
    serialize_user,
)
from app import custom_roles as custom_roles_svc
from app import entitlements
from app import org_units as org_units_svc
from app import api_keys as api_keys_svc
from app import webhooks as webhooks_svc
from app import onboarding as onboarding_svc
from app import ai as ai_svc
from app import ai_digest as ai_digest_svc
from app import ai_security as ai_security_svc
from app import ai_inventory as ai_inventory_svc
from app import ai_sales as ai_sales_svc
from app import ai_expenses as ai_expenses_svc
from app import ai_reports as ai_reports_svc
from app import ai_customer as ai_customer_svc
from app import ai_documents as ai_documents_svc
from app import purchasing as purchasing_svc
from app import purchase_requests as purchase_requests_svc
from app import purchase_suggestions as purchase_suggestions_svc
from app import sales as sales_svc
from app import sales_docs as sales_docs_svc
from app import catalog as catalog_svc
from app import pos as pos_svc
from app import expenses as expenses_svc
from app import tax as tax_svc
from app import stores as stores_svc
from app import credit as credit_svc
from app import reports as reports_svc
from app import report_export as report_export_svc
from app import report_schedules as report_schedules_svc
from app import notifications as notifications_svc
from app import audit as audit_svc
from app.middleware import client_ip_from_request
from app import auth_guard
from app import user_guard
from app.locks import lock_row
from app import backup as backup_svc
from app import tenants as tenants_svc
from app import packages as packages_svc
from app import storage as storage_svc
from app import logo_media as logo_media_svc
from app.honesty import money_json, optional_honest_narrative, require_honest_narrative
from app.schemas import validate_e164_phone_value
from app import cheques as cheques_svc
from app import stock_counts as stock_counts_svc
from app import catalog_meta as catalog_meta_svc
from app import product_images as product_images_svc
from app import party_contacts as party_contacts_svc
from app import barcodes as barcodes_svc
from app import printers_api as printers_api_mod
from app.config import settings
from app.schemas import (
    PosTillReturnCreate,
    BrandCreate,
    BrandUpdate,
    BackupSettingsUpdate,
    BackupCreateBody,
    BackupVerifyBody,
    BackupRestoreBody,
    BackupJobStatusFilterValue,
    ReportScheduleCreate,
    ReportScheduleUpdate,
    ReportTypeValue,
    ReportExportFormatValue,
    ScheduleFrequencyValue,
    JobNameValue,
    OnboardingStepIdValue,
    UuidIdValue,
    BalanceSheetCompareValue,
    CreditAgingKindValue,
    InventoryValuationMethodValue,
    ChequeDirectionValue,
    ChequeStatusValue,
    PartyStatusValue,
    StockCountReportStatusValue,
    TransferReportStatusValue,
    PendingPoReportStatusValue,
    PurchaseOrderStatusValue,
    PurchaseInvoiceStatusValue,
    SalesInvoiceStatusValue,
    PurchaseRequestStatusValue,
    SalesQuotationStatusValue,
    SalesOrderStatusValue,
    ReturnReportStatusValue,
    ReportExportStatusValue,
    ReportExportReasonValue,
    TenantStatusFilterValue,
    ApiKeyStatusFilterValue,
    ApiKeyCreate,
    ExpenseStatusFilterValue,
    JournalStatusFilterValue,
    CashTransferKindFilterValue,
    PosSessionStatusFilterValue,
    TaxFilingJurisdictionValue,
    BankStatementStatusFilterValue,
    WebhookDeliveryStatusFilterValue,
    AuditModuleValue,
    AuditActionValue,
    TenantRefValue,
    RoleKeyValue,
    RoleRefValue,
    BankStatementNotesValue,
    AuditEntityValue,
    ProductBarcodeValue,
    ReceiptOverrideToValue,
    FiniteMoneyValue,
    ProductSearchQueryValue,
    IsoDateQueryValue,
    SalesReturnReportReasonValue,
    PurchaseReturnReportReasonValue,
    MovementTypeValue,
    StockAdjustReasonValue,
    WebhookCreate,
    WebhookUpdate,
    BarcodeSymbologyValue,
    AiDocumentTypeValue,
    NotificationCategoryValue,
    NotificationStatusValue,
    CreditLimitUpdate,
    CustomerPaymentCreate,
    EarlyPaySettingsUpdate,
    SalesInvoiceNumberingUpdate,
    SalesSettingsUpdate,
    PurchasingNumberingUpdate,
    AccountingSettingsUpdate,
    PosSettingsUpdate,
    DocumentNumberingFields,
    PrintBrandingUpdate,
    InvoiceTemplateValue,
    ReceiptPaperValue,
    InvoicePrintFormatValue,
    DocumentPrintFormatValue,
    MarketListPaperValue,
    ReceiptPrintFormatValue,
    ReceiptChannelValue,
    E164PhoneValue,
    EmailVerifyConfirm,
    ResendVerificationRequest,
    ExchangeRateRefresh,
    ExchangeRateUpsert,
    CurrencyCodeValue,
    FxAutoRefreshUpdate,
    BankConnectionCreate,
    BankConnectionUpdate,
    BankAutoClearBody,
    BankStatementCreateBody,
    BankStatementMatchBody,
    BankClearGroupBody,
    ExpenseCategoryCreate,
    ExpenseCategoryUpdate,
    ExpenseCreate,
    AiDocumentExpenseCreate,
    AiChatBody,
    AiCustomerAssistBody,
    AiReportsGenerateBody,
    AiReportsExportBody,
    AiReportTemplateCreateBody,
    AiLowStockPredictionRequestsBody,
    AiDocumentPurchaseInvoiceCreate,
    ExpenseDecision,
    ExpenseReject,
    ExpenseThresholdUpdate,
    ExpenseUpdate,
    GrnCreate,
    FmcgRouteCreate,
    FmcgRouteStopCreate,
    FmcgCustomerAssignmentUpsert,
    FmcgDispatchCreate,
    FmcgRouteStopDeliveryUpdate,
    FmcgSchemePreview,
    FmcgTradeSchemeActiveUpdate,
    FmcgTradeSchemeCreate,
    HotelCheckoutBody,
    HotelCloseBill,
    HotelServiceChargeBody,
    HotelTimingFeeBody,
    HotelFolioServiceChargeCreate,
    HotelGroupReservationCreate,
    HotelReservationUpdate,
    HotelServiceCreate,
    HotelServiceUpdate,
    HotelFolioNotesUpdate,
    HotelNightAuditRun,
    HotelSettingsUpdate,
    HotelExtendStay,
    HotelFolioChargeCreate,
    HotelFolioChargeTransfer,
    HotelFolioChargeVoid,
    HotelFolioPaymentCreate,
    HotelFolioPaymentRefund,
    HotelGuestCreate,
    HotelGuestMerge,
    HotelGuestUpdate,
    HotelHousekeepingComplete,
    HotelHousekeepingCreate,
    HotelListKindValue,
    HotelMaintenanceCreate,
    HotelMoveRoom,
    HotelReservationCreate,
    HotelReservationDuplicate,
    HotelRoomCreate,
    HotelRoomUpdate,
    HotelReservationStatusValue,
    HotelRoomStatusValue,
    HotelHousekeepingStatusValue,
    HotelRatePlanCreate,
    HotelRatePlanUpdate,
    HotelDepositSettle,
    HotelGuestRequestCreate,
    HotelLostFoundCreate,
    HotelCashierShiftOpen,
    HotelCashierShiftClose,
    HotelEventCreate,
    JournalCreate,
    JournalUnpost,
    ChequeLifecycleReason,
    PeriodCloseBody,
    PeriodReopenBody,
    CreditLimitOverrideBody,
    Login,
    StaffLogin,
    NotificationPreferencesUpdate,
    PartyCreate,
    PartyUpdate,
    PartyContactCreate,
    PartyContactUpdate,
    CustomerGroupCreate,
    CustomerGroupUpdate,
    PlatformGrantAccess,
    PlatformStaffCreate,
    PlatformStaffUpdate,
    PlatformRevokeAccess,
    AccountCreate,
    CashTransferCreate,
    PasswordResetConfirm,
    PasswordResetRequest,
    PosSaleCreate,
    PosDeviceHeartbeat,
    PosOfflineAuthorize,
    PosOfflineDeviceBlock,
    PosOfflineResolve,
    PosOfflineStatusQuery,
    PosSessionClose,
    PosSessionOpeningCash,
    PosSessionOpen,
    PosCashMovementCreate,
    PosDrawerOpen,
    PrescriptionCreate,
    PrescriptionStatusUpdate,
    PrescriptionDispense,
    BatchHoldCreate,
    BatchHoldRelease,
    ProductCategoryCreate,
    ProductCategoryUpdate,
    ProductCreate,
    ProductImagePrimaryUpdate,
    ProductPriceTierCreate,
    ProductVariantCreate,
    ProductVariantUpdate,
    ProfileUpdate,
    PurchaseOrderCreate,
    PurchaseOrderAmend,
    PurchaseOrderCancel,
    PurchaseInvoiceCancel,
    PurchaseRequestCreate,
    PurchaseRequestConvert,
    PurchaseRequestReject,
    PurchaseApprovalSettingsUpdate,
    LowStockSuggestionsCreate,
    UnitOfMeasureCreate,
    UnitOfMeasureUpdate,
    UnitConvertPreview,
    PurchaseInvoiceCreate,
    PurchaseInvoiceUpdate,
    PurchaseReturnCreate,
    PurchaseReturnCancel,
    RecurringExpenseCreate,
    RecurringExpenseUpdate,
    RecurringSkipNext,
    RefreshRequest,
    SalesInvoiceCreate,
    CouponCreate,
    CouponUpdate,
    CouponValidate,
    OtherIncomeCreate,
    SalesOrderCreate,
    SalesOrderCancel,
    SalesInvoiceCancel,
    SalesOrderConfirm,
    SalesOrderFulfill,
    SalesQuotationCreate,
    SalesQuotationReject,
    SalesReturnCreate,
    SalesReturnCancel,
    SalesReturnPost,
    SmsTestRequest,
    StockAdjust,
    StockMove,
    StockOut,
    OpeningStockCreate,
    OpeningBalanceCreate,
    AccountUpdate,
    StockTransferCreate,
    StockTransferReject,
    StoreCreate,
    StoreUpdate,
    StoreDrawerSettingsUpdate,
    StoreReorderPolicyUpdate,
    WarehouseReorderPolicyUpdate,
    InventoryFefoSettingsUpdate,
    SupplierPaymentCreate,
    TaxCalculateRequest,
    TaxCreate,
    TaxUpdate,
    TenantCreate,
    TenantProfileUpdate,
    TenantSuspendRequest,
    TenantDeleteConfirm,
    TenantSelfDeleteConfirm,
    TenantSubscriptionAssign,
    TenantModulesUpdate,
    TenantAdminPasswordReset,
    TenantIndustryChange,
    TenantStoreLimitUpdate,
    TenantMaxStoresOverrideUpdate,
    TransactionCreate,
    EmailTestRequest,
    EmailSettingsUpdate,
    SmsSettingsUpdate,
    TwoFactorConfirm,
    TwoFactorDisable,
    ChangePasswordRequest,
    TwoFactorVerify,
    WebAuthnLoginOptions,
    WebAuthnPasswordlessStart,
    WebAuthnLoginVerify,
    WebAuthnRegisterVerify,
    UserCreate,
    UserUpdate,
    UserStoreMembershipsReplace,
    CustomRoleCreate,
    CustomRoleUpdate,
    BranchCreate,
    BranchUpdate,
    DepartmentCreate,
    DepartmentUpdate,
    ProductUpdate,
    StockCountCreate,
    StockCountCancel,
    StockCountItemsUpdate,
    WarehouseCreate,
    WarehouseUpdate,
)

from app.http_errors import TenantSeedError, http_exception_for_tenant_create_failure
from app import schema_compat
from app.security import (
    create_access_token,
    current_claims,
    hash_password,
    hash_token,
    issue_one_time_token,
    issue_refresh_token,
    optional_platform_ops_claims,
    require_permission,
    require_platform_permission,
    require_roles,
    validate_password_strength,
    verify_password,
    upgrade_hash_if_needed,
)
from app import totp as totp_svc
from app import platform_staff as platform_staff_svc
from app import platform_reports as platform_reports_svc
from app import user_accounts as user_accounts_svc
from app import desk_routing
from app.db import set_desk
from app.desks import desk_for_industry
from app import hotel as hotel_svc
from app import hotel_pms as hotel_pms_svc
from app import hotel_jobs as hotel_jobs_mod
from app import fmcg as fmcg_svc
from app import pharmacy as pharmacy_svc
from app.rbac import (
    HOUSE_CRM_ROLES,
    INTERNAL_ONLY_ROLES,
    PLATFORM_ROLES,
    can_assign_company_admin,
    is_platform_owner_role,
    is_platform_role,
    is_platform_tenant_delete_role,
)

api = APIRouter(prefix="/api/v1")


def require_pos_permission(action: str = "read"):
    """POS storefront permission plus the industry desk. Wholesale and FMCG stay off the till."""

    async def dep(claims: dict = Depends(require_permission("pos", action))) -> dict:
        from app.industry_dashboard import assert_pos_for_industry

        assert_pos_for_industry(claims)
        return claims

    return dep


api.include_router(printers_api_mod.router)
from app import commerce_extras_api as commerce_extras_api_mod
from app import retail_offers_api as retail_offers_api_mod
from app import billing_api as billing_api_mod
from app import restaurant_api as restaurant_api_mod

from app import entitlements  # noqa: E402

api.include_router(commerce_extras_api_mod.router)
api.include_router(billing_api_mod.router)
from app import packages_api as packages_api_mod  # noqa: E402

api.include_router(packages_api_mod.router)
api.include_router(restaurant_api_mod.router)
api.include_router(restaurant_api_mod.public_router)
api.include_router(restaurant_api_mod.order_public_router)
api.include_router(restaurant_api_mod.site_public_router)
from app import pos_lock_api as pos_lock_api_mod  # noqa: E402
from app import restaurant_menu_api as restaurant_menu_api_mod  # noqa: E402

api.include_router(pos_lock_api_mod.router)
api.include_router(restaurant_menu_api_mod.router)
api.include_router(restaurant_menu_api_mod.public_router)
from app import hotel_shop_api as hotel_shop_api_mod

api.include_router(hotel_shop_api_mod.router)
from app import hotel_invoices_api as hotel_invoices_api_mod  # noqa: E402

api.include_router(hotel_invoices_api_mod.router)
from app import hotel_channels_api as hotel_channels_api_mod  # noqa: E402

api.include_router(hotel_channels_api_mod.router)
api.include_router(hotel_channels_api_mod.public_router)
from app import till_payments_api as till_payments_api_mod  # noqa: E402

for _till_router in till_payments_api_mod.ROUTERS:
    api.include_router(_till_router)
from app import pos_extras_api as pos_extras_api_mod  # noqa: E402

api.include_router(pos_extras_api_mod.router)
api.include_router(pos_extras_api_mod.serial_router)
api.include_router(retail_offers_api_mod.router)
api.include_router(retail_offers_api_mod.scale_router)
from app import bakery_api as bakery_api_mod  # noqa: E402
from app import fmcg_orders as fmcg_orders_svc  # noqa: E402
from app import fmcg_orders_api as fmcg_orders_api_mod  # noqa: E402
from app import fmcg_batches_api as fmcg_batches_api_mod  # noqa: E402
from app import fmcg_van_api as fmcg_van_api_mod  # noqa: E402
from app import fmcg_quality_api as fmcg_quality_api_mod  # noqa: E402
from app import fmcg_promos_api as fmcg_promos_api_mod  # noqa: E402
from app import fmcg_warehouse_api as fmcg_warehouse_api_mod  # noqa: E402
from app import fmcg_fleet_api as fmcg_fleet_api_mod  # noqa: E402
from app import fmcg_tracking_api as fmcg_tracking_api_mod  # noqa: E402
from app import fmcg_forecast_api as fmcg_forecast_api_mod  # noqa: E402
from app import fmcg_reports_api as fmcg_reports_api_mod  # noqa: E402
from app import fmcg_merch_api as fmcg_merch_api_mod  # noqa: E402
from app import fmcg_landed_api as fmcg_landed_api_mod  # noqa: E402
from app import fmcg_mfg_api as fmcg_mfg_api_mod  # noqa: E402
from app import fmcg_assistant_api as fmcg_assistant_api_mod  # noqa: E402
from app import fmcg_distributors_api as fmcg_distributors_api_mod  # noqa: E402
from app import fmcg_alerts_api as fmcg_alerts_api_mod  # noqa: E402
from app import fmcg_offline_api as fmcg_offline_api_mod  # noqa: E402
from app import gym_api as gym_api_mod  # noqa: E402
from app import gym_ops_api as gym_ops_api_mod  # noqa: E402
from app import gym_fitness_api as gym_fitness_api_mod  # noqa: E402
from app import gym_nutrition_api as gym_nutrition_api_mod  # noqa: E402
from app import gym_access_api as gym_access_api_mod  # noqa: E402
from app import gym_door_api as gym_door_api_mod  # noqa: E402
from app import gym_crm_api as gym_crm_api_mod  # noqa: E402
from app import pharmacy_api as pharmacy_api_mod  # noqa: E402
from app import wholesale_docs_api as wholesale_docs_api_mod  # noqa: E402
from app import automation_api as automation_api_mod  # noqa: E402
from app import global_search as global_search_mod  # noqa: E402
from app import cost_centres_api as cost_centres_api_mod  # noqa: E402
from app import crm_api as crm_api_mod  # noqa: E402
from app import bins_api as bins_api_mod  # noqa: E402
from app import bakery_production_api as bakery_production_api_mod  # noqa: E402
from app import gym_portal_api as gym_portal_api_mod  # noqa: E402
from app import gym_insights_api as gym_insights_api_mod  # noqa: E402
from app import gym_files_api as gym_files_api_mod  # noqa: E402
from app import gym_facilities_api as gym_facilities_api_mod  # noqa: E402
from app import gym_commissions_api as gym_commissions_api_mod  # noqa: E402
from app import gym_shop_api as gym_shop_api_mod  # noqa: E402
from app import gym_assets_api as gym_assets_api_mod  # noqa: E402
from app import hrm_api as hrm_api_mod  # noqa: E402
from app import hrm_people_api as hrm_people_api_mod  # noqa: E402
from app import hrm_time_api as hrm_time_api_mod  # noqa: E402

api.include_router(bakery_api_mod.router)
api.include_router(gym_api_mod.router)
api.include_router(gym_ops_api_mod.router)
api.include_router(gym_fitness_api_mod.router)
api.include_router(gym_nutrition_api_mod.router)
api.include_router(gym_access_api_mod.router)
api.include_router(gym_door_api_mod.router)
api.include_router(gym_crm_api_mod.router)
api.include_router(pharmacy_api_mod.router)
api.include_router(wholesale_docs_api_mod.router)
api.include_router(automation_api_mod.router)
from app import integrity_api as integrity_api_mod  # noqa: E402

api.include_router(integrity_api_mod.router)
from app import controls_api as controls_api_mod  # noqa: E402

api.include_router(controls_api_mod.router)

from app import party_import_api as party_import_api_mod  # noqa: E402
from app import approvals_api as approvals_api_mod  # noqa: E402

api.include_router(party_import_api_mod.router)
api.include_router(approvals_api_mod.router)
api.include_router(global_search_mod.router)
api.include_router(cost_centres_api_mod.router)
api.include_router(crm_api_mod.router)
api.include_router(bins_api_mod.router)
api.include_router(bakery_production_api_mod.router)
api.include_router(gym_portal_api_mod.router)
api.include_router(gym_portal_api_mod.member_router)
api.include_router(gym_insights_api_mod.router)
api.include_router(gym_files_api_mod.router)
api.include_router(gym_facilities_api_mod.router)
api.include_router(gym_commissions_api_mod.router)
api.include_router(gym_shop_api_mod.router)
api.include_router(gym_assets_api_mod.router)
api.include_router(hrm_api_mod.router)
api.include_router(hrm_people_api_mod.router)
api.include_router(hrm_time_api_mod.router)
api.include_router(fmcg_orders_api_mod.router)
api.include_router(fmcg_batches_api_mod.router)
api.include_router(fmcg_van_api_mod.router)
api.include_router(fmcg_quality_api_mod.router)
api.include_router(fmcg_promos_api_mod.router)
api.include_router(fmcg_warehouse_api_mod.router)
api.include_router(fmcg_fleet_api_mod.router)
api.include_router(fmcg_tracking_api_mod.router)
api.include_router(fmcg_forecast_api_mod.router)
api.include_router(fmcg_reports_api_mod.router)
api.include_router(fmcg_merch_api_mod.router)
api.include_router(fmcg_landed_api_mod.router)
api.include_router(fmcg_mfg_api_mod.router)
api.include_router(fmcg_assistant_api_mod.router)
api.include_router(fmcg_distributors_api_mod.router)
api.include_router(fmcg_alerts_api_mod.router)
api.include_router(fmcg_offline_api_mod.router)
from app import fmcg_field_api as fmcg_field_api_mod  # noqa: E402

api.include_router(fmcg_field_api_mod.router)
from app import restaurant_tips_api as restaurant_tips_api_mod  # noqa: E402

api.include_router(restaurant_tips_api_mod.router)
from app import hrm_documents_api as hrm_documents_api_mod  # noqa: E402

api.include_router(hrm_documents_api_mod.router)
from app import hrm_lifecycle_api as hrm_lifecycle_api_mod  # noqa: E402

api.include_router(hrm_lifecycle_api_mod.router)
from app import hrm_case_work_api as hrm_case_work_api_mod  # noqa: E402

api.include_router(hrm_case_work_api_mod.router)
from app import hrm_field_api as hrm_field_api_mod  # noqa: E402

api.include_router(hrm_field_api_mod.router)
from app import hrm_rfid_api as hrm_rfid_api_mod  # noqa: E402

api.include_router(hrm_rfid_api_mod.router)
api.include_router(hrm_rfid_api_mod.reader_router)
from app import hotel_booking_api as hotel_booking_api_mod

api.include_router(hotel_booking_api_mod.router)
api.include_router(hotel_booking_api_mod.public_router)
from app import online_alerts_api as online_alerts_api_mod

api.include_router(online_alerts_api_mod.router)
from app import support_api as support_api_mod

api.include_router(support_api_mod.router)
from app import platform_email_api as platform_email_api_mod

api.include_router(platform_email_api_mod.router)
from app import platform_monitor_api as platform_monitor_api_mod  # noqa: E402

api.include_router(platform_monitor_api_mod.router)
from app import licence_activation_api as licence_activation_api_mod  # noqa: E402

api.include_router(licence_activation_api_mod.public_router)
api.include_router(licence_activation_api_mod.router)
from app import lifetime_import as lifetime_import_mod  # noqa: E402

api.include_router(lifetime_import_mod.router)
from app import platform_software_api as platform_software_api_mod  # noqa: E402

api.include_router(platform_software_api_mod.router)
from app import security_events_api as security_events_api_mod  # noqa: E402
from app import security_honeypot as security_honeypot_mod  # noqa: E402
from app import security_stepup as security_stepup_mod  # noqa: E402

api.include_router(security_events_api_mod.router)
api.include_router(security_honeypot_mod.router)
api.include_router(security_stepup_mod.router)
from app import privacy_api as privacy_api_mod  # noqa: E402

api.include_router(privacy_api_mod.router)
from app import field_marketing_api as field_marketing_api_mod  # noqa: E402

api.include_router(field_marketing_api_mod.me_router)
api.include_router(field_marketing_api_mod.admin_router)
from app import house_crm_api as house_crm_api_mod  # noqa: E402

api.include_router(house_crm_api_mod.router)
api.include_router(house_crm_api_mod.webhook_router)
from app import house_crm_sales_api as house_crm_sales_api_mod  # noqa: E402

api.include_router(house_crm_sales_api_mod.router)
from app import house_crm_marketing_api as house_crm_marketing_api_mod  # noqa: E402

api.include_router(house_crm_marketing_api_mod.router)
from app import error_log_api as error_log_api_mod

api.include_router(error_log_api_mod.router)
from app import system_health_api as system_health_api_mod

api.include_router(system_health_api_mod.router)
from app import legal_api as legal_api_mod  # noqa: E402

api.include_router(legal_api_mod.router)
from app import ecommerce_api as ecommerce_api_mod

api.include_router(ecommerce_api_mod.staff)
api.include_router(ecommerce_api_mod.storefront)
logger = logging.getLogger("ribdigi.api")


def _optional_user_phone(value: str | None) -> str | None:
    """OpenAPI E164PhoneValue → 422; service defense-in-depth → 400."""
    if value is None:
        return None
    try:
        return validate_e164_phone_value(str(value).strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def env(data=None, message: str = "Operation completed successfully"):
    return {"success": True, "data": data, "message": message}


async def _issue_email_verification(db: AsyncSession, user: m.User, tenant: m.Tenant | None) -> dict:
    """Issue a one-time link and send it. The user row must already be flushed."""
    now = datetime.utcnow()
    prior = (
        await db.execute(
            select(m.AuthToken).where(
                m.AuthToken.user_id == user.id,
                m.AuthToken.purpose == "email_verify",
                m.AuthToken.used_at.is_(None),
            )
        )
    ).scalars().all()
    for row in prior:
        row.used_at = now
    raw, token_hash, expires = issue_one_time_token()
    db.add(
        m.AuthToken(
            tenant_id=user.tenant_id,
            user_id=user.id,
            purpose="email_verify",
            token_hash=token_hash,
            expires_at=expires,
        )
    )
    await db.commit()
    from app import emailer

    try:
        result = await emailer.send_verification_email(
            to=user.email,
            token=raw,
            company_name=getattr(tenant, "company_name", None) if tenant else None,
            tenant=tenant,
        )
    except Exception:
        logger.exception("verification email send failed user_id=%s", user.id)
        result = emailer.EmailResult(sent=False, mode="error", error="send_failed")
    data = {"sent": bool(result.sent), "mode": result.mode}
    if settings.DEBUG or settings.APP_ENV.lower() != "production":
        data["error"] = result.error
        data["email_verification_token"] = raw
    return data


async def tenant_pk(db: AsyncSession, tenant_ref: str) -> str:
    await desk_routing.route_to_company(tenant_ref)
    tenant = (
        await db.execute(
            select(m.Tenant).where((m.Tenant.id == tenant_ref) | (m.Tenant.slug == tenant_ref))
        )
    ).scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return tenant.id


async def _tenant_pk_or_none(db: AsyncSession, tenant_ref: str) -> str | None:
    """tenant_pk for public auth routes: an unknown company is None, never a telling 404."""
    try:
        return await tenant_pk(db, tenant_ref)
    except HTTPException as exc:
        if exc.status_code == 404:
            return None
        raise


async def _seed_step(step: str, factory, db: AsyncSession) -> None:
    try:
        async with db.begin_nested():
            await factory()
    except TenantSeedError:
        raise
    except Exception as exc:
        logger.exception("tenant seed failed step=%s", step)
        raise TenantSeedError(step) from exc


async def _seed_optional(step: str, factory, db: AsyncSession) -> None:
    try:
        async with db.begin_nested():
            await factory()
    except Exception:
        logger.exception("tenant seed skipped step=%s", step)


async def seed_tenant_defaults(db: AsyncSession, tenant_id: str) -> None:
    from app.accounting import ensure_default_accounts
    from app import catalog_meta as catalog_meta_svc
    from app import stores as stores_svc
    from app import store_entitlements as store_ent_svc
    from app import customer_groups as customer_groups_svc
    from app.notifications import create_notification

    tenant = await db.get(m.Tenant, tenant_id)
    await _seed_optional(
        "company",
        lambda: schema_compat.ensure_tenant_company(
            db,
            tenant_id,
            name=getattr(tenant, "company_name", None),
            industry=getattr(tenant, "industry", None),
            currency=getattr(tenant, "currency", None),
        ),
        db,
    )
    await _seed_step("chart of accounts", lambda: ensure_default_accounts(db, tenant_id), db)
    await _seed_step("expense categories", lambda: expenses_svc.ensure_default_categories(db, tenant_id), db)
    await _seed_step("product catalog", lambda: catalog_meta_svc.ensure_default_catalog(db, tenant_id), db)
    await _seed_optional(
        "customer groups",
        lambda: customer_groups_svc.ensure_default_groups(db, tenant_id),
        db,
    )
    await _seed_optional(
        "welcome notification",
        lambda: create_notification(
            db,
            tenant_id=tenant_id,
            category="system",
            title="Welcome to RIBDIGI ERP",
            message="Your tenant was provisioned. Complete company setup and add products to begin.",
        ),
        db,
    )

    async def _default_tax() -> None:
        existing = await schema_compat.existing_names(db, "tax_rates", tenant_id)
        if "VAT" in existing:
            return
        await schema_compat.insert_matching_row(
            db,
            "tax_rates",
            {
                "tenant_id": tenant_id,
                "name": "VAT",
                "code": "VAT",
                "rate": 15,
                "tax_type": "vat",
                "pricing_mode": "exclusive",
                "is_reverse_charge": False,
                "is_default": True,
                "is_active": True,
                "company_id": None,
            },
        )

    await _seed_step("default tax rate", _default_tax, db)

    async def _default_store() -> None:
        existing_store = None
        try:
            existing_store = (
                await db.execute(select(m.Store).where(m.Store.tenant_id == tenant_id).limit(1))
            ).scalar_one_or_none()
        except Exception:
            existing_store = None
        if existing_store is not None:
            return
        if tenant is None:
            return
        await store_ent_svc.assert_can_create_store(db, tenant)
        await stores_svc.create_store(
            db,
            tenant_id=tenant_id,
            name="Main Store",
            code="MAIN",
        )

    await _seed_optional("default store", _default_store, db)

    async def _default_departments() -> None:
        await org_units_svc.ensure_default_departments(db, tenant_id)

    await _seed_optional("default departments", _default_departments, db)



async def _optional_login_step(db: AsyncSession, label: str, work):
    """Run audit, webhook, or passkey lookup without failing authentication.

    A missing table or column (database behind Alembic head) raises during these
    writes. Password, tenant, and 2FA checks stay outside this helper.
    """
    try:
        async with db.begin_nested():
            return await work()
    except SQLAlchemyError:
        logger.exception("login continued without optional %s", label)
        return None


async def create_session(
    db: AsyncSession,
    *,
    user: m.User,
    request: Request | None = None,
    login_method: str | None = None,
    till_only: bool = False,
) -> tuple[str, str]:
    refresh_raw, refresh_hash, refresh_exp = issue_refresh_token()
    jti = __import__("secrets").token_hex(16)
    access = create_access_token(user.id, user.tenant_id, user.role, jti=jti)
    session = m.AuthSession(
        tenant_id=user.tenant_id,
        user_id=user.id,
        refresh_token_hash=refresh_hash,
        jti=jti,
        user_agent=(request.headers.get("user-agent") if request else None),
        ip_address=(client_ip_from_request(request) if request else None),
        expires_at=refresh_exp,
        till_only=till_only,
    )
    db.add(session)
    await db.flush()
    if login_method:
        from app import security_stepup

        await security_stepup.note_sign_in(db, user, session, request)
    # Interactive login only — refresh must not fan out user.login.
    if login_method:
        await _optional_login_step(
            db,
            "user.login webhook",
            lambda: webhooks_svc.emit_event(
                db,
                tenant_id=user.tenant_id,
                event="user.login",
                data={
                    "user_id": user.id,
                    "email": user.email,
                    "role": user.role,
                    "method": login_method,
                    "session_id": session.id,
                    "ip": session.ip_address,
                },
            ),
        )
    return access, refresh_raw


@api.get("/health")
async def health(
    request: Request,
    deep: bool = False,
    ops_claims: dict | None = Depends(optional_platform_ops_claims),
):
    """Liveness. Deep dependency payloads are platform-ops only."""
    from fastapi.responses import JSONResponse

    from app import health as health_svc

    expose = ops_claims is not None
    factory = getattr(request.app.state, "session_factory", None)
    body, status_code = await health_svc.assemble_health(
        deep=bool(deep) and expose,
        session_factory=factory,
        expose_diagnostics=expose,
    )
    if status_code != 200:
        return JSONResponse(
            status_code=status_code,
            content={
                "success": False,
                "data": body,
                "message": body.get("message") or "Service unhealthy",
            },
        )
    return env(body, body.get("message") or "Operation completed successfully")


@api.get("/health/ready")
async def health_ready(
    request: Request,
    ops_claims: dict | None = Depends(optional_platform_ops_claims),
):
    """Readiness probe. Public body is generic; platform ops receive dependency checks."""
    from fastapi.responses import JSONResponse

    from app import health as health_svc

    expose = ops_claims is not None
    factory = getattr(request.app.state, "session_factory", None)
    body, status_code = await health_svc.assemble_health(
        deep=True,
        session_factory=factory,
        expose_diagnostics=expose,
    )
    if status_code != 200:
        return JSONResponse(
            status_code=status_code,
            content={
                "success": False,
                "data": body,
                "message": body.get("message") or "Service not ready",
            },
        )
    return env(body, body.get("message") or "Ready")


@api.get("/platform/health")
async def platform_health(
    request: Request,
    claims=Depends(require_platform_permission("platform", "read")),
):
    """Platform Owner / ops diagnostics (DB, broker, build identity)."""
    from fastapi.responses import JSONResponse

    from app import health as health_svc

    factory = getattr(request.app.state, "session_factory", None)
    body, status_code = await health_svc.assemble_health(
        deep=True,
        session_factory=factory,
        expose_diagnostics=True,
    )
    if status_code != 200:
        return JSONResponse(
            status_code=status_code,
            content={
                "success": False,
                "data": body,
                "message": body.get("message") or "Service unhealthy",
            },
        )
    return env(body, body.get("message") or "Ready")


@api.get("/metrics")
async def metrics_endpoint(request: Request):
    """Prometheus text exposition (optional; disable with METRICS_ENABLED=false).

    With METRICS_TOKEN set, the scraper must send `Authorization: Bearer <token>`.
    In production a token is required, so the page is not public.
    """
    import hmac

    from fastapi.responses import PlainTextResponse

    from app import metrics as metrics_svc

    if not metrics_svc.metrics_enabled():
        raise HTTPException(status_code=404, detail="Metrics disabled")
    token = (settings.METRICS_TOKEN or "").strip()
    if token or settings.APP_ENV.lower() == "production":
        sent = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
        if not token or not hmac.compare_digest(sent, token):
            raise HTTPException(status_code=404, detail="Not Found")
    return PlainTextResponse(
        metrics_svc.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@api.post("/tenants")
async def create_tenant(
    payload: TenantCreate,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    validate_password_strength(payload.admin_password, privileged=True)
    try:
        password_hash = hash_password(payload.admin_password)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Password is too long. Use 72 characters or fewer.",
        ) from None
    # OpenAPI TenantSlugValue / CompanyNameValue → 422; service defense-in-depth → 400.
    slug = tenants_svc.require_tenant_slug(payload.slug)
    company_name = tenants_svc.require_company_name(payload.company_name)
    admin_email = str(payload.admin_email).strip().lower()
    existing = (
        await db.execute(select(m.Tenant).where(m.Tenant.slug == slug))
    ).scalar_one_or_none()
    if existing or await desk_routing.taken_on_any_desk(select(m.Tenant.id).where(m.Tenant.slug == slug)):
        raise HTTPException(status_code=409, detail="Tenant slug exists")

    industry = tenants_svc.normalize_industry(payload.industry)
    # A new company is created in its own desk's database.
    set_desk(desk_for_industry(industry))
    tenants_svc.assert_industry_selectable(industry)
    trial_end = tenants_svc.default_trial_ends_at()
    now = datetime.utcnow()
    from app import store_entitlements as store_ent_svc

    try:
        tenant = m.Tenant(
            slug=slug,
            company_name=company_name,
            industry=industry,
            currency=payload.currency,
            status="trial",
            trial_ends_at=trial_end,
            trial_notices={},
            package_code="trial",
            subscription_term_unit="months",
            subscription_term_value=1,
            subscription_starts_at=now,
            subscription_ends_at=trial_end,
            package_assigned_at=now,
            max_stores_override=store_ent_svc.resolve_create_max_stores_override(
                payload.store_mode, payload.max_stores_override
            ),
        )
        db.add(tenant)
        await db.flush()

        admin = m.User(
            tenant_id=tenant.id,
            email=admin_email,
            full_name="Company Administrator",
            password_hash=password_hash,
            role="company_admin",
            email_verified=False,
            permissions=permissions_for_role("company_admin"),
        )
        db.add(admin)
        await db.flush()
        await seed_tenant_defaults(db, tenant.id)

        await audit_svc.record_event(
            db,
            tenant_id=tenant.id,
            user_id=claims.get("sub"),
            module="tenants",
            action="tenant_created",
            entity="tenant",
            entity_id=tenant.id,
            details={
                "slug": tenant.slug,
                "admin_email": admin_email,
                "admin_email_verified": False,
                "admin_user_id": admin.id,
                "admin_role": "company_admin",
                "industry": tenant.industry,
                "source": "platform_console",
            },
        )
        await db.flush()
    except HTTPException:
        await db.rollback()
        raise
    except Exception as exc:
        await db.rollback()
        logger.exception("tenant create failed slug=%s", slug)
        try:
            await notifications_svc.notify_platform_event(
                db,
                tenant_id=claims["tenant_id"],
                category="provisioning",
                title="Tenant provisioning failed",
                message=f"Could not provision tenant '{slug}'.",
                entity_type="tenant",
            )
            await db.commit()
        except Exception:
            logger.exception("provisioning failure notification failed slug=%s", slug)
        raise http_exception_for_tenant_create_failure(exc) from None

    try:
        email_info = await _issue_email_verification(db, admin, tenant)
        await db.refresh(tenant)
    except Exception as exc:
        logger.exception("tenant create persist/email failed slug=%s", slug)
        raise http_exception_for_tenant_create_failure(exc) from None
    return env(
        {
            "tenant_id": tenant.id,
            "id": tenant.id,
            "slug": tenant.slug,
            "status": tenant.status,
            "admin_email_verified": False,
            "email": email_info,
        },
        "Tenant created. The company admin must verify their email before signing in.",
    )


@api.get("/tenants/me")
async def tenant_me(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    tenant = await tenants_svc.ensure_trial_state(db, tenant)
    if tenant.status == "suspended":
        raise HTTPException(status_code=403, detail="Tenant is suspended")
    await db.commit()
    return env(await tenants_svc.serialize_tenant_with_store_usage(db, tenant))


@api.patch("/tenants/me")
async def tenant_me_update(
    payload: TenantProfileUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    if payload.industry is not None:
        current = (getattr(tenant, "industry", None) or "").strip().lower()
        if payload.industry != current:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Business type is set when the Platform Owner creates the tenant "
                    "and cannot be changed by company users."
                ),
            )
    tenant = await tenants_svc.update_profile(
        db,
        tenant,
        company_name=payload.company_name,
        currency=payload.currency,
        phone=payload.phone,
        email=str(payload.email) if payload.email is not None else None,
        website=payload.website,
        address=payload.address,
        legal_name=payload.legal_name,
        registration_number=payload.registration_number,
        contact_person=payload.contact_person,
        billing_address=payload.billing_address,
        shipping_address=payload.shipping_address,
        timezone=payload.timezone,
        fiscal_year_start=payload.fiscal_year_start,
        tax_jurisdiction=payload.tax_jurisdiction,
        tax_registration_number=payload.tax_registration_number,
        tax_filing_period=payload.tax_filing_period,
        date_format=payload.date_format,
        decimal_separator=payload.decimal_separator,
        thousand_separator=payload.thousand_separator,
        time_format=payload.time_format,
        inactivity_timeout_minutes=payload.inactivity_timeout_minutes,
        count_drawer_on_sign_out=payload.count_drawer_on_sign_out,
        offline_auth_hours=payload.offline_auth_hours,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="profile_update",
        entity="tenant",
        entity_id=tenant.id,
        details={"company_name": tenant.company_name},
    )
    await db.commit()
    return env(tenants_svc.serialize_tenant(tenant), "Company profile updated")


@api.post("/tenants/me/suspend")
async def tenant_me_suspend(
    _claims=Depends(require_roles("company_admin", "super_admin")),
):
    """Tenant Admin cannot self-suspend. Use platform tenant APIs instead."""
    raise HTTPException(
        status_code=403,
        detail=(
            "Company users cannot suspend the tenant. "
            "Only platform_owner/super_admin may suspend via platform tenant APIs."
        ),
    )


@api.post("/tenants/me/activate")
async def tenant_me_activate(
    claims=Depends(require_roles("company_admin", "super_admin", "platform_owner")),
    db: AsyncSession = Depends(get_db),
):
    """Activate own tenant when already authenticated (trial/grace → active).

    Platform owner may also reactivate the protected platform workspace if it
    was mistakenly suspended (recovery path).
    """
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    if tenant.status == "suspended":
        slug = (tenant.slug or "").strip().lower()
        tid = (tenant.id or "").strip().lower()
        is_platform_ws = (
            slug in tenants_svc.PROTECTED_TENANT_SLUGS
            or tid in tenants_svc.PROTECTED_TENANT_SLUGS
        )
        if not (is_platform_ws and is_platform_owner_role(claims.get("role"))):
            raise HTTPException(
                status_code=403,
                detail="Suspended tenants cannot self-activate; contact platform support",
            )
    tenant = await tenants_svc.activate_tenant(db, tenant)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="activate",
        entity="tenant",
        entity_id=tenant.id,
    )
    await db.commit()
    return env(tenants_svc.serialize_tenant(tenant), "Tenant activated")


@api.post("/tenants/me/logo")
async def tenant_me_logo_upload(
    file: UploadFile = File(...),
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    stored = await storage_svc.save_upload(
        tenant_id=tenant.id,
        category="logos",
        upload=file,
        allowed_types=storage_svc.LOGO_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_LOGO_BYTES),
    )
    logo_media_svc.store_display_copy(tenant.id, stored.key)
    if tenant.logo_url:
        logo_media_svc.delete_logo(tenant.logo_url, tenant_id=tenant.id)
    tenant.logo_url = stored.key
    await audit_svc.record_event(
        db,
        tenant_id=tenant.id,
        user_id=claims["sub"],
        module="tenants",
        action="logo_upload",
        entity="tenant",
        entity_id=tenant.id,
        details={"key": stored.key, "size": stored.size, "content_type": stored.content_type},
    )
    await db.commit()
    return env(
        {
            **tenants_svc.serialize_tenant(tenant),
            "uploaded": {
                "key": stored.key,
                "size": stored.size,
                "content_type": stored.content_type,
                "filename": stored.original_filename,
            },
        },
        "Logo uploaded",
    )


@api.get("/tenants/me/logo")
async def tenant_me_logo_get(
    request: Request,
    # `logo_version` from /me; a matching value lets the browser keep the image for a year.
    v: Annotated[str | None, Query(pattern=r"^[a-f0-9]{1,64}$")] = None,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    if not tenant.logo_url:
        raise HTTPException(status_code=404, detail="No logo uploaded")
    return logo_media_svc.tenant_logo_response(tenant, request=request, requested_version=v)


@api.delete("/tenants/me/logo")
async def tenant_me_logo_delete(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    if not tenant.logo_url:
        raise HTTPException(status_code=404, detail="No logo uploaded")
    logo_media_svc.delete_logo(tenant.logo_url, tenant_id=tenant.id)
    tenant.logo_url = None
    await audit_svc.record_event(
        db,
        tenant_id=tenant.id,
        user_id=claims["sub"],
        module="tenants",
        action="logo_delete",
        entity="tenant",
        entity_id=tenant.id,
    )
    await db.commit()
    return env(tenants_svc.serialize_tenant(tenant), "Logo removed")


@api.get("/tenants")
async def tenants_list(
    status: Annotated[TenantStatusFilterValue | None, Query()] = None,
    # Company name / slug contains (case-insensitive); omit or blank → all.
    q: Annotated[str | None, Query(max_length=120)] = None,
    # Known industry key (retail, hotel, …); unknown → **422**.
    industry: Annotated[str | None, Query(max_length=40)] = None,
    claims=Depends(require_platform_permission("platform_tenants", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await tenants_svc.list_tenants(db, status=status, q=q, industry=industry)
    return env([tenants_svc.serialize_tenant(t) for t in rows])


@api.post("/tenants/{tenant_ref}/suspend")
async def tenant_suspend_by_ref(
    tenant_ref: TenantRefValue,
    payload: TenantSuspendRequest,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    reason_s = require_honest_narrative(payload.reason, label="suspension reason")
    tenant = await tenants_svc.suspend_tenant(
        db, tenant, reason=reason_s, suspended_by=claims["sub"]
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="suspend",
        entity="tenant",
        entity_id=tenant.id,
        details={"reason": reason_s, "target_tenant": tenant.id},
    )
    await db.commit()
    return env(tenants_svc.serialize_tenant(tenant), "Tenant suspended")


@api.post("/tenants/{tenant_ref}/activate")
async def tenant_activate_by_ref(
    tenant_ref: TenantRefValue,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    tenant = await tenants_svc.activate_tenant(db, tenant)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="activate",
        entity="tenant",
        entity_id=tenant.id,
        details={"target_tenant": tenant.id},
    )
    await db.commit()
    return env(tenants_svc.serialize_tenant(tenant), "Tenant activated")


@api.post("/tenants/me/delete")
async def tenant_delete_self(
    payload: TenantSelfDeleteConfirm,
    claims=Depends(require_roles("company_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Tenant users cannot delete a company. The software owner deletes from the platform desk."""
    del payload, claims, db
    raise HTTPException(
        status_code=403,
        detail="Only the software owner can delete a tenant",
    )


@api.post("/tenants/{tenant_ref}/delete")
async def tenant_delete_by_ref(
    tenant_ref: TenantRefValue,
    payload: TenantDeleteConfirm,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete a company tenant. Software owner only."""
    if not is_platform_tenant_delete_role(claims.get("role")):
        raise HTTPException(
            status_code=403,
            detail="Only the software owner can delete a tenant",
        )
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    snapshot = await tenants_svc.delete_tenant(
        db,
        tenant,
        actor_role=claims.get("role") or "",
        actor_tenant_id=claims["tenant_id"],
        confirm_slug=payload.confirm_slug,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="delete",
        entity="tenant",
        entity_id=snapshot["id"],
        details={
            "target_tenant": snapshot["id"],
            "slug": snapshot["slug"],
            "company_name": snapshot["company_name"],
        },
    )
    await db.commit()
    tenants_svc._remove_tenant_files(snapshot["id"])
    return env(snapshot, "Tenant deleted")


@api.post("/tenants/{tenant_ref}/verify-admin")
async def tenant_verify_admin(
    tenant_ref: TenantRefValue,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Platform owner override: mark the company admin verified without the email link."""
    if not is_platform_owner_role(claims.get("role")):
        raise HTTPException(
            status_code=403,
            detail="Only the platform owner can verify an account without the email link",
        )
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    users = (
        await db.execute(
            select(m.User).where(
                m.User.tenant_id == tenant.id,
                m.User.role == "company_admin",
                m.User.is_active == True,  # noqa: E712
            )
        )
    ).scalars().all()
    if not users:
        raise HTTPException(status_code=404, detail="No active company admin on this tenant")
    changed = 0
    for user in users:
        if not user.email_verified:
            user.email_verified = True
            changed += 1
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="admin_email_verified",
        entity="tenant",
        entity_id=tenant.id,
        details={"target_tenant": tenant.id, "admins": len(users), "newly_verified": changed},
    )
    await db.commit()
    return env(
        {
            "tenant_id": tenant.id,
            "slug": tenant.slug,
            "admins": len(users),
            "newly_verified": changed,
        },
        "Company admin verified by the platform owner. They can sign in with this workspace slug.",
    )


@api.post("/tenants/{tenant_ref}/resend-admin-verification")
async def tenant_resend_admin_verification(
    tenant_ref: TenantRefValue,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Send a fresh verification email to each unverified company admin."""
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    users = (
        await db.execute(
            select(m.User).where(
                m.User.tenant_id == tenant.id,
                m.User.role == "company_admin",
                m.User.is_active == True,  # noqa: E712
                m.User.email_verified == False,  # noqa: E712
            )
        )
    ).scalars().all()
    if not users:
        raise HTTPException(status_code=404, detail="No unverified company admin on this tenant")
    sent = 0
    last: dict = {}
    for user in users:
        last = await _issue_email_verification(db, user, tenant)
        if last.get("sent"):
            sent += 1
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="admin_verification_resent",
        entity="tenant",
        entity_id=tenant.id,
        details={"target_tenant": tenant.id, "admins": len(users), "sent": sent},
    )
    await db.commit()
    return env(
        {"tenant_id": tenant.id, "slug": tenant.slug, "admins": len(users), "sent": sent, "email": last},
        "Verification email sent." if sent else "Verification email was not delivered. Check SMTP, or verify the account yourself.",
    )


@api.get("/packages")
async def packages_catalog(
    claims=Depends(require_platform_permission("platform_packages", "read")),
):
    """List commercial packages and default module sets for the platform owner."""
    return env(
        {
            "packages": packages_svc.list_packages(),
            "packageable_modules": list(packages_svc.PACKAGEABLE_MODULES),
            "always_on_modules": sorted(packages_svc.ALWAYS_ON_MODULES),
        }
    )


@api.post("/tenants/{tenant_ref}/subscription")
async def tenant_assign_subscription(
    tenant_ref: TenantRefValue,
    payload: TenantSubscriptionAssign,
    claims=Depends(require_platform_permission("platform_packages", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Assign package + term (months/years); calculates usage and renewal window."""
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    data = payload.model_dump(exclude_unset=True)
    prev_override = getattr(tenant, "max_stores_override", None)
    tenant = await tenants_svc.assign_subscription(
        db,
        tenant,
        package_code=payload.package_code,
        term_value=payload.term_value,
        term_unit=payload.term_unit,
        start_at=reports_svc.parse_date(payload.start_at),
        activate=payload.activate,
        enabled_modules=payload.enabled_modules,
        max_stores_override=data.get("max_stores_override"),
        apply_max_stores_override="max_stores_override" in data,
        clear_max_stores_override=bool(data.get("clear_max_stores_override")),
    )
    if "amount" in data and data.get("amount") is not None:
        from app import saas_billing as billing_svc

        await billing_svc.record_assigned_subscription_amount(
            db,
            tenant,
            package_code=payload.package_code,
            term_unit=payload.term_unit,
            amount=data["amount"],
            plan_code=data.get("plan_code"),
            currency=data.get("billing_currency"),
        )
    elif data.get("billing_currency"):
        from app import saas_billing as billing_svc

        account = await billing_svc.get_or_create_account(db, tenant)
        account.billing_currency = data["billing_currency"]
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="assign_subscription",
        entity="tenant",
        entity_id=tenant.id,
        details={
            "target_tenant": tenant.id,
            "package_code": payload.package_code,
            "term_value": payload.term_value,
            "term_unit": payload.term_unit,
            "max_stores_override": getattr(tenant, "max_stores_override", None),
            "max_stores_override_prev": prev_override,
            "amount": money_json(data["amount"]) if data.get("amount") is not None else None,
        },
    )
    await db.commit()
    return env(
        await tenants_svc.serialize_tenant_with_store_usage(db, tenant),
        "Subscription assigned",
    )


@api.patch("/tenants/{tenant_ref}/industry")
async def tenant_update_industry(
    tenant_ref: TenantRefValue,
    payload: TenantIndustryChange,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Platform Owner only — exceptional audited business-type change."""
    if not is_platform_owner_role(claims.get("role")):
        raise HTTPException(
            status_code=403,
            detail="Only the Platform Owner can change a tenant business type",
        )
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    previous = getattr(tenant, "industry", None)
    next_industry = tenants_svc.normalize_industry(payload.industry)
    tenants_svc.assert_industry_selectable(next_industry or "", previous=previous)
    reason = require_honest_narrative(payload.reason, label="business type change reason")
    tenant = await tenants_svc.update_profile(
        db, tenant, industry=payload.industry
    )
    await schema_compat.sync_company_industry(db, tenant.id, tenant.industry)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="industry_changed",
        entity="tenant",
        entity_id=tenant.id,
        details={
            "target_tenant": tenant.id,
            "previous_industry": previous,
            "industry": tenant.industry,
            "reason": reason,
        },
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="platform",
        title="Tenant industry changed",
        message=f"{tenant.company_name} business type is now {tenant.industry}.",
        entity_type="tenant",
        entity_id=tenant.id,
    )
    await db.commit()
    return env(tenants_svc.serialize_tenant(tenant), "Business type updated")


@api.post("/tenants/{tenant_ref}/admin-password-reset")
async def tenant_admin_password_reset(
    tenant_ref: TenantRefValue,
    payload: TenantAdminPasswordReset,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Reset that tenant's administrator password. The new password is never returned."""
    if not is_platform_owner_role(claims.get("role")):
        raise HTTPException(
            status_code=403,
            detail="Only the platform owner can reset a tenant administrator password",
        )
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    result = await tenants_svc.request_admin_password_reset(
        db,
        tenant,
        actor_id=claims["sub"],
        user_id=payload.user_id,
        new_password=payload.new_password,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="admin_password_reset_requested",
        entity="user",
        entity_id=result["user_id"],
        details={
            "target_tenant": tenant.id,
            "target_user_id": result["user_id"],
            "initiated_by": claims["sub"],
            "initiated_at": result["initiated_at"],
            "sessions_revoked": result["sessions_revoked"],
            "password_set": bool(result.get("password_set")),
            "email_sent": bool(result.get("email_sent")),
        },
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="admin_password_reset",
        title="Tenant administrator password reset",
        message=(
            f"A password reset was requested for the administrator of {tenant.company_name}."
        ),
        entity_type="user",
        entity_id=result["user_id"],
    )
    await db.commit()
    message = (
        "Administrator password updated"
        if result.get("password_set")
        else "Password reset link sent to the tenant administrator"
    )
    return env(result, message)


@api.patch("/tenants/{tenant_ref}/modules")
async def tenant_update_modules(
    tenant_ref: TenantRefValue,
    payload: TenantModulesUpdate,
    claims=Depends(require_platform_permission("platform_packages", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Override which modules a tenant may use (package feature control)."""
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    if payload.reset_to_package:
        tenant = await tenants_svc.clear_module_override(db, tenant)
    elif payload.enabled_modules is not None:
        tenant = await tenants_svc.set_enabled_modules(
            db, tenant, payload.enabled_modules, commit=False
        )
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide enabled_modules or set reset_to_package=true",
        )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="update_modules",
        entity="tenant",
        entity_id=tenant.id,
        details={
            "target_tenant": tenant.id,
            "reset_to_package": payload.reset_to_package,
            "enabled_modules": tenant.enabled_modules,
        },
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="platform",
        title="Tenant modules updated",
        message=f"Feature modules were updated for {tenant.company_name}.",
        entity_type="tenant",
        entity_id=tenant.id,
    )
    await db.commit()
    return env(tenants_svc.serialize_tenant(tenant), "Tenant modules updated")


@api.get("/tenants/{tenant_ref}/usage")
async def tenant_usage(
    tenant_ref: TenantRefValue,
    claims=Depends(require_platform_permission("platform_packages", "read")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    return env(await tenants_svc.serialize_tenant_with_store_usage(db, tenant))


@api.patch("/tenants/{tenant_ref}/store-entitlement")
async def tenant_store_entitlement_override(
    tenant_ref: TenantRefValue,
    payload: TenantMaxStoresOverrideUpdate,
    claims=Depends(require_platform_permission("platform_packages", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Platform override for max stores (null/clear → package catalog default / unlimited)."""
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    prev = getattr(tenant, "max_stores_override", None)
    new_val = None if payload.clear else payload.max_stores_override
    if payload.clear:
        new_val = None
    elif payload.max_stores_override is None and not payload.clear:
        # explicit null without clear flag also clears
        new_val = None
    tenant = await tenants_svc.set_max_stores_override(db, tenant, new_val)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="tenants",
        action="set_max_stores_override",
        entity="tenant",
        entity_id=tenant.id,
        details={
            "target_tenant": tenant.id,
            "old": prev,
            "new": getattr(tenant, "max_stores_override", None),
        },
    )
    await db.commit()
    return env(
        await tenants_svc.serialize_tenant_with_store_usage(db, tenant),
        "Store entitlement override updated",
    )


@api.patch("/tenants/me/store-limit")
async def tenant_me_store_limit(
    payload: TenantStoreLimitUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Company (== Tenant) store allocation cap within subscription entitlement."""
    tenants_svc.assert_writable(claims)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    prev = getattr(tenant, "store_limit", None)
    tenant = await tenants_svc.set_store_limit(db, tenant, payload.store_limit)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="stores",
        action="set_store_limit",
        entity="tenant",
        entity_id=tenant.id,
        details={"old": prev, "new": getattr(tenant, "store_limit", None)},
    )
    await db.commit()
    return env(
        await tenants_svc.serialize_tenant_with_store_usage(db, tenant),
        "Store allocation updated",
    )


@api.get("/platform/staff")
async def platform_staff_list(
    claims=Depends(require_platform_permission("platform_staff", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await platform_staff_svc.list_platform_staff(db, tenant_id=claims["tenant_id"])
    return env([platform_staff_svc.serialize_staff(u) for u in rows])


@api.get("/platform/app-users")
async def platform_app_users_list(
    claims=Depends(require_platform_permission("platform_staff", "read")),
    db: AsyncSession = Depends(get_db),
):
    """App users on the platform workspace who do not yet have software-owner dashboard access."""
    rows = await platform_staff_svc.list_app_users(db, tenant_id=claims["tenant_id"])
    return env([platform_staff_svc.serialize_staff(u) for u in rows])


@api.get("/platform/roles")
async def platform_roles_catalog(
    claims=Depends(require_platform_permission("platform_staff", "read")),
):
    from app.rbac import ROLE_LABELS, ROLE_PERMISSIONS

    return env(
        [
            {
                "key": r,
                "label": ROLE_LABELS.get(r, r),
                "permissions": ROLE_PERMISSIONS.get(r, {}),
            }
            for r in sorted(PLATFORM_ROLES)
        ]
    )


@api.post("/platform/staff")
async def platform_staff_create(
    payload: PlatformStaffCreate,
    claims=Depends(require_platform_permission("platform_staff", "write")),
    db: AsyncSession = Depends(get_db),
):
    user = await platform_staff_svc.create_platform_staff(
        db,
        tenant_id=claims["tenant_id"],
        actor_role=claims.get("role") or "",
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        role=payload.role,
        phone=payload.phone,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="platform_staff",
        action="create",
        entity="user",
        entity_id=user.id,
        details={"email": user.email, "role": user.role, "email_verified": False},
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="staff_account",
        title="Platform staff account created",
        message=f"{user.full_name} ({user.email}) was added as {user.role}.",
        entity_type="user",
        entity_id=user.id,
    )
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    email_info = await _issue_email_verification(db, user, tenant)
    data = platform_staff_svc.serialize_staff(user)
    data["verification_email"] = email_info
    return env(data, "Platform staff created. They must verify their email before signing in.")


@api.post("/platform/staff/{user_id}/verify-email")
async def platform_staff_verify_email(
    user_id: UuidIdValue,
    claims=Depends(require_platform_permission("platform_staff", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Platform owner override: activate a staff account without the email link."""
    if not is_platform_owner_role(claims.get("role")):
        raise HTTPException(status_code=403, detail="Only the platform owner can verify a staff account")
    user = (
        await db.execute(
            select(m.User).where(m.User.id == user_id, m.User.tenant_id == claims["tenant_id"])
        )
    ).scalar_one_or_none()
    if not user or not is_platform_role(user.role):
        raise HTTPException(status_code=404, detail="Platform staff user not found")
    user.email_verified = True
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="platform_staff",
        action="email_verified",
        entity="user",
        entity_id=user.id,
        details={"email": user.email},
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="staff_account",
        title="Platform staff account verified",
        message=f"{user.full_name} ({user.email}) was verified by the platform owner.",
        entity_type="user",
        entity_id=user.id,
    )
    await db.commit()
    return env(platform_staff_svc.serialize_staff(user), "Staff account verified. They can sign in.")


@api.post("/platform/staff/{user_id}/resend-verification")
async def platform_staff_resend_verification(
    user_id: UuidIdValue,
    claims=Depends(require_platform_permission("platform_staff", "write")),
    db: AsyncSession = Depends(get_db),
):
    user = (
        await db.execute(
            select(m.User).where(m.User.id == user_id, m.User.tenant_id == claims["tenant_id"])
        )
    ).scalar_one_or_none()
    if not user or not is_platform_role(user.role):
        raise HTTPException(status_code=404, detail="Platform staff user not found")
    if user.email_verified:
        raise HTTPException(status_code=400, detail="This staff account is already verified")
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    email_info = await _issue_email_verification(db, user, tenant)
    return env(
        {"id": user.id, "email": email_info},
        "Verification email sent."
        if email_info.get("sent")
        else "Verification email was not delivered. Check SMTP, or verify the account yourself.",
    )


@api.post("/platform/staff/grant")
async def platform_staff_grant(
    payload: PlatformGrantAccess,
    claims=Depends(require_platform_permission("platform_staff", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Grant an existing app user permission to open the software-owner dashboard."""
    prev = (
        await db.execute(
            select(m.User).where(
                m.User.id == payload.user_id,
                m.User.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    prev_role = prev.role if prev else None
    user = await platform_staff_svc.grant_dashboard_access(
        db,
        tenant_id=claims["tenant_id"],
        actor_id=claims["sub"],
        actor_role=claims.get("role") or "",
        user_id=payload.user_id,
        role=payload.role,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="platform_staff",
        action="grant_dashboard",
        entity="user",
        entity_id=user.id,
        details={"from_role": prev_role, "to_role": user.role, "email": user.email},
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="staff_account",
        title="Platform staff access granted",
        message=f"{user.full_name} ({user.email}) was granted {user.role} dashboard access.",
        entity_type="user",
        entity_id=user.id,
    )
    await db.commit()
    return env(
        platform_staff_svc.serialize_staff(user),
        "Software owner dashboard access granted",
    )


@api.post("/platform/staff/{user_id}/revoke")
async def platform_staff_revoke(
    user_id: UuidIdValue,
    payload: PlatformRevokeAccess,
    claims=Depends(require_platform_permission("platform_staff", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Revoke software-owner dashboard access; account stays as an app user."""
    user = await platform_staff_svc.revoke_dashboard_access(
        db,
        tenant_id=claims["tenant_id"],
        actor_id=claims["sub"],
        actor_role=claims.get("role") or "",
        user_id=user_id,
        fallback_role=payload.fallback_role,
    )
    rows = (
        await db.execute(
            select(m.AuthSession).where(
                m.AuthSession.user_id == user.id,
                m.AuthSession.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    now = datetime.utcnow()
    for s in rows:
        s.revoked_at = now
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="platform_staff",
        action="revoke_dashboard",
        entity="user",
        entity_id=user.id,
        details={"role": user.role, "email": user.email},
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="staff_account",
        title="Platform staff access revoked",
        message=f"Dashboard access was revoked for {user.full_name} ({user.email}).",
        entity_type="user",
        entity_id=user.id,
    )
    await db.commit()
    return env(
        platform_staff_svc.serialize_staff(user),
        "Software owner dashboard access revoked",
    )


@api.patch("/platform/staff/{user_id}")
async def platform_staff_update(
    user_id: UuidIdValue,
    payload: PlatformStaffUpdate,
    claims=Depends(require_platform_permission("platform_staff", "write")),
    db: AsyncSession = Depends(get_db),
):
    user = await platform_staff_svc.update_platform_staff(
        db,
        tenant_id=claims["tenant_id"],
        actor_id=claims["sub"],
        actor_role=claims.get("role") or "",
        user_id=user_id,
        full_name=payload.full_name,
        email=str(payload.email) if payload.email is not None else None,
        role=payload.role,
        phone=payload.phone,
        is_active=payload.is_active,
        password=payload.password,
    )
    if payload.is_active is False or payload.password is not None:
        rows = (
            await db.execute(
                select(m.AuthSession).where(
                    m.AuthSession.user_id == user.id,
                    m.AuthSession.revoked_at.is_(None),
                )
            )
        ).scalars().all()
        now = datetime.utcnow()
        for s in rows:
            s.revoked_at = now
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="platform_staff",
        action="update",
        entity="user",
        entity_id=user.id,
        details={
            "role": user.role,
            "is_active": user.is_active,
            "email_changed": payload.email is not None,
            "password_changed": payload.password is not None,
        },
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="staff_account",
        title="Platform staff account updated",
        message=f"{user.full_name} ({user.email}) was updated.",
        entity_type="user",
        entity_id=user.id,
    )
    await db.commit()
    return env(platform_staff_svc.serialize_staff(user), "Platform staff updated")


@api.delete("/platform/staff/{user_id}")
async def platform_staff_delete(
    user_id: UuidIdValue,
    claims=Depends(require_platform_permission("platform_staff", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete a platform staff account (platform owner / super_admin only)."""
    snapshot = await platform_staff_svc.delete_platform_staff(
        db,
        tenant_id=claims["tenant_id"],
        actor_id=claims["sub"],
        actor_role=claims.get("role") or "",
        user_id=user_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="platform_staff",
        action="delete",
        entity="user",
        entity_id=snapshot["id"],
        details={
            "email": snapshot["email"],
            "role": snapshot["role"],
            "full_name": snapshot["full_name"],
            "marked_deleted": True,
            "access_revoked": True,
        },
    )
    await notifications_svc.notify_platform_event(
        db,
        tenant_id=claims["tenant_id"],
        category="staff_account",
        title="Platform staff account deleted",
        message=f"{snapshot['full_name']} ({snapshot['email']}) was removed from platform staff.",
        entity_type="user",
        entity_id=snapshot["id"],
    )
    await db.commit()
    return env(snapshot, "Platform staff account deleted")


@api.get("/platform/directory")
async def platform_directory(
    claims=Depends(require_platform_permission("platform_tenants", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Platform-level tenant summary (no store operational metrics)."""
    return env(await platform_reports_svc.build_platform_directory(db))


@api.get("/platform/activity")
async def platform_activity(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Depends(require_platform_permission("platform_tenants", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Platform events: tenants, packages, staff, and admin password resets."""
    return env(await platform_reports_svc.build_platform_activity(db, limit=limit))


@api.get("/platform/reports")
async def platform_reports_all(
    claims=Depends(require_platform_permission("platform_reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await platform_reports_svc.build_all_platform_reports(db))


@api.get("/platform/reports/summary")
async def platform_reports_summary(
    claims=Depends(require_platform_permission("platform_reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await platform_reports_svc.build_platform_summary(db))


@api.get("/platform/reports/subscriptions")
async def platform_reports_subscriptions(
    claims=Depends(require_platform_permission("platform_reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await platform_reports_svc.build_subscription_usage_report(db))


@api.get("/platform/reports/packages")
async def platform_reports_packages(
    claims=Depends(require_platform_permission("platform_reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await platform_reports_svc.build_package_distribution_report(db))


@api.get("/platform/reports/trials")
async def platform_reports_trials(
    # omit → 45; 0/negative/>365 → **422** (was free int; service silently clamped 1–365)
    within_days: Annotated[int, Query(ge=1, le=365)] = 45,
    claims=Depends(require_platform_permission("platform_reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await platform_reports_svc.build_trial_expirations_report(
            db, within_days=max(1, min(within_days, 365))
        )
    )


@api.get("/platform/reports/export")
async def platform_reports_export(
    report: Annotated[
        Literal["summary", "subscriptions", "packages", "trials"], Query()
    ] = "summary",
    within_days: Annotated[int, Query(ge=1, le=365)] = 45,
    claims=Depends(require_platform_permission("platform_reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    text, filename = await platform_reports_svc.build_platform_report_csv(
        db, report, within_days=within_days
    )
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.get("/platform/settings")
async def platform_settings_get(
    claims=Depends(require_platform_permission("platform", "read")),
    db: AsyncSession = Depends(get_db),
):
    # Operational config is for the software owner only (same gate as billing).
    if not is_platform_owner_role(claims.get("role")):
        raise HTTPException(status_code=403, detail="Only the platform owner can view platform settings")
    from app import platform_settings as platform_settings_svc

    return env(await platform_settings_svc.build_platform_settings(db))


@api.get("/settings/email")
async def settings_email_get(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import emailer

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(emailer.email_status(tenant))


@api.patch("/settings/email")
async def settings_email_patch(
    payload: EmailSettingsUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app.email_settings import apply_email_settings_update

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    data = apply_email_settings_update(tenant, payload.model_dump(exclude_unset=True))
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="settings",
        action="email_settings_update",
        entity="email",
        details={
            "host": data.get("host"),
            "from_email": data.get("from_email"),
            "tenant_override": data.get("tenant_override"),
            "has_password": data.get("has_password"),
        },
    )
    await db.commit()
    return env(data, "Email settings updated")


@api.post("/settings/email/test")
async def settings_email_test(
    payload: EmailTestRequest | None = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import emailer

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    user = await db.get(m.User, claims["sub"])
    to = str(payload.to) if payload and payload.to else (user.email if user else None)
    if not to:
        raise HTTPException(status_code=400, detail="No recipient email available")
    result = await emailer.send_test_email(to=to, tenant=tenant)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="settings",
        action="email_test",
        entity="email",
        details={"to": to, "sent": result.sent, "mode": result.mode},
    )
    await db.commit()
    if not result.sent and result.mode == "smtp":
        raise HTTPException(status_code=502, detail=result.error or "SMTP send failed")
    return env(
        {"sent": result.sent, "mode": result.mode, "to": to, "error": result.error},
        "Test email dispatched",
    )


@api.get("/settings/sms")
async def settings_sms_get(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import sms as sms_svc

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(sms_svc.sms_status(tenant))


@api.patch("/settings/sms")
async def settings_sms_patch(
    payload: SmsSettingsUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app.sms_settings import apply_sms_settings_update

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    data = apply_sms_settings_update(tenant, payload.model_dump(exclude_unset=True))
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="settings",
        action="sms_settings_update",
        entity="sms",
        details={
            "from_number": data.get("from_number"),
            "account_sid_set": data.get("account_sid_set"),
            "tenant_override": data.get("tenant_override"),
            "has_auth_token": data.get("has_auth_token"),
        },
    )
    await db.commit()
    return env(data, "SMS settings updated")


@api.get("/settings/storage")
async def settings_storage_get(
    claims=Depends(require_platform_permission("platform", "read")),
):
    return env(storage_svc.storage_status())


@api.get("/settings/print")
async def settings_print_get(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app.print_branding import print_branding_settings

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(print_branding_settings(tenant))


@api.patch("/settings/print")
async def settings_print_patch(
    payload: PrintBrandingUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app.print_branding import apply_print_branding_update

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    data = apply_print_branding_update(
        tenant,
        payload.model_dump(exclude_unset=True),
    )
    await db.commit()
    return env(data, "Print branding updated")


@api.get("/settings/email-design")
async def settings_email_design_get(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """How this company's emails look (separate from Ribdigi House's own emails)."""
    from app import email_design

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(
        {
            "style": email_design.normalize(
                (tenant.print_branding or {}).get(email_design.TENANT_KEY), platform=False
            ),
            "defaults": email_design.TENANT_DEFAULT,
            "options": email_design.options(),
            "layout": "company",
            "has_logo": bool(getattr(tenant, "logo_url", None)),
        }
    )


@api.patch("/settings/email-design")
async def settings_email_design_put(
    payload: EmailDesignUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import email_design

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    current = (tenant.print_branding or {}).get(email_design.TENANT_KEY) or {}
    style = email_design.merged(current, payload.model_dump(exclude_unset=True), platform=False)
    email_design.save(tenant, style, platform=False)
    await db.commit()
    return env({"style": style}, "Email design saved")


@api.post("/settings/email-design/preview")
async def settings_email_design_preview(
    payload: EmailDesignPreview,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import email_design, emailer

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    data = payload.model_dump(exclude_unset=True)
    sample = data.pop("sample", "document")
    current = (tenant.print_branding or {}).get(email_design.TENANT_KEY) or {}
    style = email_design.merged(current, data, platform=False)
    company = (tenant.company_name or "Your company").strip()
    title, inner = email_design.sample_body(sample, company=_html_lib.escape(company), currency=tenant.currency or "GHS")
    html_body = emailer.render_branded_html(
        body_html=inner, company_name=company, tenant=tenant, title=title,
        allow_platform_logo=False, style=style,
    )
    return env({"html": emailer.inline_preview(html_body), "style": style})


@api.post("/settings/sms/test")
async def settings_sms_test(
    payload: SmsTestRequest | None = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import sms as sms_svc

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    user = await db.get(m.User, claims["sub"])
    to = (payload.to if payload and payload.to else None) or (user.phone if user else None)
    if not to:
        raise HTTPException(
            status_code=400,
            detail="No recipient phone — set your profile phone or pass `to`",
        )
    result = await sms_svc.send_test_sms(to=to, tenant=tenant)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="settings",
        action="sms_test",
        entity="sms",
        details={"to": result.recipients, "sent": result.sent, "mode": result.mode},
    )
    await db.commit()
    if not result.sent and result.mode == "twilio":
        raise HTTPException(status_code=502, detail=result.error or "Twilio send failed")
    return env(
        {
            "sent": result.sent,
            "mode": result.mode,
            "to": result.recipients,
            "sid": result.sid,
            "error": result.error,
        },
        "Test SMS dispatched",
    )




async def _login_industry(db: AsyncSession, tenant_id: str | None) -> str | None:
    """The company's business type, so sign-in lands each role on the right home screen."""
    tenant = await db.get(m.Tenant, tenant_id) if tenant_id else None
    return packages_svc.canonicalize_industry(getattr(tenant, "industry", None)) if tenant else None

ADMIN_SIGN_IN_ROLES = frozenset(
    {"company_admin", "super_admin", "platform_owner", "platform_admin", "platform_support", "platform_finance"}
)


@api.post("/auth/staff-login", dependencies=[Depends(auth_guard.ip_limit("login"))])
async def staff_login(payload: StaffLogin, request: Request, db: AsyncSession = Depends(get_db)):
    """Staff sign in with their username or email and password. No company code: the account
    is found across every company and desk, then signed in exactly like /auth/login."""
    ident = payload.login
    cols = (m.User.tenant_id, m.User.email, m.User.role, m.User.password_hash)
    if "@" in ident:
        stmt = select(*cols).where(func.lower(m.User.email) == ident)
    else:
        stmt = select(*cols).where(m.User.username == ident)
    rows = await desk_routing.rows_on_every_desk(db, stmt)
    if not rows:
        await auth_guard.burn_password_check(payload.password)
        await auth_guard.register_unknown(request, reason="unknown_account")
        raise auth_guard.reject_generic()
    if len(rows) > 1:
        # The which-company replies below would show the email exists, so they need its password first.
        matches = [
            row for row in rows
            if await asyncio.to_thread(verify_password, payload.password, row[3])
        ]
        if not matches:
            await auth_guard.register_unknown(request, reason="password_shared_email")
            raise auth_guard.reject_generic()
        if len(matches) == 1:
            rows = matches
    if len(rows) > 1 and all(row[2] in ADMIN_SIGN_IN_ROLES for row in rows):
        # An owner of several companies: the Admin tab picks the company by its code.
        raise HTTPException(
            status_code=403,
            detail={"code": "USE_ADMIN_SIGN_IN", "message": "Owners and admins sign in on the Admin tab with the company code."},
        )
    if len(rows) > 1:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "LOGIN_NOT_UNIQUE",
                "message": "This email is used in more than one company. Sign in with your username, or ask your admin for one.",
            },
        )
    tenant_id, email, _role, _hash = rows[0]
    return await _password_login(
        Login(email=email, password=payload.password, tenant_id=tenant_id, totp_code=payload.totp_code, portal="staff"),
        request,
        db,
    )


async def _username_taken(db: AsyncSession, username: str, *, except_user_id: str | None = None) -> bool:
    stmt = select(m.User.id).where(m.User.username == username)
    if except_user_id:
        stmt = stmt.where(m.User.id != except_user_id)
    if (await db.execute(stmt.limit(1))).first():
        return True
    return await desk_routing.taken_on_any_desk(stmt)


@api.post("/auth/login", dependencies=[Depends(auth_guard.ip_limit("login"))])
async def login(payload: Login, request: Request, db: AsyncSession = Depends(get_db)):
    return await _password_login(payload, request, db)


async def _password_login(payload: Login, request: Request, db: AsyncSession):
    """Shared by /auth/login and /auth/staff-login (each route counts its own IP bucket once).

    An unknown company code answers exactly like a wrong password, and a suspended company is only
    named to someone who has just given a correct password, so company codes cannot be probed.
    """
    try:
        tenant = await tenants_svc.resolve_tenant(db, payload.tenant_id)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        await auth_guard.burn_password_check(payload.password)
        await auth_guard.register_unknown(request, reason="unknown_company")
        raise auth_guard.reject_generic() from None
    tenant_id = tenant.id
    user = (
        await db.execute(
            select(m.User).where(
                m.User.tenant_id == tenant_id,
                m.User.email == payload.email,
            )
        )
    ).scalar_one_or_none()

    # Unknown account, locked account and wrong password give the same answer in about the same
    # time. The lock is checked first so a locked account never has its password tested.
    if user is None:
        await auth_guard.burn_password_check(payload.password)
        await auth_guard.register_unknown(request, reason="unknown_account", tenant_id=tenant_id)
        raise auth_guard.reject_generic()
    if auth_guard.is_locked(user):
        await auth_guard.burn_password_check(payload.password)
        await auth_guard.register_blocked_locked(db, user, request=request)
        raise auth_guard.reject_generic()

    password_ok = await asyncio.to_thread(verify_password, payload.password, user.password_hash)
    if not user.is_active or not password_ok:
        await auth_guard.register_failure(
            db, user, request=request, reason="password" if user.is_active else "inactive"
        )
        raise auth_guard.reject_generic()
    # Counters are cleared only when a session is issued (below, or after the second factor), so a
    # caller who knows the password cannot reset them between second-factor guesses.
    if await asyncio.to_thread(upgrade_hash_if_needed, user, payload.password):
        try:
            await db.commit()  # old bcrypt hash replaced by Argon2id
        except SQLAlchemyError:
            await db.rollback()

    # Company state (trial ended, suspended) only after a correct password: see the docstring.
    tenant = await tenants_svc.ensure_trial_state(db, tenant)
    tenants_svc.assert_tenant_active_for_login(tenant)

    # Two doors: Admin sign-in for owners and admins, User sign-in for the staff they create.
    # Checked only after the password, so a wrong door never reveals whether an account exists.
    if payload.portal == "admin" and user.role not in ADMIN_SIGN_IN_ROLES:
        raise HTTPException(
            status_code=403,
            detail={"code": "USE_USER_SIGN_IN", "message": "This account signs in on the User tab."},
        )
    if payload.portal == "staff" and user.role in ADMIN_SIGN_IN_ROLES:
        raise HTTPException(
            status_code=403,
            detail={"code": "USE_ADMIN_SIGN_IN", "message": "Owners and admins sign in on the Admin tab with the company code."},
        )

    if not user.email_verified:
        try:
            await db.flush()
        except SQLAlchemyError:
            await db.rollback()
            logger.exception("login unverified update skipped")
        else:
            await _optional_login_step(
                db,
                "login_blocked_unverified audit",
                lambda: audit_svc.record_event(
                    db,
                    tenant_id=tenant_id,
                    user_id=user.id,
                    module="auth",
                    action="login_blocked_unverified",
                    entity="user",
                    entity_id=user.id,
                    details={"email": user.email},
                    ip_address=client_ip_from_request(request),
                    user_agent=request.headers.get("user-agent"),
                ),
            )
            try:
                await db.commit()
            except SQLAlchemyError:
                await db.rollback()
                logger.exception("login unverified commit skipped")
        raise HTTPException(
            status_code=403,
            detail={
                "code": "EMAIL_NOT_VERIFIED",
                "message": "Verify your email before signing in",
            },
        )

    from app import webauthn_svc as webauthn

    has_webauthn = bool(
        await _optional_login_step(
            db,
            "webauthn lookup",
            lambda: webauthn.user_has_webauthn(db, user.id),
        )
    )
    needs_2fa = totp_svc.login_2fa_enabled() and (bool(user.totp_enabled) or has_webauthn)
    methods: list[str] = []
    if user.totp_enabled:
        methods.append("totp")
    if has_webauthn:
        methods.append("webauthn")

    # 2FA challenge when login MFA is enabled and TOTP and/or passkeys are enrolled
    if needs_2fa:
        if payload.totp_code and user.totp_enabled:
            ok = await totp_svc.verify_user_second_factor(db, user, payload.totp_code)
            if not ok:
                await auth_guard.register_failure(
                    db, user, request=request, reason="second_factor", action="2fa_failed"
                )
                raise HTTPException(status_code=401, detail="Invalid 2FA code")
        elif not payload.totp_code:
            challenge = totp_svc.create_challenge_token(
                user_id=user.id, tenant_id=tenant_id, role=user.role
            )
            await totp_svc.load_login_challenge(db, challenge)
            try:
                await db.flush()
            except SQLAlchemyError:
                await db.rollback()
                logger.exception("login 2fa-challenge update skipped")
            else:
                await _optional_login_step(
                    db,
                    "2fa_challenge audit",
                    lambda: audit_svc.record_event(
                        db,
                        tenant_id=tenant_id,
                        user_id=user.id,
                        module="auth",
                        action="2fa_challenge",
                        entity="user",
                        entity_id=user.id,
                        details={"email": user.email, "methods": methods},
                        ip_address=client_ip_from_request(request),
                        user_agent=request.headers.get("user-agent"),
                    ),
                )
                try:
                    await db.commit()
                except SQLAlchemyError:
                    await db.rollback()
                    logger.exception("login 2fa-challenge commit skipped")
            return env(
                {
                    "requires_2fa": True,
                    "challenge_token": challenge,
                    "expires_in": totp_svc.CHALLENGE_TTL_MINUTES * 60,
                    "methods": methods,
                    "user": {
                        "id": user.id,
                        "email": user.email,
                        "role": user.role,
                        "tenant_id": tenant_id,
                    },
                },
                "2FA required",
            )
        elif payload.totp_code and not user.totp_enabled:
            raise HTTPException(
                status_code=400,
                detail="TOTP is not enabled; use a passkey to complete login",
            )

    auth_guard.register_success(user)
    access, refresh = await create_session(
        db,
        user=user,
        request=request,
        login_method="totp" if (needs_2fa and payload.totp_code) else "password",
    )
    await _optional_login_step(
        db,
        "login audit",
        lambda: audit_svc.record_event(
            db,
            tenant_id=tenant_id,
            user_id=user.id,
            module="auth",
            action="login",
            entity="user",
            entity_id=user.id,
            details={"email": user.email, "totp": bool(user.totp_enabled), "webauthn": has_webauthn},
            ip_address=client_ip_from_request(request),
            user_agent=request.headers.get("user-agent"),
        ),
    )
    await db.commit()
    has_mfa = bool(user.totp_enabled) or has_webauthn
    return env(
        {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "must_enroll_2fa": totp_svc.must_enroll_2fa(user.role, has_mfa=has_mfa),
            "user": {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "tenant_id": tenant_id,
                "industry": await _login_industry(db, tenant_id),
                "email_verified": user.email_verified,
                "totp_enabled": bool(user.totp_enabled),
                "webauthn_enabled": has_webauthn,
            },
        }
    )


@api.post("/auth/2fa/verify", dependencies=[Depends(auth_guard.ip_limit("otp_verify"))])
async def auth_2fa_verify(payload: TwoFactorVerify, request: Request, db: AsyncSession = Depends(get_db)):
    claims, challenge_row = await totp_svc.load_login_challenge(db, payload.challenge_token)
    user = await db.get(m.User, claims["sub"])
    if not user or not user.is_active or user.tenant_id != claims["tenant_id"]:
        raise HTTPException(status_code=401, detail="Invalid 2FA challenge user")
    if auth_guard.is_locked(user):
        # Locked while the challenge was open (e.g. by guesses here): same answer as a wrong code.
        await auth_guard.register_blocked_locked(db, user, request=request)
        raise HTTPException(status_code=401, detail="Invalid 2FA code")
    if not user.totp_enabled:
        raise HTTPException(status_code=400, detail="2FA is not enabled for this user")
    ok = await totp_svc.verify_user_second_factor(db, user, payload.code)
    if not ok:
        await auth_guard.register_failure(
            db, user, request=request, reason="second_factor", action="2fa_failed"
        )
        raise HTTPException(status_code=401, detail="Invalid 2FA code")

    totp_svc.consume_login_challenge(challenge_row)
    auth_guard.register_success(user)
    access, refresh = await create_session(
        db, user=user, request=request, login_method="totp"
    )
    await _optional_login_step(
        db,
        "login audit",
        lambda: audit_svc.record_event(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            module="auth",
            action="login",
            entity="user",
            entity_id=user.id,
            details={"email": user.email, "totp": True},
            ip_address=client_ip_from_request(request),
            user_agent=request.headers.get("user-agent"),
        ),
    )
    await db.commit()
    return env(
        {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "must_enroll_2fa": False,
            "user": {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "tenant_id": user.tenant_id,
                "industry": await _login_industry(db, user.tenant_id),
                "email_verified": user.email_verified,
                "totp_enabled": True,
            },
        }
    )


@api.get("/auth/2fa/status")
async def auth_2fa_status(claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    from app import webauthn_svc as webauthn

    user = await db.get(m.User, claims["sub"])
    payload = totp_svc.status_payload(user)
    count = await webauthn.count_credentials(db, user.id)
    has_mfa = await webauthn.user_has_mfa(db, user)
    payload.update(
        {
            "webauthn_enabled": count > 0,
            "webauthn_count": count,
            "must_enroll_2fa": totp_svc.must_enroll_2fa(user.role, has_mfa=has_mfa),
            "methods": (
                (["totp"] if user.totp_enabled else [])
                + (["webauthn"] if count > 0 else [])
            ),
        }
    )
    return env(payload)


@api.post("/auth/webauthn/register/options")
async def webauthn_register_options(
    platform: bool = False,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    from app import webauthn_svc as webauthn

    user = await db.get(m.User, claims["sub"])
    options = await webauthn.registration_options(db, user, platform=platform)
    await db.commit()
    return env(options)


@api.post("/auth/webauthn/register/verify")
async def webauthn_register_verify(
    payload: WebAuthnRegisterVerify,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    from app import webauthn_svc as webauthn

    user = await db.get(m.User, claims["sub"])
    row = await webauthn.verify_registration(
        db, user, credential=payload.credential.model_dump(mode="json"), name=payload.name
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="auth",
        action="webauthn_register",
        entity="webauthn_credential",
        entity_id=row.id,
        details={"name": row.name},
    )
    await db.commit()
    return env(webauthn.serialize_credential(row), "Passkey registered")


@api.get("/auth/webauthn/credentials")
async def webauthn_list_credentials(
    claims=Depends(current_claims), db: AsyncSession = Depends(get_db)
):
    from app import webauthn_svc as webauthn

    rows = await webauthn.list_credentials(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    return env([webauthn.serialize_credential(r) for r in rows])


@api.delete("/auth/webauthn/credentials/{credential_id}")
async def webauthn_delete_credential(
    credential_id: UuidIdValue,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    from app import webauthn_svc as webauthn

    await webauthn.delete_credential(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        credential_id=credential_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="auth",
        action="webauthn_delete",
        entity="webauthn_credential",
        entity_id=credential_id,
    )
    await db.commit()
    return env({"id": credential_id}, "Passkey removed")


@api.post("/auth/webauthn/login/options", dependencies=[Depends(auth_guard.ip_limit("login"))])
async def webauthn_login_options(payload: WebAuthnLoginOptions, db: AsyncSession = Depends(get_db)):
    from app import webauthn_svc as webauthn

    claims, _challenge_row = await totp_svc.load_login_challenge(db, payload.challenge_token)
    user = await db.get(m.User, claims["sub"])
    if not user or not user.is_active or user.tenant_id != claims["tenant_id"]:
        raise HTTPException(status_code=401, detail="Invalid 2FA challenge user")
    options = await webauthn.authentication_options(
        db, user, require_uv=bool(claims.get("pwless"))
    )
    await db.commit()
    return env(options)


@api.post("/auth/webauthn/passwordless/start", dependencies=[Depends(auth_guard.ip_limit("login"))])
async def webauthn_passwordless_start(
    payload: WebAuthnPasswordlessStart, request: Request, db: AsyncSession = Depends(get_db)
):
    """Admin sign-in with a passkey or the device's biometric, no password.

    Only owners/admins with a registered passkey get a challenge; every other case answers with the
    same generic failure as a wrong password. The assertion (with user verification) is checked by
    /auth/webauthn/login/verify, so this token alone grants nothing.
    """
    from app import webauthn_svc as webauthn

    generic = auth_guard.reject_generic
    try:
        tenant = await tenants_svc.resolve_tenant(db, payload.tenant_id)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        await auth_guard.register_unknown(request, reason="unknown_company")
        raise generic() from None
    user = (
        await db.execute(
            select(m.User).where(m.User.tenant_id == tenant.id, m.User.email == payload.email)
        )
    ).scalar_one_or_none()
    if user is None:
        await auth_guard.register_unknown(request, reason="unknown_account", tenant_id=tenant.id)
        raise generic()
    if auth_guard.is_locked(user):
        await auth_guard.register_blocked_locked(db, user, request=request)
        raise generic()
    if (
        not user.is_active
        or not user.email_verified
        or user.role not in ADMIN_SIGN_IN_ROLES
        or not await webauthn.user_has_webauthn(db, user.id)
    ):
        await auth_guard.register_unknown(request, reason="passkey_unavailable", tenant_id=tenant.id)
        raise generic()
    tenant = await tenants_svc.ensure_trial_state(db, tenant)
    tenants_svc.assert_tenant_active_for_login(tenant)
    token = totp_svc.create_challenge_token(
        user_id=user.id, tenant_id=tenant.id, role=user.role, passwordless=True
    )
    await totp_svc.load_login_challenge(db, token)
    options = await webauthn.authentication_options(db, user, require_uv=True)
    await db.commit()
    return env({"challenge_token": token, "options": options})


@api.post("/auth/webauthn/login/verify", dependencies=[Depends(auth_guard.ip_limit("otp_verify"))])
async def webauthn_login_verify(
    payload: WebAuthnLoginVerify, request: Request, db: AsyncSession = Depends(get_db)
):
    from app import webauthn_svc as webauthn

    claims, challenge_row = await totp_svc.load_login_challenge(db, payload.challenge_token)
    user = await db.get(m.User, claims["sub"])
    if not user or not user.is_active or user.tenant_id != claims["tenant_id"]:
        raise HTTPException(status_code=401, detail="Invalid 2FA challenge user")
    if auth_guard.is_locked(user):
        await auth_guard.register_blocked_locked(db, user, request=request)
        raise HTTPException(status_code=401, detail="Passkey sign-in failed")
    await webauthn.verify_authentication(
        db,
        user,
        credential=payload.credential.model_dump(mode="json"),
        require_uv=bool(claims.get("pwless")),
    )
    totp_svc.consume_login_challenge(challenge_row)
    auth_guard.register_success(user)
    access, refresh = await create_session(
        db, user=user, request=request, login_method="webauthn"
    )
    await _optional_login_step(
        db,
        "login audit",
        lambda: audit_svc.record_event(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            module="auth",
            action="login",
            entity="user",
            entity_id=user.id,
            details={"email": user.email, "webauthn": True},
            ip_address=client_ip_from_request(request),
            user_agent=request.headers.get("user-agent"),
        ),
    )
    await db.commit()
    return env(
        {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "must_enroll_2fa": False,
            "user": {
                "id": user.id,
                "email": user.email,
                "role": user.role,
                "tenant_id": user.tenant_id,
                "industry": await _login_industry(db, user.tenant_id),
                "email_verified": user.email_verified,
                "totp_enabled": bool(user.totp_enabled),
                "webauthn_enabled": True,
            },
        }
    )


@api.post("/auth/2fa/setup")
async def auth_2fa_setup(claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    user = await db.get(m.User, claims["sub"])
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    data = await totp_svc.start_setup(db, user, tenant)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="auth",
        action="2fa_setup_started",
        entity="user",
        entity_id=user.id,
    )
    await db.commit()
    return env(data, "Scan QR code and confirm with authenticator code")


@api.post("/auth/2fa/confirm")
async def auth_2fa_confirm(
    payload: TwoFactorConfirm,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(m.User, claims["sub"])
    codes = await totp_svc.confirm_setup(db, user, payload.code)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="auth",
        action="2fa_enabled",
        entity="user",
        entity_id=user.id,
    )
    await db.commit()
    return env(
        {"enabled": True, "backup_codes": codes},
        "2FA enabled. Store backup codes securely; they are shown once.",
    )


async def _refuse_if_locked(db: AsyncSession, user: m.User, request: Request) -> None:
    if auth_guard.is_locked(user):
        await auth_guard.register_blocked_locked(db, user, request=request)
        raise HTTPException(status_code=401, detail="This account is locked for a while after wrong tries.")


@api.post("/auth/2fa/backup-codes")
async def auth_2fa_regenerate_backup_codes(
    payload: TwoFactorConfirm,
    request: Request,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(m.User, claims["sub"])
    if not user.totp_enabled:
        raise HTTPException(status_code=400, detail="Enable 2FA first")
    await _refuse_if_locked(db, user, request)
    ok = await totp_svc.verify_user_second_factor(db, user, payload.code)
    if not ok:
        await auth_guard.register_failure(db, user, request=request, reason="second_factor", action="2fa_failed")
        raise HTTPException(status_code=401, detail="Invalid 2FA code")
    codes = await totp_svc.replace_backup_codes(db, user)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="auth",
        action="2fa_backup_codes_regenerated",
        entity="user",
        entity_id=user.id,
    )
    await db.commit()
    return env({"backup_codes": codes}, "New backup codes generated")


@api.post("/auth/2fa/disable")
async def auth_2fa_disable(
    payload: TwoFactorDisable,
    request: Request,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(m.User, claims["sub"])
    if not user.totp_enabled:
        raise HTTPException(status_code=400, detail="2FA is not enabled")
    if totp_svc.login_2fa_enabled() and totp_svc.role_requires_2fa(user.role):
        raise HTTPException(
            status_code=400,
            detail="2FA cannot be disabled for this role",
        )
    await _refuse_if_locked(db, user, request)
    if not await asyncio.to_thread(verify_password, payload.password, user.password_hash):
        await auth_guard.register_failure(db, user, request=request, reason="password")
        raise HTTPException(status_code=401, detail="Invalid password")
    ok = await totp_svc.verify_user_second_factor(db, user, payload.code)
    if not ok:
        await auth_guard.register_failure(db, user, request=request, reason="second_factor", action="2fa_failed")
        raise HTTPException(status_code=401, detail="Invalid 2FA code")
    await totp_svc.disable_2fa(db, user)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="auth",
        action="2fa_disabled",
        entity="user",
        entity_id=user.id,
    )
    await db.commit()
    return env({"enabled": False}, "2FA disabled")


@api.post("/auth/refresh")
async def refresh(payload: RefreshRequest, request: Request, db: AsyncSession = Depends(get_db)):
    token_hash = hash_token(payload.refresh_token)
    await desk_routing.route_by(select(m.AuthSession.id).where(m.AuthSession.refresh_token_hash == token_hash))
    session = (
        await db.execute(select(m.AuthSession).where(m.AuthSession.refresh_token_hash == token_hash))
    ).scalar_one_or_none()
    now = datetime.utcnow()
    if session and session.revoked_at is not None and session.revoked_at < now - timedelta(seconds=60):
        # An old, already-rotated refresh token came back: treat it as stolen and end every session of
        # that user. (Within 60 s it is more likely two tabs refreshing at once, so just refuse it.)
        await db.execute(
            update(m.AuthSession)
            .where(m.AuthSession.user_id == session.user_id, m.AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await audit_svc.record_event(
            db,
            tenant_id=session.tenant_id,
            user_id=session.user_id,
            module="auth",
            action="refresh_token_reuse",
            entity="auth_session",
            entity_id=session.id,
            details={"all_sessions_revoked": True},
        )
        await db.commit()
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    if not session or session.revoked_at is not None or session.expires_at < now:
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    user = await db.get(m.User, session.user_id)
    if not user or not user.is_active or user.tenant_id != session.tenant_id:
        raise HTTPException(status_code=401, detail="Invalid session user")

    # Rotate exactly once: a second request holding the same token finds it already taken.
    claimed = await db.execute(
        update(m.AuthSession)
        .where(m.AuthSession.id == session.id, m.AuthSession.revoked_at.is_(None))
        .values(revoked_at=datetime.utcnow())
    )
    if claimed.rowcount != 1:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    # A till-only hold survives the token refresh; only a full sign-in lifts it.
    access, refresh_raw = await create_session(
        db, user=user, request=request, till_only=bool(getattr(session, "till_only", False))
    )
    await db.commit()
    return env(
        {
            "access_token": access,
            "refresh_token": refresh_raw,
            "token_type": "Bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        }
    )


class FullSignInBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=128)


@api.post("/auth/full-sign-in", dependencies=[Depends(auth_guard.ip_limit("login"))])
async def full_sign_in(payload: FullSignInBody, claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    """After a till was opened with a passcode, the account password brings back the whole system."""
    if claims.get("auth_method") == "api_key":
        raise HTTPException(status_code=403, detail="An API key has no till session.")
    from app import pos_lock as pos_lock_svc

    data = await pos_lock_svc.full_sign_in(db, claims=claims, password=payload.password)
    return env(data, "Signed in fully")


@api.post("/auth/logout")
async def logout(request: Request, claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    jti = claims.get("jti")
    if jti:
        session = (
            await db.execute(
                select(m.AuthSession).where(
                    m.AuthSession.jti == jti,
                    m.AuthSession.tenant_id == claims["tenant_id"],
                )
            )
        ).scalar_one_or_none()
        if session and session.revoked_at is None:
            session.revoked_at = datetime.utcnow()
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="auth",
        action="logout",
        entity="user",
        entity_id=claims["sub"],
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env({"revoked": True})


@api.get("/auth/sessions")
async def list_sessions(claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(m.AuthSession)
            .where(
                m.AuthSession.tenant_id == claims["tenant_id"],
                m.AuthSession.user_id == claims["sub"],
                m.AuthSession.revoked_at.is_(None),
            )
            .order_by(m.AuthSession.created_at.desc())
        )
    ).scalars().all()
    return env(
        [
            {
                "id": s.id,
                "jti": s.jti,
                "ip_address": s.ip_address,
                "user_agent": s.user_agent,
                "expires_at": s.expires_at,
                "created_at": s.created_at,
                "current": s.jti == claims.get("jti"),
            }
            for s in rows
        ]
    )


@api.delete("/auth/sessions/{session_id}")
async def revoke_session(
    session_id: UuidIdValue,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    session = (
        await db.execute(
            select(m.AuthSession).where(
                m.AuthSession.id == session_id,
                m.AuthSession.tenant_id == claims["tenant_id"],
                m.AuthSession.user_id == claims["sub"],
            )
        )
    ).scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.revoked_at = datetime.utcnow()
    await db.commit()
    return env({"id": session_id, "revoked": True})


@api.post("/auth/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    """Reauthenticate with the current password, then rotate it and revoke other sessions."""
    user = await db.get(m.User, claims["sub"])
    if not user or user.tenant_id != claims["tenant_id"]:
        raise HTTPException(status_code=404, detail="User not found")
    await _refuse_if_locked(db, user, request)
    if not await asyncio.to_thread(
        verify_password, payload.current_password, user.password_hash
    ):
        await auth_guard.register_failure(db, user, request=request, reason="change_password")
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    validate_password_strength(payload.new_password, role=user.role)
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=400, detail="New password must be different")
    user.password_hash = hash_password(payload.new_password)
    now = datetime.utcnow()
    current_jti = claims.get("jti")
    sessions = (
        await db.execute(
            select(m.AuthSession).where(
                m.AuthSession.user_id == user.id,
                m.AuthSession.tenant_id == claims["tenant_id"],
                m.AuthSession.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    revoked = 0
    for session in sessions:
        if session.jti != current_jti:
            session.revoked_at = now
            revoked += 1
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="security",
        action="password_changed",
        entity="user",
        entity_id=user.id,
        details={"other_sessions_revoked": revoked},
    )
    await db.commit()
    return env({"other_sessions_revoked": revoked}, "Password updated. Other devices were signed out.")


@api.post("/auth/sessions/revoke-others")
async def revoke_other_sessions(claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    now = datetime.utcnow()
    current_jti = claims.get("jti")
    sessions = (
        await db.execute(
            select(m.AuthSession).where(
                m.AuthSession.user_id == claims["sub"],
                m.AuthSession.tenant_id == claims["tenant_id"],
                m.AuthSession.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    revoked = 0
    for session in sessions:
        if session.jti != current_jti:
            session.revoked_at = now
            revoked += 1
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="security",
        action="sessions_revoked_others",
        entity="user",
        entity_id=claims["sub"],
        details={"revoked": revoked},
    )
    await db.commit()
    return env({"revoked": revoked}, f"Signed out {revoked} other session(s).")


@api.post("/auth/password-reset-request", dependencies=[Depends(auth_guard.ip_limit("password_reset"))])
async def password_reset_request(
    payload: PasswordResetRequest, request: Request, db: AsyncSession = Depends(get_db)
):
    tenant_id = await _tenant_pk_or_none(db, payload.tenant_id)
    if tenant_id is None:
        # Same reply as a real company, so company codes cannot be probed here.
        auth_guard.security_event("auth_password_reset_requested", request=request, known_account=False)
        return env({"requested": True}, "If the account exists, a reset token was issued")
    user = (
        await db.execute(
            select(m.User).where(m.User.tenant_id == tenant_id, m.User.email == payload.email)
        )
    ).scalar_one_or_none()
    data: dict = {"requested": True}
    auth_guard.security_event(
        "auth_password_reset_requested", request=request, tenant_id=tenant_id,
        user_id=user.id if user else None, known_account=bool(user),
    )
    if user:
        await _optional_login_step(
            db,
            "password_reset_requested audit",
            lambda: audit_svc.record_event(
                db,
                tenant_id=tenant_id,
                user_id=user.id,
                module="auth",
                action="password_reset_requested",
                entity="user",
                entity_id=user.id,
                ip_address=client_ip_from_request(request),
                user_agent=request.headers.get("user-agent"),
            ),
        )
        prior = (
            await db.execute(
                select(m.AuthToken).where(
                    m.AuthToken.user_id == user.id,
                    m.AuthToken.purpose == "password_reset",
                    m.AuthToken.used_at.is_(None),
                )
            )
        ).scalars().all()
        now = datetime.utcnow()
        for row in prior:
            row.used_at = now
        raw, token_hash, expires = issue_one_time_token()
        db.add(
            m.AuthToken(
                tenant_id=tenant_id,
                user_id=user.id,
                purpose="password_reset",
                token_hash=token_hash,
                expires_at=expires,
            )
        )
        await db.commit()
        from app import emailer

        tenant = await db.get(m.Tenant, tenant_id)
        email_result = await emailer.send_password_reset_email(
            to=user.email, token=raw, tenant=tenant
        )
        if settings.DEBUG or settings.APP_ENV.lower() != "production":
            # Development aids only: in production the reply is identical whether or not the
            # account exists (the delivery result would otherwise show that it does).
            data["email"] = {
                "sent": email_result.sent,
                "mode": email_result.mode,
                "error": email_result.error,
            }
            data["reset_token"] = raw
        elif not email_result.sent:
            logger.warning("password reset email not sent: %s", email_result.error)
    return env(data, "If the account exists, a reset token was issued")


@api.post("/auth/password-reset", dependencies=[Depends(auth_guard.ip_limit("otp_verify"))])
async def password_reset(payload: PasswordResetConfirm, request: Request, db: AsyncSession = Depends(get_db)):
    validate_password_strength(payload.new_password)
    token_hash = hash_token(payload.token)
    await desk_routing.route_by(select(m.AuthToken.id).where(m.AuthToken.token_hash == token_hash))
    row = (
        await db.execute(
            select(m.AuthToken).where(
                m.AuthToken.token_hash == token_hash,
                m.AuthToken.purpose == "password_reset",
            )
        )
    ).scalar_one_or_none()
    if not row or row.used_at is not None or row.expires_at < datetime.utcnow():
        auth_guard.security_event("auth_password_reset_token_rejected", request=request)
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    user = await db.get(m.User, row.user_id)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid reset token")
    validate_password_strength(payload.new_password, role=user.role)
    claimed = await db.execute(
        update(m.AuthToken)
        .where(m.AuthToken.id == row.id, m.AuthToken.used_at.is_(None))
        .values(used_at=datetime.utcnow())
    )
    if claimed.rowcount != 1:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user.password_hash = hash_password(payload.new_password)
    # The emailed link proves the owner: lift any lockout so they can sign in with the new password.
    auth_guard.clear_after_password_reset(user)
    await _optional_login_step(
        db,
        "password_reset_completed audit",
        lambda: audit_svc.record_event(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            module="auth",
            action="password_reset_completed",
            entity="user",
            entity_id=user.id,
            ip_address=client_ip_from_request(request),
            user_agent=request.headers.get("user-agent"),
        ),
    )

    sessions = (
        await db.execute(
            select(m.AuthSession).where(
                m.AuthSession.user_id == user.id,
                m.AuthSession.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    for session in sessions:
        session.revoked_at = datetime.utcnow()

    await db.commit()
    return env({"reset": True})


@api.post("/auth/verify-email", dependencies=[Depends(auth_guard.ip_limit("otp_verify"))])
async def verify_email(payload: EmailVerifyConfirm, db: AsyncSession = Depends(get_db)):
    token_hash = hash_token(payload.token)
    await desk_routing.route_by(select(m.AuthToken.id).where(m.AuthToken.token_hash == token_hash))
    row = (
        await db.execute(
            select(m.AuthToken).where(
                m.AuthToken.token_hash == token_hash,
                m.AuthToken.purpose == "email_verify",
            )
        )
    ).scalar_one_or_none()
    if not row or row.used_at is not None or row.expires_at < datetime.utcnow():
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    user = await db.get(m.User, row.user_id)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid verification token")
    user.email_verified = True
    row.used_at = datetime.utcnow()
    await db.commit()
    return env({"verified": True, "email": user.email}, "Email verified")


@api.post("/auth/resend-verification", dependencies=[Depends(auth_guard.ip_limit("otp_request"))])
async def resend_verification(
    payload: ResendVerificationRequest, db: AsyncSession = Depends(get_db)
):
    """Neutral resend — does not reveal whether the company or account exists or is verified."""
    tenant_id = await _tenant_pk_or_none(db, payload.tenant_id)
    if tenant_id is None:
        return env({"requested": True}, "If the account exists and needs verification, a link was sent")
    user = (
        await db.execute(
            select(m.User).where(m.User.tenant_id == tenant_id, m.User.email == payload.email)
        )
    ).scalar_one_or_none()
    data: dict = {"requested": True}
    if user and user.is_active and not user.email_verified:
        # Invalidate unused prior verify tokens for this user
        prior = (
            await db.execute(
                select(m.AuthToken).where(
                    m.AuthToken.user_id == user.id,
                    m.AuthToken.purpose == "email_verify",
                    m.AuthToken.used_at.is_(None),
                )
            )
        ).scalars().all()
        now = datetime.utcnow()
        for row in prior:
            row.used_at = now
        raw, token_hash, expires = issue_one_time_token()
        db.add(
            m.AuthToken(
                tenant_id=tenant_id,
                user_id=user.id,
                purpose="email_verify",
                token_hash=token_hash,
                expires_at=expires,
            )
        )
        await db.commit()
        from app import emailer

        tenant = await db.get(m.Tenant, tenant_id)
        email_result = await emailer.send_verification_email(
            to=user.email,
            token=raw,
            company_name=tenant.company_name if tenant else None,
            tenant=tenant,
        )
        if settings.DEBUG or settings.APP_ENV.lower() != "production":
            # Development aids only; production replies the same for every account.
            data["email"] = {
                "sent": email_result.sent,
                "mode": email_result.mode,
                "error": email_result.error,
            }
            data["verification_token"] = raw
        elif not email_result.sent:
            logger.warning("verification email not sent: %s", email_result.error)
    return env(data, "If the account exists and needs verification, a link was sent")


STAFF_GUIDE_NAME = "RIBDIGI-ERP-Customer-User-Guide.pdf"
STAFF_GUIDE_PATHS = (
    FsPath("/app/guides") / STAFF_GUIDE_NAME,
    FsPath(__file__).resolve().parents[1] / "guides" / STAFF_GUIDE_NAME,
)


@api.get("/staff-guide")
async def download_staff_guide(
    claims=Depends(require_permission("staff_guide", "download")),
    db: AsyncSession = Depends(get_db),
):
    """PDF for this tenant's industry, enabled modules, and the caller's role."""
    from app.staff_guide import build_staff_guide_pdf

    pdf = await build_staff_guide_pdf(db, claims)
    filename = f"{(claims.get('tenant_id') or 'company')[:8]}-staff-guide.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


async def _can_pay_suppliers(request: Request, claims: dict, db: AsyncSession) -> bool:
    """The same checks ``POST /suppliers/{id}/payments`` makes, so a screen can ask before it saves anything."""
    from app.rbac import has_explicit_permission

    try:
        await require_permission("credit", "write")(request, claims, db)
    except HTTPException:
        return False
    overrides = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    return has_explicit_permission(claims.get("role", ""), "credit", "read", overrides=overrides)


@api.get("/me")
async def me(request: Request, claims=Depends(current_claims), db: AsyncSession = Depends(get_db)):
    user = await db.get(m.User, claims["sub"])
    from app.rbac import is_platform_role

    # Platform roles: live catalog (same as require_platform_permission).
    if is_platform_role(user.role):
        perms = permissions_for_role(user.role)
    else:
        perms = user.permissions or permissions_for_role(user.role)
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    usage = packages_svc.usage_snapshot(tenant) if tenant else None
    live_industry = packages_svc.canonicalize_industry(getattr(tenant, "industry", None) if tenant else None)
    live_modules = packages_svc.resolve_enabled_modules(tenant) if tenant else []
    raw_industry = (getattr(tenant, "industry", None) if tenant else None)
    from app import store_access as store_access_svc
    from app import store_entitlements as store_ent_svc

    loc = await store_access_svc.bind_location_scope(
        db, tenant_id=claims["tenant_id"], user_id=user.id, claims={}
    )
    assigned = loc.get("store_ids")
    from app import hotel_jobs as _hotel_jobs

    # A custom role copied from a hotel staff role gets that role's menus and home screen.
    job_role = await _hotel_jobs.job_role(db, claims["tenant_id"], user.role)
    return env(
        {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "phone": user.phone,
            "role": user.role,
            "job_role": job_role or user.role,
            "tenant_id": user.tenant_id,
            "branch_id": getattr(user, "branch_id", None),
            "department_id": getattr(user, "department_id", None),
            "store_id": assigned[0] if assigned else None,
            "store_ids": assigned,
            "store_scope": loc.get("store_scope"),
            "email_verified": user.email_verified,
            "till_only": bool(claims.get("till_only")),
            "permissions": perms,
            "can_pay_suppliers": await _can_pay_suppliers(request, claims, db),
            "record_scope": record_scope_from_permissions(user.role, perms if isinstance(perms, dict) else None),
            "package_code": claims.get("package_code") or (getattr(tenant, "package_code", None) if tenant else "trial"),
            "enabled_modules": live_modules,
            "package_name": entitlements.package_name(
                claims.get("package_code") or (getattr(tenant, "package_code", None) if tenant else "trial")
            ),
            "package_locked_features": entitlements.locked_features(
                claims.get("package_code") or (getattr(tenant, "package_code", None) if tenant else "trial"),
                live_industry,
                getattr(tenant, "feature_overrides", None) if tenant else None,
            ),
            "industry": live_industry,
            "industry_raw": (str(raw_industry).strip() if raw_industry else None) or None,
            "industry_valid": live_industry is not None,
            "subscription": usage,
            # Same trial / grace state the retail dashboard shows; every desk greeting reads it.
            "subscription_status": tenants_svc.subscription_status(tenant),
            **store_ent_svc.ui_store_flags(tenant),
            "inactivity_timeout_minutes": int(
                getattr(tenant, "inactivity_timeout_minutes", None) or 30
            )
            if tenant
            else 30,
            "count_drawer_on_sign_out": tenants_svc.count_drawer_on_sign_out(tenant),
            "offline_auth_hours": int(getattr(tenant, "offline_auth_hours", None) or 168)
            if tenant
            else 168,
            "branch_id": getattr(user, "branch_id", None),
            "store_ids": claims.get("store_ids"),
            "store_scope": claims.get("store_scope") or "all",
            "company_name": getattr(tenant, "company_name", None) if tenant else None,
            "currency": (getattr(tenant, "currency", None) or "GHS") if tenant else "GHS",
            "date_format": (getattr(tenant, "date_format", None) or "DD/MM/YYYY") if tenant else "DD/MM/YYYY",
            "decimal_separator": (getattr(tenant, "decimal_separator", None) or ".") if tenant else ".",
            "thousand_separator": (
                getattr(tenant, "thousand_separator", None)
                if tenant and getattr(tenant, "thousand_separator", None) is not None
                else ","
            ),
            "time_format": (getattr(tenant, "time_format", None) or "24h") if tenant else "24h",
            "has_logo": bool(getattr(tenant, "logo_url", None)) if tenant else False,
            "logo_version": logo_media_svc.tenant_logo_version(tenant),
            **totp_svc.status_payload(user),
        }
    )


@api.patch("/me")
async def update_me(
    payload: ProfileUpdate,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(m.User, claims["sub"])
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.full_name is not None:
        from app.honesty import require_honest_narrative

        user.full_name = require_honest_narrative(
            payload.full_name, label="full name", max_length=150
        )
    if payload.phone is not None:
        # ProfileUpdate.phone ∈ E164PhoneValue — defense-in-depth → 400.
        from app.schemas import validate_e164_phone_value

        try:
            user.phone = validate_e164_phone_value(str(payload.phone).strip())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    await db.commit()
    return env(
        {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "phone": user.phone,
            "role": user.role,
        },
        "Profile updated",
    )


async def _get_tenant_user(
    db: AsyncSession,
    tenant_id: str,
    user_id: str,
    *,
    actor_role: str | None = None,
) -> m.User:
    user = (
        await db.execute(
            select(m.User).where(m.User.id == user_id, m.User.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if actor_role is not None and not is_platform_role(actor_role) and is_platform_role(user.role):
        raise HTTPException(status_code=404, detail="User not found")
    if user.role in HOUSE_CRM_ROLES:
        raise HTTPException(status_code=409, detail="This account is CRM staff. Manage it under CRM team.")
    if user.role in INTERNAL_ONLY_ROLES:
        raise HTTPException(status_code=409, detail="This account is a field marketer. Manage it under Field marketing.")
    return user


async def _serialize_users_with_stores(
    db: AsyncSession, tenant_id: str, users: list[m.User]
) -> list[dict]:
    from app import store_access as store_access_svc

    mapping = await store_access_svc.memberships_by_user_ids(
        db, tenant_id=tenant_id, user_ids=[u.id for u in users]
    )
    return [
        store_access_svc.with_store_fields(serialize_user(u), mapping.get(u.id, []))
        for u in users
    ]


async def _serialize_user_with_stores(db: AsyncSession, tenant_id: str, user: m.User) -> dict:
    rows = await _serialize_users_with_stores(db, tenant_id, [user])
    return rows[0]


def _user_shares_actor_stores(payload: dict, *, actor_id: str, allowed: list[str] | None) -> bool:
    """A store-scoped viewer sees people assigned to those stores.

    No membership still means every store in this company. Someone assigned
    only to other stores is omitted. Privileged viewers pass ``allowed=None``.
    """
    if allowed is None or payload.get("id") == actor_id:
        return True
    ids = payload.get("store_ids") or []
    if not ids:
        return True
    return bool(set(allowed).intersection(ids))


async def _reject_user_outside_actor_stores(
    db: AsyncSession, claims: dict, user: m.User
) -> None:
    from app import store_access as store_access_svc

    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    if allowed is None or user.id == claims["sub"]:
        return
    payload = await _serialize_user_with_stores(db, claims["tenant_id"], user)
    if not _user_shares_actor_stores(payload, actor_id=claims["sub"], allowed=allowed):
        raise HTTPException(status_code=404, detail="User not found")


async def _revoke_user_sessions(db: AsyncSession, *, tenant_id: str, user_id: str) -> int:
    now = datetime.utcnow()
    sessions = (
        await db.execute(
            select(m.AuthSession).where(
                m.AuthSession.tenant_id == tenant_id,
                m.AuthSession.user_id == user_id,
                m.AuthSession.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    for session in sessions:
        session.revoked_at = now
    return len(sessions)


@api.get("/roles")
async def roles_catalog(
    include_inactive: bool = False,
    claims=Depends(require_permission("users", "read")),
    db: AsyncSession = Depends(get_db),
):
    """System + custom roles. Default hides inactive custom roles; set include_inactive for manage UI."""
    return env(
        await custom_roles_svc.catalog_for_tenant(
            db, claims["tenant_id"], include_inactive=bool(include_inactive)
        )
    )


@api.get("/roles/{role}")
async def role_detail(
    role: RoleRefValue,
    claims=Depends(require_permission("users", "read")),
    db: AsyncSession = Depends(get_db),
):
    industry = await custom_roles_svc.tenant_industry(db, claims["tenant_id"])
    if role in VALID_ROLES:
        if not custom_roles_svc.system_role_visible_for_industry(role, industry):
            raise HTTPException(status_code=404, detail="Role not found")
        return env(custom_roles_svc.serialize_system_role_for_tenant(role, industry))
    custom = await custom_roles_svc.get_custom_role_ref(
        db, claims["tenant_id"], role, active_only=False
    )
    if not custom:
        raise HTTPException(status_code=404, detail="Role not found")
    return env(custom_roles_svc.serialize_custom_role(custom))


@api.post("/roles")
async def create_custom_role(
    payload: CustomRoleCreate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    if claims.get("role") not in {"company_admin", "super_admin"}:
        raise HTTPException(status_code=403, detail="Only company admins can create custom roles")
    row = await custom_roles_svc.create_custom_role(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        key=payload.key,
        label=payload.label,
        permissions=payload.permissions,
        base_role=payload.base_role,
        record_scope=payload.record_scope,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="custom_role_created",
        entity="custom_role",
        entity_id=row.id,
        details={"key": row.key, "label": row.label},
    )
    await db.commit()
    return env(custom_roles_svc.serialize_custom_role(row), "Custom role created")


@api.patch("/roles/{role}")
async def update_custom_role(
    role: RoleRefValue,
    payload: CustomRoleUpdate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    if claims.get("role") not in {"company_admin", "super_admin"}:
        raise HTTPException(status_code=403, detail="Only company admins can update custom roles")
    if role in VALID_ROLES:
        raise HTTPException(status_code=400, detail="System roles are immutable")
    existing = await custom_roles_svc.get_custom_role_ref(
        db, claims["tenant_id"], role, active_only=False
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Role not found")
    row = await custom_roles_svc.update_custom_role(
        db,
        tenant_id=claims["tenant_id"],
        key=existing.key,
        label=payload.label,
        permissions=payload.permissions,
        record_scope=payload.record_scope,
        is_active=payload.is_active,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="custom_role_updated",
        entity="custom_role",
        entity_id=row.id,
        details={"key": row.key},
    )
    await db.commit()
    return env(custom_roles_svc.serialize_custom_role(row), "Custom role updated")


@api.delete("/roles/{role}")
async def delete_custom_role(
    role: RoleRefValue,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    if claims.get("role") not in {"company_admin", "super_admin"}:
        raise HTTPException(status_code=403, detail="Only company admins can delete custom roles")
    if role in VALID_ROLES:
        raise HTTPException(status_code=400, detail="System roles cannot be deleted")
    existing = await custom_roles_svc.get_custom_role_ref(
        db, claims["tenant_id"], role, active_only=False
    )
    if not existing:
        raise HTTPException(status_code=404, detail="Role not found")
    entity_id = existing.id
    await custom_roles_svc.delete_custom_role(db, tenant_id=claims["tenant_id"], key=existing.key)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="custom_role_deleted",
        entity="custom_role",
        entity_id=entity_id,
        details={"key": role},
    )
    await db.commit()
    return env({"role": existing.key}, "Custom role deleted")


def require_org_read():
    """Branches and departments are listed on the Stores screen too, so stores:read may see them."""

    async def dep(request: Request, claims: dict = Depends(current_claims), db: AsyncSession = Depends(get_db)) -> dict:
        try:
            return await require_permission("users", "read")(request=request, claims=claims, db=db)
        except HTTPException as refused:
            try:
                return await require_permission("stores", "read")(request=request, claims=claims, db=db)
            except HTTPException:
                raise refused from None

    return dep


@api.get("/branches")
async def list_branches(
    active_only: bool = False,
    is_active: bool | None = None,
    claims=Depends(require_org_read()),
    db: AsyncSession = Depends(get_db),
):
    rows = await org_units_svc.list_branches(
        db, claims["tenant_id"], active_only=active_only, is_active=is_active
    )
    return env([org_units_svc.serialize_branch(r) for r in rows])


@api.post("/branches")
async def create_branch(
    payload: BranchCreate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    row = await org_units_svc.create_branch(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        address=payload.address,
        phone=payload.phone,
        email=str(payload.email) if payload.email is not None else None,
        manager_id=payload.manager_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="branch_created",
        entity="branch",
        entity_id=row.id,
        details={"code": row.code},
    )
    await db.commit()
    return env(org_units_svc.serialize_branch(row), "Branch created")


@api.patch("/branches/{branch_id}")
async def update_branch(
    branch_id: UuidIdValue,
    payload: BranchUpdate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    row = await org_units_svc.update_branch(
        db,
        tenant_id=claims["tenant_id"],
        branch_id=branch_id,
        name=payload.name,
        address=payload.address,
        phone=payload.phone,
        email=str(payload.email) if payload.email is not None else None,
        manager_id=payload.manager_id,
        clear_manager=payload.clear_manager,
        is_active=payload.is_active,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="branch_updated",
        entity="branch",
        entity_id=row.id,
        details={"code": row.code, "is_active": bool(row.is_active)},
    )
    await db.commit()
    return env(org_units_svc.serialize_branch(row), "Branch updated")


@api.get("/departments")
async def list_departments(
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    active_only: bool = False,
    is_active: bool | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    claims=Depends(require_org_read()),
    db: AsyncSession = Depends(get_db),
):
    rows = await org_units_svc.list_departments(
        db,
        claims["tenant_id"],
        branch_id=branch_id,
        active_only=active_only,
        is_active=is_active,
        q=q,
    )
    return env([org_units_svc.serialize_department(r) for r in rows])


@api.post("/departments")
async def create_department(
    payload: DepartmentCreate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    row = await org_units_svc.create_department(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        branch_id=payload.branch_id,
        head_user_id=payload.head_user_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="department_created",
        entity="department",
        entity_id=row.id,
        details={"code": row.code},
    )
    await db.commit()
    return env(org_units_svc.serialize_department(row), "Department created")


@api.patch("/departments/{department_id}")
async def update_department(
    department_id: UuidIdValue,
    payload: DepartmentUpdate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    row = await org_units_svc.update_department(
        db,
        tenant_id=claims["tenant_id"],
        department_id=department_id,
        name=payload.name,
        branch_id=payload.branch_id,
        clear_branch=payload.clear_branch,
        head_user_id=payload.head_user_id,
        clear_head=payload.clear_head,
        is_active=payload.is_active,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="department_updated",
        entity="department",
        entity_id=row.id,
        details={"code": row.code, "is_active": bool(row.is_active)},
    )
    await db.commit()
    return env(org_units_svc.serialize_department(row), "Department updated")


@api.get("/users")
async def users(
    is_active: bool | None = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("users", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List tenant users. Optional is_active / branch_id / store_id filters.

    A viewer assigned to specific stores does not receive staff who are
    assigned only to other stores. Company-wide staff with no membership
    stay visible. Privileged roles still see the whole company.
    """
    from app import store_access as store_access_svc

    actor_stores = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    if store_id:
        await store_access_svc.assert_store_access(
            db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=store_id
        )

    stmt = (
        select(m.User)
        .where(m.User.tenant_id == claims["tenant_id"])
        .order_by(m.User.full_name.asc())
    )
    if is_active is not None:
        stmt = stmt.where(m.User.is_active.is_(bool(is_active)))
    if branch_id:
        await org_units_svc.get_branch(db, claims["tenant_id"], branch_id)
        stmt = stmt.where(m.User.branch_id == branch_id)
    rows = list((await db.execute(stmt)).scalars().all())
    actor_role = claims.get("role") or ""
    if not is_platform_role(actor_role):
        rows = [u for u in rows if not is_platform_role(u.role)]
    payloads = await _serialize_users_with_stores(db, claims["tenant_id"], rows)
    payloads = [
        p
        for p in payloads
        if _user_shares_actor_stores(p, actor_id=claims["sub"], allowed=actor_stores)
    ]
    if store_id:
        payloads = [p for p in payloads if store_id in (p.get("store_ids") or [])]
    return env(payloads)


@api.get("/users/cashier-presence")
async def users_cashier_presence(
    claims=Depends(require_permission("users", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Cashiers' POS selling status for roles that already manage users.

    Cashiers do not have users:read, so they cannot list other cashiers.
    Rows are limited to the signed-in tenant.
    """
    from app import store_access as store_access_svc
    from app.cashier_presence import list_cashier_presence

    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    return env(await list_cashier_presence(db, claims["tenant_id"], store_ids=allowed))


class AccountUnlockBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=200)


def _sign_in_security_row(user: m.User) -> dict:
    return {
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        **auth_guard.lock_state(user),
    }


@api.get("/users/security/locked")
async def users_sign_in_security(
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """This company's accounts that are locked or have recent wrong sign-in tries (admins only)."""
    rows = (
        await db.execute(
            select(m.User).where(
                m.User.tenant_id == claims["tenant_id"],
                (m.User.locked_until.is_not(None)) | (m.User.failed_login_attempts > 0),
            )
        )
    ).scalars().all()
    hide_platform = not is_platform_role(claims.get("role"))
    out = [
        _sign_in_security_row(u)
        for u in rows
        if not (hide_platform and is_platform_role(u.role))
    ]
    out = [row for row in out if row["locked"] or row["failed_login_attempts"] > 0]
    return env(out)


@api.get("/users/security/events")
async def users_sign_in_events(
    user_id: Annotated[UuidIdValue | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Recent sign-in security events (failures, lockouts, unlocks, resets) for this company."""
    if user_id:
        await _get_tenant_user(db, claims["tenant_id"], user_id, actor_role=claims.get("role"))
    events = await auth_guard.recent_auth_events(
        db, tenant_id=claims["tenant_id"], user_id=user_id, limit=limit
    )
    return env(events)


@api.get("/users/{user_id}/security")
async def user_sign_in_security(
    user_id: UuidIdValue,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    user = await _get_tenant_user(db, claims["tenant_id"], user_id, actor_role=claims.get("role"))
    events = await auth_guard.recent_auth_events(db, tenant_id=claims["tenant_id"], user_id=user.id, limit=20)
    return env({**_sign_in_security_row(user), "events": events})


@api.post("/users/{user_id}/unlock")
async def user_unlock(
    user_id: UuidIdValue,
    request: Request,
    payload: AccountUnlockBody | None = None,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Lift a sign-in lockout early. Only inside the admin's own company (404 otherwise)."""
    user = await _get_tenant_user(db, claims["tenant_id"], user_id, actor_role=claims.get("role"))
    user_guard.assert_may_manage(claims, user)
    state = await auth_guard.unlock_account(
        db,
        user,
        actor_id=claims["sub"],
        actor_tenant_id=claims["tenant_id"],
        request=request,
        note=payload.note if payload else None,
    )
    return env({**_sign_in_security_row(user), **state}, "Account unlocked")


async def _platform_target_user(db: AsyncSession, tenant_ref: str, user_id: str) -> m.User:
    tenant = await tenants_svc.resolve_tenant(db, tenant_ref)
    user = (
        await db.execute(select(m.User).where(m.User.id == user_id, m.User.tenant_id == tenant.id))
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@api.get("/platform/tenants/{tenant_ref}/users/{user_id}/security")
async def platform_user_sign_in_security(
    tenant_ref: TenantRefValue,
    user_id: UuidIdValue,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    user = await _platform_target_user(db, tenant_ref, user_id)
    events = await auth_guard.recent_auth_events(db, tenant_id=user.tenant_id, user_id=user.id, limit=20)
    return env({**_sign_in_security_row(user), "events": events})


@api.post("/platform/tenants/{tenant_ref}/users/{user_id}/unlock")
async def platform_user_unlock(
    tenant_ref: TenantRefValue,
    user_id: UuidIdValue,
    request: Request,
    payload: AccountUnlockBody | None = None,
    claims=Depends(require_platform_permission("platform_tenants", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Software owner staff unlock any company's account; recorded in both companies' logs."""
    user = await _platform_target_user(db, tenant_ref, user_id)
    state = await auth_guard.unlock_account(
        db,
        user,
        actor_id=claims["sub"],
        actor_tenant_id=claims["tenant_id"],
        request=request,
        note=payload.note if payload else None,
    )
    return env({**_sign_in_security_row(user), **state}, "Account unlocked")


@api.get("/users/import/template")
async def users_import_template(
    claims=Depends(require_permission("users", "read")),
):
    from app import user_import as user_import_svc

    csv_text = user_import_svc.template_csv()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=users-import-template.csv"},
    )


@api.post("/users/import")
async def users_import(
    file: UploadFile = File(...),
    dry_run: bool = True,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Validate (default) or commit a user CSV import. Commit is all-or-nothing."""
    from app import user_import as user_import_svc

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("latin-1")

    rows = user_import_svc.parse_csv_rows(content)
    report = await user_import_svc.validate_import_rows(
        db,
        tenant_id=claims["tenant_id"],
        rows=rows,
        actor_role=claims.get("role"),
    )
    prepared = report.pop("_prepared", [])
    for item in prepared:
        user_guard.assert_covers(claims, item["role"], None)
        user_guard.assert_scope(claims, item["role"], None)
    if prepared:
        await user_guard.assert_store_grant(db, claims, [])
    if dry_run:
        return env(report, "Validation complete — no users created")

    if not report["can_commit"]:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "IMPORT_VALIDATION_FAILED",
                "message": "Fix CSV errors before importing",
                "report": report,
            },
        )

    created = await user_import_svc.commit_import(
        db,
        tenant_id=claims["tenant_id"],
        actor_user_id=claims["sub"],
        prepared=prepared,
    )
    await db.commit()
    report["created"] = [{"id": c["id"], "email": c["user"]["email"], "role": c["user"]["role"]} for c in created]
    report["imported"] = len(created)
    return env(report, f"Imported {len(created)} users")


@api.get("/users/{user_id}")
async def get_user(
    user_id: UuidIdValue,
    claims=Depends(require_permission("users", "read")),
    db: AsyncSession = Depends(get_db),
):
    user = await _get_tenant_user(
        db, claims["tenant_id"], user_id, actor_role=claims.get("role")
    )
    await _reject_user_outside_actor_stores(db, claims, user)
    return env(await _serialize_user_with_stores(db, claims["tenant_id"], user))


@api.get("/users/{user_id}/stores")
async def get_user_stores(
    user_id: UuidIdValue,
    claims=Depends(require_permission("users", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List store memberships for a user (empty = all stores / grandfather)."""
    from app import store_access as store_access_svc

    target = await _get_tenant_user(db, claims["tenant_id"], user_id, actor_role=claims.get("role"))
    await _reject_user_outside_actor_stores(db, claims, target)
    rows = await store_access_svc.list_memberships(
        db, tenant_id=claims["tenant_id"], user_id=user_id, active_only=True
    )
    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=user_id
    )
    return env(
        {
            "memberships": [store_access_svc.serialize_membership(r) for r in rows],
            "store_ids": [r.store_id for r in rows],
            "all_stores": allowed is None,
        }
    )


@api.put("/users/{user_id}/stores")
async def put_user_stores(
    user_id: UuidIdValue,
    payload: UserStoreMembershipsReplace,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Replace store memberships. Empty store_ids clears assignments (all stores)."""
    from app import store_access as store_access_svc
    from app import audit as audit_svc

    target = await _get_tenant_user(db, claims["tenant_id"], user_id, actor_role=claims.get("role"))
    await _reject_user_outside_actor_stores(db, claims, target)
    rows = await store_access_svc.replace_memberships(
        db,
        tenant_id=claims["tenant_id"],
        user_id=user_id,
        store_ids=list(payload.store_ids or []),
        actor_user_id=claims.get("sub"),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="users",
        action="user.stores.replace",
        entity="user",
        entity_id=user_id,
        details={"store_ids": [r.store_id for r in rows]},
    )
    await db.commit()
    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=user_id
    )
    return env(
        {
            "memberships": [store_access_svc.serialize_membership(r) for r in rows],
            "store_ids": [r.store_id for r in rows],
            "all_stores": allowed is None,
        },
        "Store assignments updated",
    )


@api.post("/users")
async def add_user(
    payload: UserCreate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    role_key, role_perms = await custom_roles_svc.resolve_role_assignment(
        db, claims["tenant_id"], payload.role
    )
    if is_platform_role(role_key):
        raise HTTPException(
            status_code=400,
            detail="Create platform staff via POST /platform/staff (not tenant /users)",
        )
    if role_key == "super_admin":
        raise HTTPException(
            status_code=400,
            detail="Create platform owners via POST /platform/staff",
        )
    if role_key == "company_admin" and not can_assign_company_admin(claims.get("role")):
        raise HTTPException(
            status_code=403,
            detail="Only a company admin can assign company_admin",
        )
    validate_password_strength(payload.password, role=role_key)
    exists = (
        await db.execute(
            select(m.User).where(
                m.User.tenant_id == claims["tenant_id"],
                m.User.email == payload.email,
            )
        )
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="User email already exists in tenant")
    if payload.username and await _username_taken(db, payload.username):
        raise HTTPException(status_code=409, detail="That username is taken. Try another.")
    branch_id, department_id = await org_units_svc.assert_user_org_assignment(
        db,
        claims["tenant_id"],
        branch_id=payload.branch_id,
        department_id=payload.department_id,
    )
    if payload.record_scope is not None:
        try:
            scope = normalize_record_scope(payload.record_scope)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        role_perms = dict(role_perms)
        role_perms[RECORD_SCOPE_KEY] = scope
    user_guard.assert_covers(claims, role_key, role_perms)
    user_guard.assert_scope(claims, role_key, role_perms)
    user = m.User(
        tenant_id=claims["tenant_id"],
        email=payload.email,
        full_name=require_honest_narrative(
            payload.full_name, label="full name", max_length=150
        ),
        phone=_optional_user_phone(payload.phone),
        password_hash=hash_password(payload.password),
        role=role_key,
        permissions=role_perms,
        branch_id=branch_id,
        department_id=department_id,
        # The signed-in admin chose this password and will hand it to the user.
        email_verified=True,
        is_active=True,
        username=payload.username,
    )
    db.add(user)
    await db.flush()
    from app import store_access as store_access_svc

    store_ids = await store_access_svc.assign_stores_on_create(
        db,
        tenant_id=claims["tenant_id"],
        user_id=user.id,
        role=role_key,
        store_id=payload.store_id,
        store_ids=list(payload.store_ids or []),
        actor_user_id=claims.get("sub"),
    )
    await user_guard.assert_store_grant(db, claims, store_ids)

    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="user_created",
        entity="user",
        entity_id=user.id,
        details={
            "email": user.email,
            "role": user.role,
            "email_verified": True,
            "store_ids": store_ids,
        },
    )
    await db.commit()
    user_payload = store_access_svc.with_store_fields(serialize_user(user), store_ids)
    return env(
        {"id": user.id, "user": user_payload},
        "User created. They can sign in with this workspace.",
    )


@api.post("/users/{user_id}/confirm-email")
async def confirm_user_email(
    user_id: UuidIdValue,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Clear the email gate for a user an admin already provisioned."""
    user = await _get_tenant_user(
        db, claims["tenant_id"], user_id, actor_role=claims.get("role")
    )
    await _reject_user_outside_actor_stores(db, claims, user)
    user_guard.assert_may_manage(claims, user)
    user.email_verified = True
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="email_confirmed",
        entity="user",
        entity_id=user.id,
        details={"email": user.email},
    )
    await db.commit()
    return env(
        await _serialize_user_with_stores(db, claims["tenant_id"], user),
        "User can sign in. Email verification is not required.",
    )


@api.patch("/users/{user_id}")
async def update_user(
    user_id: UuidIdValue,
    payload: UserUpdate,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    user = await _get_tenant_user(
        db, claims["tenant_id"], user_id, actor_role=claims.get("role")
    )
    await _reject_user_outside_actor_stores(db, claims, user)
    user_guard.assert_may_manage(claims, user)
    user_guard.assert_not_own_access(
        claims,
        user,
        changes_access=bool(
            payload.record_scope is not None
            or payload.clear_branch
            or payload.clear_department
            or payload.branch_id is not None
            or payload.department_id is not None
            or payload.clear_store
            or payload.store_id is not None
            or payload.store_ids is not None
        ),
    )
    changes: dict = {}

    if payload.full_name is not None:
        name = require_honest_narrative(
            payload.full_name, label="full name", max_length=150
        )
        user.full_name = name
        changes["full_name"] = name

    if payload.phone is not None:
        # UserUpdate.phone ∈ E164PhoneValue — defense-in-depth → 400.
        user.phone = _optional_user_phone(payload.phone)
        changes["phone"] = user.phone

    if payload.username is not None and payload.username != user.username:
        if await _username_taken(db, payload.username, except_user_id=user.id):
            raise HTTPException(status_code=409, detail="That username is taken. Try another.")
        user.username = payload.username
        changes["username"] = user.username

    if payload.role is not None:
        role_key, role_perms = await custom_roles_svc.resolve_role_assignment(
            db, claims["tenant_id"], payload.role
        )
        if is_platform_role(role_key):
            raise HTTPException(
                status_code=400,
                detail="Assign platform roles via POST /platform/staff (not tenant /users)",
            )
        if user.id == claims["sub"] and role_key != user.role:
            raise HTTPException(status_code=400, detail="Cannot change your own role")
        if role_key != user.role:
            user_guard.assert_covers(claims, role_key, role_perms)
            user_guard.assert_scope(claims, role_key, role_perms)
        if role_key == "company_admin" and not can_assign_company_admin(claims.get("role")):
            raise HTTPException(
                status_code=403,
                detail="Only a company admin can assign company_admin",
            )
        await user_accounts_svc.require_remaining_company_admin(
            db,
            tenant_id=claims["tenant_id"],
            user=user,
            next_role=role_key,
            next_active=bool(user.is_active) if payload.is_active is None else bool(payload.is_active),
            action="reassign",
        )
        if user.role != role_key:
            changes["role"] = {"from": user.role, "to": role_key}
            prev_scope = None
            if isinstance(user.permissions, dict):
                prev_scope = user.permissions.get(RECORD_SCOPE_KEY)
            user.role = role_key
            perms = dict(role_perms)
            if prev_scope is not None:
                perms[RECORD_SCOPE_KEY] = prev_scope
            user.permissions = perms
            await _revoke_user_sessions(db, tenant_id=claims["tenant_id"], user_id=user.id)

    if payload.password is not None:
        validate_password_strength(payload.password, role=user.role)
        user.password_hash = hash_password(payload.password)
        changes["password_reset"] = True
        await _revoke_user_sessions(db, tenant_id=claims["tenant_id"], user_id=user.id)

    if payload.is_active is not None:
        if user.id == claims["sub"] and payload.is_active is False:
            raise HTTPException(status_code=400, detail="Cannot deactivate your own account")
        if payload.role is None:
            await user_accounts_svc.require_remaining_company_admin(
                db,
                tenant_id=claims["tenant_id"],
                user=user,
                next_active=bool(payload.is_active),
                action="deactivate",
            )
        if bool(user.is_active) != bool(payload.is_active):
            user.is_active = bool(payload.is_active)
            changes["is_active"] = user.is_active
            if not user.is_active:
                await _revoke_user_sessions(db, tenant_id=claims["tenant_id"], user_id=user.id)

    if payload.record_scope is not None:
        try:
            scope = normalize_record_scope(payload.record_scope)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        user_guard.assert_scope(claims, user.role, {RECORD_SCOPE_KEY: scope})
        perms = dict(user.permissions or permissions_for_role(user.role))
        if perms.get(RECORD_SCOPE_KEY) != scope:
            perms[RECORD_SCOPE_KEY] = scope
            user.permissions = perms
            changes["record_scope"] = scope

    if (
        payload.clear_branch
        or payload.clear_department
        or payload.branch_id is not None
        or payload.department_id is not None
    ):
        desired_branch = None if payload.clear_branch else (
            payload.branch_id if payload.branch_id is not None else user.branch_id
        )
        desired_dept = None if payload.clear_department else (
            payload.department_id if payload.department_id is not None else user.department_id
        )
        branch_id, department_id = await org_units_svc.assert_user_org_assignment(
            db,
            claims["tenant_id"],
            branch_id=desired_branch,
            department_id=desired_dept,
        )
        if user.branch_id != branch_id:
            user.branch_id = branch_id
            changes["branch_id"] = branch_id
        if user.department_id != department_id:
            user.department_id = department_id
            changes["department_id"] = department_id
        if "branch_id" in changes:
            from app import store_access as store_access_svc

            pruned = await store_access_svc.prune_memberships_for_branch(
                db,
                tenant_id=claims["tenant_id"],
                user_id=user.id,
                branch_id=user.branch_id,
                actor_user_id=claims.get("sub"),
            )
            if pruned is not None:
                changes["store_ids"] = [r.store_id for r in pruned]
                await user_guard.assert_store_grant(db, claims, changes["store_ids"])

    if payload.clear_store or payload.store_id is not None or payload.store_ids is not None:
        from app import store_access as store_access_svc

        if payload.clear_store:
            desired_stores: list[str] = []
        elif payload.store_ids is not None:
            desired_stores = store_access_svc.merge_store_ids(payload.store_id, list(payload.store_ids))
        else:
            desired_stores = [payload.store_id] if payload.store_id else []
        await user_guard.assert_store_grant(db, claims, desired_stores)
        rows = await store_access_svc.replace_memberships(
            db,
            tenant_id=claims["tenant_id"],
            user_id=user.id,
            store_ids=desired_stores,
            actor_user_id=claims.get("sub"),
        )
        changes["store_ids"] = [r.store_id for r in rows]

    if not changes:
        return env(
            await _serialize_user_with_stores(db, claims["tenant_id"], user),
            "No changes",
        )

    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="user_updated",
        entity="user",
        entity_id=user.id,
        details=changes,
    )
    await db.commit()
    return env(
        await _serialize_user_with_stores(db, claims["tenant_id"], user),
        "User updated",
    )


@api.delete("/users/{user_id}")
async def deactivate_user(
    user_id: UuidIdValue,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete: deactivate the user and revoke sessions (no hard delete)."""
    user = await _get_tenant_user(
        db, claims["tenant_id"], user_id, actor_role=claims.get("role")
    )
    await _reject_user_outside_actor_stores(db, claims, user)
    user_guard.assert_may_manage(claims, user)
    if user.id == claims["sub"]:
        raise HTTPException(status_code=400, detail="Cannot deactivate your own account")
    await user_accounts_svc.require_remaining_company_admin(
        db,
        tenant_id=claims["tenant_id"],
        user=user,
        next_active=False,
        action="deactivate",
    )
    if not user.is_active:
        return env(
            await _serialize_user_with_stores(db, claims["tenant_id"], user),
            "User already inactive",
        )
    user.is_active = False
    revoked = await _revoke_user_sessions(db, tenant_id=claims["tenant_id"], user_id=user.id)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="user_deactivated",
        entity="user",
        entity_id=user.id,
        details={"email": user.email, "sessions_revoked": revoked},
    )
    await db.commit()
    return env(
        await _serialize_user_with_stores(db, claims["tenant_id"], user),
        "User deactivated",
    )


@api.delete("/users/{user_id}/account")
async def delete_user_account(
    user_id: UuidIdValue,
    claims=Depends(require_permission("users", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete a tenant staff account (company admin / users write)."""
    target = await _get_tenant_user(
        db, claims["tenant_id"], user_id, actor_role=claims.get("role")
    )
    await _reject_user_outside_actor_stores(db, claims, target)
    # Platform accounts keep their own answer from delete_tenant_user.
    if not is_platform_role(target.role):
        user_guard.assert_may_manage(claims, target)
    snapshot = await user_accounts_svc.delete_tenant_user(
        db,
        tenant_id=claims["tenant_id"],
        actor_id=claims["sub"],
        user_id=user_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="users",
        action="user_deleted",
        entity="user",
        entity_id=snapshot["id"],
        details={"email": snapshot["email"], "role": snapshot["role"], "full_name": snapshot["full_name"]},
    )
    await db.commit()
    return env(snapshot, "User account deleted")


@api.get("/dashboard")
async def dashboard(
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("dashboard", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.dashboard import build_dashboard
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    from app import cache as cache_svc
    from app.db import current_desk

    async def _load():
        return await build_dashboard(
            db,
            claims["tenant_id"],
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )

    desk = current_desk()
    tenant_id = claims["tenant_id"]

    async def _refresh():
        # Runs after the request has ended, so it opens its own session on the same desk database.
        from app.db import SessionLocal, on_desk

        with on_desk(desk):
            async with SessionLocal() as bg_db:
                return await build_dashboard(
                    bg_db, tenant_id, store_id=scope["store_id"], store_ids=scope["store_ids"]
                )

    # Key carries tenant, desk database and the exact store scope this user may see, so one
    # user's narrower view is never served to another. Short TTL: figures may trail by seconds.
    return env(
        await cache_svc.get_or_set(
            claims["tenant_id"],
            "dashboard",
            (current_desk(), scope["store_id"], sorted(scope["store_ids"]) if scope["store_ids"] is not None else None),
            int(settings.DASHBOARD_CACHE_TTL_SECONDS),
            _load,
            lock_wait_seconds=25.0,
            stale_seconds=int(settings.DASHBOARD_STALE_SECONDS),
            refresh_loader=_refresh,
        )
    )


@api.get("/products")
async def products(
    is_active: bool | None = None,
    rx_only: bool | None = None,
    q: Annotated[ProductSearchQueryValue, Query()] = "",
    limit: int | None = Query(default=None, ge=1, le=500),
    offset: int = Query(default=0, ge=0, le=100_000),
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List products. Optional is_active filters soft-deactivated rows (Inventory manage UI)."""
    await catalog_meta_svc.ensure_default_catalog(db, claims["tenant_id"])
    extra_parts: list[str] = []
    params: dict = {}
    if is_active is not None:
        extra_parts.append("is_active = :ia")
        params["ia"] = bool(is_active)
    if rx_only is not None:
        extra_parts.append("rx_only = :rx")
        params["rx"] = bool(rx_only)
    q_clean = (q or "").strip()
    if q_clean:
        extra_parts.append("(name ILIKE :q OR sku ILIKE :q OR barcode ILIKE :q)")
        params["q"] = f"%{q_clean}%"
    extra = " AND ".join(extra_parts)
    from app import schema_compat

    rows = await schema_compat.list_mapped(
        db,
        m.Product,
        tenant_id=claims["tenant_id"],
        extra=extra,
        extra_params=params,
        order_by="name",
        limit=limit,
        offset=offset,
    )
    return env(await catalog_meta_svc.serialize_products_list(db, claims["tenant_id"], rows))


@api.get("/products/variants")
async def list_tenant_product_variants(
    is_active: bool | None = None,
    q: Annotated[ProductSearchQueryValue, Query()] = "",
    limit: int | None = Query(default=500, ge=1, le=500),
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List every variant for the current tenant (inventory variant roster).

    Not scoped to an open product. Optional is_active / q filter. Tenant isolation
    is tenant_id only — no company_id inner join that would drop legacy rows.
    """
    rows = await catalog_svc.list_variants(
        db,
        claims["tenant_id"],
        None,
        is_active=is_active,
        q=q or None,
        limit=limit,
    )
    return env([catalog_svc.serialize_variant(v) for v in rows])


@api.post("/products")
async def add_product(
    payload: ProductCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    if payload.tracks_serials:
        entitlements.require(claims, "serials")
    data = payload.model_dump()
    category_id, brand_id, unit_id, category_label = await catalog_meta_svc.resolve_product_refs(
        db,
        claims["tenant_id"],
        category_id=data.pop("category_id", None),
        brand_id=data.pop("brand_id", None),
        unit_id=data.pop("unit_id", None),
        category_name=data.get("category"),
    )
    data["category"] = category_label
    data["category_id"] = category_id
    data["brand_id"] = brand_id
    data["unit_id"] = unit_id
    if data.get("barcode") is not None:
        data["barcode"] = barcodes_svc.normalize_barcode(data.get("barcode"))
        if data["barcode"]:
            await barcodes_svc.assert_barcode_unique(
                db,
                tenant_id=claims["tenant_id"],
                barcode_value=data["barcode"],
            )
    from app.tax import normalize_supply_class, sync_product_tax_flags

    supply = normalize_supply_class(
        data.get("tax_supply_class"),
        tax_exempt=bool(data.get("tax_exempt")),
        strict=True,
    )
    data["tax_supply_class"] = supply
    data["tax_exempt"] = supply == "exempt"
    from app.honesty import optional_honest_narrative, require_honest_narrative

    data["name"] = require_honest_narrative(
        data.get("name"), label="product name", max_length=200
    )
    if data.get("description") is not None:
        data["description"] = optional_honest_narrative(
            data["description"], label="product description"
        )
    if data.get("dosage_instructions") is not None:
        data["dosage_instructions"] = optional_honest_narrative(
            data["dosage_instructions"], label="dosage instructions"
        )
    data["rx_only"] = bool(data.get("rx_only"))
    data["min_order_qty"] = money_json(data.get("min_order_qty") or 0)
    for dim in ("weight", "length", "width", "height"):
        if data.get(dim) is not None:
            data[dim] = money_json(data[dim])
    sku_norm = catalog_svc.normalize_sku(data.get("sku"))
    if not sku_norm:
        sku_norm = await catalog_svc.allocate_sku(db, claims["tenant_id"], prefix="SKU")
    else:
        await catalog_svc.assert_sku_available(db, claims["tenant_id"], sku_norm)
    data["sku"] = sku_norm
    from app import schema_compat
    from app.models import uid

    product = await schema_compat.insert_and_get(
        db,
        m.Product,
        {
            **data,
            "id": uid(),
            "tenant_id": claims["tenant_id"],
            "created_by": claims["sub"],
            "reserved_qty": 0,
            "minimum_stock": data.get("reorder_level") or 0,
        },
    )
    if product is None:
        raise HTTPException(status_code=500, detail="The server could not complete this request.")
    await db.flush()
    if money_json(product.stock_qty or 0) > 0:
        opening = money_json(product.stock_qty)
        # get_mapped returns a detached row. Assigning stock_qty here does not
        # UPDATE the table, so the locked re-read in apply_stock_change would
        # add the opening quantity on top of the inserted on-hand.
        await schema_compat.update_matching_row(db, "products", product.id, {"stock_qty": 0})
        await db.flush()
        await apply_stock_change(
            db,
            tenant_id=claims["tenant_id"],
            product_id=product.id,
            quantity_delta=opening,
            movement_type="opening_stock",
            user_id=claims["sub"],
            reference_type="product",
            reference_id=product.id,
            notes="Opening stock on product create",
        )
    await db.commit()
    fresh = await schema_compat.get_mapped(db, m.Product, product.id)
    listed = await catalog_meta_svc.serialize_products_list(
        db, claims["tenant_id"], [fresh or product]
    )
    return env(listed[0] if listed else catalog_meta_svc.serialize_product(fresh or product), "Product created")


@api.get("/products/import/template")
async def products_import_template(
    claims=Depends(require_permission("inventory", "read")),
):
    from app import product_import as product_import_svc

    csv_text = product_import_svc.template_csv()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=products-import-template.csv"},
    )


@api.get("/products/export")
async def products_export(
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-18.2 — catalog CSV export using the same columns as the import template."""
    from app import product_import as product_import_svc

    csv_text = await product_import_svc.export_tenant_products_csv(db, claims["tenant_id"])
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=products-export.csv"},
    )


@api.post("/products/import")
async def products_import(
    file: UploadFile = File(...),
    dry_run: bool = True,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Validate (default) or commit a product CSV import. Commit is all-or-nothing."""
    from app import product_import as product_import_svc

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("latin-1")

    rows = product_import_svc.parse_csv_rows(content)
    report = await product_import_svc.validate_import_rows(
        db, tenant_id=claims["tenant_id"], rows=rows
    )
    prepared = report.pop("_prepared", [])
    if dry_run:
        return env(report, "Validation complete — no products created")

    if not report["can_commit"]:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "IMPORT_VALIDATION_FAILED",
                "message": "Fix CSV errors before importing",
                "report": report,
            },
        )

    created = await product_import_svc.commit_import(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        prepared=prepared,
    )
    await db.commit()
    report["created"] = created
    report["imported"] = len(created)
    return env(report, f"Imported {len(created)} products")


@api.get("/products/{product_id}")
async def get_product(
    product_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.id == product_id,
                m.Product.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return env(catalog_meta_svc.serialize_product(product))


@api.get("/products/{product_id}/price-tiers")
async def list_product_price_tiers(
    product_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import trade as trade_svc
    from app.catalog import get_product

    await get_product(db, claims["tenant_id"], product_id)
    rows = await trade_svc.list_price_tiers(
        db, tenant_id=claims["tenant_id"], product_id=product_id
    )
    return env([trade_svc.serialize_tier(r) for r in rows])


@api.post("/products/{product_id}/price-tiers")
async def create_product_price_tier(
    product_id: UuidIdValue,
    payload: ProductPriceTierCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import trade as trade_svc

    row = await trade_svc.create_price_tier(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        min_qty=payload.min_qty,
        unit_price=payload.unit_price,
        customer_group_id=payload.customer_group_id,
        valid_from=reports_svc.parse_date(payload.valid_from),
        valid_to=reports_svc.parse_date(payload.valid_to),
        applies_to_retail=payload.applies_to_retail,
    )
    await db.commit()
    return env(trade_svc.serialize_tier(row), "Price tier saved")


@api.get("/customers/groups/{group_id}/price-list")
async def customer_group_price_list(
    group_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import trade as trade_svc

    return env(await trade_svc.group_price_list(db, tenant_id=claims["tenant_id"], group_id=group_id))


@api.delete("/products/{product_id}/price-tiers/{tier_id}")
async def delete_product_price_tier(
    product_id: UuidIdValue,
    tier_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import trade as trade_svc

    await trade_svc.delete_price_tier(
        db, tenant_id=claims["tenant_id"], product_id=product_id, tier_id=tier_id
    )
    await db.commit()
    return env({"id": tier_id, "deleted": True}, "Price tier deleted")


@api.patch("/products/{product_id}")
async def patch_product(
    product_id: UuidIdValue,
    payload: ProductUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    if payload.tracks_serials:
        entitlements.require(claims, "serials")
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.id == product_id,
                m.Product.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    tracked = (
        "name",
        "sku",
        "barcode",
        "cost_price",
        "selling_price",
        "reorder_level",
        "description",
        "category",
        "category_id",
        "brand_id",
        "unit_id",
        "tax_rate_id",
        "tax_supply_class",
        "tax_exempt",
        "tracks_batches",
        "tracks_serials",
        "dosage_instructions",
        "rx_only",
        "min_order_qty",
        "is_active",
        "weight",
        "length",
        "width",
        "height",
        "prep_station",
    )
    before = {key: getattr(product, key, None) for key in tracked}

    data = payload.model_dump(exclude_unset=True)
    if not data:
        return env(catalog_meta_svc.serialize_product(product), "No changes")

    if any(k in data for k in ("category_id", "brand_id", "unit_id", "category")):
        category_id, brand_id, unit_id, category_label = await catalog_meta_svc.resolve_product_refs(
            db,
            claims["tenant_id"],
            category_id=data.get("category_id", product.category_id),
            brand_id=data.get("brand_id", product.brand_id),
            unit_id=data.get("unit_id", product.unit_id),
            category_name=data.get("category", product.category),
        )
        product.category_id = category_id
        product.brand_id = brand_id
        product.unit_id = unit_id
        product.category = category_label
        data.pop("category_id", None)
        data.pop("brand_id", None)
        data.pop("unit_id", None)
        data.pop("category", None)

    if "sku" in data and data["sku"]:
        sku = str(data["sku"]).strip()
        clash = (
            await db.execute(
                select(m.Product).where(
                    m.Product.tenant_id == claims["tenant_id"],
                    m.Product.sku == sku,
                    m.Product.id != product.id,
                )
            )
        ).scalar_one_or_none()
        if clash:
            raise HTTPException(status_code=409, detail="SKU already exists")
        product.sku = sku
        data.pop("sku")

    for key, value in data.items():
        if key == "name" and value is not None:
            from app.honesty import require_honest_narrative

            product.name = require_honest_narrative(
                value, label="product name", max_length=200
            )
        elif key == "barcode":
            code = barcodes_svc.normalize_barcode(str(value) if value is not None else None)
            if code:
                await barcodes_svc.assert_barcode_unique(
                    db,
                    tenant_id=claims["tenant_id"],
                    barcode_value=code,
                    exclude_product_id=product.id,
                )
            product.barcode = code
        elif key in {"cost_price", "selling_price", "reorder_level", "min_order_qty"} and value is not None:
            setattr(product, key, money_json(value))
        elif key == "description":
            from app.honesty import optional_honest_narrative

            if value is None:
                product.description = None
            else:
                product.description = optional_honest_narrative(
                    value, label="product description"
                )
        elif key in {"weight", "length", "width", "height"}:
            setattr(product, key, money_json(value) if value is not None else None)
        elif key == "tax_rate_id":
            product.tax_rate_id = value
        elif key == "tax_supply_class" and value is not None:
            from app.tax import sync_product_tax_flags

            sync_product_tax_flags(product, supply_class=str(value))
        elif key == "tax_exempt" and value is not None:
            from app.tax import sync_product_tax_flags

            sync_product_tax_flags(product, tax_exempt=bool(value))
        elif key == "tracks_batches" and value is not None:
            product.tracks_batches = bool(value)
        elif key == "tracks_serials" and value is not None:
            product.tracks_serials = bool(value)
        elif key == "dosage_instructions":
            from app.honesty import optional_honest_narrative

            if value is None:
                product.dosage_instructions = None
            else:
                product.dosage_instructions = optional_honest_narrative(
                    value, label="dosage instructions"
                )
        elif key == "rx_only" and value is not None:
            product.rx_only = bool(value)
        elif key == "is_active" and value is not None:
            product.is_active = bool(value)
        elif key == "prep_station":
            from app.printers import normalize_prep_station

            product.prep_station = normalize_prep_station(value)
        elif key == "clear_prep_station" and value:
            product.prep_station = None

    after = {key: getattr(product, key, None) for key in tracked}

    def _jsonable(value):
        from decimal import Decimal

        if isinstance(value, Decimal):
            return money_json(value)
        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()
            except Exception:
                return str(value)
        if isinstance(value, float):
            return money_json(round(value, 4))
        return value

    changes = {
        key: {"before": _jsonable(before[key]), "after": _jsonable(after[key])}
        for key in tracked
        if before.get(key) != after.get(key)
    }

    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="product_update",
        entity="product",
        entity_id=product.id,
        details={
            "sku": product.sku,
            "fields": sorted(payload.model_dump(exclude_unset=True).keys()),
            "changes": changes,
        },
    )
    await db.commit()
    await db.refresh(product)
    return env(catalog_meta_svc.serialize_product(product), "Product updated")


@api.get("/catalog/categories")
async def catalog_categories(
    is_active: bool | None = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List product categories. Optional is_active filters soft-deactivated rows (Catalog manage UI)."""
    await catalog_meta_svc.ensure_default_catalog(db, claims["tenant_id"])
    rows = await catalog_meta_svc.list_categories(
        db, claims["tenant_id"], is_active=is_active
    )
    return env(catalog_meta_svc.serialize_categories_tree(rows))


@api.post("/catalog/categories")
async def catalog_create_category(
    payload: ProductCategoryCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await catalog_meta_svc.create_category(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        parent_id=payload.parent_id,
        tax_rate_id=payload.tax_rate_id,
        prep_station=payload.prep_station,
    )
    await db.commit()
    rows = await catalog_meta_svc.list_categories(db, claims["tenant_id"])
    tree = catalog_meta_svc.serialize_categories_tree(rows)
    hit = next((c for c in tree if c["id"] == row.id), catalog_meta_svc.serialize_category(row))
    return env(hit, "Category created")


@api.patch("/catalog/categories/{category_id}")
async def catalog_patch_category(
    category_id: UuidIdValue,
    payload: ProductCategoryUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    clear_parent = "parent_id" in data and data["parent_id"] is None
    clear_tax_rate = "tax_rate_id" in data and data["tax_rate_id"] is None
    row = await catalog_meta_svc.update_category(
        db,
        tenant_id=claims["tenant_id"],
        category_id=category_id,
        code=data.get("code"),
        name=data.get("name"),
        parent_id=data.get("parent_id"),
        tax_rate_id=data.get("tax_rate_id"),
        is_active=data.get("is_active"),
        clear_parent=clear_parent,
        clear_tax_rate=clear_tax_rate,
        prep_station=data.get("prep_station"),
        clear_prep_station=bool(data.get("clear_prep_station")),
    )
    await db.commit()
    # Return enriched tree fields for the updated row
    rows = await catalog_meta_svc.list_categories(db, claims["tenant_id"])
    tree = catalog_meta_svc.serialize_categories_tree(rows)
    hit = next((c for c in tree if c["id"] == row.id), catalog_meta_svc.serialize_category(row))
    return env(hit, "Category updated")


@api.delete("/catalog/categories/{category_id}")
async def catalog_delete_category(
    category_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await catalog_meta_svc.deactivate_category(
        db, tenant_id=claims["tenant_id"], category_id=category_id
    )
    await db.commit()
    return env(catalog_meta_svc.serialize_category(row), "Category deactivated")


@api.get("/catalog/brands")
async def catalog_brands(
    is_active: bool | None = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List brands. Optional is_active filters soft-deactivated rows (Catalog manage UI)."""
    rows = await catalog_meta_svc.list_brands(
        db, claims["tenant_id"], is_active=is_active
    )
    return env([catalog_meta_svc.serialize_brand(r) for r in rows])


@api.post("/catalog/brands")
async def catalog_create_brand(
    payload: BrandCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await catalog_meta_svc.create_brand(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        description=payload.description,
    )
    await db.commit()
    return env(catalog_meta_svc.serialize_brand(row), "Brand created")


@api.patch("/catalog/brands/{brand_id}")
async def catalog_patch_brand(
    brand_id: UuidIdValue,
    payload: BrandUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    clear_description = "description" in data and data["description"] is None
    row = await catalog_meta_svc.update_brand(
        db,
        tenant_id=claims["tenant_id"],
        brand_id=brand_id,
        code=data.get("code"),
        name=data.get("name"),
        description=data.get("description"),
        is_active=data.get("is_active"),
        clear_description=clear_description,
    )
    await db.commit()
    return env(catalog_meta_svc.serialize_brand(row), "Brand updated")


@api.delete("/catalog/brands/{brand_id}")
async def catalog_delete_brand(
    brand_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await catalog_meta_svc.deactivate_brand(
        db, tenant_id=claims["tenant_id"], brand_id=brand_id
    )
    await db.commit()
    return env(catalog_meta_svc.serialize_brand(row), "Brand deactivated")


@api.post("/catalog/brands/{brand_id}/logo")
async def catalog_brand_logo_upload(
    brand_id: UuidIdValue,
    file: UploadFile = File(...),
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    brand = await catalog_meta_svc.get_brand(db, claims["tenant_id"], brand_id)
    stored = await storage_svc.save_upload(
        tenant_id=claims["tenant_id"],
        category="brand_logos",
        upload=file,
        allowed_types=storage_svc.LOGO_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_LOGO_BYTES),
    )
    if brand.logo_url:
        storage_svc.delete_key(brand.logo_url, tenant_id=claims["tenant_id"])
    brand.logo_url = stored.key
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="brand_logo_upload",
        entity="brand",
        entity_id=brand.id,
        details={"key": stored.key, "size": stored.size, "content_type": stored.content_type},
    )
    await db.commit()
    await db.refresh(brand)
    return env(
        {
            **catalog_meta_svc.serialize_brand(brand),
            "uploaded": {
                "key": stored.key,
                "size": stored.size,
                "content_type": stored.content_type,
                "filename": stored.original_filename,
            },
        },
        "Brand logo uploaded",
    )


@api.get("/catalog/brands/{brand_id}/logo")
async def catalog_brand_logo_get(
    brand_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    brand = await catalog_meta_svc.get_brand(db, claims["tenant_id"], brand_id)
    if not brand.logo_url:
        raise HTTPException(status_code=404, detail="Brand logo not found")
    return storage_svc.media_response(brand.logo_url, tenant_id=claims["tenant_id"])


@api.delete("/catalog/brands/{brand_id}/logo")
async def catalog_brand_logo_delete(
    brand_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    brand = await catalog_meta_svc.get_brand(db, claims["tenant_id"], brand_id)
    if not brand.logo_url:
        raise HTTPException(status_code=404, detail="Brand logo not found")
    storage_svc.delete_key(brand.logo_url, tenant_id=claims["tenant_id"])
    brand.logo_url = None
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="brand_logo_delete",
        entity="brand",
        entity_id=brand.id,
    )
    await db.commit()
    await db.refresh(brand)
    return env(catalog_meta_svc.serialize_brand(brand), "Brand logo removed")


@api.get("/catalog/units")
async def catalog_units(
    is_active: bool | None = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List units of measure. Optional is_active filters soft-deactivated rows (Catalog manage UI)."""
    await catalog_meta_svc.ensure_default_catalog(db, claims["tenant_id"])
    await db.commit()
    rows = await catalog_meta_svc.list_units(
        db, claims["tenant_id"], is_active=is_active
    )
    return env(await catalog_meta_svc.serialize_units(db, claims["tenant_id"], rows))


@api.post("/catalog/units")
async def catalog_create_unit(
    payload: UnitOfMeasureCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    await catalog_meta_svc.ensure_default_catalog(db, claims["tenant_id"])
    row = await catalog_meta_svc.create_unit(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        base_unit_id=payload.base_unit_id,
        conversion_ratio=payload.conversion_ratio,
    )
    await db.commit()
    from app import schema_compat

    row = await schema_compat.get_mapped(db, m.UnitOfMeasure, row.id) or row
    base = None
    if row.base_unit_id:
        base = await schema_compat.get_mapped(db, m.UnitOfMeasure, row.base_unit_id)
    return env(catalog_meta_svc.serialize_unit(row, base=base), "Unit created")


@api.post("/catalog/units/convert")
async def catalog_convert_unit(
    payload: UnitConvertPreview,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.catalog import get_product
    from app.uom import to_stock_qty

    product = await get_product(db, claims["tenant_id"], payload.product_id)
    quantity_base, entered_unit_id, entered_qty = await to_stock_qty(
        db,
        tenant_id=claims["tenant_id"],
        quantity=payload.quantity,
        from_unit_id=payload.from_unit_id,
        product=product,
    )
    return env(
        {
            "product_id": product.id,
            "stock_unit_id": product.unit_id,
            "from_unit_id": entered_unit_id,
            "quantity_entered": entered_qty,
            "quantity_base": quantity_base,
        }
    )


@api.patch("/catalog/units/{unit_id}")
async def catalog_patch_unit(
    unit_id: UuidIdValue,
    payload: UnitOfMeasureUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    row = await catalog_meta_svc.update_unit(
        db,
        tenant_id=claims["tenant_id"],
        unit_id=unit_id,
        code=data.get("code"),
        name=data.get("name"),
        is_active=data.get("is_active"),
        base_unit_id=data.get("base_unit_id"),
        conversion_ratio=data.get("conversion_ratio"),
        clear_base=bool(data.get("clear_base")),
    )
    await db.commit()
    from app import schema_compat

    row = await schema_compat.get_mapped(db, m.UnitOfMeasure, row.id) or row
    base = None
    if row.base_unit_id:
        base = await schema_compat.get_mapped(db, m.UnitOfMeasure, row.base_unit_id)
    return env(catalog_meta_svc.serialize_unit(row, base=base), "Unit updated")

@api.delete("/catalog/units/{unit_id}")
async def catalog_delete_unit(
    unit_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await catalog_meta_svc.deactivate_unit(
        db, tenant_id=claims["tenant_id"], unit_id=unit_id
    )
    await db.commit()
    return env(catalog_meta_svc.serialize_unit(row), "Unit deactivated")


@api.post("/products/{product_id}/image")
async def product_image_upload(
    product_id: UuidIdValue,
    file: UploadFile = File(...),
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    product = await catalog_svc.get_product(db, claims["tenant_id"], product_id)
    stored = await storage_svc.save_upload(
        tenant_id=claims["tenant_id"],
        category="product_images",
        upload=file,
        allowed_types=storage_svc.LOGO_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_LOGO_BYTES),
    )
    await product_images_svc.add_product_image(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product.id,
        storage_key=stored.key,
        content_type=stored.content_type,
        original_filename=stored.original_filename,
        is_primary=True,
    )
    await db.commit()
    await db.refresh(product)
    return env(catalog_meta_svc.serialize_product(product), "Product image uploaded")


@api.get("/products/{product_id}/image")
async def product_image_get(
    product_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.id == product_id,
                m.Product.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    if not product or not product.image_url:
        raise HTTPException(status_code=404, detail="Product image not found")
    return storage_svc.media_response(product.image_url, tenant_id=claims["tenant_id"])


@api.delete("/products/{product_id}/image")
async def product_image_delete(
    product_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    product = await product_images_svc.delete_primary_product_image(
        db, tenant_id=claims["tenant_id"], product_id=product_id
    )
    await db.commit()
    return env(catalog_meta_svc.serialize_product(product), "Product image removed")


@api.get("/products/{product_id}/images")
async def product_images_list(
    product_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await product_images_svc.list_product_images(
        db, tenant_id=claims["tenant_id"], product_id=product_id
    )
    return env([product_images_svc.serialize_image(r) for r in rows])


@api.post("/products/{product_id}/images")
async def product_images_upload(
    product_id: UuidIdValue,
    file: UploadFile = File(...),
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    await catalog_svc.get_product(db, claims["tenant_id"], product_id)
    stored = await storage_svc.save_upload(
        tenant_id=claims["tenant_id"],
        category="product_images",
        upload=file,
        allowed_types=storage_svc.LOGO_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_LOGO_BYTES),
    )
    row = await product_images_svc.add_product_image(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        storage_key=stored.key,
        content_type=stored.content_type,
        original_filename=stored.original_filename,
        is_primary=False,
    )
    await db.commit()
    return env(product_images_svc.serialize_image(row), "Product image added")


@api.patch("/products/{product_id}/images/{image_id}")
async def product_images_patch(
    product_id: UuidIdValue,
    image_id: UuidIdValue,
    payload: ProductImagePrimaryUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    if not payload.is_primary:
        raise HTTPException(status_code=400, detail="Only setting primary is supported")
    row = await product_images_svc.set_primary_product_image(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        image_id=image_id,
    )
    await db.commit()
    return env(product_images_svc.serialize_image(row), "Primary image updated")


@api.delete("/products/{product_id}/images/{image_id}")
async def product_images_delete(
    product_id: UuidIdValue,
    image_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    await product_images_svc.delete_product_image(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        image_id=image_id,
    )
    await db.commit()
    return env(None, "Product image removed")


@api.post("/products/{product_id}/barcode/generate")
async def product_barcode_generate(
    product_id: UuidIdValue,
    force: bool = False,
    # omit → code128; blank/invalid → 422 (was free str; "" coerced to code128)
    symbology: Annotated[BarcodeSymbologyValue, Query()] = "code128",
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Assign a barcode (Code128 from SKU, or EAN-13 / UPC-A GTIN)."""
    sym = barcodes_svc.normalize_symbology(symbology)
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.id == product_id,
                m.Product.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.barcode and not force:
        return env(catalog_meta_svc.serialize_product(product), "Barcode already set")

    candidate = await barcodes_svc.allocate_unique_barcode(
        db,
        tenant_id=claims["tenant_id"],
        sku=product.sku,
        symbology=sym,
        seed=f"{product.id}:{product.sku}",
        exclude_product_id=product.id,
    )

    product.barcode = candidate
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="barcode_generate",
        entity="product",
        entity_id=product.id,
        details={"barcode": product.barcode, "sku": product.sku, "symbology": sym},
    )
    await db.commit()
    await db.refresh(product)
    out = catalog_meta_svc.serialize_product(product)
    out["symbology"] = sym
    return env(out, "Barcode generated")


@api.get("/products/{product_id}/barcode.png")
async def product_barcode_png(
    product_id: UuidIdValue,
    symbology: Annotated[BarcodeSymbologyValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.id == product_id,
                m.Product.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    code = product.barcode or product.sku
    if not code:
        raise HTTPException(status_code=404, detail="No barcode or SKU available")
    sym = (
        barcodes_svc.normalize_symbology(symbology)
        if symbology
        else barcodes_svc.detect_symbology(str(code))
    )
    png = barcodes_svc.render_barcode_png(str(code), symbology=sym)
    return Response(
        content=png,
        media_type="image/png",
        headers={"Content-Disposition": f'inline; filename="barcode-{product.sku}.png"'},
    )


@api.get("/products/{product_id}/qr.png")
async def product_qr_png(
    product_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.id == product_id,
                m.Product.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    code = product.barcode or product.sku
    if not code:
        raise HTTPException(status_code=404, detail="No barcode or SKU available")
    png = barcodes_svc.render_qr_png(str(code))
    return Response(
        content=png,
        media_type="image/png",
        headers={"Content-Disposition": f'inline; filename="qr-{product.sku}.png"'},
    )


@api.get("/products/{product_id}/barcode/label")
async def product_barcode_label(
    product_id: UuidIdValue,
    # omit → 1; 0/negative/>40 → **422** (was free int; service silently clamped 1–40)
    copies: Annotated[int, Query(ge=1, le=40)] = 1,
    symbology: Annotated[BarcodeSymbologyValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable HTML label sheet (barcode + QR) for shelf / price tags."""
    product = (
        await db.execute(
            select(m.Product).where(
                m.Product.id == product_id,
                m.Product.tenant_id == claims["tenant_id"],
            )
        )
    ).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    code = product.barcode or product.sku
    if not code:
        raise HTTPException(status_code=404, detail="No barcode or SKU available")
    sym = (
        barcodes_svc.normalize_symbology(symbology)
        if symbology
        else barcodes_svc.detect_symbology(str(code))
    )
    data_uri, qr_uri = barcodes_svc.label_image_data_uris(str(code), symbology=sym)
    page = barcodes_svc.label_html(
        company_name=(tenant.company_name if tenant else "RIBDIGI ERP"),
        product_name=product.name,
        sku=product.sku,
        barcode_value=str(code),
        price=money_json(product.selling_price or 0),
        currency=(tenant.currency if tenant else "GHS"),
        png_data_uri=data_uri,
        copies=copies,
        symbology=sym,
        qr_png_data_uri=qr_uri,
    )
    return Response(content=page, media_type="text/html; charset=utf-8")


@api.get("/inventory/low-stock")
async def lowstock(
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    await store_access_svc.assert_store_access(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=store_id
    )
    await store_access_svc.assert_warehouse_access(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], warehouse_id=warehouse_id
    )
    data = await reports_svc.inventory_low_stock(
        db, claims["tenant_id"], store_id=store_id, warehouse_id=warehouse_id
    )
    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    if allowed is not None:
        rows = [
            r
            for r in (data.get("warehouse_low_stock") or [])
            if not r.get("store_id") or r.get("store_id") in allowed
        ]
        data["warehouse_low_stock"] = rows
        data["warehouse_count"] = len(rows)
    return env(data)


@api.get("/inventory/movements")
async def movements(
    # Optional filters ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach product/warehouse/store lookup).
    product_id: Annotated[UuidIdValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    movement_type: Annotated[MovementTypeValue | None, Query()] = None,
    created_by: Annotated[UuidIdValue | None, Query()] = None,
    reason: Annotated[StockAdjustReasonValue | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Immutable stock movement history (BR-5.3). No DELETE endpoint."""
    from app import store_access as store_access_svc

    await store_access_svc.assert_store_access(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=store_id
    )
    await store_access_svc.assert_warehouse_access(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], warehouse_id=warehouse_id
    )
    return env(
        await reports_svc.inventory_movements(
            db,
            claims["tenant_id"],
            product_id=product_id or None,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            warehouse_id=warehouse_id or None,
            store_id=store_id or None,
            movement_type=movement_type or None,
            created_by=created_by or None,
            reason=reason or None,
        )
    )


@api.get("/inventory/stock-counts")
async def list_stock_counts(
    status: Annotated[StockCountReportStatusValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await stock_counts_svc.list_counts(
        db, claims["tenant_id"], status=status
    )
    out = []
    for row in rows:
        data = await stock_counts_svc.serialize_count(db, row)
        data.pop("items", None)
        out.append(data)
    return env(out)


@api.post("/inventory/stock-counts")
async def create_stock_count(
    payload: StockCountCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    count = await stock_counts_svc.create_count(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=payload.warehouse_id,
        notes=payload.notes,
        product_ids=payload.product_ids,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="stock_count_create",
        entity="stock_count",
        entity_id=count.id,
        details={"warehouse_id": count.warehouse_id, "count_number": count.count_number},
    )
    await db.commit()
    return env(await stock_counts_svc.serialize_count(db, count), "Stock count created")


@api.get("/inventory/stock-counts/{count_id}")
async def get_stock_count(
    count_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    count = await stock_counts_svc.get_count(db, claims["tenant_id"], count_id)
    return env(await stock_counts_svc.serialize_count(db, count))


@api.patch("/inventory/stock-counts/{count_id}/items")
async def patch_stock_count_items(
    count_id: UuidIdValue,
    payload: StockCountItemsUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    count = await stock_counts_svc.update_count_items(
        db,
        tenant_id=claims["tenant_id"],
        count_id=count_id,
        # exclude_unset: omit notes → no change; explicit null → clear (BR-5.2).
        items=[i.model_dump(exclude_unset=True) for i in payload.items],
    )
    await db.commit()
    return env(await stock_counts_svc.serialize_count(db, count), "Count lines updated")


@api.post("/inventory/stock-counts/{count_id}/complete")
async def complete_stock_count(
    count_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    count = await stock_counts_svc.complete_count(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        count_id=count_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="stock_count_complete",
        entity="stock_count",
        entity_id=count.id,
        details={"count_number": count.count_number, "warehouse_id": count.warehouse_id},
    )
    await db.commit()
    return env(await stock_counts_svc.serialize_count(db, count), "Stock count completed")


@api.post("/inventory/stock-counts/{count_id}/cancel")
async def cancel_stock_count(
    count_id: UuidIdValue,
    payload: StockCountCancel,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    count = await stock_counts_svc.cancel_count(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        count_id=count_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await stock_counts_svc.serialize_count(db, count), "Stock count cancelled")


@api.post("/inventory/adjust/{product_id}")
@idempotent("/inventory/adjust/{id}")
async def adjust(
    product_id: UuidIdValue,
    payload: StockAdjust,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Coded stock adjustment (BR-5.2): damage | theft | expiry | found | lost."""
    from app import limited_actions

    await limited_actions.check_stock_adjust(db, claims, payload)
    if money_json(payload.quantity) < 0:
        from app import controls as controls_svc

        await controls_svc.require_stock_write_off(db, claims, product_id, abs(money_json(payload.quantity)))
    product = await limited_actions.stock_adjust(db, claims, product_id, payload)
    await db.commit()
    return env(
        {
            "product_id": product.id,
            "stock_qty": money_json(product.stock_qty),
            "reason": (payload.reason or "").strip().lower(),
            "warehouse_id": payload.warehouse_id or None,
        },
        "Stock adjusted",
    )


@api.post("/inventory/stock-in")
@idempotent("/inventory/stock-in")
async def stock_in(
    payload: StockMove,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    await store_access_svc.require_location_warehouse(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=payload.warehouse_id,
    )
    result = await catalog_svc.stock_in_with_batch(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        product_id=payload.product_id,
        quantity=money_json(payload.quantity),
        unit_id=payload.unit_id,
        notes=payload.notes,
        warehouse_id=payload.warehouse_id,
        variant_id=payload.variant_id,
        batch_number=payload.batch_number,
        manufacturing_date=reports_svc.parse_date(payload.manufacturing_date),
        expiry_date=reports_svc.parse_date(payload.expiry_date),
        reference_type=payload.reference_type,
        reference_id=payload.reference_id,
    )
    product = await db.get(m.Product, payload.product_id)
    if product is not None and getattr(product, "tracks_serials", False):
        from app import pos_extras as pos_extras_svc

        units = money_json(payload.quantity)
        serials = pos_extras_svc.clean_serials(payload.serials or [])
        if abs(units - round(units)) > 1e-9 or len(serials) != int(round(units)):
            raise HTTPException(
                status_code=422,
                detail={"code": "SERIALS_REQUIRED", "message": f"{product.name} needs one serial number for each unit received."},
            )
        await pos_extras_svc.receive_serials(
            db,
            tenant_id=claims["tenant_id"],
            product=product,
            serials=serials,
            warehouse_id=payload.warehouse_id,
            ref=payload.reference_id or "stock_in",
        )
        result = {**(result or {}), "serials": serials}
    await db.commit()
    if (payload.reference_type or "").lower() not in {"grn", "opening_stock", "purchase", "transfer"}:
        # Plain stock-in posts no journal, so the ledger inventory (1200) will not include it.
        result = {
            **(result or {}),
            "ledger_warning": (
                "This stock was added without an accounting entry, so the ledger inventory value will not "
                "include it. Use Opening stock or a goods receipt when the stock has a cost."
            ),
        }
    return env(result, "Stock in recorded")


@api.post("/inventory/opening-stock")
@idempotent("/inventory/opening-stock")
async def opening_stock_post(
    payload: OpeningStockCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    """BR-5.2 — initialize on-hand stock (go-live / fiscal year) with optional equity journal."""
    from app import opening_stock as opening_stock_svc
    from app import store_access as store_access_svc

    for line in payload.lines:
        await store_access_svc.require_location_warehouse(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            warehouse_id=line.warehouse_id,
        )

    result = await opening_stock_svc.post_opening_stock(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        lines=[
            {
                **line.model_dump(),
                "manufacturing_date": reports_svc.parse_date(line.manufacturing_date),
                "expiry_date": reports_svc.parse_date(line.expiry_date),
            }
            for line in payload.lines
        ],
        post_journal=payload.post_journal,
        reference=payload.reference,
        notes=payload.notes,
    )
    await db.commit()
    return env(result, "Opening stock recorded")


@api.get("/inventory/opening-stock")
async def opening_stock_list(
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
    # omit → 100; 0/negative/>500 → **422** (was free int; service silently clamped 1–500)
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):
    from app import opening_stock as opening_stock_svc

    rows = await opening_stock_svc.list_opening_stock_movements(
        db, claims["tenant_id"], limit=min(max(limit, 1), 500)
    )
    return env(rows)


@api.post("/inventory/stock-out")
@idempotent("/inventory/stock-out")
async def stock_out(
    payload: StockOut,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import limited_actions

    ref, ref_id = await limited_actions.check_stock_out(db, claims, payload)
    if ref not in {"sale", "transfer"}:
        from app import controls as controls_svc

        await controls_svc.require_stock_write_off(
            db, claims, payload.product_id, money_json(payload.quantity), unit_id=payload.unit_id
        )
    result = await limited_actions.stock_out(db, claims, payload, ref, ref_id)
    await db.commit()
    return env(result, "Stock out recorded")


@api.get("/inventory/warehouse-stock")
async def inventory_warehouse_stock(
    warehouse_id: UuidIdValue,
    include_zero: bool = False,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-5.4 — view on-hand + reorder policy for one warehouse."""
    from app import inventory as inventory_svc
    from app import store_access as store_access_svc

    if not (warehouse_id or "").strip():
        raise HTTPException(status_code=400, detail="warehouse_id is required")
    await store_access_svc.assert_warehouse_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=warehouse_id.strip(),
    )
    return env(
        await inventory_svc.list_warehouse_stock(
            db,
            claims["tenant_id"],
            warehouse_id.strip(),
            include_zero=include_zero,
        )
    )


@api.put("/inventory/warehouse-stock/reorder")
async def inventory_warehouse_stock_reorder(
    payload: WarehouseReorderPolicyUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    """BR-5.4 — set per-warehouse reorder level/qty."""
    from app import inventory as inventory_svc
    from app import store_access as store_access_svc

    await store_access_svc.assert_warehouse_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=payload.warehouse_id,
    )
    row = await inventory_svc.set_warehouse_reorder_policy(
        db,
        tenant_id=claims["tenant_id"],
        warehouse_id=payload.warehouse_id,
        product_id=payload.product_id,
        reorder_level=payload.reorder_level,
        reorder_qty=payload.reorder_qty,
    )
    await db.commit()
    return env(row, "Warehouse reorder policy saved")


@api.get("/inventory/products/lookup")
async def inventory_products_lookup(
    q: Annotated[ProductSearchQueryValue, Query()] = "",
    barcode: Annotated[ProductBarcodeValue | None, Query()] = None,
    # omit → 48; 0/negative/>100 → **422** (was free int; service silently clamped 1–100)
    limit: Annotated[int, Query(ge=1, le=100)] = 48,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-18.2 — barcode / SKU / name product lookup (inventory:read; API-key friendly)."""
    from app import inventory as inventory_svc

    return env(
        await inventory_svc.lookup_products(
            db,
            claims["tenant_id"],
            q=q,
            barcode=barcode,
            limit=limit,
        )
    )


@api.get("/products/{product_id}/warehouse-stock")
async def product_warehouse_stock(
    product_id: UuidIdValue,
    include_zero: bool = True,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-18.2 / BR-5.4 — per-warehouse stock levels for one product."""
    from app import inventory as inventory_svc

    return env(
        await inventory_svc.list_product_warehouse_stock(
            db,
            claims["tenant_id"],
            product_id,
            include_zero=include_zero,
        )
    )


@api.get("/products/{product_id}/variants")
async def list_product_variants(
    product_id: UuidIdValue,
    is_active: bool | None = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List product variants. Optional is_active filters soft-deactivated rows (Inventory manage UI)."""
    rows = await catalog_svc.list_variants(
        db, claims["tenant_id"], product_id, is_active=is_active
    )
    return env([catalog_svc.serialize_variant(v) for v in rows])


@api.post("/products/{product_id}/variants")
async def create_product_variant(
    product_id: UuidIdValue,
    payload: ProductVariantCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    variant = None
    try:
        variant = await catalog_svc.create_variant(
            db,
            tenant_id=claims["tenant_id"],
            product_id=product_id,
            **payload.model_dump(exclude_none=True),
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="A variant with this SKU or barcode already exists for this company",
        )
    if variant is None:
        raise HTTPException(status_code=500, detail="The server could not complete this request.")
    return env(catalog_svc.serialize_variant(variant), "Variant created")


@api.patch("/products/{product_id}/variants/{variant_id}")
async def patch_product_variant(
    product_id: UuidIdValue,
    variant_id: UuidIdValue,
    payload: ProductVariantUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    variant = await catalog_svc.update_variant(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        variant_id=variant_id,
        name=data.get("name"),
        sku=data.get("sku"),
        barcode=data.get("barcode"),
        size=data.get("size"),
        color=data.get("color"),
        flavor=data.get("flavor"),
        dosage=data.get("dosage"),
        cost_price=data.get("cost_price"),
        selling_price=data.get("selling_price"),
        is_active=data.get("is_active"),
        clear_barcode="barcode" in data and data["barcode"] is None,
        clear_size="size" in data and data["size"] is None,
        clear_color="color" in data and data["color"] is None,
        clear_flavor="flavor" in data and data["flavor"] is None,
        clear_dosage="dosage" in data and data["dosage"] is None,
    )
    await db.commit()
    return env(catalog_svc.serialize_variant(variant), "Variant updated")


@api.post("/products/{product_id}/variants/{variant_id}/barcode/generate")
async def variant_barcode_generate(
    product_id: UuidIdValue,
    variant_id: UuidIdValue,
    force: bool = False,
    symbology: Annotated[BarcodeSymbologyValue, Query()] = "code128",
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Assign a barcode to a product variant (Code128 / EAN-13 / UPC-A)."""
    sym = barcodes_svc.normalize_symbology(symbology)
    product = await catalog_svc.get_product(db, claims["tenant_id"], product_id)
    variant = await catalog_svc.get_variant(db, claims["tenant_id"], variant_id)
    if variant.product_id != product.id:
        raise HTTPException(status_code=404, detail="Variant not found")
    if variant.barcode and not force:
        out = catalog_svc.serialize_variant(variant)
        out["symbology"] = barcodes_svc.detect_symbology(variant.barcode)
        return env(out, "Barcode already set")

    candidate = await barcodes_svc.allocate_unique_barcode(
        db,
        tenant_id=claims["tenant_id"],
        sku=variant.sku,
        symbology=sym,
        seed=f"{variant.id}:{variant.sku}",
        exclude_variant_id=variant.id,
    )
    from app import schema_compat

    variant = await schema_compat.apply_updates(
        db, m.ProductVariant, variant.id, {"barcode": candidate}
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="variant_barcode_generate",
        entity="product_variant",
        entity_id=variant.id,
        details={
            "barcode": variant.barcode,
            "sku": variant.sku,
            "product_id": product.id,
            "symbology": sym,
        },
    )
    out = catalog_svc.serialize_variant(variant)
    out["symbology"] = sym
    await db.commit()
    return env(out, "Barcode generated")


@api.get("/products/{product_id}/variants/{variant_id}/barcode.png")
async def variant_barcode_png(
    product_id: UuidIdValue,
    variant_id: UuidIdValue,
    symbology: Annotated[BarcodeSymbologyValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    product = await catalog_svc.get_product(db, claims["tenant_id"], product_id)
    variant = await catalog_svc.get_variant(db, claims["tenant_id"], variant_id)
    if variant.product_id != product.id:
        raise HTTPException(status_code=404, detail="Variant not found")
    code = variant.barcode or variant.sku
    if not code:
        raise HTTPException(status_code=404, detail="No barcode or SKU available")
    sym = (
        barcodes_svc.normalize_symbology(symbology)
        if symbology
        else barcodes_svc.detect_symbology(str(code))
    )
    png = barcodes_svc.render_barcode_png(str(code), symbology=sym)
    return Response(
        content=png,
        media_type="image/png",
        headers={"Content-Disposition": f'inline; filename="barcode-{variant.sku}.png"'},
    )


@api.get("/products/{product_id}/variants/{variant_id}/qr.png")
async def variant_qr_png(
    product_id: UuidIdValue,
    variant_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    product = await catalog_svc.get_product(db, claims["tenant_id"], product_id)
    variant = await catalog_svc.get_variant(db, claims["tenant_id"], variant_id)
    if variant.product_id != product.id:
        raise HTTPException(status_code=404, detail="Variant not found")
    code = variant.barcode or variant.sku
    if not code:
        raise HTTPException(status_code=404, detail="No barcode or SKU available")
    png = barcodes_svc.render_qr_png(str(code))
    return Response(
        content=png,
        media_type="image/png",
        headers={"Content-Disposition": f'inline; filename="qr-{variant.sku}.png"'},
    )


@api.get("/products/{product_id}/variants/{variant_id}/barcode/label")
async def variant_barcode_label(
    product_id: UuidIdValue,
    variant_id: UuidIdValue,
    # omit → 1; 0/negative/>40 → **422** (was free int; service silently clamped 1–40)
    copies: Annotated[int, Query(ge=1, le=40)] = 1,
    symbology: Annotated[BarcodeSymbologyValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    product = await catalog_svc.get_product(db, claims["tenant_id"], product_id)
    variant = await catalog_svc.get_variant(db, claims["tenant_id"], variant_id)
    if variant.product_id != product.id:
        raise HTTPException(status_code=404, detail="Variant not found")
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    code = variant.barcode or variant.sku
    if not code:
        raise HTTPException(status_code=404, detail="No barcode or SKU available")
    sym = (
        barcodes_svc.normalize_symbology(symbology)
        if symbology
        else barcodes_svc.detect_symbology(str(code))
    )
    data_uri, qr_uri = barcodes_svc.label_image_data_uris(str(code), symbology=sym)
    page = barcodes_svc.label_html(
        company_name=(tenant.company_name if tenant else "RIBDIGI ERP"),
        product_name=f"{product.name} / {variant.name}",
        sku=variant.sku,
        barcode_value=str(code),
        price=money_json(variant.selling_price or product.selling_price or 0),
        currency=(tenant.currency if tenant else "GHS"),
        png_data_uri=data_uri,
        copies=copies,
        symbology=sym,
        qr_png_data_uri=qr_uri,
    )
    return Response(content=page, media_type="text/html; charset=utf-8")


@api.delete("/products/{product_id}/variants/{variant_id}")
async def delete_product_variant(
    product_id: UuidIdValue,
    variant_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    variant = await catalog_svc.deactivate_variant(
        db,
        tenant_id=claims["tenant_id"],
        product_id=product_id,
        variant_id=variant_id,
    )
    await db.commit()
    return env(catalog_svc.serialize_variant(variant), "Variant deactivated")


@api.get("/products/{product_id}/batches")
async def list_product_batches(
    product_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    await catalog_svc.get_product(db, claims["tenant_id"], product_id)
    rows = await catalog_svc.list_batches(db, claims["tenant_id"], product_id=product_id)
    return env([catalog_svc.serialize_batch(b) for b in rows])


@api.get("/inventory/batches")
async def inventory_batches_list(
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """On-hand lots for the company. Product batch routes stay per product."""
    rows = await catalog_svc.list_batches(db, claims["tenant_id"])
    return env([catalog_svc.serialize_batch(b) for b in rows])


@api.get("/inventory/batches/expiring")
async def inventory_batches_expiring(
    # omit → 30; 0/negative/>365 → **422** (was free int; negative/huge horizons accepted)
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await catalog_svc.list_expiring_batches(
        db, claims["tenant_id"], within_days=days
    )
    return env(
        {
            "within_days": days,
            "count": len(rows),
            "batches": [catalog_svc.serialize_batch(b) for b in rows],
        }
    )


async def party_list(kind: str, claims: dict, db: AsyncSession):
    rows = (
        await db.execute(
            select(m.Party).where(m.Party.tenant_id == claims["tenant_id"], m.Party.kind == kind)
        )
    ).scalars().all()
    return env(rows)


_PARTY_PROFILE_TYPES = {
    "customer": frozenset({"walk_in", "registered"}),
    "supplier": frozenset({"registered", "trade", "manufacturer", "service", "other"}),
}
_PARTY_STATUSES = frozenset({"active", "inactive"})


def _serialize_party(row: m.Party, group: m.CustomerGroup | None = None) -> dict:
    lat = getattr(row, "latitude", None)
    lng = getattr(row, "longitude", None)
    data = {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "kind": row.kind,
        "code": getattr(row, "code", None),
        "name": row.name,
        "profile_type": getattr(row, "profile_type", None) or "registered",
        "category": getattr(row, "category", None),
        "status": getattr(row, "status", None) or "active",
        "email": row.email,
        "phone": row.phone,
        "address": getattr(row, "address", None),
        "latitude": money_json(lat) if lat is not None else None,
        "longitude": money_json(lng) if lng is not None else None,
        "credit_limit": money_json(row.credit_limit),
        "payment_terms_days": int(getattr(row, "payment_terms_days", None) or 30),
        "balance": money_json(row.balance),
        "loyalty_points": money_json(getattr(row, "loyalty_points", 0) or 0),
        "customer_group_id": getattr(row, "customer_group_id", None),
        "company_id": getattr(row, "company_id", None),
    }
    if group is not None:
        from app.customer_groups import serialize_group

        data["customer_group"] = serialize_group(group)
    else:
        data["customer_group"] = None
    return data


async def _party_with_contacts(
    db: AsyncSession,
    party: m.Party,
    *,
    group: m.CustomerGroup | None = None,
) -> dict:
    data = _serialize_party(party, group)
    contacts = await party_contacts_svc.list_contacts(
        db, tenant_id=party.tenant_id, party_id=party.id, kind=party.kind
    )
    data["contacts"] = [party_contacts_svc.serialize_contact(c) for c in contacts]
    return data


def _normalize_party_profile(data: dict, *, kind: str) -> dict:
    from app.honesty import optional_honest_narrative, require_honest_narrative

    if "name" in data and data["name"] is not None:
        # OpenAPI PartyNameValue → 422; service defense-in-depth → 400.
        data["name"] = require_honest_narrative(
            data["name"], label="party name", max_length=180
        )
    if "code" in data:
        # OpenAPI PartyCodeValue → 422; service defense-in-depth → 400.
        data["code"] = optional_honest_narrative(
            data["code"], label="party code", max_length=64
        )
    if "profile_type" in data:
        pt = data["profile_type"]
        # Defense in depth: PartyCreate/Update Literals reject blank/unknown with
        # 422 first. Empty used to coerce to "registered" — schema honesty closes
        # that gap (R1). Kind-specific allow-list remains here.
        if pt is None or str(pt).strip() == "":
            raise HTTPException(
                status_code=400,
                detail=f"profile_type must be one of {sorted(_PARTY_PROFILE_TYPES[kind])}",
            )
        pt = str(pt).strip().lower()
        allowed = _PARTY_PROFILE_TYPES[kind]
        if pt not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid profile_type; expected one of {sorted(allowed)}",
            )
        data["profile_type"] = pt
    if "status" in data and data["status"] is not None:
        st = str(data["status"]).strip().lower()
        if st not in _PARTY_STATUSES:
            raise HTTPException(status_code=400, detail="Invalid status; expected active or inactive")
        data["status"] = st
    if "category" in data and data["category"] is not None:
        # OpenAPI PartyCategoryValue → 422; service defense-in-depth → 400.
        data["category"] = optional_honest_narrative(
            data["category"], label="party category", max_length=80
        )
    if "address" in data and data["address"] is not None:
        # OpenAPI AddressValue → 422; service defense-in-depth → 400.
        data["address"] = optional_honest_narrative(
            data["address"], label="party address", max_length=500
        )
    if "phone" in data and data["phone"] is not None:
        # OpenAPI E164PhoneValue → 422; service defense-in-depth → 400.
        from app.schemas import validate_e164_phone_value

        try:
            data["phone"] = validate_e164_phone_value(str(data["phone"]).strip())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    for coord, lo, hi in (("latitude", -90.0, 90.0), ("longitude", -180.0, 180.0)):
        if coord not in data or data[coord] is None:
            continue
        try:
            val = money_json(data[coord])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid {coord}") from exc
        if val < lo or val > hi:
            raise HTTPException(status_code=400, detail=f"{coord} out of range")
        data[coord] = val
    return data


async def _ensure_party_code_unique(
    db: AsyncSession,
    tenant_id: str,
    code: str | None,
    *,
    exclude_id: str | None = None,
) -> None:
    if not code:
        return
    q = select(m.Party).where(m.Party.tenant_id == tenant_id, m.Party.code == code)
    if exclude_id:
        q = q.where(m.Party.id != exclude_id)
    existing = (await db.execute(q)).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Party code already in use for this tenant")


@api.get("/customers/groups")
async def list_customer_groups(
    is_active: bool | None = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List customer groups. Optional is_active filters soft-deactivated rows (Sales manage UI)."""
    from app import customer_groups as customer_groups_svc
    from app import schema_compat

    company_id = await schema_compat.resolve_tenant_company_id(db, claims["tenant_id"])
    rows = await customer_groups_svc.list_groups(
        db, claims["tenant_id"], is_active=is_active, company_id=company_id
    )
    await db.commit()
    return env([customer_groups_svc.serialize_group(r) for r in rows])


@api.post("/customers/groups")
async def create_customer_group(
    payload: CustomerGroupCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import customer_groups as customer_groups_svc

    row = await customer_groups_svc.create_group(
        db,
        tenant_id=claims["tenant_id"],
        name=payload.name,
        code=payload.code,
        discount_percent=payload.discount_percent,
    )
    await db.commit()
    # create_group returns a loaded row that is not in this Session (raw insert).
    return env(customer_groups_svc.serialize_group(row))


@api.patch("/customers/groups/{group_id}")
async def patch_customer_group(
    group_id: UuidIdValue,
    payload: CustomerGroupUpdate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import customer_groups as customer_groups_svc

    row = await customer_groups_svc.update_group(
        db,
        tenant_id=claims["tenant_id"],
        group_id=group_id,
        name=payload.name,
        discount_percent=payload.discount_percent,
        is_active=payload.is_active,
    )
    await db.commit()
    await db.refresh(row)
    return env(customer_groups_svc.serialize_group(row))


@api.get("/customers")
async def customers(
    status: Annotated[PartyStatusValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import customers as customers_svc

    # Schema PartyStatusValue rejects blank/invalid → 422; keep allow-list defense-in-depth.
    st = None
    if status:
        st = status.strip().lower()
        if st not in _PARTY_STATUSES:
            raise HTTPException(status_code=422, detail="Invalid status filter")
    rows = await customers_svc.list_customers(db, claims, status=st)
    group_ids = {r.customer_group_id for r in rows if r.customer_group_id}
    groups: dict[str, m.CustomerGroup] = {}
    if group_ids:
        groups = {
            g.id: g
            for g in (
                await db.execute(
                    select(m.CustomerGroup).where(
                        m.CustomerGroup.tenant_id == claims["tenant_id"],
                        m.CustomerGroup.id.in_(group_ids),
                    )
                )
            ).scalars().all()
        }
    await db.commit()
    return env([_serialize_party(r, groups.get(r.customer_group_id)) for r in rows])


@api.get("/customers/{customer_id}")
async def get_customer(
    customer_id: UuidIdValue,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import customers as customers_svc

    party = await customers_svc.get_customer(db, claims, customer_id)
    group = await customers_svc.load_group(db, claims["tenant_id"], party.customer_group_id)
    data = await _party_with_contacts(db, party, group=group)
    await db.commit()
    return env(data)


@api.post("/customers")
async def add_customer(
    payload: PartyCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import customers as customers_svc

    data = _normalize_party_profile(payload.model_dump(), kind="customer")
    if data.get("credit_limit"):
        entitlements.require(claims, "customer_credit")
    await _ensure_party_code_unique(db, claims["tenant_id"], data.get("code"))
    party, group = await customers_svc.create_customer(db, claims, data)
    await webhooks_svc.emit_event(
        db,
        tenant_id=claims["tenant_id"],
        event="customer.created",
        data={
            "customer_id": party.id,
            "code": party.code,
            "name": party.name,
            "customer_group_id": party.customer_group_id,
        },
    )
    await db.commit()
    return env(_serialize_party(party, group))


@api.patch("/customers/{customer_id}")
async def patch_customer(
    customer_id: UuidIdValue,
    payload: PartyUpdate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import customers as customers_svc

    party = await customers_svc.get_customer(db, claims, customer_id)
    data = _normalize_party_profile(payload.model_dump(exclude_unset=True), kind="customer")
    data.pop("tenant_id", None)
    data.pop("company_id", None)
    # Keeping or clearing a limit already there needs no package; setting a new one does.
    limit = data.get("credit_limit")
    if limit and float(limit) != float(party.credit_limit or 0):
        entitlements.require(claims, "customer_credit")
    _tenant_id, company_id, _party_cols = await customers_svc.ownership_from_auth(db, claims)
    if "customer_group_id" in data:
        group_id = data["customer_group_id"]
        group = await customers_svc.resolve_assignable_group(
            db, tenant_id=claims["tenant_id"], group_id=group_id, company_id=company_id
        )
        party.customer_group_id = group.id if group else None
        data.pop("customer_group_id")
    if "code" in data:
        await _ensure_party_code_unique(
            db, claims["tenant_id"], data.get("code"), exclude_id=party.id
        )
    for key, value in data.items():
        setattr(party, key, value)
    await db.commit()
    await db.refresh(party)
    group = await customers_svc.load_group(db, claims["tenant_id"], party.customer_group_id)
    return env(_serialize_party(party, group))


@api.get("/customers/{customer_id}/contacts")
async def list_customer_contacts(
    customer_id: UuidIdValue,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await party_contacts_svc.list_contacts(
        db, tenant_id=claims["tenant_id"], party_id=customer_id, kind="customer"
    )
    return env([party_contacts_svc.serialize_contact(r) for r in rows])


@api.post("/customers/{customer_id}/contacts")
async def create_customer_contact(
    customer_id: UuidIdValue,
    payload: PartyContactCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    row = await party_contacts_svc.create_contact(
        db,
        tenant_id=claims["tenant_id"],
        party_id=customer_id,
        kind="customer",
        name=payload.name,
        phone=payload.phone,
        email=str(payload.email) if payload.email is not None else None,
        designation=payload.designation,
        is_primary=payload.is_primary,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="party_contact_created",
        entity="party_contact",
        entity_id=row.id,
        details={"party_id": customer_id, "kind": "customer"},
    )
    await db.commit()
    return env(party_contacts_svc.serialize_contact(row), "Contact created")


@api.patch("/customers/{customer_id}/contacts/{contact_id}")
async def patch_customer_contact(
    customer_id: UuidIdValue,
    contact_id: UuidIdValue,
    payload: PartyContactUpdate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"] is not None:
        data["email"] = str(data["email"])
    row = await party_contacts_svc.update_contact(
        db,
        tenant_id=claims["tenant_id"],
        party_id=customer_id,
        kind="customer",
        contact_id=contact_id,
        **data,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="party_contact_updated",
        entity="party_contact",
        entity_id=row.id,
        details={"party_id": customer_id, "kind": "customer"},
    )
    await db.commit()
    return env(party_contacts_svc.serialize_contact(row), "Contact updated")


@api.delete("/customers/{customer_id}/contacts/{contact_id}")
async def delete_customer_contact(
    customer_id: UuidIdValue,
    contact_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    await party_contacts_svc.delete_contact(
        db,
        tenant_id=claims["tenant_id"],
        party_id=customer_id,
        kind="customer",
        contact_id=contact_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="party_contact_deleted",
        entity="party_contact",
        entity_id=contact_id,
        details={"party_id": customer_id, "kind": "customer"},
    )
    await db.commit()
    return env({"id": contact_id}, "Contact deleted")


@api.get("/products/{product_id}/price")
async def product_price_for_customer(
    product_id: UuidIdValue,
    # Optional customer/variant ∈ UuidIdValue; omit/`null` OK; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach party/variant lookup).
    customer_id: Annotated[UuidIdValue | None, Query()] = None,
    variant_id: Annotated[UuidIdValue | None, Query()] = None,
    # omit → no qty break; ≤0 → 422. Wholesale channel uses this for price tiers.
    quantity: Annotated[float | None, Query()] = None,
    sales_channel: Annotated[str | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.catalog import get_product, get_variant, resolve_sale_line
    from app import customer_groups as customer_groups_svc
    from app.trade import resolve_document_channel

    product = await get_product(db, claims["tenant_id"], product_id)
    variant = None
    if variant_id:
        variant = await get_variant(db, claims["tenant_id"], variant_id)
    list_price = money_json(
        (variant.selling_price if variant is not None else product.selling_price) or 0
    )
    channel = await resolve_document_channel(
        db,
        tenant_id=claims["tenant_id"],
        requested=sales_channel,
        source="order",
    )
    item: dict = {"product_id": product_id, "variant_id": variant_id}
    qty = None
    if quantity is not None:
        qty = money_json(quantity)
        if qty <= 0:
            raise HTTPException(status_code=422, detail="quantity must be greater than zero")
        item["quantity"] = qty
    _product, _variant, unit_price = await resolve_sale_line(
        db,
        claims["tenant_id"],
        item,
        customer_id=customer_id,
        sales_channel=channel,
    )
    pct, group = await customer_groups_svc.customer_group_discount(
        db, claims["tenant_id"], customer_id
    )
    return env(
        {
            "product_id": product_id,
            "variant_id": variant_id,
            "customer_id": customer_id,
            "list_price": list_price,
            "quantity": qty,
            "sales_channel": channel,
            "unit_price": unit_price,
            "discount_percent": pct,
            "customer_group": customer_groups_svc.serialize_group(group) if group else None,
        }
    )


@api.get("/suppliers")
async def suppliers(
    status: Annotated[PartyStatusValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    q = select(m.Party).where(
        m.Party.tenant_id == claims["tenant_id"], m.Party.kind == "supplier"
    )
    # Schema PartyStatusValue rejects blank/invalid → 422; keep allow-list defense-in-depth.
    if status:
        st = status.strip().lower()
        if st not in _PARTY_STATUSES:
            raise HTTPException(status_code=422, detail="Invalid status filter")
        q = q.where(m.Party.status == st)
    rows = (await db.execute(q)).scalars().all()
    from app.credit import empty_supplier_money, supplier_paid_and_left
    from app.fx import get_base_currency

    money = await supplier_paid_and_left(db, claims["tenant_id"])
    zero = empty_supplier_money(await get_base_currency(db, claims["tenant_id"]))
    await db.commit()
    return env([{**_serialize_party(r), **money.get(r.id, zero)} for r in rows])


@api.get("/suppliers/{supplier_id}")
async def get_supplier(
    supplier_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    party = (
        await db.execute(
            select(m.Party).where(
                m.Party.id == supplier_id,
                m.Party.tenant_id == claims["tenant_id"],
                m.Party.kind == "supplier",
            )
        )
    ).scalar_one_or_none()
    if not party:
        raise HTTPException(status_code=404, detail="Supplier not found")
    data = await _party_with_contacts(db, party)
    from app.credit import empty_supplier_money, supplier_paid_and_left
    from app.fx import get_base_currency

    money = await supplier_paid_and_left(db, claims["tenant_id"], supplier_id=party.id)
    data.update(
        money.get(party.id)
        or empty_supplier_money(await get_base_currency(db, claims["tenant_id"]))
    )
    await db.commit()
    return env(data)


@api.post("/suppliers")
async def add_supplier(
    payload: PartyCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = _normalize_party_profile(payload.model_dump(), kind="supplier")
    data.pop("customer_group_id", None)
    await _ensure_party_code_unique(db, claims["tenant_id"], data.get("code"))
    party = m.Party(tenant_id=claims["tenant_id"], kind="supplier", **data)
    db.add(party)
    await db.flush()
    await webhooks_svc.emit_event(
        db,
        tenant_id=claims["tenant_id"],
        event="supplier.created",
        data={
            "supplier_id": party.id,
            "code": party.code,
            "name": party.name,
            "email": party.email,
            "status": party.status,
        },
    )
    await db.commit()
    await db.refresh(party)
    return env(_serialize_party(party))


@api.patch("/suppliers/{supplier_id}")
async def patch_supplier(
    supplier_id: UuidIdValue,
    payload: PartyUpdate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    party = (
        await db.execute(
            select(m.Party).where(
                m.Party.id == supplier_id,
                m.Party.tenant_id == claims["tenant_id"],
                m.Party.kind == "supplier",
            )
        )
    ).scalar_one_or_none()
    if not party:
        raise HTTPException(status_code=404, detail="Supplier not found")
    data = _normalize_party_profile(payload.model_dump(exclude_unset=True), kind="supplier")
    data.pop("customer_group_id", None)
    if "code" in data:
        await _ensure_party_code_unique(
            db, claims["tenant_id"], data.get("code"), exclude_id=party.id
        )
    for key, value in data.items():
        setattr(party, key, value)
    await db.commit()
    await db.refresh(party)
    return env(_serialize_party(party))


@api.get("/suppliers/{supplier_id}/contacts")
async def list_supplier_contacts(
    supplier_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await party_contacts_svc.list_contacts(
        db, tenant_id=claims["tenant_id"], party_id=supplier_id, kind="supplier"
    )
    return env([party_contacts_svc.serialize_contact(r) for r in rows])


@api.post("/suppliers/{supplier_id}/contacts")
async def create_supplier_contact(
    supplier_id: UuidIdValue,
    payload: PartyContactCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    row = await party_contacts_svc.create_contact(
        db,
        tenant_id=claims["tenant_id"],
        party_id=supplier_id,
        kind="supplier",
        name=payload.name,
        phone=payload.phone,
        email=str(payload.email) if payload.email is not None else None,
        designation=payload.designation,
        is_primary=payload.is_primary,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="party_contact_created",
        entity="party_contact",
        entity_id=row.id,
        details={"party_id": supplier_id, "kind": "supplier"},
    )
    await db.commit()
    return env(party_contacts_svc.serialize_contact(row), "Contact created")


@api.patch("/suppliers/{supplier_id}/contacts/{contact_id}")
async def patch_supplier_contact(
    supplier_id: UuidIdValue,
    contact_id: UuidIdValue,
    payload: PartyContactUpdate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"] is not None:
        data["email"] = str(data["email"])
    row = await party_contacts_svc.update_contact(
        db,
        tenant_id=claims["tenant_id"],
        party_id=supplier_id,
        kind="supplier",
        contact_id=contact_id,
        **data,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="party_contact_updated",
        entity="party_contact",
        entity_id=row.id,
        details={"party_id": supplier_id, "kind": "supplier"},
    )
    await db.commit()
    return env(party_contacts_svc.serialize_contact(row), "Contact updated")


@api.delete("/suppliers/{supplier_id}/contacts/{contact_id}")
async def delete_supplier_contact(
    supplier_id: UuidIdValue,
    contact_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    await party_contacts_svc.delete_contact(
        db,
        tenant_id=claims["tenant_id"],
        party_id=supplier_id,
        kind="supplier",
        contact_id=contact_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="party_contact_deleted",
        entity="party_contact",
        entity_id=contact_id,
        details={"party_id": supplier_id, "kind": "supplier"},
    )
    await db.commit()
    return env({"id": contact_id}, "Contact deleted")


async def tx_list(kind: str, claims: dict, db: AsyncSession):
    rows = (
        await db.execute(
            select(m.Transaction)
            .where(m.Transaction.tenant_id == claims["tenant_id"], m.Transaction.tx_type == kind)
            .order_by(m.Transaction.created_at.desc())
        )
    ).scalars().all()
    return env(rows)


async def tx_add(kind: str, payload: TransactionCreate, claims: dict, db: AsyncSession):
    items = [i.model_dump() for i in payload.items]
    if not items and payload.payload and payload.payload.items:
        items = [i.model_dump() for i in payload.payload.items]
    if kind in {"sale", "pos_sale", "purchase"} and not items:
        raise HTTPException(
            status_code=400,
            detail="items are required for sale/purchase/pos so stock can be updated correctly",
        )

    tx_override_info = None
    if kind in {"sale", "pos_sale"} and payload.party_id:
        from app.credit import claims_may_override_credit, enforce_customer_credit_limit
        from app.sales import require_active_customer

        await lock_row(db, m.Party, payload.party_id, claims["tenant_id"])
        party = await require_active_customer(db, claims["tenant_id"], payload.party_id)
        tx_override_info = enforce_customer_credit_limit(
            party,
            amount=money_json(payload.total or 0),
            override=bool(payload.override_credit_limit),
            override_allowed=claims_may_override_credit(claims),
            override_reason=payload.override_reason,
            extra={"source": kind},
        )

    ref = f"{kind.upper()}-{datetime.utcnow():%Y%m%d%H%M%S%f}"
    body = payload.model_dump()
    body.pop("items", None)
    body.pop("override_credit_limit", None)
    body.pop("override_reason", None)
    body.pop("payload", None)
    # Server-owned bag — only typed LineItem rows (no client poison keys).
    body["payload"] = {"items": items}
    tx = m.Transaction(tenant_id=claims["tenant_id"], tx_type=kind, reference=ref, **body)
    db.add(tx)
    await db.flush()

    outbound = kind in {"sale", "pos_sale"}
    await apply_line_items_stock(
        db,
        tenant_id=claims["tenant_id"],
        items=items,
        movement_type="stock_out" if outbound else "stock_in",
        user_id=claims["sub"],
        reference_type=kind,
        reference_id=tx.id,
        outbound=outbound,
    )

    if payload.party_id and kind in {"sale", "pos_sale"}:
        party = await db.get(m.Party, payload.party_id)
        if party and party.tenant_id == claims["tenant_id"]:
            party.balance = money_json(party.balance or 0) + money_json(payload.total or 0)
    if payload.party_id and kind == "purchase":
        party = await db.get(m.Party, payload.party_id)
        if party and party.tenant_id == claims["tenant_id"]:
            party.balance = money_json(party.balance or 0) + money_json(payload.total or 0)

    if tx_override_info:
        db.add(
            m.AuditLog(
                tenant_id=claims["tenant_id"],
                user_id=claims["sub"],
                action="credit_limit_override",
                entity="customer",
                entity_id=tx_override_info["customer_id"],
                details={**tx_override_info, "source": kind, "transaction_id": tx.id, "reference": ref},
            )
        )

    await db.commit()
    return env(
        {
            "id": tx.id,
            "reference": ref,
            "credit_limit_overridden": bool(tx_override_info),
        }
    )


@api.get("/sales")
async def sales(claims=Depends(require_permission("sales", "read")), db: AsyncSession = Depends(get_db)):
    return await tx_list("sale", claims, db)


@api.post("/sales")
async def sale(
    payload: TransactionCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    return await tx_add("sale", payload, claims, db)


@api.get("/sales/invoices")
async def list_sales_invoices(
    response: Response,
    status: Annotated[SalesInvoiceStatusValue | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 2000,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.sales import SI_MANAGE_STATUSES

    stmt = (
        select(m.SalesInvoice)
        .where(m.SalesInvoice.tenant_id == claims["tenant_id"])
        .order_by(m.SalesInvoice.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.SalesInvoice, claims)
    # Schema SalesInvoiceStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in SI_MANAGE_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid sales invoice status '{wanted}'. "
                    f"Allowed: {sorted(SI_MANAGE_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.SalesInvoice.status == wanted)
    # Newest first, bounded: a company with hundreds of thousands of invoices must not be able to
    # pull them all in one request. X-Has-More tells the screen there are older rows to page to.
    rows = (await db.execute(stmt.limit(limit + 1).offset(offset))).scalars().all()
    more = len(rows) > limit
    rows = rows[:limit]
    response.headers["X-Result-Limit"] = str(limit)
    response.headers["X-Has-More"] = "true" if more else "false"
    return env(await sales_svc.serialize_invoices(db, list(rows)))


@api.get("/sales/made")
async def list_sales_made(
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Completed invoices plus register sales. Draft invoices stay on the Invoices tab.

    A register sale that already created an invoice is listed once, as the invoice.
    """
    from app.rbac import record_scope_for_claims
    from app.reports import _amount_base, _tx_base

    inv_stmt = (
        select(m.SalesInvoice)
        .where(
            m.SalesInvoice.tenant_id == claims["tenant_id"],
            m.SalesInvoice.status != "draft",
        )
        .order_by(m.SalesInvoice.created_at.desc())
    )
    inv_stmt = apply_created_by_scope(inv_stmt, m.SalesInvoice, claims)
    invoices = (await db.execute(inv_stmt)).scalars().all()
    invoice_ids = {inv.id for inv in invoices}

    tx_stmt = (
        select(m.Transaction)
        .where(
            m.Transaction.tenant_id == claims["tenant_id"],
            m.Transaction.tx_type.in_(("sale", "pos_sale")),
        )
        .order_by(m.Transaction.created_at.desc())
    )
    transactions = (await db.execute(tx_stmt)).scalars().all()
    scope_ids = claims.get("scope_user_ids")
    if scope_ids is None and record_scope_for_claims(claims) != "all":
        scope_ids = [str(claims.get("sub") or "")]
    elif scope_ids is not None:
        scope_ids = [str(x) for x in scope_ids]

    party_ids = {inv.customer_id for inv in invoices if inv.customer_id}
    party_ids.update(tx.party_id for tx in transactions if tx.party_id)
    names: dict[str, str] = {}
    if party_ids:
        parties = (
            await db.execute(
                select(m.Party).where(
                    m.Party.tenant_id == claims["tenant_id"],
                    m.Party.id.in_(list(party_ids)),
                )
            )
        ).scalars().all()
        names = {p.id: p.name for p in parties}

    rows: list[dict] = []
    for inv in invoices:
        when = inv.posted_at or inv.created_at
        rows.append(
            {
                "id": inv.id,
                "source": "invoice",
                "number": inv.invoice_number,
                "customer": names.get(inv.customer_id) or "Customer",
                "when": when.isoformat() if when else None,
                "status": inv.status,
                "total": _amount_base(inv, inv.total_amount or 0),
                "invoice_id": inv.id,
                "_sort": when or datetime.min,
            }
        )
    for tx in transactions:
        payload = tx.payload or {}
        linked = payload.get("sales_invoice_id")
        if linked and linked in invoice_ids:
            continue
        if scope_ids is not None:
            cashier = str(payload.get("cashier_user_id") or "")
            if cashier not in scope_ids:
                continue
        when = tx.created_at
        customer = names.get(tx.party_id) if tx.party_id else None
        customer = customer or payload.get("customer_name") or "Walk-in"
        rows.append(
            {
                "id": tx.id,
                "source": "register",
                "number": tx.reference,
                "customer": customer,
                "when": when.isoformat() if when else None,
                "status": tx.status or "completed",
                "total": _tx_base(tx),
                "invoice_id": linked,
                "_sort": when or datetime.min,
            }
        )
    rows.sort(key=lambda row: row["_sort"], reverse=True)
    for row in rows:
        row.pop("_sort", None)
    return env(rows)


@api.get("/sales/settings")
async def sales_settings(
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import numbering_settings

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(
        {
            "invoice_numbering": numbering_settings(tenant, "sales_invoice"),
            "quotation_numbering": numbering_settings(tenant, "quotation"),
            "sales_order_numbering": numbering_settings(tenant, "sales_order"),
            "sales_return_numbering": numbering_settings(tenant, "sales_return"),
            "credit_note_numbering": numbering_settings(tenant, "credit_note"),
            "payment_receipt_numbering": numbering_settings(tenant, "customer_payment"),
        }
    )


@api.patch("/sales/settings")
async def update_sales_settings(
    payload: SalesSettingsUpdate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import apply_numbering_update, numbering_settings

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    inv = payload.invoice_numbering
    if inv is None and payload.prefix is not None:
        inv = DocumentNumberingFields(
            prefix=payload.prefix, next_number=payload.next_number or 1
        )
    if inv is not None:
        apply_numbering_update(
            tenant, "sales_invoice", prefix=inv.prefix, next_number=inv.next_number
        )
    if payload.quotation_numbering is not None:
        apply_numbering_update(
            tenant,
            "quotation",
            prefix=payload.quotation_numbering.prefix,
            next_number=payload.quotation_numbering.next_number,
        )
    if payload.sales_order_numbering is not None:
        apply_numbering_update(
            tenant,
            "sales_order",
            prefix=payload.sales_order_numbering.prefix,
            next_number=payload.sales_order_numbering.next_number,
        )
    if payload.sales_return_numbering is not None:
        apply_numbering_update(
            tenant,
            "sales_return",
            prefix=payload.sales_return_numbering.prefix,
            next_number=payload.sales_return_numbering.next_number,
        )
    if payload.credit_note_numbering is not None:
        apply_numbering_update(
            tenant,
            "credit_note",
            prefix=payload.credit_note_numbering.prefix,
            next_number=payload.credit_note_numbering.next_number,
        )
    if payload.payment_receipt_numbering is not None:
        apply_numbering_update(
            tenant,
            "customer_payment",
            prefix=payload.payment_receipt_numbering.prefix,
            next_number=payload.payment_receipt_numbering.next_number,
        )
    if (
        inv is None
        and payload.quotation_numbering is None
        and payload.sales_order_numbering is None
        and payload.sales_return_numbering is None
        and payload.credit_note_numbering is None
        and payload.payment_receipt_numbering is None
    ):
        raise HTTPException(status_code=400, detail="No numbering fields to update")
    await db.commit()
    return env(
        {
            "invoice_numbering": numbering_settings(tenant, "sales_invoice"),
            "quotation_numbering": numbering_settings(tenant, "quotation"),
            "sales_order_numbering": numbering_settings(tenant, "sales_order"),
            "sales_return_numbering": numbering_settings(tenant, "sales_return"),
            "credit_note_numbering": numbering_settings(tenant, "credit_note"),
            "payment_receipt_numbering": numbering_settings(tenant, "customer_payment"),
        },
        "Sales document numbering updated",
    )


@api.get("/purchasing/settings")
async def purchasing_settings(
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import numbering_settings

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(
        {
            "purchase_order_numbering": numbering_settings(tenant, "purchase_order"),
            "grn_numbering": numbering_settings(tenant, "grn"),
            "purchase_invoice_numbering": numbering_settings(tenant, "purchase_invoice"),
            "purchase_request_numbering": numbering_settings(tenant, "purchase_request"),
            "purchase_return_numbering": numbering_settings(tenant, "purchase_return"),
            "debit_note_numbering": numbering_settings(tenant, "debit_note"),
            "supplier_payment_numbering": numbering_settings(tenant, "supplier_payment"),
        }
    )


@api.patch("/purchasing/settings")
async def update_purchasing_settings(
    payload: PurchasingNumberingUpdate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import apply_numbering_update, numbering_settings

    if (
        payload.purchase_order_numbering is None
        and payload.grn_numbering is None
        and payload.purchase_invoice_numbering is None
        and payload.purchase_request_numbering is None
        and payload.purchase_return_numbering is None
        and payload.debit_note_numbering is None
        and payload.supplier_payment_numbering is None
    ):
        raise HTTPException(status_code=400, detail="No numbering fields to update")
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    if payload.purchase_order_numbering is not None:
        apply_numbering_update(
            tenant,
            "purchase_order",
            prefix=payload.purchase_order_numbering.prefix,
            next_number=payload.purchase_order_numbering.next_number,
        )
    if payload.grn_numbering is not None:
        apply_numbering_update(
            tenant,
            "grn",
            prefix=payload.grn_numbering.prefix,
            next_number=payload.grn_numbering.next_number,
        )
    if payload.purchase_invoice_numbering is not None:
        apply_numbering_update(
            tenant,
            "purchase_invoice",
            prefix=payload.purchase_invoice_numbering.prefix,
            next_number=payload.purchase_invoice_numbering.next_number,
        )
    if payload.purchase_request_numbering is not None:
        apply_numbering_update(
            tenant,
            "purchase_request",
            prefix=payload.purchase_request_numbering.prefix,
            next_number=payload.purchase_request_numbering.next_number,
        )
    if payload.purchase_return_numbering is not None:
        apply_numbering_update(
            tenant,
            "purchase_return",
            prefix=payload.purchase_return_numbering.prefix,
            next_number=payload.purchase_return_numbering.next_number,
        )
    if payload.debit_note_numbering is not None:
        apply_numbering_update(
            tenant,
            "debit_note",
            prefix=payload.debit_note_numbering.prefix,
            next_number=payload.debit_note_numbering.next_number,
        )
    if payload.supplier_payment_numbering is not None:
        apply_numbering_update(
            tenant,
            "supplier_payment",
            prefix=payload.supplier_payment_numbering.prefix,
            next_number=payload.supplier_payment_numbering.next_number,
        )
    await db.commit()
    return env(
        {
            "purchase_order_numbering": numbering_settings(tenant, "purchase_order"),
            "grn_numbering": numbering_settings(tenant, "grn"),
            "purchase_invoice_numbering": numbering_settings(tenant, "purchase_invoice"),
            "purchase_request_numbering": numbering_settings(tenant, "purchase_request"),
            "purchase_return_numbering": numbering_settings(tenant, "purchase_return"),
            "debit_note_numbering": numbering_settings(tenant, "debit_note"),
            "supplier_payment_numbering": numbering_settings(tenant, "supplier_payment"),
        },
        "Purchasing document numbering updated",
    )


@api.post("/sales/invoices")
@idempotent("/sales/invoices")
async def create_sales_invoice(
    payload: SalesInvoiceCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    invoice = await sales_svc.create_sales_invoice(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        customer_id=payload.customer_id,
        cost_centre_id=payload.cost_centre_id,
        discount_amount=payload.discount_amount,
        discount_type=payload.discount_type,
        discount_percent=payload.discount_percent,
        notes=payload.notes,
        store_id=payload.store_id,
        currency=payload.currency,
        exchange_rate=payload.exchange_rate,
        is_reverse_charge=bool(payload.is_reverse_charge),
        coupon_code=payload.coupon_code,
        sales_channel=payload.sales_channel,
        items=[i.model_dump() for i in payload.items],
    )
    await db.commit()
    return env(await sales_svc.serialize_invoice(db, invoice), "Sales invoice created as draft")


@api.get("/sales/coupons")
async def list_sales_coupons(
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import coupons as coupons_svc

    return env(await coupons_svc.list_coupons(db, claims["tenant_id"]))


@api.post("/sales/coupons")
async def create_sales_coupon(
    payload: CouponCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import coupons as coupons_svc

    row = await coupons_svc.create_coupon(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        payload=payload.model_dump(),
    )
    await db.commit()
    return env(coupons_svc.serialize_coupon(row, redemption_count=0), "Coupon created")


@api.patch("/sales/coupons/{coupon_id}")
async def patch_sales_coupon(
    coupon_id: UuidIdValue,
    payload: CouponUpdate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import coupons as coupons_svc

    row = await coupons_svc.update_coupon(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        coupon_id=coupon_id,
        payload=payload.model_dump(exclude_unset=True),
    )
    await db.commit()
    return env(coupons_svc.serialize_coupon(row), "Coupon updated")


@api.post("/sales/coupons/validate")
async def validate_sales_coupon(
    payload: CouponValidate,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import coupons as coupons_svc

    data = await coupons_svc.apply_coupon(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        header_base=payload.header_base,
        product_ids=payload.product_ids,
        category_ids=payload.category_ids,
        customer_id=payload.customer_id,
    )
    return env(data, "Coupon is valid")


@api.get("/sales/invoices/{invoice_id}")
async def get_sales_invoice(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    invoice = await sales_svc.get_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, invoice.created_by)
    return env(await sales_svc.serialize_invoice(db, invoice))


@api.get("/sales/invoices/{invoice_id}/print")
async def print_sales_invoice(
    invoice_id: UuidIdValue,
    # omit → tenant print branding default; blank/invalid → 422
    template: Annotated[InvoiceTemplateValue | None, Query()] = None,
    # omit → pdf; blank/invalid → 422 (was `format or "pdf"`)
    format: Annotated[InvoicePrintFormatValue, Query()] = "pdf",
    # omit → branding default receipt paper; blank/invalid → 422 (was silent branding fallback)
    paper: Annotated[ReceiptPaperValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable sales invoice: template=a4|thermal, format=pdf|text|json|html, paper=58mm|80mm (thermal)."""
    from app import invoice_print as invoice_print_svc
    from app.print_branding import print_branding_settings

    existing = await sales_svc.get_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    payload = await invoice_print_svc.build_invoice_print_payload(
        db, tenant_id=claims["tenant_id"], invoice_id=invoice_id
    )
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    branding = print_branding_settings(tenant)
    tmpl = (template or branding["default_invoice_template"] or "a4").lower()
    fmt = format
    paper = paper if paper is not None else branding["default_receipt_paper"]
    # Defense in depth: Query Literals reject blank/unknown with 422.
    if tmpl not in {"a4", "thermal"}:
        raise HTTPException(status_code=400, detail="template must be a4 or thermal")
    if fmt not in {"pdf", "text", "json", "html"}:
        raise HTTPException(status_code=400, detail="format must be pdf, text, json, or html")

    if tmpl == "thermal":
        text = invoice_print_svc.render_invoice_thermal_text(payload, paper=paper)
        if fmt == "html":
            return Response(
                content=invoice_print_svc.render_invoice_thermal_html(payload, paper=paper),
                media_type="text/html; charset=utf-8",
            )
        if fmt == "json":
            public = {k: v for k, v in payload.items() if k != "logo_key"}
            public["template"] = "thermal"
            public["paper"] = paper
            public["text"] = text
            public["html"] = invoice_print_svc.render_invoice_thermal_html(
                payload, paper=paper
            )
            return env(public)
        if fmt == "text":
            return PlainTextResponse(text, media_type="text/plain; charset=utf-8")
        pdf = invoice_print_svc.to_invoice_thermal_pdf(payload, paper=paper)
        filename = f"invoice_{payload['invoice_number']}_{paper}.pdf".replace("/", "-")
        return Response(
            content=pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # A4
    if fmt == "html":
        return Response(
            content=invoice_print_svc.render_invoice_a4_html(payload, tenant=tenant),
            media_type="text/html; charset=utf-8",
        )
    if fmt == "json":
        public = {k: v for k, v in payload.items() if k != "logo_key"}
        public["template"] = "a4"
        public["text"] = invoice_print_svc.render_invoice_thermal_text(payload, paper="80mm")
        return env(public)
    if fmt == "text":
        # Readable plain-text A4-ish dump
        text = invoice_print_svc.render_invoice_thermal_text(payload, paper="80mm")
        return PlainTextResponse(text, media_type="text/plain; charset=utf-8")
    pdf = invoice_print_svc.to_invoice_a4_pdf(payload)
    filename = f"invoice_{payload['invoice_number']}_a4.pdf".replace("/", "-")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.post("/sales/invoices/{invoice_id}/post")
@idempotent("/sales/invoices/{id}/post")
async def post_sales_invoice(
    invoice_id: UuidIdValue,
    payload: CreditLimitOverrideBody | None = None,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.credit import claims_may_override_credit

    ov = payload or CreditLimitOverrideBody()
    existing = await sales_svc.get_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    invoice = await sales_svc.post_sales_invoice(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        invoice_id=invoice_id,
        override_credit_limit=bool(ov.override_credit_limit),
        override_reason=ov.override_reason,
        credit_override_allowed=claims_may_override_credit(claims),
    )
    await webhooks_svc.emit_event(
        db,
        tenant_id=claims["tenant_id"],
        event="sale.created",
        data={
            "invoice_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "amount": money_json(invoice.total_amount or 0),
            "customer_id": invoice.customer_id,
            "status": invoice.status,
        },
    )
    await db.commit()
    data = await sales_svc.serialize_invoice(db, invoice)
    data["credit_limit_overridden"] = bool(getattr(invoice, "credit_limit_overridden", False))
    return env(data, "Invoice posted; stock and AR updated")


@api.post("/sales/invoices/{invoice_id}/send")
async def send_sales_invoice(
    invoice_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email invoice. Optional Query `to` ∈ EmailStr; omit → customer email; blank/invalid → 422."""
    existing = await sales_svc.get_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    invoice, delivery = await sales_svc.send_sales_invoice(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        invoice_id=invoice_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="invoice_email",
        entity="sales_invoice",
        entity_id=invoice.id,
        details=delivery,
    )
    await db.commit()
    data = await sales_svc.serialize_invoice(db, invoice)
    data["delivery"] = delivery
    return env(data, f"Invoice emailed to {delivery['to']}")


@api.post("/sales/invoices/{invoice_id}/cancel")
async def cancel_sales_invoice(
    invoice_id: UuidIdValue,
    payload: SalesInvoiceCancel,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_svc.get_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    invoice = await sales_svc.cancel_sales_invoice(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        invoice_id=invoice_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await sales_svc.serialize_invoice(db, invoice), "Draft invoice cancelled")


@api.get("/sales/quotations")
async def list_quotations(
    status: Annotated[SalesQuotationStatusValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.sales_docs import QT_MANAGE_STATUSES

    stmt = (
        select(m.SalesQuotation)
        .where(m.SalesQuotation.tenant_id == claims["tenant_id"])
        .order_by(m.SalesQuotation.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.SalesQuotation, claims)
    # Schema SalesQuotationStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in QT_MANAGE_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid quotation status '{wanted}'. "
                    f"Allowed: {sorted(QT_MANAGE_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.SalesQuotation.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await sales_docs_svc.serialize_quotation(db, q) for q in rows])


def _client_request_reused() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "CLIENT_REQUEST_REUSED",
            "message": "This client_request_id was already used for a different request.",
        },
    )


def _sale_request_fingerprint(payload: PosSaleCreate) -> dict:
    """Commercial contents of a POS retry. Session and device fields stay out."""
    items = []
    for item in payload.items:
        items.append(
            {
                "product_id": str(item.product_id),
                "variant_id": str(item.variant_id) if item.variant_id else None,
                "quantity": money_json(item.quantity),
                "unit_price": money_json(item.unit_price) if item.unit_price is not None else None,
            }
        )
    payments = None
    if payload.payments:
        payments = [
            {
                "payment_method": str(p.payment_method),
                "amount": money_json(p.amount),
                "reference": (p.reference or None),
            }
            for p in payload.payments
        ]
    return {
        "party_id": str(payload.party_id) if payload.party_id else None,
        "payment_method": str(payload.payment_method or "cash"),
        "payments": payments,
        "discount_amount": money_json(payload.discount_amount or 0),
        "discount_type": str(payload.discount_type or "fixed"),
        "discount_percent": money_json(payload.discount_percent or 0),
        "coupon_code": (payload.coupon_code or None),
        "items": items,
    }


def _assert_sale_replay(existing: m.Transaction, payload: PosSaleCreate) -> None:
    incoming = _sale_request_fingerprint(payload)
    stored = None
    if isinstance(existing.payload, dict):
        stored = existing.payload.get("request_fingerprint")
    if stored != incoming:
        raise _client_request_reused()


def _pos_replay_response(existing: m.Transaction, client_request_id: str):
    return env(
        {
            "id": existing.id,
            "reference": existing.reference,
            "total": money_json(existing.total or 0),
            "status": existing.status,
            "idempotent_replay": True,
            "client_request_id": client_request_id,
        },
        "POS sale already recorded",
    )


_POS_REPLAY_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}


def _pos_replay_lock(tenant_id: str, client_request_id: str) -> asyncio.Lock:
    """One in-process lock per tenant and client_request_id.

    The unique constraint still guards other processes. This lock lets the
    loser wait until the winner commits, then read that sale.
    """
    key = (str(tenant_id), str(client_request_id))
    lock = _POS_REPLAY_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _POS_REPLAY_LOCKS[key] = lock
    return lock


async def _pos_sale_replay_after_conflict(db, tenant_id, client_request_id, payload):
    """Return the original sale after a unique-key race, once that sale is visible."""
    await db.rollback()
    if not client_request_id:
        return None
    for attempt in range(20):
        existing = await _find_existing_pos_sale(db, tenant_id, client_request_id)
        if existing is not None:
            _assert_sale_replay(existing, payload)
            return _pos_replay_response(existing, client_request_id)
        # End this read so the next one can see the winner's commit.
        await db.rollback()
        await asyncio.sleep(0 if attempt < 4 else 0.02)
    return None


async def _find_existing_pos_sale(db: AsyncSession, tenant_id: str, client_request_id: str | None):
    if not client_request_id:
        return None
    return (
        await db.execute(
            select(m.Transaction).where(
                m.Transaction.tenant_id == tenant_id,
                m.Transaction.client_request_id == client_request_id,
                m.Transaction.tx_type == "pos_sale",
            )
        )
    ).scalar_one_or_none()


async def _find_existing_quote(db: AsyncSession, tenant_id: str, client_request_id: str | None):
    if not client_request_id:
        return None
    return (
        await db.execute(
            select(m.SalesQuotation).where(
                m.SalesQuotation.tenant_id == tenant_id,
                m.SalesQuotation.client_request_id == client_request_id,
            )
        )
    ).scalar_one_or_none()


async def _assert_quote_replay(db: AsyncSession, quote: m.SalesQuotation, payload: SalesQuotationCreate) -> None:
    """Reject a reused quote id when the customer, lines, or discount differ.

    A retry that omits unit price still matches. The client is asking for the
    price already stored on the quote. An explicit price that differs is rejected.
    """
    if str(quote.customer_id) != str(payload.customer_id):
        raise _client_request_reused()
    if str(quote.discount_type or "fixed") != str(payload.discount_type or "fixed"):
        raise _client_request_reused()
    if abs(money_json(quote.discount_percent or 0) - money_json(payload.discount_percent or 0)) > 0.001:
        raise _client_request_reused()
    if str(payload.discount_type or "fixed") == "fixed":
        if abs(money_json(quote.discount_amount or 0) - money_json(payload.discount_amount or 0)) > 0.01:
            raise _client_request_reused()
    stored_notes = (quote.notes or "").strip()
    incoming_notes = (payload.notes or "").strip() if payload.notes else ""
    if stored_notes != incoming_notes:
        raise _client_request_reused()
    rows = await sales_docs_svc.list_quotation_items(db, quote.tenant_id, quote.id)
    if len(rows) != len(payload.items):
        raise _client_request_reused()
    stored = {
        (str(row.product_id), str(row.variant_id) if row.variant_id else ""): row
        for row in rows
    }
    for item in payload.items:
        key = (str(item.product_id), str(item.variant_id) if item.variant_id else "")
        row = stored.get(key)
        if row is None or abs(money_json(row.quantity) - money_json(item.quantity)) > 0.001:
            raise _client_request_reused()
        if item.unit_price is not None and abs(money_json(row.unit_price) - money_json(item.unit_price)) > 0.001:
            raise _client_request_reused()


@api.post("/sales/quotations")
async def create_quotation(
    payload: SalesQuotationCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    client_request_id = (payload.client_request_id or "").strip() or None

    prior = await _find_existing_quote(db, claims["tenant_id"], client_request_id)
    if prior is not None:
        await _assert_quote_replay(db, prior, payload)
        data = await sales_docs_svc.serialize_quotation(db, prior)
        data["idempotent_replay"] = True
        return env(data, "Quotation already recorded")
    quote = await sales_docs_svc.create_quotation(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        customer_id=payload.customer_id,
        discount_amount=payload.discount_amount,
        discount_type=payload.discount_type,
        discount_percent=payload.discount_percent,
        notes=payload.notes,
        valid_days=payload.valid_days,
        items=[i.model_dump() for i in payload.items],
        sales_channel=payload.sales_channel,
    )
    if client_request_id:
        quote.client_request_id = client_request_id
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        prior = await _find_existing_quote(db, claims["tenant_id"], client_request_id)
        if prior is None:
            raise
        await _assert_quote_replay(db, prior, payload)
        data = await sales_docs_svc.serialize_quotation(db, prior)
        data["idempotent_replay"] = True
        return env(data, "Quotation already recorded")
    data = await sales_docs_svc.serialize_quotation(db, quote)
    data["idempotent_replay"] = False
    return env(data, "Quotation created")


@api.get("/sales/quotations/{quotation_id}")
async def get_quotation(
    quotation_id: UuidIdValue,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    quote = await sales_docs_svc.get_quotation(db, claims["tenant_id"], quotation_id)
    assert_record_access(claims, quote.created_by)
    return env(await sales_docs_svc.serialize_quotation(db, quote))


@api.get("/sales/quotations/{quotation_id}/print")
async def print_sales_quotation(
    quotation_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable quotation HTML or A4 PDF. Empty customer email does not block."""
    from app.document_print import (
        build_sales_quotation_print,
        print_response,
        store_name_by_id,
    )

    quote = await sales_docs_svc.get_quotation(db, claims["tenant_id"], quotation_id)
    assert_record_access(claims, quote.created_by)
    data = await sales_docs_svc.serialize_quotation(db, quote)
    customer = await sales_svc.get_customer(db, claims["tenant_id"], quote.customer_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    payload = build_sales_quotation_print(
        data,
        tenant=tenant,
        customer=customer,
        store_name=await store_name_by_id(
            db, tenant_id=claims["tenant_id"], store_id=getattr(quote, "store_id", None)
        ),
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"quotation_{payload.get('title') or quotation_id}.pdf",
    )


@api.post("/sales/quotations/{quotation_id}/send")
async def send_quotation(
    quotation_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email quotation. Optional Query `to` ∈ EmailStr; omit → customer email; blank/invalid → 422."""
    existing = await sales_docs_svc.get_quotation(db, claims["tenant_id"], quotation_id)
    assert_record_access(claims, existing.created_by)
    quote, delivery = await sales_docs_svc.send_quotation(
        db,
        claims["tenant_id"],
        quotation_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="quotation_email",
        entity="sales_quotation",
        entity_id=quote.id,
        details=delivery,
    )
    await db.commit()
    data = await sales_docs_svc.serialize_quotation(db, quote)
    data["delivery"] = delivery
    return env(data, f"Quotation emailed to {delivery['to']}")


@api.post("/sales/quotations/{quotation_id}/accept")
async def accept_quotation(
    quotation_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_quotation(db, claims["tenant_id"], quotation_id)
    assert_record_access(claims, existing.created_by)
    quote = await sales_docs_svc.accept_quotation(db, claims["tenant_id"], quotation_id)
    await db.commit()
    return env(await sales_docs_svc.serialize_quotation(db, quote), "Quotation accepted")


@api.post("/sales/quotations/{quotation_id}/reject")
async def reject_quotation(
    quotation_id: UuidIdValue,
    payload: SalesQuotationReject,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_quotation(db, claims["tenant_id"], quotation_id)
    assert_record_access(claims, existing.created_by)
    quote = await sales_docs_svc.reject_quotation(
        db,
        claims["tenant_id"],
        quotation_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_quotation(db, quote), "Quotation rejected")


@api.post("/sales/quotations/{quotation_id}/convert-order")
async def convert_quotation_order(
    quotation_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_quotation(db, claims["tenant_id"], quotation_id)
    assert_record_access(claims, existing.created_by)
    order = await sales_docs_svc.convert_quotation_to_order(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], quotation_id=quotation_id
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Converted to sales order")


@api.post("/sales/quotations/{quotation_id}/convert-invoice")
async def convert_quotation_invoice(
    quotation_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_quotation(db, claims["tenant_id"], quotation_id)
    assert_record_access(claims, existing.created_by)
    invoice = await sales_docs_svc.convert_quotation_to_invoice(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], quotation_id=quotation_id
    )
    await db.commit()
    return env(await sales_svc.serialize_invoice(db, invoice), "Converted to draft invoice")


@api.get("/sales/orders")
async def list_sales_orders(
    status: Annotated[SalesOrderStatusValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.sales_docs import SO_MANAGE_STATUSES

    stmt = (
        select(m.SalesOrder)
        .where(m.SalesOrder.tenant_id == claims["tenant_id"])
        .order_by(m.SalesOrder.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.SalesOrder, claims)
    # Schema SalesOrderStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in SO_MANAGE_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid sales order status '{wanted}'. "
                    f"Allowed: {sorted(SO_MANAGE_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.SalesOrder.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await sales_docs_svc.serialize_order(db, o) for o in rows])


@api.post("/sales/orders")
async def create_sales_order(
    payload: SalesOrderCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    order = await sales_docs_svc.create_order(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        customer_id=payload.customer_id,
        quotation_id=payload.quotation_id,
        store_id=payload.store_id,
        delivery_date=reports_svc.parse_date(payload.delivery_date),
        delivery_address=payload.delivery_address,
        discount_amount=payload.discount_amount,
        discount_type=payload.discount_type,
        discount_percent=payload.discount_percent,
        notes=payload.notes,
        items=[i.model_dump() for i in payload.items],
        sales_channel=payload.sales_channel,
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Sales order created")


@api.get("/sales/orders/{order_id}")
async def get_sales_order(
    order_id: UuidIdValue,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    order = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, order.created_by)
    return env(await sales_docs_svc.serialize_order(db, order))


@api.get("/sales/orders/{order_id}/print")
async def print_sales_order(
    order_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable sales order HTML or A4 PDF. Empty customer email does not block."""
    from app.document_print import (
        build_sales_order_print,
        print_response,
        store_name_by_id,
    )

    order = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, order.created_by)
    data = await sales_docs_svc.serialize_order(db, order)
    customer = await sales_svc.get_customer(db, claims["tenant_id"], order.customer_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    payload = build_sales_order_print(
        data,
        tenant=tenant,
        customer=customer,
        store_name=await store_name_by_id(
            db, tenant_id=claims["tenant_id"], store_id=getattr(order, "store_id", None)
        ),
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"sales_order_{order.order_number or order_id}.pdf",
    )


@api.post("/sales/orders/{order_id}/send")
async def send_sales_order(
    order_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email sales order. Optional Query `to` ∈ EmailStr; omit → customer email; blank/invalid → 422."""
    from app import document_email as document_email_svc

    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    order, delivery = await document_email_svc.send_sales_order(
        db,
        tenant_id=claims["tenant_id"],
        order_id=order_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="sales_order_email",
        entity="sales_order",
        entity_id=order.id,
        details=delivery,
    )
    await db.commit()
    data = await sales_docs_svc.serialize_order(db, order)
    data["delivery"] = delivery
    return env(data, f"Sales order emailed to {delivery['to']}")


@api.post("/sales/orders/{order_id}/confirm")
async def confirm_sales_order(
    order_id: UuidIdValue,
    payload: SalesOrderConfirm = SalesOrderConfirm(),
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    order = await sales_docs_svc.confirm_order(
        db,
        claims["tenant_id"],
        order_id,
        user_id=claims["sub"],
        store_id=payload.store_id,
        delivery_date=reports_svc.parse_date(payload.delivery_date),
        delivery_address=payload.delivery_address,
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Order confirmed")


@api.post("/sales/orders/{order_id}/process")
async def process_sales_order(
    order_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    order = await sales_docs_svc.start_processing_order(db, claims["tenant_id"], order_id)
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Order processing")


@api.post("/sales/orders/{order_id}/ship")
async def ship_sales_order(
    order_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    order = await sales_docs_svc.ship_order(db, claims["tenant_id"], order_id)
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Order shipped")


@api.post("/sales/orders/{order_id}/fulfill")
async def fulfill_sales_order(
    order_id: UuidIdValue,
    payload: SalesOrderFulfill,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    order = await sales_docs_svc.fulfill_order(
        db,
        tenant_id=claims["tenant_id"],
        order_id=order_id,
        items=[i.model_dump() for i in payload.items],
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Order fulfilled")


@api.post("/sales/orders/{order_id}/deliver")
async def deliver_sales_order(
    order_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    order = await sales_docs_svc.deliver_order(db, claims["tenant_id"], order_id)
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Order delivered")


@api.post("/sales/orders/{order_id}/cancel")
async def cancel_sales_order(
    order_id: UuidIdValue,
    payload: SalesOrderCancel,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    order = await sales_docs_svc.cancel_order(
        db,
        claims["tenant_id"],
        order_id,
        user_id=claims["sub"],
        reason=payload.reason,
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_order(db, order), "Order cancelled")


@api.post("/sales/orders/{order_id}/convert-invoice")
async def convert_order_invoice(
    order_id: UuidIdValue,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_order(db, claims["tenant_id"], order_id)
    assert_record_access(claims, existing.created_by)
    invoice = await sales_docs_svc.convert_order_to_invoice(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], order_id=order_id
    )
    await db.commit()
    return env(await sales_svc.serialize_invoice(db, invoice), "Converted to draft invoice")


@api.get("/sales/returns")
async def list_sales_returns(
    status: Annotated[ReturnReportStatusValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.reports import RETURN_REPORT_STATUSES

    stmt = (
        select(m.SalesReturn)
        .where(m.SalesReturn.tenant_id == claims["tenant_id"])
        .order_by(m.SalesReturn.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.SalesReturn, claims)
    # Schema ReturnReportStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in RETURN_REPORT_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid return status '{wanted}'. "
                    f"Allowed: {sorted(RETURN_REPORT_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.SalesReturn.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await sales_docs_svc.serialize_return(db, r) for r in rows])


@api.post("/sales/returns")
@idempotent("/sales/returns")
async def create_sales_return(
    payload: SalesReturnCreate,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    ret = await sales_docs_svc.create_return(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        sales_invoice_id=payload.sales_invoice_id,
        reason=payload.reason,
        restock=payload.restock,
        notes=payload.notes,
        items=[i.model_dump() for i in payload.items],
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_return(db, ret), "Sales return created as draft")


@api.get("/sales/returns/{return_id}")
async def get_sales_return(
    return_id: UuidIdValue,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    ret = await sales_docs_svc.get_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, ret.created_by)
    return env(await sales_docs_svc.serialize_return(db, ret))


@api.get("/sales/returns/{return_id}/print")
async def print_sales_return(
    return_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("sales", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable sales return / credit note HTML or A4 PDF. Walk-in till returns have no customer."""
    from app.document_print import (
        build_sales_return_print,
        get_tenant_party,
        print_response,
        store_name_by_id,
    )

    ret = await sales_docs_svc.get_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, ret.created_by)
    data = await sales_docs_svc.serialize_return(db, ret)
    customer = await get_tenant_party(
        db, claims["tenant_id"], ret.customer_id, kind="customer"
    )
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    payload = build_sales_return_print(
        data,
        tenant=tenant,
        customer=customer,
        store_name=await store_name_by_id(
            db, tenant_id=claims["tenant_id"], store_id=getattr(ret, "store_id", None)
        ),
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"credit_note_{ret.credit_note_number or ret.return_number or return_id}.pdf",
    )


@api.post("/sales/returns/{return_id}/send")
async def send_sales_return(
    return_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email sales return / credit note. Optional Query `to` ∈ EmailStr; omit → customer email; blank/invalid → 422."""
    from app import document_email as document_email_svc

    existing = await sales_docs_svc.get_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, existing.created_by)
    ret, delivery = await document_email_svc.send_sales_return(
        db,
        tenant_id=claims["tenant_id"],
        return_id=return_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="sales_return_email",
        entity="sales_return",
        entity_id=ret.id,
        details=delivery,
    )
    await db.commit()
    data = await sales_docs_svc.serialize_return(db, ret)
    data["delivery"] = delivery
    return env(data, f"Credit note emailed to {delivery['to']}")


@api.post("/sales/returns/{return_id}/post")
@idempotent("/sales/returns/{id}/post")
async def post_sales_return(
    return_id: UuidIdValue,
    payload: SalesReturnPost = SalesReturnPost(),
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, existing.created_by)
    ret = await sales_docs_svc.post_return(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        return_id=return_id,
        settlement_method=payload.settlement_method,
        payment_method=payload.payment_method,
        liquid_account_id=payload.liquid_account_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="sales",
        action="sales_return_post",
        entity="sales_return",
        entity_id=ret.id,
        details={
            "return_number": getattr(ret, "return_number", None),
            "credit_note_number": getattr(ret, "credit_note_number", None),
            "sales_invoice_id": getattr(ret, "sales_invoice_id", None),
            "restock": getattr(ret, "restock", None),
        },
    )
    await db.commit()
    return env(
        await sales_docs_svc.serialize_return(db, ret),
        f"Return posted ({ret.credit_note_number}); stock/AR/journal updated",
    )


@api.post("/sales/returns/{return_id}/cancel")
async def cancel_sales_return(
    return_id: UuidIdValue,
    payload: SalesReturnCancel,
    claims=Depends(require_permission("sales", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await sales_docs_svc.get_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, existing.created_by)
    ret = await sales_docs_svc.cancel_return(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        return_id=return_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await sales_docs_svc.serialize_return(db, ret), "Draft sales return cancelled")


@api.post("/sales/payments")
@idempotent("/sales/payments")
async def record_sales_payment(
    payload: CustomerPaymentCreate,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    from app.rbac import has_permission

    role = claims.get("role", "")
    perms = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    allowed = has_permission(role, "credit", "write", overrides=perms) or has_permission(
        role, "sales", "write", overrides=perms
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Missing permission: sales:write or credit:write")
    payment = await sales_svc.record_customer_payment(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        customer_id=payload.customer_id,
        amount=payload.amount,
        sales_invoice_id=payload.sales_invoice_id,
        payment_method=payload.payment_method,
        reference=payload.reference,
        notes=payload.notes,
        cheque_number=payload.cheque_number,
        bank_name=payload.bank_name,
        cheque_date=reports_svc.parse_date(payload.cheque_date),
        apply_early_discount=payload.apply_early_discount,
        liquid_account_id=payload.liquid_account_id,
        currency=payload.currency,
        exchange_rate=payload.exchange_rate,
    )
    await db.commit()
    return env(
        {
            "id": payment.id,
            "payment_number": payment.payment_number,
            "amount": money_json(payment.amount),
            "sales_invoice_id": payment.sales_invoice_id,
            "currency": getattr(payment, "currency", None) or "",
            "exchange_rate": money_json(getattr(payment, "exchange_rate", None), default=1),
            "fx_gain_loss": money_json(getattr(payment, "fx_gain_loss", 0) or 0),
        },
        "Payment recorded",
    )


@api.get("/sales/payments/{payment_id}/print")
async def print_customer_payment(
    payment_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    """Printable customer payment receipt HTML or A4 PDF."""
    from app.document_print import (
        build_customer_payment_print,
        get_customer_payment,
        print_response,
    )
    from app.rbac import has_permission

    role = claims.get("role", "")
    perms = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    if not (
        has_permission(role, "sales", "read", overrides=perms)
        or has_permission(role, "credit", "read", overrides=perms)
    ):
        raise HTTPException(status_code=403, detail="Missing permission: sales:read or credit:read")
    payment = await get_customer_payment(db, claims["tenant_id"], payment_id)
    assert_record_access(claims, payment.created_by)
    customer = await sales_svc.get_customer(db, claims["tenant_id"], payment.customer_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    invoice_number = ""
    if payment.sales_invoice_id:
        invoice = await db.get(m.SalesInvoice, payment.sales_invoice_id)
        if invoice and invoice.tenant_id == claims["tenant_id"]:
            invoice_number = invoice.invoice_number or ""
    payload = build_customer_payment_print(
        payment, tenant=tenant, customer=customer, invoice_number=invoice_number
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"payment_receipt_{payment.payment_number or payment_id}.pdf",
    )


@api.post("/sales/payments/{payment_id}/send")
async def send_customer_payment(
    payment_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    """Email customer payment receipt. Optional Query `to` ∈ EmailStr; omit → customer email."""
    from app import document_email as document_email_svc
    from app.rbac import has_permission

    role = claims.get("role", "")
    perms = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    if not (
        has_permission(role, "sales", "write", overrides=perms)
        or has_permission(role, "credit", "write", overrides=perms)
    ):
        raise HTTPException(status_code=403, detail="Missing permission: sales:write or credit:write")
    from app.document_print import get_customer_payment

    existing = await get_customer_payment(db, claims["tenant_id"], payment_id)
    assert_record_access(claims, existing.created_by)
    payment, delivery = await document_email_svc.send_customer_payment(
        db,
        tenant_id=claims["tenant_id"],
        payment_id=payment_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="credit",
        action="customer_payment_email",
        entity="customer_payment",
        entity_id=payment.id,
        details=delivery,
    )
    await db.commit()
    return env(
        {
            "id": payment.id,
            "payment_number": payment.payment_number,
            "amount": money_json(payment.amount),
            "delivery": delivery,
        },
        f"Payment receipt emailed to {delivery['to']}",
    )


@api.get("/purchases")
async def purchases(claims=Depends(require_permission("purchasing", "read")), db: AsyncSession = Depends(get_db)):
    return await tx_list("purchase", claims, db)


@api.post("/purchases")
async def purchase(
    payload: TransactionCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    return await tx_add("purchase", payload, claims, db)


@api.get("/purchasing/requests")
async def list_purchase_requests(
    status: Annotated[PurchaseRequestStatusValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.purchase_requests import PR_MANAGE_STATUSES

    stmt = (
        select(m.PurchaseRequest)
        .where(m.PurchaseRequest.tenant_id == claims["tenant_id"])
        .order_by(m.PurchaseRequest.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.PurchaseRequest, claims)
    # Schema PurchaseRequestStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in PR_MANAGE_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid purchase request status '{wanted}'. "
                    f"Allowed: {sorted(PR_MANAGE_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.PurchaseRequest.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await purchase_requests_svc.serialize_request(db, r) for r in rows])


@api.get("/purchasing/requests/settings")
async def purchase_request_settings(
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await purchase_requests_svc.get_approval_settings(db, claims["tenant_id"]))


@api.patch("/purchasing/requests/settings")
async def update_purchase_request_settings(
    payload: PurchaseApprovalSettingsUpdate,
    claims=Depends(require_permission("purchasing", "approve")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    data = await purchase_requests_svc.update_approval_settings(
        db,
        tenant,
        levels=[lvl.model_dump() for lvl in payload.levels],
    )
    await db.commit()
    return env(data, "Purchase approval matrix updated")


@api.get("/purchasing/suggestions/low-stock")
async def list_low_stock_suggestions(
    # Optional location ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach store/warehouse lookup).
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    include_open: bool = False,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await purchase_suggestions_svc.list_low_stock_suggestions(
            db,
            claims["tenant_id"],
            store_id=store_id,
            warehouse_id=warehouse_id,
            include_open=include_open,
        )
    )


@api.post("/purchasing/requests/from-low-stock")
async def create_purchase_requests_from_low_stock(
    payload: LowStockSuggestionsCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    result = await purchase_suggestions_svc.create_requests_from_low_stock(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        lines=[ln.model_dump() for ln in payload.lines],
        notes=payload.notes,
        department=payload.department,
        include_open=payload.include_open,
    )
    await db.commit()
    n = result["created_count"]
    return env(result, f"Created {n} draft purchase request(s) from low-stock suggestions")


@api.post("/purchasing/requests")
async def create_purchase_request(
    payload: PurchaseRequestCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await purchase_requests_svc.create_request(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        preferred_supplier_id=payload.preferred_supplier_id,
        warehouse_id=payload.warehouse_id,
        required_date=reports_svc.parse_date(payload.required_date),
        department=payload.department,
        notes=payload.notes,
        items=[i.model_dump() for i in payload.items],
    )
    await db.commit()
    return env(await purchase_requests_svc.serialize_request(db, row), "Purchase request created")


@api.get("/purchasing/requests/{request_id}")
async def get_purchase_request(
    request_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    row = await purchase_requests_svc.get_request(db, claims["tenant_id"], request_id)
    assert_record_access(claims, row.created_by)
    return env(await purchase_requests_svc.serialize_request(db, row))


@api.get("/purchasing/requests/{request_id}/print")
async def print_purchase_request(
    request_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable purchase request HTML or A4 PDF."""
    from app.document_print import (
        build_purchase_request_print,
        get_tenant_party,
        print_response,
        warehouse_store_name,
    )

    row = await purchase_requests_svc.get_request(db, claims["tenant_id"], request_id)
    assert_record_access(claims, row.created_by)
    data = await purchase_requests_svc.serialize_request(db, row)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    supplier = await get_tenant_party(
        db, claims["tenant_id"], row.preferred_supplier_id, kind="supplier"
    )
    payload = build_purchase_request_print(
        data,
        tenant=tenant,
        supplier=supplier,
        store_name=await warehouse_store_name(
            db, tenant_id=claims["tenant_id"], warehouse_id=row.warehouse_id
        ),
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"purchase_request_{row.request_number or request_id}.pdf",
    )


@api.post("/purchasing/requests/{request_id}/send")
async def send_purchase_request(
    request_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email purchase request. Optional Query `to` ∈ EmailStr; omit → preferred supplier or requester email."""
    from app import document_email as document_email_svc

    existing = await purchase_requests_svc.get_request(db, claims["tenant_id"], request_id)
    assert_record_access(claims, existing.created_by)
    row, delivery = await document_email_svc.send_purchase_request(
        db,
        tenant_id=claims["tenant_id"],
        request_id=request_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="purchase_request_email",
        entity="purchase_request",
        entity_id=row.id,
        details=delivery,
    )
    await db.commit()
    data = await purchase_requests_svc.serialize_request(db, row)
    data["delivery"] = delivery
    return env(data, f"Purchase request emailed to {delivery['to']}")


@api.post("/purchasing/requests/{request_id}/submit")
async def submit_purchase_request(
    request_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await purchase_requests_svc.get_request(db, claims["tenant_id"], request_id)
    assert_record_access(claims, existing.created_by)
    row = await purchase_requests_svc.submit_request(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], request_id=request_id
    )
    await db.commit()
    return env(await purchase_requests_svc.serialize_request(db, row), "Purchase request submitted")


@api.post("/purchasing/requests/{request_id}/approve")
async def approve_purchase_request(
    request_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "approve")),
    db: AsyncSession = Depends(get_db),
):
    row = await purchase_requests_svc.approve_request(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        request_id=request_id,
        actor_role=claims.get("role"),
    )
    await db.commit()
    data = await purchase_requests_svc.serialize_request(db, row)
    if row.status == "pending":
        msg = (
            f"Level {int(row.approval_step) - 1} approved; "
            f"awaiting level {row.approval_step}"
        )
    else:
        msg = "Purchase request approved"
    return env(data, msg)


@api.post("/purchasing/requests/{request_id}/reject")
async def reject_purchase_request(
    request_id: UuidIdValue,
    payload: PurchaseRequestReject,
    claims=Depends(require_permission("purchasing", "approve")),
    db: AsyncSession = Depends(get_db),
):
    row = await purchase_requests_svc.reject_request(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        request_id=request_id,
        reason=payload.reason,
        actor_role=claims.get("role"),
    )
    await db.commit()
    return env(await purchase_requests_svc.serialize_request(db, row), "Purchase request rejected")


@api.post("/purchasing/requests/{request_id}/convert")
async def convert_purchase_request(
    request_id: UuidIdValue,
    payload: PurchaseRequestConvert | None = None,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await purchase_requests_svc.get_request(db, claims["tenant_id"], request_id)
    assert_record_access(claims, existing.created_by)
    row, po = await purchase_requests_svc.convert_to_po(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        request_id=request_id,
        supplier_id=(payload.supplier_id if payload else None),
    )
    await db.commit()
    data = await purchase_requests_svc.serialize_request(db, row)
    data["purchase_order"] = await purchasing_svc.serialize_po(db, po)
    return env(data, "Purchase request converted to draft PO")


@api.get("/purchasing/orders")
async def list_purchase_orders(
    status: Annotated[PurchaseOrderStatusValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.purchasing import PO_MANAGE_STATUSES

    stmt = (
        select(m.PurchaseOrder)
        .where(m.PurchaseOrder.tenant_id == claims["tenant_id"])
        .order_by(m.PurchaseOrder.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.PurchaseOrder, claims)
    # Schema PurchaseOrderStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in PO_MANAGE_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid purchase order status '{wanted}'. "
                    f"Allowed: {sorted(PO_MANAGE_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.PurchaseOrder.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await purchasing_svc.serialize_po(db, po) for po in rows])


@api.post("/purchasing/orders")
async def create_purchase_order(
    payload: PurchaseOrderCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    po = await purchasing_svc.create_purchase_order(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        supplier_id=payload.supplier_id,
        warehouse_id=payload.warehouse_id,
        notes=payload.notes,
        delivery_address=payload.delivery_address,
        items=[i.model_dump() for i in payload.items],
    )
    await webhooks_svc.emit_event(
        db,
        tenant_id=claims["tenant_id"],
        event="purchase.order.created",
        data={
            "po_id": po.id,
            "po_number": po.po_number,
            "supplier_id": po.supplier_id,
            "warehouse_id": po.warehouse_id,
            "total_amount": money_json(getattr(po, "total_amount", 0) or 0),
            "status": po.status,
        },
    )
    await db.commit()
    return env(await purchasing_svc.serialize_po(db, po), "Purchase order created")


@api.get("/purchasing/orders/{po_id}")
async def get_purchase_order(
    po_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    po = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, po.created_by)
    return env(await purchasing_svc.serialize_po(db, po))


@api.post("/purchasing/orders/{po_id}/send")
async def send_purchase_order(
    po_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email PO. Optional Query `to` ∈ EmailStr; omit → supplier email; blank/invalid → 422."""
    existing = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, existing.created_by)
    po, delivery = await purchasing_svc.send_purchase_order(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        po_id=po_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="po_email",
        entity="purchase_order",
        entity_id=po.id,
        details=delivery,
    )
    await db.commit()
    data = await purchasing_svc.serialize_po(db, po)
    data["delivery"] = delivery
    return env(data, f"Purchase order emailed to {delivery['to']}")


@api.post("/purchasing/orders/{po_id}/issue")
async def issue_purchase_order(
    po_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Raise draft PO to sent without email (paper handoff). Already sent is a no-op."""
    existing = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, existing.created_by)
    po = await purchasing_svc.issue_purchase_order(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        po_id=po_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="po_issue",
        entity="purchase_order",
        entity_id=po.id,
        details={"po_number": po.po_number, "channel": "print"},
    )
    await db.commit()
    return env(await purchasing_svc.serialize_po(db, po), "Purchase order issued for print")


@api.get("/purchasing/orders/{po_id}/print")
async def print_purchase_order(
    po_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable PO HTML or A4 PDF. No email required. Does not change status."""
    po = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, po.created_by)
    data = await purchasing_svc.serialize_po(db, po)
    supplier = await purchasing_svc.get_supplier(db, claims["tenant_id"], po.supplier_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    product_ids = [str(i.get("product_id") or "") for i in (data.get("items") or []) if i.get("product_id")]
    labels: dict[str, str] = {}
    if product_ids:
        rows = (
            await db.execute(
                select(m.Product).where(
                    m.Product.tenant_id == claims["tenant_id"],
                    m.Product.id.in_(product_ids),
                )
            )
        ).scalars().all()
        labels = {p.id: (p.name or p.sku or p.id) for p in rows}
    store_name = await purchasing_svc.po_print_store_name(
        db, tenant_id=claims["tenant_id"], warehouse_id=po.warehouse_id
    )
    payload = purchasing_svc.purchase_order_print_payload(
        data,
        supplier_name=supplier.name,
        supplier_email=getattr(supplier, "email", None) or "",
        company_name=tenant.company_name or "",
        currency=(tenant.currency if tenant else None) or "GHS",
        product_labels=labels,
        tenant=tenant,
        store_name=store_name,
    )
    fmt = format or "html"
    if fmt == "pdf":
        from app.invoice_print import to_purchase_order_a4_pdf

        pdf = to_purchase_order_a4_pdf(payload)
        filename = f"purchase_order_{payload.get('po_number') or po_id}.pdf".replace("/", "-")
        return Response(
            content=pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
        )
    html_page = purchasing_svc.purchase_order_print_html(
        data,
        supplier_name=supplier.name,
        supplier_email=getattr(supplier, "email", None) or "",
        company_name=tenant.company_name or "",
        currency=(tenant.currency if tenant else None) or "GHS",
        product_labels=labels,
        tenant=tenant,
        store_name=store_name,
    )
    return Response(content=html_page, media_type="text/html; charset=utf-8")


@api.get("/purchasing/orders/{po_id}/market-list")
async def print_market_list(
    po_id: UuidIdValue,
    paper: Annotated[MarketListPaperValue, Query()] = "a4",
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable shopping sheet (HTML) for buying the items yourself, on A4 or 80mm. Does not change status."""
    po = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, po.created_by)
    data = await purchasing_svc.serialize_po(db, po)
    supplier = await purchasing_svc.get_supplier(db, claims["tenant_id"], po.supplier_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    product_ids = [str(i.get("product_id") or "") for i in (data.get("items") or []) if i.get("product_id")]
    labels: dict[str, str] = {}
    if product_ids:
        rows = (
            await db.execute(
                select(m.Product).where(m.Product.tenant_id == claims["tenant_id"], m.Product.id.in_(product_ids))
            )
        ).scalars().all()
        labels = {p.id: (p.name or p.sku or p.id) for p in rows}
    store_name = await purchasing_svc.po_print_store_name(db, tenant_id=claims["tenant_id"], warehouse_id=po.warehouse_id)
    render = purchasing_svc.market_list_thermal_html if paper == "80mm" else purchasing_svc.market_list_print_html
    html_page = render(
        data,
        supplier_name=supplier.name,
        company_name=tenant.company_name or "",
        currency=(tenant.currency if tenant else None) or "GHS",
        product_labels=labels,
        tenant=tenant,
        store_name=store_name,
    )
    return Response(content=html_page, media_type="text/html; charset=utf-8")


@api.post("/purchasing/orders/{po_id}/amend")
async def amend_purchase_order(
    po_id: UuidIdValue,
    payload: PurchaseOrderAmend,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, existing.created_by)
    items = [i.model_dump() for i in payload.items] if payload.items is not None else None
    po, amendment, delivery = await purchasing_svc.amend_purchase_order(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        po_id=po_id,
        items=items,
        notes=payload.notes,
        delivery_address=payload.delivery_address,
        due_date=reports_svc.parse_date(payload.due_date),
        clear_due_date=payload.clear_due_date,
        reason=payload.reason,
        notify_supplier=payload.notify_supplier,
        notify_to=str(payload.to) if payload.to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="po_amend",
        entity="purchase_order",
        entity_id=po.id,
        details={
            "revision_no": amendment.revision_no,
            "reason": amendment.reason,
            "notified_supplier": amendment.notified_supplier,
            "delivery": delivery,
        },
    )
    await db.commit()
    data = await purchasing_svc.serialize_po(db, po)
    data["amendment"] = purchasing_svc.serialize_po_amendment(amendment)
    if delivery:
        data["delivery"] = delivery
    msg = f"Purchase order amended (rev.{amendment.revision_no})"
    if delivery:
        msg += f"; emailed {delivery['to']}"
    return env(data, msg)


@api.get("/purchasing/orders/{po_id}/amendments")
async def list_purchase_order_amendments(
    po_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    po = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, po.created_by)
    rows = await purchasing_svc.list_po_amendments(db, claims["tenant_id"], po_id)
    return env([purchasing_svc.serialize_po_amendment(r) for r in rows])


@api.post("/purchasing/orders/{po_id}/cancel")
async def cancel_purchase_order(
    po_id: UuidIdValue,
    payload: PurchaseOrderCancel,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await purchasing_svc.get_po(db, claims["tenant_id"], po_id)
    assert_record_access(claims, existing.created_by)
    po = await purchasing_svc.cancel_purchase_order(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        po_id=po_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await purchasing_svc.serialize_po(db, po), "Purchase order cancelled")


@api.get("/purchasing/grn")
async def list_grns(
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(m.GoodsReceipt)
        .where(m.GoodsReceipt.tenant_id == claims["tenant_id"])
        .order_by(m.GoodsReceipt.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.GoodsReceipt, claims)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await purchasing_svc.serialize_grn(db, g) for g in rows])


@api.post("/purchasing/grn")
@idempotent("/purchasing/grn")
async def create_grn(
    payload: GrnCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    grn = await purchasing_svc.create_grn(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        purchase_order_id=payload.purchase_order_id,
        warehouse_id=payload.warehouse_id,
        notes=payload.notes,
        items=[
            {
                **i.model_dump(),
                "manufacturing_date": reports_svc.parse_date(i.manufacturing_date),
                "expiry_date": reports_svc.parse_date(i.expiry_date),
            }
            for i in payload.items
        ],
    )
    await webhooks_svc.emit_event(
        db,
        tenant_id=claims["tenant_id"],
        event="purchase.grn.received",
        data={
            "grn_id": grn.id,
            "grn_number": grn.grn_number,
            "purchase_order_id": grn.purchase_order_id,
            "supplier_id": grn.supplier_id,
            "warehouse_id": grn.warehouse_id,
            "status": grn.status,
        },
    )
    await db.commit()
    return env(await purchasing_svc.serialize_grn(db, grn), "GRN posted and stock updated")


@api.get("/purchasing/grn/{grn_id}")
async def get_grn(
    grn_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    grn = await purchasing_svc.get_grn(db, claims["tenant_id"], grn_id)
    assert_record_access(claims, grn.created_by)
    return env(await purchasing_svc.serialize_grn(db, grn))


@api.get("/purchasing/grn/{grn_id}/print")
async def print_grn(
    grn_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable GRN HTML or A4 PDF. Empty supplier email does not block."""
    from app.document_print import (
        build_grn_print,
        print_response,
        warehouse_store_name,
    )

    grn = await purchasing_svc.get_grn(db, claims["tenant_id"], grn_id)
    assert_record_access(claims, grn.created_by)
    data = await purchasing_svc.serialize_grn(db, grn)
    supplier = await purchasing_svc.get_supplier(db, claims["tenant_id"], grn.supplier_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    po_number = ""
    if grn.purchase_order_id:
        po = await db.get(m.PurchaseOrder, grn.purchase_order_id)
        if po and po.tenant_id == claims["tenant_id"]:
            po_number = po.po_number or ""
    payload = build_grn_print(
        data,
        tenant=tenant,
        supplier=supplier,
        po_number=po_number,
        store_name=await warehouse_store_name(
            db, tenant_id=claims["tenant_id"], warehouse_id=grn.warehouse_id
        ),
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"grn_{grn.grn_number or grn_id}.pdf",
    )


@api.post("/purchasing/grn/{grn_id}/send")
async def send_grn(
    grn_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email GRN. Optional Query `to` ∈ EmailStr; omit → supplier email; blank/invalid → 422."""
    from app import document_email as document_email_svc

    existing = await purchasing_svc.get_grn(db, claims["tenant_id"], grn_id)
    assert_record_access(claims, existing.created_by)
    grn, delivery = await document_email_svc.send_grn(
        db,
        tenant_id=claims["tenant_id"],
        grn_id=grn_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="grn_email",
        entity="goods_receipt",
        entity_id=grn.id,
        details=delivery,
    )
    await db.commit()
    data = await purchasing_svc.serialize_grn(db, grn)
    data["delivery"] = delivery
    note = (
        "Supplies received note emailed to"
        if (claims.get("industry") or "").strip().lower() == "hotel"
        else "Goods received note emailed to"
    )
    return env(data, f"{note} {delivery['to']}")


@api.get("/purchasing/returns")
async def list_purchase_returns(
    status: Annotated[ReturnReportStatusValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.reports import RETURN_REPORT_STATUSES

    stmt = (
        select(m.PurchaseReturn)
        .where(m.PurchaseReturn.tenant_id == claims["tenant_id"])
        .order_by(m.PurchaseReturn.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.PurchaseReturn, claims)
    # Schema ReturnReportStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in RETURN_REPORT_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid return status '{wanted}'. "
                    f"Allowed: {sorted(RETURN_REPORT_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.PurchaseReturn.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await purchasing_svc.serialize_purchase_return(db, r) for r in rows])


@api.post("/purchasing/returns")
@idempotent("/purchasing/returns")
async def create_purchase_return(
    payload: PurchaseReturnCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    ret = await purchasing_svc.create_purchase_return(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        goods_receipt_id=payload.goods_receipt_id,
        reason=payload.reason,
        notes=payload.notes,
        items=[i.model_dump() for i in payload.items],
    )
    await db.commit()
    return env(await purchasing_svc.serialize_purchase_return(db, ret), "Purchase return created as draft")


@api.get("/purchasing/returns/{return_id}")
async def get_purchase_return(
    return_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    ret = await purchasing_svc.get_purchase_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, ret.created_by)
    return env(await purchasing_svc.serialize_purchase_return(db, ret))


@api.get("/purchasing/returns/{return_id}/print")
async def print_purchase_return(
    return_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable purchase return / debit note HTML or A4 PDF."""
    from app.document_print import (
        build_purchase_return_print,
        print_response,
        warehouse_store_name,
    )

    ret = await purchasing_svc.get_purchase_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, ret.created_by)
    data = await purchasing_svc.serialize_purchase_return(db, ret)
    supplier = await purchasing_svc.get_supplier(db, claims["tenant_id"], ret.supplier_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    payload = build_purchase_return_print(
        data,
        tenant=tenant,
        supplier=supplier,
        store_name=await warehouse_store_name(
            db, tenant_id=claims["tenant_id"], warehouse_id=ret.warehouse_id
        ),
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"debit_note_{ret.debit_note_number or ret.return_number or return_id}.pdf",
    )


@api.post("/purchasing/returns/{return_id}/send")
async def send_purchase_return(
    return_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email purchase return / debit note. Optional Query `to` ∈ EmailStr; omit → supplier email."""
    from app import document_email as document_email_svc

    existing = await purchasing_svc.get_purchase_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, existing.created_by)
    ret, delivery = await document_email_svc.send_purchase_return(
        db,
        tenant_id=claims["tenant_id"],
        return_id=return_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="purchase_return_email",
        entity="purchase_return",
        entity_id=ret.id,
        details=delivery,
    )
    await db.commit()
    data = await purchasing_svc.serialize_purchase_return(db, ret)
    data["delivery"] = delivery
    return env(data, f"Debit note emailed to {delivery['to']}")


@api.post("/purchasing/returns/{return_id}/post")
@idempotent("/purchasing/returns/{id}/post")
async def post_purchase_return(
    return_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await purchasing_svc.get_purchase_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, existing.created_by)
    ret = await purchasing_svc.post_purchase_return(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], return_id=return_id
    )
    await db.commit()
    return env(
        await purchasing_svc.serialize_purchase_return(db, ret),
        "Return posted; stock/AP/journal updated",
    )


@api.post("/purchasing/returns/{return_id}/cancel")
async def cancel_purchase_return(
    return_id: UuidIdValue,
    payload: PurchaseReturnCancel,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await purchasing_svc.get_purchase_return(db, claims["tenant_id"], return_id)
    assert_record_access(claims, existing.created_by)
    ret = await purchasing_svc.cancel_purchase_return(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        return_id=return_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(
        await purchasing_svc.serialize_purchase_return(db, ret),
        "Draft purchase return cancelled",
    )


@api.get("/purchasing/invoices")
async def list_purchase_invoices(
    status: Annotated[PurchaseInvoiceStatusValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.purchasing import PI_MANAGE_STATUSES

    stmt = (
        select(m.PurchaseInvoice)
        .where(m.PurchaseInvoice.tenant_id == claims["tenant_id"])
        .order_by(m.PurchaseInvoice.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.PurchaseInvoice, claims)
    # Schema PurchaseInvoiceStatusValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in PI_MANAGE_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Invalid purchase invoice status '{wanted}'. "
                    f"Allowed: {sorted(PI_MANAGE_STATUSES)}"
                ),
            )
        else:
            stmt = stmt.where(m.PurchaseInvoice.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await purchasing_svc.serialize_purchase_invoice(db, r) for r in rows])


@api.post("/purchasing/invoices")
@idempotent("/purchasing/invoices")
async def create_purchase_invoice(
    payload: PurchaseInvoiceCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    inv = await purchasing_svc.create_purchase_invoice(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        supplier_id=payload.supplier_id,
        goods_receipt_id=payload.goods_receipt_id,
        purchase_order_id=payload.purchase_order_id,
        supplier_invoice_number=payload.supplier_invoice_number,
        discount_amount=payload.discount_amount,
        attachment_url=payload.attachment_url,
        notes=payload.notes,
        is_reverse_charge=bool(payload.is_reverse_charge),
        currency=payload.currency,
        exchange_rate=payload.exchange_rate,
        warehouse_id=payload.warehouse_id,
        store_id=payload.store_id,
        cost_centre_id=payload.cost_centre_id,
        items=[i.model_dump() for i in payload.items] if payload.items else None,
    )
    await db.commit()
    return env(await purchasing_svc.serialize_purchase_invoice(db, inv), "Purchase invoice drafted")


@api.get("/purchasing/invoices/{invoice_id}")
async def get_purchase_invoice(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    inv = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, inv.created_by)
    return env(await purchasing_svc.serialize_purchase_invoice(db, inv))


@api.get("/purchasing/invoices/{invoice_id}/print")
async def print_purchase_invoice(
    invoice_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable supplier bill HTML or A4 PDF. Empty supplier email does not block."""
    from app.document_print import (
        build_purchase_invoice_print,
        print_response,
        store_name_by_id,
        warehouse_store_name,
    )

    inv = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, inv.created_by)
    data = await purchasing_svc.serialize_purchase_invoice(db, inv)
    supplier = await purchasing_svc.get_supplier(db, claims["tenant_id"], inv.supplier_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    store_name = await store_name_by_id(
        db, tenant_id=claims["tenant_id"], store_id=getattr(inv, "store_id", None)
    )
    if not store_name:
        store_name = await warehouse_store_name(
            db, tenant_id=claims["tenant_id"], warehouse_id=getattr(inv, "warehouse_id", None)
        )
    payload = build_purchase_invoice_print(
        data, tenant=tenant, supplier=supplier, store_name=store_name
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"supplier_bill_{inv.invoice_number or invoice_id}.pdf",
    )


@api.post("/purchasing/invoices/{invoice_id}/send")
async def send_purchase_invoice(
    invoice_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email supplier bill. Optional Query `to` ∈ EmailStr; omit → supplier email; blank/invalid → 422."""
    from app import document_email as document_email_svc

    existing = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    inv, delivery = await document_email_svc.send_purchase_invoice(
        db,
        tenant_id=claims["tenant_id"],
        invoice_id=invoice_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="purchase_invoice_email",
        entity="purchase_invoice",
        entity_id=inv.id,
        details=delivery,
    )
    await db.commit()
    data = await purchasing_svc.serialize_purchase_invoice(db, inv)
    data["delivery"] = delivery
    return env(data, f"Supplier bill emailed to {delivery['to']}")


@api.patch("/purchasing/invoices/{invoice_id}")
async def patch_purchase_invoice(
    invoice_id: UuidIdValue,
    payload: PurchaseInvoiceUpdate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import purchase_ocr as purchase_ocr_svc

    existing = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    inv = await purchase_ocr_svc.update_purchase_invoice_draft(
        db,
        tenant_id=claims["tenant_id"],
        invoice_id=invoice_id,
        supplier_invoice_number=payload.supplier_invoice_number,
        notes=payload.notes,
        invoice_date=reports_svc.parse_date(payload.invoice_date),
        due_date=reports_svc.parse_date(payload.due_date),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="purchase_invoice_update",
        entity="purchase_invoice",
        entity_id=inv.id,
        details={"invoice_number": inv.invoice_number},
    )
    await db.commit()
    return env(await purchasing_svc.serialize_purchase_invoice(db, inv), "Purchase invoice updated")


@api.post("/purchasing/invoices/{invoice_id}/ocr-suggest")
async def purchase_invoice_ocr_suggest(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import purchase_ocr as purchase_ocr_svc

    existing = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    result = await purchase_ocr_svc.suggest_for_purchase_invoice(
        db, tenant_id=claims["tenant_id"], invoice_id=invoice_id
    )
    return env(result, "OCR suggestions ready — review before applying")


@api.post("/purchasing/invoices/{invoice_id}/approve")
@idempotent("/purchasing/invoices/{id}/approve")
async def approve_purchase_invoice(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    inv = await purchasing_svc.approve_purchase_invoice(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], invoice_id=invoice_id
    )
    await db.commit()
    return env(await purchasing_svc.serialize_purchase_invoice(db, inv), "Purchase invoice approved")


@api.post("/purchasing/invoices/{invoice_id}/cancel")
async def cancel_purchase_invoice(
    invoice_id: UuidIdValue,
    payload: PurchaseInvoiceCancel,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, existing.created_by)
    inv = await purchasing_svc.cancel_purchase_invoice(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        invoice_id=invoice_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await purchasing_svc.serialize_purchase_invoice(db, inv), "Purchase invoice cancelled")


@api.post("/purchasing/invoices/{invoice_id}/attachment")
async def upload_purchase_invoice_attachment(
    invoice_id: UuidIdValue,
    file: UploadFile = File(...),
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    inv = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, inv.created_by)
    stored = await storage_svc.save_upload(
        tenant_id=claims["tenant_id"],
        category="purchase_invoices",
        upload=file,
        allowed_types=storage_svc.ATTACHMENT_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_ATTACHMENT_BYTES),
    )
    if inv.attachment_url:
        storage_svc.delete_key(inv.attachment_url, tenant_id=claims["tenant_id"])
    inv.attachment_url = stored.key
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="invoice_attachment_upload",
        entity="purchase_invoice",
        entity_id=inv.id,
        details={"key": stored.key, "size": stored.size, "content_type": stored.content_type},
    )
    await db.commit()
    data = await purchasing_svc.serialize_purchase_invoice(db, inv)
    data["uploaded"] = {
        "key": stored.key,
        "size": stored.size,
        "content_type": stored.content_type,
        "filename": stored.original_filename,
    }
    return env(data, "Attachment uploaded")


@api.get("/purchasing/invoices/{invoice_id}/attachment")
async def download_purchase_invoice_attachment(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "read")),
    db: AsyncSession = Depends(get_db),
):
    inv = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, inv.created_by)
    if not inv.attachment_url:
        raise HTTPException(status_code=404, detail="No attachment uploaded")
    # External URLs (legacy client-supplied) are not served from local media
    if "://" in inv.attachment_url:
        raise HTTPException(
            status_code=400,
            detail="Attachment is an external URL; open attachment_url directly",
        )
    return storage_svc.media_response(
        inv.attachment_url, tenant_id=claims["tenant_id"], as_attachment=True
    )


@api.delete("/purchasing/invoices/{invoice_id}/attachment")
async def delete_purchase_invoice_attachment(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    inv = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    assert_record_access(claims, inv.created_by)
    if not inv.attachment_url:
        raise HTTPException(status_code=404, detail="No attachment uploaded")
    storage_svc.delete_key(inv.attachment_url, tenant_id=claims["tenant_id"])
    inv.attachment_url = None
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="purchasing",
        action="invoice_attachment_delete",
        entity="purchase_invoice",
        entity_id=inv.id,
    )
    await db.commit()
    return env(await purchasing_svc.serialize_purchase_invoice(db, inv), "Attachment removed")


@api.get("/pos/stores")
async def pos_stores(
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """Active stores available for POS shift open (cashiers may lack stores:read)."""
    from app import store_access as store_access_svc

    rows = (
        await db.execute(
            select(m.Store)
            .where(
                m.Store.tenant_id == claims["tenant_id"],
                m.Store.is_active == True,  # noqa: E712
            )
            .order_by(m.Store.name.asc())
        )
    ).scalars().all()
    rows = await store_access_svc.filter_stores_for_user(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], stores=list(rows)
    )
    return env(
        [
            {
                "id": s.id,
                "name": s.name,
                "code": s.code,
                "address": s.address,
                "phone": s.phone,
            }
            for s in rows
        ]
    )


@api.get("/pos/offline-policy")
async def pos_offline_policy(
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """Configurable offline POS window + honest workflow limitations. Not Offline Complete."""
    from app import offline_pos as offline_pos_svc
    from app import tenants as tenants_svc

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    data = offline_pos_svc.policy_payload(tenant)
    data["store_ids"] = claims.get("store_ids")
    data["store_scope"] = claims.get("store_scope") or "all"
    data["branch_id"] = claims.get("branch_id")
    return env(data)


@api.post("/pos/offline/authorize")
async def pos_offline_authorize(
    payload: PosOfflineAuthorize,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    """Online revalidation → server-issued, device-bound offline grant and stock slice."""
    from app import offline_pos as offline_pos_svc

    grant, allocations = await offline_pos_svc.issue_grant(
        db,
        claims=claims,
        device_id=payload.device_id,
        store_id=payload.store_id,
        pending_items=payload.pending_items,
        allocation_pct=payload.allocation_pct,
        label=payload.label,
        app_version=payload.app_version,
        pending_queue_count=payload.pending_queue_count,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="pos",
        action="offline_grant_issued",
        entity="offline_grant",
        entity_id=grant.id,
        details={
            "device_id": payload.device_id,
            "store_id": payload.store_id,
            "valid_until": grant.valid_until.isoformat(),
            "allocation_products": len(allocations),
        },
    )
    await db.commit()
    return env(offline_pos_svc.serialize_grant(grant, allocations), "Offline access revalidated")


@api.post("/pos/offline/status")
async def pos_offline_status(
    payload: PosOfflineStatusQuery,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """Grant expiry, allocation remaining, other devices' pending count, and conflict resolutions."""
    from app import offline_pos as offline_pos_svc

    data = await offline_pos_svc.device_status(
        db,
        claims=claims,
        device_id=payload.device_id,
        client_request_ids=list(payload.client_request_ids or []),
    )
    return env(data)


@api.get("/pos/offline/catalog")
async def pos_offline_catalog(
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    """Store-scoped catalogue + permitted customers for the encrypted device cache."""
    from app import offline_pos as offline_pos_svc

    data = await offline_pos_svc.offline_catalog(db, claims=claims, store_id=store_id)
    await db.commit()
    return env(data)


@api.post("/pos/offline/release")
async def pos_offline_release(
    payload: PosOfflineStatusQuery,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    """Return this device's unsold stock slice (sign-out / end of shift). Queued sales stay valid."""
    from app import offline_pos as offline_pos_svc

    released = await offline_pos_svc.release_device(
        db, tenant_id=claims["tenant_id"], device_id=payload.device_id, reason="released"
    )
    await db.commit()
    return env({"device_id": payload.device_id, "grants_released": released})


@api.get("/pos/offline/conflicts")
async def pos_offline_conflicts(
    device_id: Annotated[str | None, Query(max_length=64)] = None,
    include_resolved: bool = False,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """Offline sales needing attention. Managers (pos:approve) see their stores; cashiers their own."""
    from app import offline_pos as offline_pos_svc

    rows = await offline_pos_svc.list_events(
        db, claims=claims, device_id=device_id, open_only=not include_resolved
    )
    return env([offline_pos_svc.serialize_event(r) for r in rows])


@api.post("/pos/offline/conflicts/{event_id}/resolve")
async def pos_offline_resolve(
    event_id: UuidIdValue,
    payload: PosOfflineResolve,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """Approve or dismiss a conflicted offline sale. The record is kept either way."""
    from app import offline_pos as offline_pos_svc

    row = await offline_pos_svc.resolve_event(
        db, claims=claims, event_id=event_id, action=payload.action, note=payload.note
    )
    await db.commit()
    return env(offline_pos_svc.serialize_event(row), "Resolution recorded")


@api.post("/pos/offline/devices/{device_id}/block")
async def pos_offline_block_device(
    device_id: str,
    payload: PosOfflineDeviceBlock,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """Block or unblock a device from offline selling; blocking revokes its grant (pos:approve)."""
    from app import offline_pos as offline_pos_svc
    from app import store_access as store_access_svc

    if not offline_pos_svc.claims_can(claims, "pos", "approve"):
        raise HTTPException(status_code=403, detail="Missing permission: pos:approve")
    existing = (
        await db.execute(
            select(m.PosDevice).where(
                m.PosDevice.tenant_id == claims["tenant_id"],
                m.PosDevice.device_id == device_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.store_id:
        await store_access_svc.assert_store_access(
            db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=existing.store_id
        )
    row = await offline_pos_svc.set_device_blocked(
        db, tenant_id=claims["tenant_id"], device_id=device_id, blocked=payload.blocked
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="pos",
        action="offline_device_blocked" if payload.blocked else "offline_device_unblocked",
        entity="pos_device",
        entity_id=row.id,
        details={"device_id": device_id},
    )
    await db.commit()
    return env(_serialize_pos_device(row))


@api.get("/pos/offline/provisional")
async def pos_offline_provisional(
    claims=Depends(require_permission("dashboard", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Whether any device still holds unsynced offline sales (reports/stock are provisional)."""
    from app import offline_pos as offline_pos_svc
    from app import store_access as store_access_svc

    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    data = await offline_pos_svc.store_pending_summary(
        db, tenant_id=claims["tenant_id"], store_ids=allowed
    )
    return env(data)


@api.post("/pos/sessions/open")
async def pos_open_session(
    payload: PosSessionOpen,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    from app.industry_dashboard import assert_pos_for_industry

    assert_pos_for_industry(claims)
    from app import store_access as store_access_svc

    store_id = await store_access_svc.resolve_requested_store_id(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        client_store_id=payload.store_id,
    )
    try:
        session = await pos_svc.open_session(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            store_id=store_id,
            opening_cash=payload.opening_cash,
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await pos_svc.get_open_session_for_user(
            db, claims["tenant_id"], claims["sub"]
        )
        if existing:
            requested = float(payload.opening_cash or 0)
            if requested > 0:
                try:
                    existing = await pos_svc.set_opening_cash(
                        db,
                        tenant_id=claims["tenant_id"],
                        session_id=existing.id,
                        opening_cash=requested,
                    )
                    await db.commit()
                    return env(
                        await pos_svc.serialize_session(db, existing),
                        "Opening cash updated",
                    )
                except HTTPException:
                    await db.rollback()
                    existing = await pos_svc.get_open_session_for_user(
                        db, claims["tenant_id"], claims["sub"]
                    )
            return env(
                await pos_svc.serialize_session(db, existing),
                "POS shift already open",
            )
        raise
    return env(await pos_svc.serialize_session(db, session), "POS shift opened")


@api.get("/pos/sessions/current")
async def pos_current_session(
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    session = await pos_svc.get_open_session_for_user(db, claims["tenant_id"], claims["sub"])
    if not session:
        return env(None, "No open POS shift")
    return env(await pos_svc.serialize_session(db, session))


@api.get("/pos/sessions")
async def pos_list_sessions(
    status: Annotated[PosSessionStatusFilterValue | None, Query()] = None,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    # Schema PosSessionStatusFilterValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all). Runtime statuses: open|closed.
    stmt = (
        select(m.PosSession)
        .where(m.PosSession.tenant_id == claims["tenant_id"])
        .order_by(m.PosSession.opened_at.desc())
        .limit(50)
    )
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in {"open", "closed"}:
            raise HTTPException(
                status_code=422,
                detail="status must be open or closed",
            )
        else:
            stmt = stmt.where(m.PosSession.status == wanted)
    role = (claims.get("role") or "").strip().lower()
    if role == "cashier":
        stmt = stmt.where(m.PosSession.user_id == claims["sub"])
    else:
        from app import store_access as store_access_svc

        allowed = await store_access_svc.assigned_store_ids(
            db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
        )
        if allowed is not None:
            stmt = stmt.where(
                (m.PosSession.user_id == claims["sub"])
                | (m.PosSession.store_id.in_(allowed))
            )
    rows = (await db.execute(stmt)).scalars().all()
    from app import store_access as store_access_svc

    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    if allowed is not None:
        allow = set(allowed)
        rows = [s for s in rows if not s.store_id or s.store_id in allow]
    return env([await pos_svc.serialize_session(db, s) for s in rows])


@api.post("/pos/sessions/{session_id}/close")
async def pos_close_session(
    session_id: UuidIdValue,
    payload: PosSessionClose,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    session = await pos_svc.get_session(db, claims["tenant_id"], session_id)
    pos_svc.assert_can_operate_session(session, claims)
    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=session.store_id,
    )
    session = await pos_svc.close_session(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        session_id=session_id,
        actual_cash=payload.counted_cash(),
        notes=payload.notes,
    )
    await db.commit()
    return env(await pos_svc.serialize_session(db, session), "POS shift closed")


@api.patch("/pos/sessions/{session_id}/opening-cash")
async def pos_set_opening_cash(
    session_id: UuidIdValue,
    payload: PosSessionOpeningCash,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    session = await pos_svc.get_session(db, claims["tenant_id"], session_id)
    pos_svc.assert_can_operate_session(session, claims)
    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=session.store_id,
    )
    session = await pos_svc.set_opening_cash(
        db,
        tenant_id=claims["tenant_id"],
        session_id=session_id,
        opening_cash=payload.opening_cash,
    )
    await db.commit()
    return env(await pos_svc.serialize_session(db, session), "Opening cash updated")


@api.get("/pos/sessions/{session_id}/drawer")
async def pos_session_drawer(
    session_id: UuidIdValue,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_drawer as cash_drawer_svc
    from app import store_access as store_access_svc

    session = await pos_svc.get_session(db, claims["tenant_id"], session_id)
    pos_svc.assert_can_operate_session(session, claims)
    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=session.store_id,
    )
    summary = await pos_svc.drawer_summary(session)
    cfg = await cash_drawer_svc.resolve_config(
        db, tenant_id=claims["tenant_id"], store_id=session.store_id
    )
    return env({**summary, "hardware": cfg, "kick_base64": cash_drawer_svc.kick_base64()})


@api.post("/pos/sessions/{session_id}/drawer/open")
async def pos_open_cash_drawer(
    session_id: UuidIdValue,
    payload: PosDrawerOpen,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_drawer as cash_drawer_svc
    from app import store_access as store_access_svc

    session = await pos_svc.get_session(db, claims["tenant_id"], session_id)
    if session.status != "open":
        raise HTTPException(status_code=400, detail="POS session is not open")
    pos_svc.assert_can_operate_session(session, claims)
    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=session.store_id,
    )
    result = await cash_drawer_svc.open_drawer(
        db,
        tenant_id=claims["tenant_id"],
        store_id=session.store_id,
        reason=payload.reason,
        user_id=claims.get("sub"),
        require_specific_reason=True,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="pos",
        action="drawer_open",
        entity="pos_session",
        entity_id=session.id,
        details={"reason": result.get("reason") or payload.reason, "result": result},
    )
    await db.commit()
    return env(result, result.get("message") or "Drawer command issued")


@api.get("/pos/sessions/{session_id}/movements")
async def pos_list_cash_movements(
    session_id: UuidIdValue,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    session = await pos_svc.get_session(db, claims["tenant_id"], session_id)
    pos_svc.assert_can_operate_session(session, claims)
    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=session.store_id,
    )
    return env(await pos_svc.list_cash_movements(db, session))


@api.post("/pos/sessions/{session_id}/movements")
async def pos_record_cash_movement(
    session_id: UuidIdValue,
    payload: PosCashMovementCreate,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    session = await pos_svc.get_session(db, claims["tenant_id"], session_id)
    pos_svc.assert_can_operate_session(session, claims)
    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=session.store_id,
    )
    row = await pos_svc.record_cash_movement(
        db,
        session=session,
        user_id=claims["sub"],
        movement_type=payload.movement_type,
        amount=payload.amount,
        reason=payload.reason,
    )
    await db.commit()
    return env(
        {
            "movement": pos_svc.serialize_cash_movement(row),
            "session": await pos_svc.serialize_session(db, session),
        },
        "Cash movement recorded",
    )


@api.get("/pos/sessions/{session_id}/report")
async def pos_session_report(
    session_id: UuidIdValue,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    session = await pos_svc.get_session(db, claims["tenant_id"], session_id)
    pos_svc.assert_can_operate_session(session, claims)
    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=session.store_id,
    )
    return env(await pos_svc.shift_report(db, session))


@api.get("/pos/settings")
async def pos_settings(
    store_id: UuidIdValue | None = None,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import numbering_settings, resolve_pos_company_id

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    company_id = await resolve_pos_company_id(db, claims["tenant_id"], store_id)
    from app.printers import pos_show_receipt_email_sms

    return env(
        {
            "pos_sale_numbering": numbering_settings(
                tenant, "pos_sale", company_id=company_id
            ),
            "pos_session_numbering": numbering_settings(tenant, "pos_session"),
            "show_receipt_email_sms": pos_show_receipt_email_sms(tenant),
        }
    )


@api.patch("/pos/settings")
async def update_pos_settings(
    payload: PosSettingsUpdate,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    _ = payload
    raise HTTPException(
        status_code=400,
        detail="POS and shift numbers are allocated by the server and cannot be set from the client",
    )


def _serialize_pos_device(row: m.PosDevice) -> dict:
    return {
        "id": row.id,
        "device_id": row.device_id,
        "label": row.label,
        "store_id": row.store_id,
        "user_id": row.user_id,
        "app_version": row.app_version,
        "user_agent": row.user_agent,
        "pending_queue_count": int(row.pending_queue_count or 0),
        "offline_blocked": bool(getattr(row, "offline_blocked", False)),
        "selling_online": bool(row.selling_online) if row.selling_online is not None else True,
        "offline_since": row.offline_since.isoformat() + "Z" if row.offline_since else None,
        "last_seen_at": row.last_seen_at.isoformat() + "Z" if row.last_seen_at else None,
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
        "updated_at": row.updated_at.isoformat() + "Z" if row.updated_at else None,
    }


@api.post("/pos/devices/heartbeat")
async def pos_device_heartbeat(
    payload: PosDeviceHeartbeat,
    request: Request,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    """Upsert POS terminal last-seen (application monitoring only; not MDM)."""
    from app import store_access as store_access_svc

    from app.cashier_presence import note_selling_state

    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=payload.store_id,
    )
    now = datetime.utcnow()
    selling_online = True if payload.selling_online is None else bool(payload.selling_online)
    row = (
        await db.execute(
            select(m.PosDevice).where(
                m.PosDevice.tenant_id == claims["tenant_id"],
                m.PosDevice.device_id == payload.device_id,
            )
        )
    ).scalar_one_or_none()
    ua = (request.headers.get("user-agent") or "")[:300] or None
    created = False
    if row is None:
        created = True
        row = m.PosDevice(
            tenant_id=claims["tenant_id"],
            device_id=payload.device_id,
            label=(payload.label or None),
            store_id=payload.store_id,
            user_id=claims.get("sub"),
            app_version=payload.app_version,
            user_agent=ua,
            pending_queue_count=payload.pending_queue_count,
            created_at=now,
        )
        note_selling_state(row, selling_online=selling_online, now=now)
        db.add(row)
        try:
            await db.flush()
        except IntegrityError:
            # Two check-ins from a freshly opened till raced on the first insert;
            # the other one created the row, so update it instead of failing.
            await db.rollback()
            row = (
                await db.execute(
                    select(m.PosDevice).where(
                        m.PosDevice.tenant_id == claims["tenant_id"],
                        m.PosDevice.device_id == payload.device_id,
                    )
                )
            ).scalar_one()
            created = False
    if not created:
        row.label = payload.label if payload.label is not None else row.label
        if payload.store_id is not None:
            row.store_id = payload.store_id
        row.user_id = claims.get("sub") or row.user_id
        if payload.app_version is not None:
            row.app_version = payload.app_version
        row.user_agent = ua or row.user_agent
        row.pending_queue_count = payload.pending_queue_count
        note_selling_state(row, selling_online=selling_online, now=now)
    await db.commit()
    await db.refresh(row)
    return env(_serialize_pos_device(row), "Device heartbeat recorded")


@api.get("/pos/devices")
async def list_pos_devices(
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """List POS terminals by last-seen (managers/admins with pos:read)."""
    from app import store_access as store_access_svc

    stmt = (
        select(m.PosDevice)
        .where(m.PosDevice.tenant_id == claims["tenant_id"])
        .order_by(m.PosDevice.last_seen_at.desc())
        .limit(200)
    )
    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    if allowed is not None:
        stmt = stmt.where(m.PosDevice.store_id.in_(allowed))
    rows = (await db.execute(stmt)).scalars().all()
    return env([_serialize_pos_device(r) for r in rows])


@api.post("/pos/sales")
async def pos_sale(
    payload: PosSaleCreate,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    def sale_totals(tx):
        return {
            "subtotal": money_json(tx.subtotal),
            "tax": money_json(tx.tax),
            "total": money_json(tx.total),
        }

    offline_sync = bool(payload.offline_sync or payload.offline_created_at)
    if not offline_sync:
        return await _pos_sale_impl(payload, claims, db, sale_totals=sale_totals)
    from app import offline_pos as offline_pos_svc

    try:
        return await _pos_sale_impl(payload, claims, db, sale_totals=sale_totals)
    except HTTPException as exc:
        # Any rejection of a queued sale is kept as a visible conflict with the full
        # request, so an authorised user can resolve it. The device keeps its copy too.
        await db.rollback()
        store_id = None
        if payload.session_id:
            sess = await db.get(m.PosSession, payload.session_id)
            if sess is not None and sess.tenant_id == claims["tenant_id"]:
                store_id = sess.store_id
        event = await offline_pos_svc.record_sync_failure(
            db,
            claims=claims,
            request=payload.model_dump(mode="json"),
            exc=exc,
            store_id=store_id,
        )
        await db.commit()
        raise offline_pos_svc.exception_with_event(exc, event) from None


async def _pos_sale_impl(payload: PosSaleCreate, claims: dict, db: AsyncSession, sale_totals=None):
    client_request_id = (payload.client_request_id or "").strip() or None
    if not client_request_id:
        return await _pos_sale_impl_body(payload, claims, db, sale_totals=sale_totals)
    async with _pos_replay_lock(claims["tenant_id"], client_request_id):
        return await _pos_sale_impl_body(payload, claims, db, sale_totals=sale_totals)


async def _pos_sale_impl_body(payload: PosSaleCreate, claims: dict, db: AsyncSession, sale_totals=None):
    from app.industry_dashboard import assert_pos_for_industry

    assert_pos_for_industry(claims)
    # Same client_request_id returns the original sale only when the commercial
    # request matches. Different contents are rejected. Never a second sale.
    client_request_id = (payload.client_request_id or "").strip() or None
    request_fingerprint = _sale_request_fingerprint(payload) if client_request_id else None
    if client_request_id:
        existing = await _find_existing_pos_sale(db, claims["tenant_id"], client_request_id)
        if existing:
            _assert_sale_replay(existing, payload)
            return env(
                {
                    "id": existing.id,
                    "reference": existing.reference,
                    "total": money_json(existing.total or 0),
                    "status": existing.status,
                    "idempotent_replay": True,
                    "client_request_id": client_request_id,
                },
                "POS sale already recorded",
            )

    items = [i.model_dump() for i in payload.items]
    cashier_row = await db.get(m.User, claims.get("sub"))
    started_by_id = None
    if payload.started_by_user_id and payload.started_by_user_id != claims.get("sub"):
        starter = await db.get(m.User, payload.started_by_user_id)
        if starter is None or starter.tenant_id != claims["tenant_id"]:
            raise HTTPException(status_code=422, detail="The cashier who started this sale was not found")
        started_by_id = starter.id
    offline_sync = bool(payload.offline_sync or payload.offline_created_at)
    offline_grant = None
    resolution = None
    original_session_id = None
    if offline_sync:
        from app import offline_pos as offline_pos_svc
        from app import tenants as tenants_svc

        offline_created = offline_pos_svc.parse_offline_created_at(payload.offline_created_at)
        resolution = await offline_pos_svc.load_resolution(
            db,
            tenant_id=claims["tenant_id"],
            client_request_id=client_request_id,
            event_id=payload.resolution_event_id,
        )
        approved = resolution.resolution if resolution is not None else None
        session, original_session_id = await offline_pos_svc.resolve_sync_session(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            session_id=payload.session_id,
        )
        offline_grant = await offline_pos_svc.validate_sale_grant(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            device_id=payload.device_id,
            grant_id=payload.offline_grant_id,
            offline_created_at=offline_created,
            window_approved=approved == "approve_outside_window",
        )
        if approved == "approve_server_price":
            for item in items:
                item.pop("unit_price", None)
        tenant_row = await tenants_svc.get_tenant(db, claims["tenant_id"])
        await offline_pos_svc.preflight_offline_sale(
            db,
            tenant=tenant_row,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            store_id=session.store_id,
            items=items,
            customer_id=payload.party_id,
            offline_created_at=offline_created,
            device_id=payload.device_id,
            client_request_id=client_request_id,
            accept_server_price=approved == "approve_server_price",
        )
        if offline_grant is not None:
            await offline_pos_svc.check_grant_allocation(
                db,
                grant=offline_grant,
                qty_by_product=offline_pos_svc.qty_by_product(items),
                override_requested=bool(payload.allocation_override),
                override_approved=approved == "approve_allocation_override",
            )
    else:
        session = await pos_svc.require_open_session(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            session_id=payload.session_id,
        )
    from app.tax import resolve_product_tax
    from app.catalog import resolve_sale_line
    from app.sale_discounts import resolve_discount

    subtotal = 0.0
    tax_total = 0.0
    line_discounts = 0.0
    priced_items = []
    # Shop offers. A sale rung offline was charged without them, so it is booked as charged.
    offer_savings: dict[int, tuple[float, str]] = {}
    from app import packages as industry_rules

    if not offline_sync and industry_rules.canonicalize_industry(claims.get("industry")) == "retail":
        from app import retail_offers as offers_svc

        offer_savings = await offers_svc.sale_savings(db, claims["tenant_id"], items, customer_id=payload.party_id)
    for item_index, item in enumerate(items):
        product, variant, unit_price = await resolve_sale_line(
            db,
            claims["tenant_id"],
            item,
            customer_id=payload.party_id,
        )
        spec = await resolve_product_tax(db, claims["tenant_id"], product)
        gross_before_discount = money_json(round(
            money_json(item["quantity"]) * money_json(unit_price), 2
        ))
        line_discount = money_json(round(money_json(item.get("discount") or 0), 2))
        line_discount, line_disc_type, line_disc_pct = resolve_discount(
            base_amount=gross_before_discount,
            discount=line_discount,
            discount_type=item.get("discount_type") or "fixed",
            discount_percent=item.get("discount_percent") or 0,
            label="Line discount",
        )
        offer_name = None
        if line_discount <= 0 and item_index in offer_savings:
            saving, offer_name = offer_savings[item_index]
            line_discount = money_json(min(saving, gross_before_discount))
            line_disc_type = "fixed"
            line_disc_pct = 0
        if line_discount <= 0:
            try:
                from app import fmcg as fmcg_svc
                from app import packages as packages_svc
                from app import tenants as tenants_svc

                tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
                if packages_svc.module_allowed(tenant, "fmcg"):
                    scheme_disc, _meta = await fmcg_svc.best_line_scheme_discount(
                        db,
                        tenant_id=claims["tenant_id"],
                        product_id=product.id,
                        line_qty=float(item["quantity"]),
                        line_amount=float(gross_before_discount),
                    )
                    if scheme_disc > 0:
                        line_discount = money_json(min(scheme_disc, gross_before_discount))
                        line_disc_type = "fixed"
                        line_disc_pct = 0
            except Exception:
                pass
        taxable_base = money_json(round(gross_before_discount - line_discount, 2))
        line_sub, line_tax, line_gross = spec.compute_amounts(taxable_base)
        subtotal += line_sub
        line_discounts += line_discount
        if not spec.is_reverse_charge:
            tax_total += line_tax
        priced_items.append(
            {
                **item,
                "variant_id": variant.id if variant else item.get("variant_id"),
                "name": variant.name if variant else product.name,
                "sku": variant.sku if variant else product.sku,
                "unit_price": unit_price,
                "discount": line_discount,
                "discount_type": line_disc_type,
                "discount_percent": line_disc_pct,
                **({"offer": offer_name} if offer_name else {}),
                "tax_rate": spec.rate_pct,
                "tax_supply_class": spec.supply_class,
                "line_subtotal": line_sub,
                "line_tax": 0.0 if spec.is_reverse_charge else line_tax,
                "line_total": line_gross,
                "is_reverse_charge": spec.is_reverse_charge,
            }
        )
    header_base = money_json(round(subtotal + tax_total, 2))
    coupon_meta = None
    if payload.coupon_code and str(payload.coupon_code).strip():
        from app import coupons as coupons_svc

        cat_ids = []
        for item in priced_items:
            prod = await db.get(m.Product, item.get("product_id"))
            if prod and prod.category_id:
                cat_ids.append(prod.category_id)
        coupon_meta = await coupons_svc.apply_coupon(
            db,
            tenant_id=claims["tenant_id"],
            code=payload.coupon_code,
            header_base=header_base,
            product_ids=[i.get("product_id") for i in priced_items],
            category_ids=cat_ids,
            customer_id=payload.party_id,
        )
        cart_discount, cart_disc_type, cart_disc_pct = (
            coupon_meta["discount_amount"],
            coupon_meta["discount_type"],
            coupon_meta["discount_percent"],
        )
    else:
        cart_discount = money_json(round(money_json(payload.discount_amount or 0), 2))
        cart_discount, cart_disc_type, cart_disc_pct = resolve_discount(
            base_amount=header_base,
            discount=cart_discount,
            discount_type=payload.discount_type,
            discount_percent=payload.discount_percent or 0,
            label="Cart discount",
        )
    total = money_json(round(subtotal + tax_total - cart_discount, 2))

    payments = pos_svc.resolve_sale_payments(
        total=total,
        payment_method=payload.payment_method,
        payments=[p.model_dump() for p in payload.payments] if payload.payments else None,
    )
    if offline_sync:
        offline_pos_svc.assert_offline_tenders(payments)
    from app import loyalty_gift as loyalty_gift_svc

    await loyalty_gift_svc.settle_pos_tenders(
        db,
        tenant_id=claims["tenant_id"],
        party_id=payload.party_id,
        payments=payments,
    )
    payment_method = pos_svc.primary_payment_method(payments)
    credit_amount = pos_svc.credit_portion(payments)
    settlement = pos_svc.sale_settlement(total=total, payments=payments)
    if credit_amount > 0:
        from app.rbac import has_permission

        role = claims.get("role", "")
        perms = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
        if not has_permission(role, "credit", "write", overrides=perms):
            raise HTTPException(status_code=403, detail="Missing permission: credit:write")
    if credit_amount > 0 and not payload.party_id:
        raise HTTPException(
            status_code=400,
            detail="Select a customer for credit sales",
        )
    credit_override = bool(payload.override_credit_limit)
    credit_override_allowed = None
    credit_override_reason = payload.override_reason
    if resolution is not None and resolution.resolution == "approve_credit_override":
        credit_override = True
        credit_override_allowed = True
        credit_override_reason = resolution.resolution_note

    party = None
    # OpenAPI PosCustomerNameValue → 422; service defense-in-depth → 400.
    from app.honesty import optional_honest_narrative

    customer_name = optional_honest_narrative(
        payload.customer_name, label="POS customer name", max_length=180
    )
    if payload.party_id:
        from app.sales import require_active_customer

        await lock_row(db, m.Party, payload.party_id, claims["tenant_id"])
        party = await require_active_customer(db, claims["tenant_id"], payload.party_id)
        customer_name = party.name

    pos_override_info = None
    if party is not None and credit_amount > 0:
        from app.credit import claims_may_override_credit, enforce_customer_credit_limit

        pos_override_info = enforce_customer_credit_limit(
            party,
            amount=money_json(credit_amount),
            override=credit_override,
            override_allowed=(
                credit_override_allowed
                if credit_override_allowed is not None
                else claims_may_override_credit(claims)
            ),
            override_reason=credit_override_reason,
            extra={"source": "pos_sale"},
        )

    ref = await pos_svc.next_pos_sale_number(
        db,
        claims["tenant_id"],
        company_id=await pos_svc.resolve_pos_company_id(
            db, claims["tenant_id"], session.store_id
        ),
    )
    body = payload.model_dump()
    body.pop("items", None)
    body.pop("session_id", None)
    body.pop("payment_method", None)
    body.pop("payments", None)
    body.pop("customer_name", None)
    body.pop("discount_amount", None)
    body.pop("discount_type", None)
    body.pop("discount_percent", None)
    body.pop("coupon_code", None)
    body.pop("override_credit_limit", None)
    body.pop("override_reason", None)
    body.pop("client_request_id", None)
    body.pop("device_id", None)
    body.pop("offline_created_at", None)
    body.pop("offline_sync", None)
    body.pop("offline_grant_id", None)
    body.pop("resolution_event_id", None)
    body.pop("allocation_override", None)
    body.pop("local_receipt_number", None)
    body.pop("prescription_id", None)

    from app.trade import assert_channel_allowed, default_sales_channel

    pos_channel = assert_channel_allowed(
        claims.get("industry"),
        default_sales_channel(claims.get("industry"), source="pos"),
        source="pos",
    )
    body["payload"] = {
        "items": priced_items,
        "payment_method": payment_method,
        "payments": payments,
        "session_id": session.id,
        "customer_name": customer_name,
        "discount_amount": cart_discount,
        "discount_type": cart_disc_type,
        "discount_percent": cart_disc_pct,
        "line_discounts": money_json(round(line_discounts, 2)),
        "client_request_id": client_request_id,
        "coupon_code": (coupon_meta or {}).get("code"),
        "coupon_id": (coupon_meta or {}).get("coupon_id"),
        "offline_sync": bool(offline_sync),
        "offline_created_at": str(payload.offline_created_at) if payload.offline_created_at else None,
        "offline_grant_id": offline_grant.id if offline_grant is not None else None,
        "offline_legacy_no_grant": bool(offline_sync and offline_grant is None),
        "offline_resolution": resolution.resolution if resolution is not None else None,
        "offline_resolution_event_id": resolution.id if resolution is not None else None,
        "local_receipt_number": payload.local_receipt_number,
        "original_session_id": original_session_id,
        "device_id": payload.device_id or claims.get("pos_device_id"),
        "request_fingerprint": request_fingerprint,
        "cashier_user_id": claims.get("sub"),
        "cashier_name": cashier_row.full_name if cashier_row is not None else None,
        "cash_tendered": None if payload.cash_tendered is None else money_json(payload.cash_tendered),
        "pos_operator_session_id": claims.get("pos_operator_session_id"),
        # Set when this cashier took over a sale another cashier had started.
        "started_by_user_id": started_by_id,
        "paid_amount": settlement["paid_amount"],
        "credit_amount": settlement["credit_amount"],
        "balance_due": settlement["balance_due"],
        "payment_status": settlement["payment_status"],
        "prescription_id": payload.prescription_id,
        "sales_channel": pos_channel,
    }
    if payload.cost_centre_id:
        from app import cost_centres as cc_svc

        await cc_svc.require_active(db, claims["tenant_id"], payload.cost_centre_id)
        body["payload"]["cost_centre_id"] = payload.cost_centre_id
    tx = m.Transaction(
        tenant_id=claims["tenant_id"],
        tx_type="pos_sale",
        reference=ref,
        party_id=payload.party_id,
        session_id=session.id,
        client_request_id=client_request_id,
        subtotal=money_json(round(subtotal, 2)),
        tax=money_json(round(tax_total, 2)),
        total=money_json(total),
        # Schema Literal["completed"] already rejects blank/unknown with 422.
        status=payload.status,
        payload=body["payload"],
    )
    from app import pos_extras as pos_extras_svc
    from app import till_payments as till_payments_svc

    # Serial-tracked goods leave stock unit by unit, by serial number.
    for item in payload.items:
        sold = await db.get(m.Product, item.product_id)
        if sold is not None and getattr(sold, "tracks_serials", False):
            await pos_extras_svc.sell_serials(
                db,
                tenant_id=claims["tenant_id"],
                product=sold,
                serials=list(item.serials or []),
                quantity=money_json(item.quantity),
                sale_ref=ref,
            )

    # A Mobile Money prompt pays one sale only, and only once it is approved.
    for tender in payments:
        if str(tender.get("reference") or "").startswith("till_"):
            await till_payments_svc.claim(
                db,
                tenant_id=claims["tenant_id"],
                reference=str(tender["reference"]),
                amount=money_json(tender.get("amount") or 0),
                used_ref=ref,
            )
    db.add(tx)
    try:
        await db.flush()
    except IntegrityError:
        # Unique (tenant, client_request_id) fires on flush when a concurrent
        # retry already inserted the sale. Compare contents before replaying.
        replay = await _pos_sale_replay_after_conflict(
            db, claims["tenant_id"], client_request_id, payload
        )
        if replay is not None:
            return replay
        raise
    if coupon_meta:
        from app import coupons as coupons_svc

        await coupons_svc.record_redemption(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            coupon_id=coupon_meta["coupon_id"],
            amount=cart_discount,
            customer_id=payload.party_id,
            source_type="pos_sale",
            source_id=tx.id,
        )
    payment_rows = await pos_svc.record_pos_payments(
        db,
        tenant_id=claims["tenant_id"],
        sale_id=tx.id,
        payments=payments,
    )

    warehouse_id = None
    if session.store_id:
        wh = await stores_svc.warehouse_for_store(db, claims["tenant_id"], session.store_id)
        warehouse_id = wh.id

    await pharmacy_svc.assert_pos_prescription(
        db,
        tenant_id=claims["tenant_id"],
        industry=claims.get("industry"),
        prescription_id=payload.prescription_id,
        items=items,
    )

    await apply_line_items_stock(
        db,
        tenant_id=claims["tenant_id"],
        items=items,
        movement_type="stock_out",
        user_id=claims["sub"],
        reference_type="pos_sale",
        reference_id=tx.id,
        outbound=True,
        warehouse_id=warehouse_id,
        offline_device_id=payload.device_id,
    )
    from app import offline_pos as offline_alloc_svc

    sold_qty = offline_alloc_svc.qty_by_product(items)
    allocation_remaining = None
    if offline_grant is not None:
        await offline_alloc_svc.consume_grant_allocation(
            db, grant=offline_grant, qty_by_product=sold_qty
        )
    elif not offline_sync:
        allocation_remaining = await offline_alloc_svc.consume_online_allocation(
            db,
            tenant_id=claims["tenant_id"],
            device_id=payload.device_id,
            qty_by_product=sold_qty,
        )
    await pharmacy_svc.apply_pos_dispense(
        db,
        tenant_id=claims["tenant_id"],
        industry=claims.get("industry"),
        prescription_id=payload.prescription_id,
        sale_id=tx.id,
        items=items,
        user_id=claims["sub"],
    )
    await pos_svc.apply_sale_to_session(
        session, total=total, payment_method=payment_method, payments=payments
    )
    await loyalty_gift_svc.award_sale_points(
        db,
        tenant_id=claims["tenant_id"],
        party_id=payload.party_id,
        total=total,
        payments=payments,
    )

    ar_invoice = None
    if payload.party_id and credit_amount > 0:
        party = await db.get(m.Party, payload.party_id)
        if party and party.tenant_id == claims["tenant_id"]:
            party.balance = money_json(party.balance or 0) + money_json(credit_amount)
            from app.sales import open_ar_from_pos_sale

            ar_invoice = await open_ar_from_pos_sale(
                db,
                tenant_id=claims["tenant_id"],
                user_id=claims["sub"],
                customer=party,
                tx=tx,
                priced_items=priced_items,
                subtotal=money_json(round(subtotal, 2)),
                tax_amount=money_json(round(tax_total, 2)),
                total=money_json(total),
                paid_amount=settlement["paid_amount"],
                cart_discount=cart_discount,
                cart_disc_type=cart_disc_type,
                cart_disc_pct=cart_disc_pct,
                coupon_id=(coupon_meta or {}).get("coupon_id"),
                store_id=session.store_id,
            )
            if ar_invoice is not None and hasattr(ar_invoice, "sales_channel"):
                ar_invoice.sales_channel = pos_channel
            payload_map = dict(tx.payload or {})
            payload_map["sales_invoice_id"] = ar_invoice.id
            payload_map["invoice_number"] = ar_invoice.invoice_number
            payload_map["invoice_status"] = ar_invoice.status
            tx.payload = payload_map
            from sqlalchemy.orm.attributes import flag_modified

            flag_modified(tx, "payload")

    from app.accounting import post_pos_sale_journal

    await post_pos_sale_journal(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        tx=tx,
        payment_method=payment_method,
        payments=payments,
    )

    from app import cash_drawer as cash_drawer_svc

    drawer = await cash_drawer_svc.maybe_open_on_cash_sale(
        db,
        tenant_id=claims["tenant_id"],
        store_id=session.store_id,
        payment_method="cash" if pos_svc.has_cash_tender(payments) else payment_method,
        sale_id=tx.id,
        user_id=claims.get("sub"),
    )
    if pos_override_info:
        db.add(
            m.AuditLog(
                tenant_id=claims["tenant_id"],
                user_id=claims["sub"],
                action="credit_limit_override",
                entity="customer",
                entity_id=pos_override_info["customer_id"],
                details={
                    **pos_override_info,
                    "source": "pos_sale",
                    "transaction_id": tx.id,
                    "reference": ref,
                },
            )
        )
    await webhooks_svc.emit_event(
        db,
        tenant_id=claims["tenant_id"],
        event="sale.created",
        data={
            "sale_id": tx.id,
            "reference": ref,
            "amount": money_json(tx.total or 0),
            "customer_id": payload.party_id,
            "payment_method": payment_method,
            "status": tx.status,
            "source": "pos",
            "session_id": session.id,
            "credit_amount": money_json(credit_amount or 0),
        },
    )
    # Fully settled at till (no on-account credit tender) → also emit sale.paid.
    if money_json(credit_amount or 0) <= 0:
        await webhooks_svc.emit_event(
            db,
            tenant_id=claims["tenant_id"],
            event="sale.paid",
            data={
                "sale_id": tx.id,
                "reference": ref,
                "amount": money_json(tx.total or 0),
                "customer_id": payload.party_id,
                "payment_method": payment_method,
                "payments": [
                    {
                        "payment_method": p.get("payment_method"),
                        "amount": money_json(p.get("amount") or 0),
                    }
                    for p in payments
                ],
                "source": "pos",
            },
        )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="pos",
        action="pos_checkout",
        entity="transaction",
        entity_id=tx.id,
        details={
            "reference": ref,
            "session_id": session.id,
            "store_id": session.store_id,
            "total": money_json(tx.total or 0),
            "subtotal": money_json(tx.subtotal or 0),
            "tax": money_json(tx.tax or 0),
            "discount_amount": money_json(cart_discount),
            "line_discounts": money_json(round(line_discounts, 2)),
            "coupon_code": (coupon_meta or {}).get("code"),
            "payment_method": payment_method,
            "party_id": payload.party_id,
            "item_count": len(priced_items),
        },
    )
    if money_json(cart_discount) > 0 or money_json(round(line_discounts, 2)) > 0:
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="pos",
            action="pos_discount",
            entity="transaction",
            entity_id=tx.id,
            details={
                "reference": ref,
                "discount_amount": money_json(cart_discount),
                "line_discounts": money_json(round(line_discounts, 2)),
                "coupon_code": (coupon_meta or {}).get("code"),
                "discount_type": cart_disc_type,
            },
        )
    if offline_sync:
        from app import offline_pos as offline_pos_svc

        await offline_pos_svc.record_sync_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims.get("sub"),
            device_id=payload.device_id,
            client_request_id=client_request_id,
            sale_id=tx.id,
            store_id=session.store_id,
            offline_created_at=offline_pos_svc.parse_offline_created_at(
                payload.offline_created_at
            ),
            result="synced",
            details={
                "reference": ref,
                "local_receipt_number": payload.local_receipt_number,
                "grant_id": offline_grant.id if offline_grant is not None else None,
                "legacy_no_grant": offline_grant is None,
                "resolution": resolution.resolution if resolution is not None else None,
                "original_session_id": original_session_id,
            },
        )
        await offline_pos_svc.close_events_for_synced_sale(
            db,
            tenant_id=claims["tenant_id"],
            client_request_id=client_request_id,
            sale_id=tx.id,
        )
    try:
        await db.commit()
    except IntegrityError:
        replay = await _pos_sale_replay_after_conflict(
            db, claims["tenant_id"], client_request_id, payload
        )
        if replay is not None:
            return replay
        raise
    payload_out = {
        "id": tx.id,
        "reference": ref,
        "session_id": session.id,
        **(sale_totals(tx) if sale_totals else {
            "subtotal": money_json(tx.subtotal),
            "tax": money_json(tx.tax),
            "total": money_json(tx.total),
        }),
        "discount_amount": money_json(cart_discount),
        "line_discounts": money_json(round(line_discounts, 2)),
        "payment_method": payment_method,
        "payments": [pos_svc.serialize_payment(p) for p in payment_rows],
        "customer_name": customer_name,
        "party_id": payload.party_id,
        "paid_amount": settlement["paid_amount"],
        "credit_amount": settlement["credit_amount"],
        "balance_due": settlement["balance_due"],
        "payment_status": settlement["payment_status"],
        "sales_invoice_id": ar_invoice.id if ar_invoice is not None else None,
        "invoice_number": ar_invoice.invoice_number if ar_invoice is not None else None,
        "credit_limit_overridden": bool(pos_override_info),
        "client_request_id": client_request_id,
        "idempotent_replay": False,
        "sales_channel": pos_channel,
        "prescription_id": payload.prescription_id,
        "local_receipt_number": payload.local_receipt_number,
        "offline_sync": bool(offline_sync),
        "original_session_id": original_session_id,
    }
    if allocation_remaining is not None:
        payload_out["offline_allocation_remaining"] = allocation_remaining
    if drawer is not None:
        payload_out["drawer"] = drawer
    # Printing starts only now that the sale is saved: a failed sale never prints, and a
    # printer problem never undoes a sale. An offline sale already printed at the till.
    print_jobs_out: list[dict] = []
    if not offline_sync:
        sale_id = tx.id
        try:
            from app import printers as printers_svc

            tenant_row = await tenants_svc.get_tenant(db, claims["tenant_id"])
            store_row = await db.get(m.Store, session.store_id) if session.store_id else None
            print_rows = await printers_svc.enqueue_pos_sale_prints(
                db,
                tenant_id=claims["tenant_id"],
                tx=tx,
                user_id=claims.get("sub"),
                store_id=session.store_id,
                tenant=tenant_row,
                store=store_row,
                terminal_id=payload.device_id or claims.get("pos_device_id"),
            )
            rows_out = [printers_svc.serialize_job(j) for j in print_rows]
            await db.commit()
            print_jobs_out = rows_out
        except Exception:
            logger.exception("POS print enqueue failed sale_id=%s", sale_id)
            await db.rollback()
    payload_out["print_jobs"] = print_jobs_out
    payload_out["print_browser_fallback"] = False
    payload_out["print_note"] = (
        "Queued is not printed. A paired till agent or an allowlisted network printer prints the receipt."
    )
    return env(payload_out, "POS sale recorded")


@api.get("/pos/products/search")
async def pos_search(
    q: Annotated[ProductSearchQueryValue, Query()] = "",
    barcode: Annotated[ProductBarcodeValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    from app.tax import resolve_products_tax_map
    from app import store_access as store_access_svc
    from app.inventory import store_warehouse_on_hand

    stmt = select(m.Product).where(
        m.Product.tenant_id == claims["tenant_id"],
        m.Product.is_active == True,  # noqa: E712
    )
    q_clean = (q or "").strip()
    # Exact barcode param, or treat scanner wedge input in `q` as a barcode first.
    barcode_key = (barcode or "").strip() or (q_clean if barcodes_svc.looks_like_barcode(q_clean) else "")
    if barcode_key and not (barcode or "").strip():
        # A plain word such as "sugar" also looks like a barcode; search names when nothing matches exactly.
        exact_hit = (
            await db.execute(
                select(m.Product.id).where(
                    m.Product.tenant_id == claims["tenant_id"],
                    m.Product.is_active == True,  # noqa: E712
                    (func.lower(m.Product.barcode) == barcode_key.lower())
                    | (func.lower(m.Product.sku) == barcode_key.lower()),
                ).limit(1)
            )
        ).scalar_one_or_none()
        exact_variant = (
            await db.execute(
                select(m.ProductVariant.id).where(
                    m.ProductVariant.tenant_id == claims["tenant_id"],
                    m.ProductVariant.is_active == True,  # noqa: E712
                    (func.lower(m.ProductVariant.barcode) == barcode_key.lower())
                    | (func.lower(m.ProductVariant.sku) == barcode_key.lower()),
                ).limit(1)
            )
        ).scalar_one_or_none()
        if exact_hit is None and exact_variant is None:
            barcode_key = ""
    if barcode_key:
        stmt = stmt.where(
            (m.Product.barcode == barcode_key)
            | (m.Product.sku == barcode_key)
            | (func.lower(m.Product.barcode) == barcode_key.lower())
            | (func.lower(m.Product.sku) == barcode_key.lower())
        )
    elif q_clean:
        like = f"%{q_clean}%"
        stmt = stmt.where(
            m.Product.name.ilike(like)
            | m.Product.sku.ilike(like)
            | m.Product.barcode.ilike(like)
        )
    if not barcode_key and not q_clean:
        stmt = stmt.order_by(m.Product.name)
    products = (await db.execute(stmt.limit(48))).scalars().all()
    product_by_id = {p.id: p for p in products}

    out_products = list(products)
    variants: list = []
    # Also surface matching variants for barcode/SKU search
    vstmt = select(m.ProductVariant).where(
        m.ProductVariant.tenant_id == claims["tenant_id"],
        m.ProductVariant.is_active == True,  # noqa: E712
    )
    if barcode_key:
        vstmt = vstmt.where(
            (m.ProductVariant.barcode == barcode_key)
            | (m.ProductVariant.sku == barcode_key)
            | (func.lower(m.ProductVariant.barcode) == barcode_key.lower())
            | (func.lower(m.ProductVariant.sku) == barcode_key.lower())
        )
    elif q_clean:
        like = f"%{q_clean}%"
        vstmt = vstmt.where(
            m.ProductVariant.name.ilike(like)
            | m.ProductVariant.sku.ilike(like)
            | m.ProductVariant.barcode.ilike(like)
        )
    else:
        vstmt = None
    if vstmt is not None:
        variants = (await db.execute(vstmt.limit(20))).scalars().all()
        missing_ids = {v.product_id for v in variants if v.product_id not in product_by_id}
        if missing_ids:
            parents = (
                await db.execute(
                    select(m.Product).where(
                        m.Product.tenant_id == claims["tenant_id"],
                        m.Product.id.in_(missing_ids),
                    )
                )
            ).scalars().all()
            for parent in parents:
                product_by_id[parent.id] = parent

    specs = await resolve_products_tax_map(db, claims["tenant_id"], list(product_by_id.values()))

    def tax_fields_for(product: m.Product | None) -> dict:
        if product is None:
            return {
                "tax_rate_pct": 0.0,
                "tax_pricing_mode": "exclusive",
                "tax_reverse_charge": False,
                "tax_components": None,
            }
        spec = specs.get(product.id)
        if spec is None:
            return {
                "tax_rate_pct": 0.0,
                "tax_pricing_mode": "exclusive",
                "tax_reverse_charge": False,
                "tax_components": None,
            }
        return {
            "tax_rate_pct": money_json(spec.rate_pct or 0),
            "tax_pricing_mode": (spec.pricing_mode or "exclusive"),
            "tax_reverse_charge": bool(spec.is_reverse_charge),
            "tax_components": list(spec.components) if spec.components else None,
            "tax_supply_class": spec.supply_class,
        }

    out = []
    for p in out_products:
        row = {
            "id": p.id,
            "product_id": p.id,
            "variant_id": None,
            "name": p.name,
            "sku": p.sku,
            "barcode": p.barcode,
            "category": (getattr(p, "category", None) or "").strip() or None,
            "category_id": getattr(p, "category_id", None),
            "cost_price": money_json(p.cost_price or 0),
            "selling_price": money_json(p.selling_price or 0),
            "stock_qty": money_json(p.stock_qty or 0),
            "kind": "product",
            "has_image": bool(p.image_url),
        }
        row.update(tax_fields_for(p))
        out.append(row)
    for v in variants:
        parent = product_by_id.get(v.product_id)
        row = {
            "id": v.id,
            "product_id": v.product_id,
            "variant_id": v.id,
            "name": v.name,
            "sku": v.sku,
            "barcode": v.barcode,
            "category": (getattr(parent, "category", None) or "").strip() or None if parent is not None else None,
            "category_id": getattr(parent, "category_id", None) if parent is not None else None,
            "cost_price": money_json(
                v.cost_price
                if v.cost_price is not None
                else (parent.cost_price if parent is not None and parent.cost_price is not None else 0)
            ),
            "selling_price": money_json(v.selling_price or 0),
            "stock_qty": money_json(v.stock_qty or 0),
            "kind": "variant",
            "has_image": False,
        }
        row.update(tax_fields_for(parent))
        out.append(row)

    scoped_store = (store_id or "").strip() or None
    open_session = await pos_svc.get_open_session_for_user(
        db, claims["tenant_id"], claims["sub"]
    )
    session_store = (getattr(open_session, "store_id", None) or "").strip() or None
    if session_store:
        scoped_store = session_store
    if scoped_store:
        await stores_svc.get_store(db, claims["tenant_id"], scoped_store)
        await store_access_svc.assert_store_access(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            store_id=scoped_store,
        )
        product_ids = {str(r.get("product_id") or "") for r in out if r.get("product_id")}
        warehouse_qty = await store_warehouse_on_hand(
            db, claims["tenant_id"], scoped_store, product_ids
        )
        for r in out:
            pid = str(r.get("product_id") or "")
            parent = product_by_id.get(pid)
            r["stock_qty"] = money_json(warehouse_qty.get(pid, 0))
            r.update(
                catalog_meta_svc.pos_stock_flags(
                    r["stock_qty"],
                    minimum_stock=getattr(parent, "minimum_stock", 0) if parent is not None else 0,
                    reorder_level=parent.reorder_level if parent is not None else 0,
                )
            )
    else:
        for r in out:
            pid = str(r.get("product_id") or "")
            parent = product_by_id.get(pid)
            r.update(
                catalog_meta_svc.pos_stock_flags(
                    r["stock_qty"],
                    minimum_stock=getattr(parent, "minimum_stock", 0) if parent is not None else 0,
                    reorder_level=parent.reorder_level if parent is not None else 0,
                )
            )
    from app.packages import canonicalize_industry as _canon_industry

    pharmacy_pos = _canon_industry(claims.get("industry")) == "pharmacy"
    if pharmacy_pos:
        from app.catalog import nearest_saleable_expiry_map

        expiry_map = await nearest_saleable_expiry_map(
            db,
            claims["tenant_id"],
            {str(r.get("product_id") or "") for r in out if r.get("product_id")},
            pharmacy=True,
        )
        for r in out:
            pid = str(r.get("product_id") or "")
            parent = product_by_id.get(pid)
            r["rx_only"] = bool(getattr(parent, "rx_only", False)) if parent is not None else False
            r["nearest_expiry_date"] = expiry_map.get(pid)
    return env(out[:40])


@api.get("/pos/receipts")
async def pos_receipts_for_return(
    q: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """Recent till receipts (newest first), searchable by receipt number, for returns."""
    from app import pos_returns as returns_svc

    sales = await returns_svc.find_till_receipts(db, claims["tenant_id"], q=q, limit=limit)
    rows = []
    for sale in sales:
        payload = sale.payload or {}
        rows.append(
            {
                "id": sale.id,
                "reference": sale.reference,
                "created_at": sale.created_at,
                "total": money_json(sale.total or 0),
                "customer_name": payload.get("customer_name") or None,
                "item_count": len(payload.get("items") or []),
            }
        )
    return env(rows)


@api.get("/pos/sales/{sale_id}/returnable")
async def pos_sale_returnable(
    sale_id: UuidIdValue,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    """A till receipt's lines with how many of each can still be returned."""
    from app import pos_returns as returns_svc

    sale = await returns_svc.get_till_sale(db, claims["tenant_id"], sale_id)
    return env(await returns_svc.serialize_till_receipt(db, claims["tenant_id"], sale))


@api.post("/pos/sales/{sale_id}/returns")
@idempotent("/pos/sales/{id}/returns")
async def pos_sale_return(
    sale_id: UuidIdValue,
    payload: PosTillReturnCreate,
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    """Take items back from a till receipt and refund them (stock, books and drawer)."""
    from app import pos_returns as returns_svc
    from app.sales_docs import serialize_return

    ret = await returns_svc.create_till_return(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        sale_id=sale_id,
        items=[item.model_dump() for item in payload.items],
        reason=payload.reason,
        refund_method=payload.refund_method,
        notes=payload.notes,
    )
    from app import controls as controls_svc

    try:
        await controls_svc.require_within_limit(
            db, claims, "refund_limit", money_json(ret.total_amount), "refund"
        )
    except HTTPException:
        await db.rollback()
        raise
    await db.commit()
    data = await serialize_return(db, ret)
    data["gift_card_restored"] = money_json(getattr(ret, "gift_card_restored", 0) or 0)
    session = await db.get(m.PosSession, ret.session_id) if ret.session_id else None
    if session is not None:
        data["session"] = await pos_svc.serialize_session(db, session)
    return env(data, f"Return {ret.return_number} saved")


@api.get("/pos/sales/{sale_id}/receipt")
async def pos_receipt(
    sale_id: UuidIdValue,
    # omit → json; blank/invalid → 422 (was `format or "json"`)
    format: Annotated[ReceiptPrintFormatValue, Query()] = "json",
    # omit → receipt printer paper, else branding default; blank/invalid → 422
    paper: Annotated[ReceiptPaperValue | None, Query()] = None,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    from app import receipts as receipts_svc
    from app.print_branding import print_branding_settings

    receipt = await receipts_svc.build_sale_receipt(
        db,
        tenant_id=claims["tenant_id"],
        sale_id=sale_id,
        user_id=claims.get("sub"),
    )
    branding = print_branding_settings(
        await tenants_svc.get_tenant(db, claims["tenant_id"])
    )
    fmt = format
    if paper is None:
        from app import printers as printers_svc

        for printer in await printers_svc.matching_printers(
            db,
            tenant_id=claims["tenant_id"],
            store_id=receipt.get("store_id"),
            purpose="customer_receipt",
        ):
            if printer.paper in {"58mm", "80mm"}:
                paper = printer.paper
                break
    if paper is None:
        paper = branding["default_receipt_paper"]
    if fmt == "json":
        public = {k: v for k, v in receipt.items() if k != "logo_key"}
        public["paper"] = paper
        public["text"] = receipts_svc.render_thermal_text(receipt, paper=paper)
        public["html"] = receipts_svc.render_thermal_html(receipt, paper=paper)
        from app import cash_drawer as cash_drawer_svc

        public["drawer_kick_base64"] = cash_drawer_svc.kick_base64()
        public["drawer_kick_hex"] = cash_drawer_svc.kick_hex()
        return env(public)
    if fmt == "text":
        text = receipts_svc.render_thermal_text(receipt, paper=paper)
        return PlainTextResponse(text, media_type="text/plain; charset=utf-8")
    if fmt == "pdf":
        pdf = receipts_svc.to_thermal_pdf(receipt, paper=paper)
        filename = f"receipt_{receipt['reference']}.pdf".replace("/", "-")
        return Response(
            content=pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    # Defense in depth: ReceiptPrintFormatValue Literal rejects unknown with 422.
    raise HTTPException(status_code=400, detail="format must be json, text, or pdf")


@api.get("/pos/sales/{sale_id}/print-jobs")
async def pos_sale_print_jobs(
    sale_id: UuidIdValue,
    claims=Depends(require_pos_permission("read")),
    db: AsyncSession = Depends(get_db),
):
    from app import printers as printers_svc

    tx = await db.get(m.Transaction, sale_id)
    if not tx or tx.tenant_id != claims["tenant_id"] or tx.tx_type != "pos_sale":
        raise HTTPException(status_code=404, detail="POS sale not found")
    rows = await printers_svc.list_jobs(
        db, tenant_id=claims["tenant_id"], source_id=sale_id
    )
    return env([printers_svc.serialize_job(r, include_payload=True) for r in rows])


@api.post("/pos/sales/{sale_id}/receipt/send")
async def pos_receipt_send(
    sale_id: UuidIdValue,
    # omit → email; blank/invalid → 422 (was `channel or "email"`)
    channel: Annotated[ReceiptChannelValue, Query()] = "email",
    # omit → cashier email/phone; blank/invalid → 422 via ReceiptOverrideToValue
    # (email or E.164); channel refine remains below (email vs sms).
    to: Annotated[ReceiptOverrideToValue | None, Query()] = None,
    # omit → 80mm; blank/invalid → 422 (was silent 80mm for garbage)
    paper: Annotated[ReceiptPaperValue, Query()] = "80mm",
    claims=Depends(require_pos_permission("write")),
    db: AsyncSession = Depends(get_db),
):
    """Send digital receipt via email or SMS."""
    from app import receipts as receipts_svc
    from app import emailer
    from app import sms as sms_svc

    receipt = await receipts_svc.build_sale_receipt(
        db,
        tenant_id=claims["tenant_id"],
        sale_id=sale_id,
        user_id=claims.get("sub"),
    )
    text = receipts_svc.render_thermal_text(receipt, paper=paper)
    channel = channel.lower() if isinstance(channel, str) else channel

    override: str | None = None
    if to is not None:
        # Channel refine: schema already ensured email|E.164 shape.
        try:
            if channel == "email":
                override = str(TypeAdapter(EmailStr).validate_python(to))
            else:
                override = TypeAdapter(E164PhoneValue).validate_python(to)
        except PydanticValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=(
                    "to must be a valid email"
                    if channel == "email"
                    else "to must be E.164 (+ and 8–15 digits)"
                ),
            ) from exc

    if channel == "email":
        user = await db.get(m.User, claims["sub"])
        recipient = override or (user.email if user else None)
        if not recipient:
            raise HTTPException(status_code=400, detail="No email recipient")
        tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
        inner = receipts_svc.render_thermal_html(receipt, paper=paper)
        branded = emailer.render_branded_html(
            body_html=inner,
            company_name=getattr(tenant, "company_name", None),
            tenant=tenant,
            title=f"Receipt {receipt['reference']}",
        )
        result = await emailer.send_email(
            to=recipient,
            subject=f"Receipt {receipt['reference']}",
            text_body=text,
            html_body=branded,
            tenant=tenant,
        )
        await db.commit()
        if not result.sent and result.mode == "smtp":
            raise HTTPException(status_code=502, detail=result.error or "Email send failed")
        return env(
            {"channel": "email", "to": recipient, "sent": result.sent, "mode": result.mode},
            "Receipt emailed",
        )

    if channel == "sms":
        user = await db.get(m.User, claims["sub"])
        recipient = override or (user.phone if user else None)
        if not recipient:
            raise HTTPException(status_code=400, detail="No SMS recipient phone")
        body = (
            f"RIBDIGI receipt {receipt['reference']}: "
            f"{receipt.get('currency', '')} {_money_safe(receipt.get('total'))} "
            f"via {receipt.get('payment_method')}"
        )
        tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
        result = await sms_svc.send_sms(to=recipient, body=body, tenant=tenant)
        await db.commit()
        if not result.sent and result.mode == "twilio":
            raise HTTPException(status_code=502, detail=result.error or "SMS send failed")
        return env(
            {
                "channel": "sms",
                "to": result.recipients,
                "sent": result.sent,
                "mode": result.mode,
            },
            "Receipt SMS sent",
        )

    raise HTTPException(status_code=400, detail="channel must be email or sms")


def _money_safe(value) -> str:
    try:
        return f"{money_json(value or 0):.2f}"
    except (TypeError, ValueError):
        return "0.00"


@api.get("/expenses/categories")
async def list_expense_categories(
    is_active: bool | None = None,
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List expense categories. Optional is_active filters soft-deactivated rows (Expenses manage UI)."""
    await expenses_svc.ensure_default_categories(db, claims["tenant_id"])
    await db.commit()
    stmt = (
        select(m.ExpenseCategory)
        .where(m.ExpenseCategory.tenant_id == claims["tenant_id"])
        .order_by(m.ExpenseCategory.name)
    )
    if is_active is not None:
        stmt = stmt.where(m.ExpenseCategory.is_active.is_(bool(is_active)))
    rows = (await db.execute(stmt)).scalars().all()
    account_ids = {c.account_id for c in rows if getattr(c, "account_id", None)}
    accounts: dict[str, m.Account] = {}
    if account_ids:
        accounts = {
            a.id: a
            for a in (
                await db.execute(
                    select(m.Account).where(
                        m.Account.tenant_id == claims["tenant_id"],
                        m.Account.id.in_(account_ids),
                    )
                )
            )
            .scalars()
            .all()
        }
    return env(
        [
            expenses_svc.serialize_category(c, accounts.get(c.account_id) if c.account_id else None)
            for c in rows
        ]
    )


@api.post("/expenses/categories")
async def create_expense_category(
    payload: ExpenseCategoryCreate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    account = await expenses_svc.resolve_expense_category_account(
        db, claims["tenant_id"], payload.account_id
    )
    cat = m.ExpenseCategory(
        tenant_id=claims["tenant_id"],
        # OpenAPI ExpenseCategoryCodeValue → 422; service defense-in-depth → 400.
        code=require_honest_narrative(
            payload.code.strip().upper(), label="expense category code", max_length=40
        ),
        name=require_honest_narrative(
            payload.name, label="expense category name", max_length=120
        ),
        budget_amount=payload.budget_amount,
        account_id=account.id if account else None,
    )
    db.add(cat)
    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Category code already exists") from exc
    await db.refresh(cat)
    return env(expenses_svc.serialize_category(cat, account))


@api.patch("/expenses/categories/{category_id}")
async def patch_expense_category(
    category_id: UuidIdValue,
    payload: ExpenseCategoryUpdate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    cat = await expenses_svc.update_category(
        db,
        claims["tenant_id"],
        category_id,
        name=data.get("name"),
        budget_amount=data.get("budget_amount"),
        is_active=data.get("is_active"),
        account_id=data.get("account_id"),
        clear_account=bool(data.get("clear_account")),
    )
    await db.commit()
    await db.refresh(cat)
    account = None
    if cat.account_id:
        account = await db.get(m.Account, cat.account_id)
    return env(expenses_svc.serialize_category(cat, account))


@api.get("/expenses/settings")
async def expense_settings(
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import numbering_settings

    data = await expenses_svc.get_approval_settings(db, claims["tenant_id"])
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    data["expense_numbering"] = numbering_settings(tenant, "expense")
    return env(data)


@api.patch("/expenses/settings")
async def update_expense_settings(
    payload: ExpenseThresholdUpdate,
    claims=Depends(require_permission("expenses", "approve")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import apply_numbering_update, numbering_settings

    tenant = await db.get(m.Tenant, claims["tenant_id"])
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    if (
        payload.levels is None
        and payload.expense_approval_threshold is None
        and payload.expense_l2_threshold is None
        and payload.expense_numbering is None
    ):
        raise HTTPException(status_code=400, detail="No settings fields provided")
    data = None
    if (
        payload.levels is not None
        or payload.expense_approval_threshold is not None
        or payload.expense_l2_threshold is not None
    ):
        levels_payload = None
        if payload.levels is not None:
            levels_payload = [lvl.model_dump() for lvl in payload.levels]
        data = await expenses_svc.update_approval_settings(
            db,
            tenant,
            expense_approval_threshold=payload.expense_approval_threshold,
            expense_l2_threshold=payload.expense_l2_threshold,
            levels=levels_payload,
        )
    else:
        data = await expenses_svc.get_approval_settings(db, claims["tenant_id"])
    if payload.expense_numbering is not None:
        # Numbering can be updated by expense writers; approve gate already covers admins.
        apply_numbering_update(
            tenant,
            "expense",
            prefix=payload.expense_numbering.prefix,
            next_number=payload.expense_numbering.next_number,
        )
    data["expense_numbering"] = numbering_settings(tenant, "expense")
    await db.commit()
    return env(data, "Expense settings updated")


@api.get("/expenses/recurring")
async def list_recurring_expenses(
    is_active: bool | None = None,
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List recurring schedules. Optional is_active filters soft-deactivated rows (Expenses manage UI)."""
    stmt = (
        select(m.RecurringExpense)
        .where(m.RecurringExpense.tenant_id == claims["tenant_id"])
        .order_by(m.RecurringExpense.created_at.desc())
    )
    if is_active is not None:
        stmt = stmt.where(m.RecurringExpense.is_active.is_(bool(is_active)))
    rows = (await db.execute(stmt)).scalars().all()
    return env([expenses_svc.serialize_recurring(r) for r in rows])


@api.post("/expenses/recurring")
async def create_recurring_expense(
    payload: RecurringExpenseCreate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await expenses_svc.create_recurring(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        amount=payload.amount,
        frequency=payload.frequency,
        description=payload.description,
        category_id=payload.category_id,
        category=payload.category,
        payment_method=payload.payment_method,
        payee=payload.payee,
        branch_id=payload.branch_id,
        department_id=payload.department_id,
    )
    await db.commit()
    return env(expenses_svc.serialize_recurring(row), "Recurring expense created")


@api.patch("/expenses/recurring/{recurring_id}")
async def update_recurring_expense(
    recurring_id: UuidIdValue,
    payload: RecurringExpenseUpdate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await expenses_svc.update_recurring(
        db,
        tenant_id=claims["tenant_id"],
        recurring_id=recurring_id,
        is_active=payload.is_active,
        amount=payload.amount,
        payee=payload.payee,
        clear_payee=payload.clear_payee,
        description=payload.description,
        payment_method=payload.payment_method,
        frequency=payload.frequency,
        category_id=payload.category_id,
        category=payload.category,
        branch_id=payload.branch_id,
        department_id=payload.department_id,
        clear_branch=payload.clear_branch,
        clear_department=payload.clear_department,
    )
    await db.commit()
    if payload.is_active is True:
        msg = "Recurring expense activated"
    elif payload.is_active is False:
        msg = "Recurring expense deactivated"
    else:
        msg = "Recurring schedule updated"
    return env(expenses_svc.serialize_recurring(row), msg)


@api.post("/expenses/recurring/{recurring_id}/skip-next")
async def skip_next_recurring_expense(
    recurring_id: UuidIdValue,
    payload: RecurringSkipNext,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Skip the next occurrence: advance next_run_at by one period (no expense created)."""
    row = await expenses_svc.skip_next_recurring(
        db,
        tenant_id=claims["tenant_id"],
        recurring_id=recurring_id,
        user_id=claims["sub"],
        reason=payload.reason,
    )
    await db.commit()
    msg = "Next occurrence skipped"
    if not row.is_active:
        msg = "Next occurrence skipped; schedule ended past end_date"
    return env(expenses_svc.serialize_recurring(row), msg)


@api.post("/expenses/recurring/generate")
async def generate_recurring_expenses(
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    created = await expenses_svc.generate_due_recurring(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    await db.commit()
    return env(
        [await expenses_svc.serialize_expense_full(db, e) for e in created],
        f"Generated {len(created)} expense(s)",
    )


@api.get("/incomes")
async def list_other_incomes(
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import other_income as income_svc

    rows = await income_svc.list_incomes(db, claims["tenant_id"])
    return env([income_svc.serialize_income(r) for r in rows])


@api.post("/incomes")
async def add_other_income(
    payload: OtherIncomeCreate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import other_income as income_svc
    from app.accounting import ensure_default_accounts

    await ensure_default_accounts(db, claims["tenant_id"])
    row = await income_svc.create_income(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        payload=payload.model_dump(),
    )
    await db.commit()
    return env(income_svc.serialize_income(row), "Income posted")


@api.get("/incomes")
async def list_other_incomes(
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import other_income as income_svc

    rows = await income_svc.list_incomes(db, claims["tenant_id"])
    return env([income_svc.serialize_income(r) for r in rows])


@api.post("/incomes")
async def add_other_income(
    payload: OtherIncomeCreate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import other_income as income_svc
    from app.accounting import ensure_default_accounts

    await ensure_default_accounts(db, claims["tenant_id"])
    row = await income_svc.create_income(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        payload=payload.model_dump(),
    )
    await db.commit()
    return env(income_svc.serialize_income(row), "Income posted")


@api.get("/expenses")
async def expenses(
    status: Annotated[ExpenseStatusFilterValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(m.Expense)
        .where(m.Expense.tenant_id == claims["tenant_id"])
        .order_by(m.Expense.created_at.desc())
    )
    stmt = apply_created_by_scope(stmt, m.Expense, claims)
    # Schema ExpenseStatusFilterValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in {"pending", "approved", "rejected"}:
            raise HTTPException(
                status_code=422,
                detail="status must be pending, approved, or rejected",
            )
        else:
            stmt = stmt.where(m.Expense.status == wanted)
    if store_id:
        stmt = stmt.where(m.Expense.store_id == store_id)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await expenses_svc.serialize_expense_full(db, e) for e in rows])


@api.post("/expenses")
@idempotent("/expenses")
async def add_expense(
    payload: ExpenseCreate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.create_expense(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        amount=payload.amount,
        description=payload.description,
        category_id=payload.category_id,
        category=payload.category,
        payment_method=payload.payment_method,
        reference=payload.reference,
        payee=payload.payee,
        store_id=payload.store_id,
        branch_id=payload.branch_id,
        department_id=payload.department_id,
        liquid_account_id=payload.liquid_account_id,
        cost_centre_id=payload.cost_centre_id,
        expense_date=reports_svc.parse_date(payload.expense_date),
    )
    await db.commit()
    return env(await expenses_svc.serialize_expense_full(db, expense), "Expense recorded")


@api.get("/expenses/{expense_id}")
async def get_expense(
    expense_id: UuidIdValue,
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, expense.created_by)
    return env(await expenses_svc.serialize_expense_full(db, expense))


@api.get("/expenses/{expense_id}/print")
async def print_expense(
    expense_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable expense HTML or A4 PDF. Expenses have no party email, so print only."""
    from app.document_print import build_expense_print, print_response, store_name_by_id

    expense = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, expense.created_by)
    data = await expenses_svc.serialize_expense_full(db, expense)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    payload = build_expense_print(
        data,
        tenant=tenant,
        store_name=await store_name_by_id(
            db, tenant_id=claims["tenant_id"], store_id=getattr(expense, "store_id", None)
        ),
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"expense_{data.get('reference') or expense_id}.pdf",
    )


@api.patch("/expenses/{expense_id}")
async def patch_expense(
    expense_id: UuidIdValue,
    payload: ExpenseUpdate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, existing.created_by)
    expense = await expenses_svc.update_expense(
        db,
        tenant_id=claims["tenant_id"],
        expense_id=expense_id,
        user_id=claims["sub"],
        amount=payload.amount,
        description=payload.description,
        payee=payload.payee,
        reference=payload.reference,
        expense_date=reports_svc.parse_date(payload.expense_date),
        payment_method=payload.payment_method,
        category_id=payload.category_id,
        category=payload.category,
        store_id=payload.store_id,
        branch_id=payload.branch_id,
        department_id=payload.department_id,
        clear_store=payload.clear_store,
        clear_branch=payload.clear_branch,
        clear_department=payload.clear_department,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="expenses",
        action="expense_update",
        entity="expense",
        entity_id=expense.id,
        details={"status": expense.status, "amount": money_json(expense.amount)},
    )
    await db.commit()
    return env(await expenses_svc.serialize_expense_full(db, expense), "Expense updated")


@api.post("/expenses/{expense_id}/ocr-suggest")
async def expense_ocr_suggest(
    expense_id: UuidIdValue,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import expense_ocr as ocr_svc

    expense = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, expense.created_by)
    result = await ocr_svc.suggest_for_expense(
        db, tenant_id=claims["tenant_id"], expense_id=expense_id
    )
    return env(result, "OCR suggestions ready — review before applying")


@api.post("/expenses/{expense_id}/attachment")
async def upload_expense_attachment(
    expense_id: UuidIdValue,
    file: UploadFile = File(...),
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, expense.created_by)
    stored = await storage_svc.save_upload(
        tenant_id=claims["tenant_id"],
        category="expenses",
        upload=file,
        allowed_types=storage_svc.ATTACHMENT_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_ATTACHMENT_BYTES),
    )
    if expense.attachment_url and "://" not in expense.attachment_url:
        storage_svc.delete_key(expense.attachment_url, tenant_id=claims["tenant_id"])
    expense.attachment_url = stored.key
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="expenses",
        action="expense_attachment_upload",
        entity="expense",
        entity_id=expense.id,
        details={"key": stored.key, "size": stored.size, "content_type": stored.content_type},
    )
    await db.commit()
    data = expenses_svc.serialize_expense(expense)
    data["uploaded"] = {
        "key": stored.key,
        "size": stored.size,
        "content_type": stored.content_type,
        "filename": stored.original_filename,
    }
    return env(data, "Attachment uploaded")


@api.get("/expenses/{expense_id}/attachment")
async def download_expense_attachment(
    expense_id: UuidIdValue,
    claims=Depends(require_permission("expenses", "read")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, expense.created_by)
    if not expense.attachment_url:
        raise HTTPException(status_code=404, detail="No attachment uploaded")
    if "://" in expense.attachment_url:
        raise HTTPException(
            status_code=400,
            detail="Attachment is an external URL; open attachment_url directly",
        )
    return storage_svc.media_response(
        expense.attachment_url, tenant_id=claims["tenant_id"], as_attachment=True
    )


@api.delete("/expenses/{expense_id}/attachment")
async def delete_expense_attachment(
    expense_id: UuidIdValue,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, expense.created_by)
    if not expense.attachment_url:
        raise HTTPException(status_code=404, detail="No attachment uploaded")
    if "://" not in expense.attachment_url:
        storage_svc.delete_key(expense.attachment_url, tenant_id=claims["tenant_id"])
    expense.attachment_url = None
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="expenses",
        action="expense_attachment_delete",
        entity="expense",
        entity_id=expense.id,
    )
    await db.commit()
    return env(expenses_svc.serialize_expense(expense), "Attachment removed")


@api.post("/expenses/{expense_id}/approve")
@idempotent("/expenses/{id}/approve")
async def approve_expense(
    expense_id: UuidIdValue,
    payload: ExpenseDecision = ExpenseDecision(),
    claims=Depends(require_permission("expenses", "approve")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.approve_expense(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        expense_id=expense_id,
        comment=payload.comment,
        actor_role=claims.get("role"),
    )
    if expense.status == "approved":
        await webhooks_svc.emit_event(
            db,
            tenant_id=claims["tenant_id"],
            event="expense.approved",
            data={
                "expense_id": expense.id,
                "amount": money_json(expense.amount or 0),
                "category": expense.category,
                "approved_by": expense.approved_by,
                "approved_at": expense.approved_at.isoformat()
                if getattr(expense, "approved_at", None)
                else None,
            },
        )
    await db.commit()
    msg = "Expense approved" if expense.status == "approved" else f"Level {int(expense.approval_step) - 1} approved; awaiting next level"
    return env(await expenses_svc.serialize_expense_full(db, expense), msg)


@api.post("/expenses/{expense_id}/reject")
async def reject_expense(
    expense_id: UuidIdValue,
    payload: ExpenseReject,
    claims=Depends(require_permission("expenses", "approve")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.reject_expense(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        expense_id=expense_id,
        reason=payload.reason,
        actor_role=claims.get("role"),
    )
    await db.commit()
    return env(await expenses_svc.serialize_expense_full(db, expense), "Expense rejected")


@api.delete("/expenses/{expense_id}")
async def delete_expense(
    expense_id: UuidIdValue,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    expense = await expenses_svc.get_expense(db, claims["tenant_id"], expense_id)
    assert_record_access(claims, expense.created_by)
    if expense.status == "approved":
        raise HTTPException(status_code=409, detail="Approved expenses cannot be deleted")
    if expense.attachment_url and "://" not in expense.attachment_url:
        storage_svc.delete_key(expense.attachment_url, tenant_id=claims["tenant_id"])
    await db.delete(expense)
    await db.commit()
    return env({"id": expense_id}, "Expense deleted")


@api.get("/accounting/accounts")
async def accounts(
    is_active: bool | None = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List COA accounts. Optional is_active filters soft-deactivated rows (Accounting manage UI)."""
    from app.accounting import ensure_default_accounts
    from app import bank_recon as bank_recon_svc
    from app import cash_transfers as cash_xfer_svc
    from app import schema_compat

    await ensure_default_accounts(db, claims["tenant_id"])
    await db.commit()
    names = await schema_compat.table_column_names(db, "accounts")
    if "tenant_id" in names:
        where = "tenant_id = :tid"
        params: dict = {"tid": claims["tenant_id"]}
        if is_active is not None and "is_active" in names:
            where += " AND is_active = :active"
            params["active"] = bool(is_active)
        company_id = await schema_compat.resolve_tenant_company_id(db, claims["tenant_id"])
        if company_id and "company_id" in names:
            where += " AND (company_id = :cid OR company_id IS NULL)"
            params["cid"] = company_id
        if "code" in names:
            where += " ORDER BY code"
        live = await schema_compat.fetch_live_dicts(db, "accounts", where, params)
        return env([cash_xfer_svc.serialize_account(r) for r in live])
    stmt = (
        select(m.Account)
        .where(m.Account.tenant_id == claims["tenant_id"])
        .order_by(m.Account.code)
    )
    if is_active is not None:
        stmt = stmt.where(m.Account.is_active.is_(bool(is_active)))
    rows = (await db.execute(stmt)).scalars().all()
    return env([bank_recon_svc.serialize_account(r) for r in rows])


@api.post("/accounting/accounts")
async def create_account(
    payload: AccountCreate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_transfers as cash_xfer_svc
    from app import audit as audit_svc

    row = await cash_xfer_svc.create_account(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        account_type=payload.account_type,
        liquid_kind=payload.liquid_kind,
        bank_name=payload.bank_name,
        account_number=payload.account_number,
        bank_branch=payload.bank_branch,
        parent_id=payload.parent_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="accounting",
        action="account_create",
        entity="account",
        entity_id=row.id,
        details={"code": row.code, "liquid_kind": payload.liquid_kind},
    )
    await db.commit()
    await db.refresh(row)
    return env(cash_xfer_svc.serialize_account(row), "Account created")


@api.patch("/accounting/accounts/{account_id}")
async def patch_account(
    account_id: UuidIdValue,
    payload: AccountUpdate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_transfers as cash_xfer_svc
    from app import audit as audit_svc

    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    row = await cash_xfer_svc.update_account(
        db,
        tenant_id=claims["tenant_id"],
        account_id=account_id,
        name=data.get("name"),
        bank_name=data.get("bank_name"),
        account_number=data.get("account_number"),
        bank_branch=data.get("bank_branch"),
        is_active=data.get("is_active"),
        parent_id=data.get("parent_id") if "parent_id" in data else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="accounting",
        action="account_update",
        entity="account",
        entity_id=row.id,
        details=data,
    )
    await db.commit()
    await db.refresh(row)
    return env(cash_xfer_svc.serialize_account(row), "Account updated")


@api.get("/accounting/accounts/{account_id}")
async def get_account(
    account_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_transfers as cash_xfer_svc

    row = await cash_xfer_svc.get_account(db, claims["tenant_id"], account_id)
    return env(cash_xfer_svc.serialize_account(row))


@api.get("/accounting/opening-balances")
async def coa_opening_status(
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import opening_balances as opening_bal_svc

    status = await opening_bal_svc.opening_status(db, claims["tenant_id"])
    await db.commit()
    return env(status)


@api.post("/accounting/opening-balances")
@idempotent("/accounting/opening-balances")
async def coa_opening_post(
    payload: OpeningBalanceCreate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    """BR-10.1 — post COA opening balances as a balanced journal (equity plug to 3000)."""
    from app import opening_balances as opening_bal_svc

    result = await opening_bal_svc.post_coa_opening_balances(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        lines=[line.model_dump() for line in payload.lines],
        reference=payload.reference,
        notes=payload.notes,
    )
    await db.commit()
    return env(result, "COA opening balances posted")


@api.get("/accounting/liquid-accounts")
async def liquid_accounts(
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import ensure_default_accounts
    from app import bank_recon as bank_recon_svc

    await ensure_default_accounts(db, claims["tenant_id"])
    await db.commit()
    rows = await bank_recon_svc.list_liquid_accounts(db, claims["tenant_id"])
    return env([bank_recon_svc.serialize_account(r) for r in rows])


@api.get("/accounting/transfers")
async def list_cash_transfers(
    kind: Annotated[CashTransferKindFilterValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_transfers as cash_xfer_svc

    # Schema CashTransferKindFilterValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    rows = await cash_xfer_svc.list_transfers(db, claims["tenant_id"], kind=kind)
    amap = await cash_xfer_svc.accounts_map_for_transfers(db, claims["tenant_id"], rows)
    return env([cash_xfer_svc.serialize_transfer(r, accounts=amap) for r in rows])


@api.post("/accounting/transfers")
@idempotent("/accounting/transfers")
async def create_cash_transfer(
    payload: CashTransferCreate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_transfers as cash_xfer_svc
    from app import audit as audit_svc

    row = await cash_xfer_svc.create_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        kind=payload.kind,
        from_account_id=payload.from_account_id,
        to_account_id=payload.to_account_id,
        amount=payload.amount,
        reference=payload.reference,
        notes=payload.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="accounting",
        action="cash_transfer",
        entity="cash_transfer",
        entity_id=row.id,
        details={
            "kind": row.kind,
            "amount": money_json(row.amount),
            "from_account_id": row.from_account_id,
            "to_account_id": row.to_account_id,
        },
    )
    await db.commit()
    await db.refresh(row)
    amap = await cash_xfer_svc.accounts_map_for_transfers(db, claims["tenant_id"], [row])
    return env(
        cash_xfer_svc.serialize_transfer(row, accounts=amap),
        "Cash/bank movement posted",
    )


@api.get("/accounting/transfers/{transfer_id}")
async def get_cash_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_transfers as cash_xfer_svc

    row = await cash_xfer_svc.get_transfer(db, claims["tenant_id"], transfer_id)
    amap = await cash_xfer_svc.accounts_map_for_transfers(db, claims["tenant_id"], [row])
    return env(cash_xfer_svc.serialize_transfer(row, accounts=amap))


@api.get("/settings/bank-feed")
async def bank_feed_settings(claims=Depends(require_permission("accounting", "read"))):
    from app import bank_connectors as bank_connectors_svc

    return env(bank_connectors_svc.settings_payload())


@api.get("/accounting/bank-connections")
async def list_bank_connections(
    is_active: bool | None = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List bank feed connections. Optional is_active filters soft-deactivated rows (Reconcile manage UI)."""
    from app import bank_connectors as bank_connectors_svc

    rows = await bank_connectors_svc.list_connections(
        db, claims["tenant_id"], is_active=is_active
    )
    return env([bank_connectors_svc.serialize_connection(r) for r in rows])


@api.post("/accounting/bank-connections")
async def create_bank_connection(
    payload: BankConnectionCreate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import ensure_default_accounts
    from app import bank_connectors as bank_connectors_svc
    from app import audit as audit_svc

    await ensure_default_accounts(db, claims["tenant_id"])
    row = await bank_connectors_svc.create_connection(
        db,
        tenant_id=claims["tenant_id"],
        account_id=payload.account_id,
        provider=payload.provider,
        display_name=payload.display_name,
        external_account_id=payload.external_account_id,
        feed_url=payload.feed_url,
        access_token=payload.access_token,
        auto_sync=payload.auto_sync,
        auto_match_after_sync=payload.auto_match_after_sync,
        sync_lookback_days=payload.sync_lookback_days,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="accounting",
        action="bank_connection_create",
        entity="bank_account_connection",
        entity_id=row.id,
        details={"provider": row.provider, "account_id": row.account_id},
    )
    await db.commit()
    return env(bank_connectors_svc.serialize_connection(row), "Bank connection created")


@api.patch("/accounting/bank-connections/{connection_id}")
async def update_bank_connection(
    connection_id: UuidIdValue,
    payload: BankConnectionUpdate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_connectors as bank_connectors_svc

    row = await bank_connectors_svc.update_connection(
        db,
        tenant_id=claims["tenant_id"],
        connection_id=connection_id,
        payload=payload.model_dump(exclude_unset=True),
    )
    await db.commit()
    return env(bank_connectors_svc.serialize_connection(row), "Bank connection updated")


@api.delete("/accounting/bank-connections/{connection_id}")
async def delete_bank_connection(
    connection_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_connectors as bank_connectors_svc
    from app import audit as audit_svc

    await bank_connectors_svc.delete_connection(
        db, tenant_id=claims["tenant_id"], connection_id=connection_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="accounting",
        action="bank_connection_delete",
        entity="bank_account_connection",
        entity_id=connection_id,
    )
    await db.commit()
    return env({"id": connection_id}, "Bank connection removed")


@api.post("/accounting/bank-connections/{connection_id}/sync")
async def sync_bank_connection(
    connection_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import ensure_default_accounts
    from app import bank_connectors as bank_connectors_svc
    from app import audit as audit_svc

    await ensure_default_accounts(db, claims["tenant_id"])
    result = await bank_connectors_svc.sync_connection(
        db,
        tenant_id=claims["tenant_id"],
        connection_id=connection_id,
        user_id=claims.get("sub"),
        force=False,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="accounting",
        action="bank_connection_sync",
        entity="bank_account_connection",
        entity_id=connection_id,
        details={
            "imported": result.get("imported"),
            "statement_id": result.get("statement_id"),
            "provider": result.get("provider"),
        },
    )
    await db.commit()
    return env(result, "Bank feed synced")


@api.get("/accounting/bank-statements")
async def list_bank_statements(
    status: Annotated[BankStatementStatusFilterValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_recon as bank_recon_svc

    rows = await bank_recon_svc.list_statements(
        db, claims["tenant_id"], status=status
    )
    out = []
    for row in rows:
        lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], row.id)
        out.append(bank_recon_svc.serialize_statement(row, lines))
    return env(out)


@api.post("/accounting/bank-statements")
async def create_bank_statement(
    payload: BankStatementCreateBody,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import ensure_default_accounts
    from app import bank_recon as bank_recon_svc

    # Schema BankStatementCreateBody rejects unknown keys / blank account_id /
    # zero line amounts → 422.
    await ensure_default_accounts(db, claims["tenant_id"])
    stmt = await bank_recon_svc.create_statement(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        account_id=payload.account_id,
        statement_date=payload.statement_date,
        opening_balance=money_json(payload.opening_balance or 0),
        closing_balance=money_json(payload.closing_balance or 0),
        notes=payload.notes,
        lines=[ln.model_dump() for ln in payload.lines],
    )
    await db.commit()
    lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], stmt.id)
    return env(bank_recon_svc.serialize_statement(stmt, lines), "Bank statement created")


@api.post("/accounting/bank-statements/import")
async def import_bank_statement(
    account_id: UuidIdValue,
    file: UploadFile = File(...),
    # omit/`null` → feed/default; nan/inf/out-of-range → **422** (was free float)
    opening_balance: Annotated[FiniteMoneyValue | None, Query()] = None,
    closing_balance: Annotated[FiniteMoneyValue | None, Query()] = None,
    statement_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    notes: Annotated[BankStatementNotesValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Import a CSV or OFX/QFX bank statement file into a reconcilable statement."""
    from app.accounting import ensure_default_accounts
    from app import bank_recon as bank_recon_svc

    await ensure_default_accounts(db, claims["tenant_id"])
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("latin-1")

    stmt, meta = await bank_recon_svc.import_statement_from_feed(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        account_id=account_id,
        content=content,
        filename=file.filename,
        opening_balance=opening_balance,
        closing_balance=closing_balance,
        statement_date=statement_date,
        notes=notes,
    )
    await db.commit()
    lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], stmt.id)
    data = bank_recon_svc.serialize_statement(stmt, lines)
    data["import"] = meta
    return env(data, f"Imported {meta['format'].upper()} statement ({meta['line_count']} lines)")


@api.get("/accounting/bank-statements/{statement_id}")
async def get_bank_statement(
    statement_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_recon as bank_recon_svc

    stmt = await bank_recon_svc.get_statement(db, claims["tenant_id"], statement_id)
    lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], statement_id)
    data = bank_recon_svc.serialize_statement(stmt, lines)
    data["unmatched_book_lines"] = await bank_recon_svc.unmatched_book_lines(
        db, tenant_id=claims["tenant_id"], account_id=stmt.account_id
    )
    data["suggestions"] = await bank_recon_svc.auto_match_suggestions(
        db, tenant_id=claims["tenant_id"], statement_id=statement_id
    )
    data["clearing_groups"] = await bank_recon_svc.list_clearing_groups(
        db, tenant_id=claims["tenant_id"], statement_id=statement_id
    )
    return env(data)


@api.post("/accounting/bank-statements/{statement_id}/clear-group")
async def clear_bank_statement_group(
    statement_id: UuidIdValue,
    payload: BankClearGroupBody,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Clear N bank lines against M book lines when totals match."""
    from app import bank_recon as bank_recon_svc

    # Schema BankClearGroupBody rejects unknown keys / empty id lists → 422.
    result = await bank_recon_svc.create_clearing_group(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        statement_id=statement_id,
        statement_line_ids=payload.statement_line_ids,
        journal_line_ids=payload.journal_line_ids,
        notes=payload.notes,
    )
    await db.commit()
    stmt = await bank_recon_svc.get_statement(db, claims["tenant_id"], statement_id)
    lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], statement_id)
    data = bank_recon_svc.serialize_statement(stmt, lines)
    data["clear_result"] = result
    data["clearing_groups"] = await bank_recon_svc.list_clearing_groups(
        db, tenant_id=claims["tenant_id"], statement_id=statement_id
    )
    data["unmatched_book_lines"] = await bank_recon_svc.unmatched_book_lines(
        db, tenant_id=claims["tenant_id"], account_id=stmt.account_id
    )
    data["suggestions"] = await bank_recon_svc.auto_match_suggestions(
        db, tenant_id=claims["tenant_id"], statement_id=statement_id
    )
    return env(data, "Clearing group applied")


@api.post("/accounting/bank-statements/{statement_id}/clear-groups/{group_id}/dissolve")
async def dissolve_bank_clearing_group(
    statement_id: UuidIdValue,
    group_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_recon as bank_recon_svc

    stmt = await bank_recon_svc.get_statement(db, claims["tenant_id"], statement_id)
    result = await bank_recon_svc.dissolve_clearing_group(
        db, tenant_id=claims["tenant_id"], group_id=group_id
    )
    await db.commit()
    lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], statement_id)
    data = bank_recon_svc.serialize_statement(stmt, lines)
    data["dissolve"] = result
    data["clearing_groups"] = await bank_recon_svc.list_clearing_groups(
        db, tenant_id=claims["tenant_id"], statement_id=statement_id
    )
    return env(data, "Clearing group dissolved")


@api.post("/accounting/bank-statements/{statement_id}/auto-clear")
async def auto_clear_bank_statement(
    statement_id: UuidIdValue,
    payload: BankAutoClearBody | None = None,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Apply high-confidence (default) bank↔book matches in one shot."""
    from app import bank_recon as bank_recon_svc

    body = payload or BankAutoClearBody()
    result = await bank_recon_svc.apply_auto_matches(
        db,
        tenant_id=claims["tenant_id"],
        statement_id=statement_id,
        min_confidence=body.min_confidence,
        date_window_days=body.date_window_days,
    )
    await db.commit()
    stmt = await bank_recon_svc.get_statement(db, claims["tenant_id"], statement_id)
    lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], statement_id)
    data = bank_recon_svc.serialize_statement(stmt, lines)
    data["auto_clear"] = result
    data["suggestions"] = await bank_recon_svc.auto_match_suggestions(
        db, tenant_id=claims["tenant_id"], statement_id=statement_id
    )
    return env(data, f"Auto-cleared {result['applied_count']} line(s)")


@api.post("/accounting/bank-statements/{statement_id}/lines/{line_id}/match")
async def match_bank_statement_line(
    statement_id: UuidIdValue,
    line_id: UuidIdValue,
    payload: BankStatementMatchBody,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_recon as bank_recon_svc

    # Schema BankStatementMatchBody rejects unknown keys / blank journal_line_id → 422.
    stmt = await bank_recon_svc.get_statement(db, claims["tenant_id"], statement_id)
    line = await bank_recon_svc.match_line(
        db,
        tenant_id=claims["tenant_id"],
        line_id=line_id,
        journal_line_id=payload.journal_line_id,
    )
    if line.statement_id != stmt.id:
        raise HTTPException(status_code=404, detail="Statement line not found")
    await db.commit()
    return env(bank_recon_svc.serialize_line(line), "Line matched")


@api.post("/accounting/bank-statements/{statement_id}/lines/{line_id}/unmatch")
async def unmatch_bank_statement_line(
    statement_id: UuidIdValue,
    line_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_recon as bank_recon_svc

    stmt = await bank_recon_svc.get_statement(db, claims["tenant_id"], statement_id)
    line = await bank_recon_svc.unmatch_line(db, tenant_id=claims["tenant_id"], line_id=line_id)
    if line.statement_id != stmt.id:
        raise HTTPException(status_code=404, detail="Statement line not found")
    await db.commit()
    return env(bank_recon_svc.serialize_line(line), "Line unmatched")


@api.post("/accounting/bank-statements/{statement_id}/lines/{line_id}/ignore")
async def ignore_bank_statement_line(
    statement_id: UuidIdValue,
    line_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_recon as bank_recon_svc

    stmt = await bank_recon_svc.get_statement(db, claims["tenant_id"], statement_id)
    line = await bank_recon_svc.ignore_line(db, tenant_id=claims["tenant_id"], line_id=line_id)
    if line.statement_id != stmt.id:
        raise HTTPException(status_code=404, detail="Statement line not found")
    await db.commit()
    return env(bank_recon_svc.serialize_line(line), "Line ignored")


@api.post("/accounting/bank-statements/{statement_id}/complete")
async def complete_bank_statement(
    statement_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import bank_recon as bank_recon_svc

    stmt = await bank_recon_svc.complete_statement(
        db, tenant_id=claims["tenant_id"], statement_id=statement_id
    )
    await db.commit()
    lines = await bank_recon_svc.list_statement_lines(db, claims["tenant_id"], stmt.id)
    return env(bank_recon_svc.serialize_statement(stmt, lines), "Statement reconciled")


@api.get("/accounting/cheques")
async def list_cheques(
    direction: Annotated[ChequeDirectionValue | None, Query()] = None,
    status: Annotated[ChequeStatusValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await cheques_svc.list_cheques(
        db, claims["tenant_id"], direction=direction, status=status
    )
    return env([cheques_svc.serialize_cheque(r) for r in rows])


@api.get("/accounting/cheques/{cheque_id}")
async def get_cheque_detail(
    cheque_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    row = await cheques_svc.get_cheque(db, claims["tenant_id"], cheque_id)
    return env(cheques_svc.serialize_cheque(row))


@api.post("/accounting/cheques/{cheque_id}/deposit")
async def deposit_cheque_api(
    cheque_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await cheques_svc.deposit_cheque(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], cheque_id=cheque_id
    )
    await db.commit()
    return env(cheques_svc.serialize_cheque(row), "Cheque deposited to bank")


@api.post("/accounting/cheques/{cheque_id}/clear")
async def clear_cheque_api(
    cheque_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await cheques_svc.clear_cheque(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], cheque_id=cheque_id
    )
    await db.commit()
    return env(cheques_svc.serialize_cheque(row), "Cheque cleared")


@api.post("/accounting/cheques/{cheque_id}/bounce")
async def bounce_cheque_api(
    cheque_id: UuidIdValue,
    payload: ChequeLifecycleReason,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await cheques_svc.bounce_cheque(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        cheque_id=cheque_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(cheques_svc.serialize_cheque(row), "Cheque bounced")


@api.post("/accounting/cheques/{cheque_id}/cancel")
async def cancel_cheque_api(
    cheque_id: UuidIdValue,
    payload: ChequeLifecycleReason,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await cheques_svc.cancel_cheque(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        cheque_id=cheque_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(cheques_svc.serialize_cheque(row), "Cheque cancelled")


@api.get("/accounting/settings")
async def accounting_settings(
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import numbering_settings

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(
        {
            "journal_numbering": numbering_settings(tenant, "journal_entry"),
            "cash_transfer_numbering": numbering_settings(tenant, "cash_transfer"),
        }
    )


@api.patch("/accounting/settings")
async def update_accounting_settings(
    payload: AccountingSettingsUpdate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import apply_numbering_update, numbering_settings

    if payload.journal_numbering is None and payload.cash_transfer_numbering is None:
        raise HTTPException(status_code=400, detail="No numbering fields to update")
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    if payload.journal_numbering is not None:
        apply_numbering_update(
            tenant,
            "journal_entry",
            prefix=payload.journal_numbering.prefix,
            next_number=payload.journal_numbering.next_number,
        )
    if payload.cash_transfer_numbering is not None:
        apply_numbering_update(
            tenant,
            "cash_transfer",
            prefix=payload.cash_transfer_numbering.prefix,
            next_number=payload.cash_transfer_numbering.next_number,
        )
    await db.commit()
    return env(
        {
            "journal_numbering": numbering_settings(tenant, "journal_entry"),
            "cash_transfer_numbering": numbering_settings(tenant, "cash_transfer"),
        },
        "Accounting document numbering updated",
    )


@api.get("/accounting/journal-entries")
async def list_journals(
    status: Annotated[JournalStatusFilterValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import accounting as accounting_svc

    # Schema JournalStatusFilterValue rejects blank/invalid → 422; keep allow-list
    # defense-in-depth (no silent empty filter / blank→all).
    stmt = (
        select(m.JournalEntry)
        .where(m.JournalEntry.tenant_id == claims["tenant_id"])
        .order_by(m.JournalEntry.created_at.desc())
        .limit(100)
    )
    if status is not None:
        wanted = (status or "").strip().lower()
        if not wanted:
            pass
        elif wanted not in {"posted", "unposted"}:
            raise HTTPException(
                status_code=422,
                detail="status must be posted or unposted",
            )
        else:
            stmt = stmt.where(m.JournalEntry.status == wanted)
    rows = (await db.execute(stmt)).scalars().all()
    return env([await accounting_svc.serialize_journal(db, e) for e in rows])


@api.post("/accounting/journal-entries")
@idempotent("/accounting/journal-entries")
async def create_journal(
    payload: JournalCreate,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import accounting as accounting_svc
    from app import controls as controls_svc

    await controls_svc.require_within_limit(
        db, claims, "journal_limit", sum(money_json(ln.debit or 0) for ln in payload.lines), "journal entry"
    )
    from app import limited_actions

    entry = await limited_actions.journal(db, claims, payload)
    await db.commit()
    return env(await accounting_svc.serialize_journal(db, entry), "Journal entry posted")


@api.get("/accounting/period")
async def accounting_period_status(
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import accounting as accounting_svc

    return env(await accounting_svc.period_status(db, claims["tenant_id"]))


@api.post("/accounting/period/close")
async def accounting_period_close(
    payload: PeriodCloseBody,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    """BR-10.2 — close books through an inclusive calendar date."""
    from app import accounting as accounting_svc

    parsed = reports_svc.parse_date(payload.through_date)
    status = await accounting_svc.close_books(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        through_date=accounting_svc.as_calendar_date(parsed),
        reason=payload.reason,
    )
    await db.commit()
    return env(status, "Books closed")


@api.post("/accounting/period/reopen")
async def accounting_period_reopen(
    payload: PeriodReopenBody,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    """BR-10.2 — reopen books (earlier through_date or clear)."""
    from app import accounting as accounting_svc

    parsed = reports_svc.parse_date(payload.through_date)
    status = await accounting_svc.reopen_books(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        through_date=accounting_svc.as_calendar_date(parsed),
        reason=payload.reason,
    )
    await db.commit()
    return env(status, "Books reopened")


@api.post("/accounting/journal-entries/{entry_id}/unpost")
async def unpost_journal(
    entry_id: UuidIdValue,
    payload: JournalUnpost,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import accounting as accounting_svc

    entry = await accounting_svc.unpost_journal_entry(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        entry_id=entry_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await accounting_svc.serialize_journal(db, entry), "Journal entry unposted")


@api.post("/accounting/journal-entries/{entry_id}/attachment")
async def upload_journal_attachment(
    entry_id: UuidIdValue,
    file: UploadFile = File(...),
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import accounting as accounting_svc

    entry = await accounting_svc.get_journal_entry(db, claims["tenant_id"], entry_id)
    stored = await storage_svc.save_upload(
        tenant_id=claims["tenant_id"],
        category="journals",
        upload=file,
        allowed_types=storage_svc.ATTACHMENT_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_ATTACHMENT_BYTES),
    )
    if entry.attachment_url and "://" not in entry.attachment_url:
        storage_svc.delete_key(entry.attachment_url, tenant_id=claims["tenant_id"])
    entry.attachment_url = stored.key
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="accounting",
        action="journal_attachment_upload",
        entity="journal_entry",
        entity_id=entry.id,
        details={"key": stored.key, "size": stored.size, "content_type": stored.content_type},
    )
    await db.commit()
    data = await accounting_svc.serialize_journal(db, entry)
    data["uploaded"] = {
        "key": stored.key,
        "size": stored.size,
        "content_type": stored.content_type,
        "filename": stored.original_filename,
    }
    return env(data, "Attachment uploaded")


@api.get("/accounting/journal-entries/{entry_id}/attachment")
async def download_journal_attachment(
    entry_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import accounting as accounting_svc

    entry = await accounting_svc.get_journal_entry(db, claims["tenant_id"], entry_id)
    if not entry.attachment_url:
        raise HTTPException(status_code=404, detail="No attachment uploaded")
    if "://" in entry.attachment_url:
        raise HTTPException(
            status_code=400,
            detail="Attachment is an external URL; open attachment_url directly",
        )
    return storage_svc.media_response(
        entry.attachment_url, tenant_id=claims["tenant_id"], as_attachment=True
    )


@api.delete("/accounting/journal-entries/{entry_id}/attachment")
async def delete_journal_attachment(
    entry_id: UuidIdValue,
    claims=Depends(require_permission("accounting", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import accounting as accounting_svc

    entry = await accounting_svc.get_journal_entry(db, claims["tenant_id"], entry_id)
    if not entry.attachment_url:
        raise HTTPException(status_code=404, detail="No attachment uploaded")
    if "://" not in entry.attachment_url:
        storage_svc.delete_key(entry.attachment_url, tenant_id=claims["tenant_id"])
    entry.attachment_url = None
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="accounting",
        action="journal_attachment_delete",
        entity="journal_entry",
        entity_id=entry.id,
    )
    await db.commit()
    return env(await accounting_svc.serialize_journal(db, entry), "Attachment removed")


async def _financial_location_kwargs(
    db: AsyncSession, claims: dict, store_id: str | None, branch_id: str | None
) -> dict:
    from app import store_access as store_access_svc

    if store_id:
        await store_access_svc.assert_store_access(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            store_id=store_id,
        )
    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    return {
        "store_id": store_id or None,
        "branch_id": branch_id or None,
        "limit_store_ids": allowed,
    }


@api.get("/accounting/trial-balance")
async def get_trial_balance(
    as_of: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Optional location filters ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/
    # `http://…`/non-UUID → **422** (was free `str`; garbage could reach store/branch lookup).
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import ensure_default_accounts, trial_balance

    await ensure_default_accounts(db, claims["tenant_id"])
    await db.commit()
    loc = await _financial_location_kwargs(db, claims, store_id, branch_id)
    return env(
        await trial_balance(
            db,
            claims["tenant_id"],
            as_of=reports_svc.parse_date(as_of, end_of_day=True),
            **loc,
        )
    )


@api.get("/accounting/profit-loss")
async def get_profit_loss(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Same UuidIdValue Query honesty as trial-balance location filters.
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import ensure_default_accounts, profit_and_loss

    await ensure_default_accounts(db, claims["tenant_id"])
    await db.commit()
    loc = await _financial_location_kwargs(db, claims, store_id, branch_id)
    return env(
        await profit_and_loss(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            **loc,
        )
    )


@api.get("/reports/profit-loss")
async def report_profit_loss(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import ensure_default_accounts, profit_and_loss

    await ensure_default_accounts(db, claims["tenant_id"])
    await db.commit()
    loc = await _financial_location_kwargs(db, claims, store_id, branch_id)
    return env(
        await profit_and_loss(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            **loc,
        )
    )


@api.get("/reports/trial-balance")
async def report_trial_balance(
    as_of: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    return await get_trial_balance(
        as_of=as_of,
        store_id=store_id,
        branch_id=branch_id,
        claims=claims,
        db=db,
    )


@api.get("/reports/cash-flow")
async def report_cash_flow(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    loc = await _financial_location_kwargs(db, claims, store_id, branch_id)
    return env(
        await reports_svc.cash_flow(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            **loc,
        )
    )


@api.get("/reports/balance-sheet")
async def report_balance_sheet(
    as_of: Annotated[IsoDateQueryValue | None, Query()] = None,
    # omit → no compare; blank/invalid → 422 (was free str → service 400; "" → no compare)
    compare: Annotated[BalanceSheetCompareValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    loc = await _financial_location_kwargs(db, claims, store_id, branch_id)
    return env(
        await reports_svc.balance_sheet(
            db,
            claims["tenant_id"],
            as_of=reports_svc.parse_date(as_of, end_of_day=True),
            compare=compare,
            **loc,
        )
    )


@api.get("/accounting/balance-sheet")
async def accounting_balance_sheet(
    as_of: Annotated[IsoDateQueryValue | None, Query()] = None,
    compare: Annotated[BalanceSheetCompareValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    loc = await _financial_location_kwargs(db, claims, store_id, branch_id)
    return env(
        await reports_svc.balance_sheet(
            db,
            claims["tenant_id"],
            as_of=reports_svc.parse_date(as_of, end_of_day=True),
            compare=compare,
            **loc,
        )
    )


@api.get("/accounting/accounts/{account_id}/statement")
async def accounting_account_statement(
    account_id: UuidIdValue,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("accounting", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import account_statement

    return env(
        await account_statement(
            db,
            claims["tenant_id"],
            account_id,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
        )
    )


@api.get("/reports/account-statement")
async def reports_account_statement(
    account_id: UuidIdValue,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.accounting import account_statement

    return env(
        await account_statement(
            db,
            claims["tenant_id"],
            account_id,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
        )
    )


@api.get("/reports/export")
async def reports_export(
    # required; blank/unknown → 422 (was free str → service 400)
    report_type: Annotated[ReportTypeValue, Query()],
    # omit → csv; blank/invalid → 422 (was `fmt or "csv"`)
    format: Annotated[ReportExportFormatValue, Query()] = "csv",
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # omit/`null` → export default year; <2000/>2100 → **422** (was free int)
    year: Annotated[int, Query(ge=2000, le=2100)] | None = None,
    # omit/`null` → export default month; <1/>12 → **422** (was free int)
    month: Annotated[int, Query(ge=1, le=12)] | None = None,
    # Optional location/category filters ∈ UuidIdValue; omit/`null` OK; blank/`!!!`/
    # `http://…`/non-UUID → **422** (was free `str`).
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    # omit → export default (tax_filing_gh → GH); blank/unsupported → 422
    jurisdiction: Annotated[TaxFilingJurisdictionValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    category_id: Annotated[UuidIdValue | None, Query()] = None,
    # omit/`null` → export default horizon; 0/negative/>365 → **422** (was free int)
    days: Annotated[int, Query(ge=1, le=365)] | None = None,
    as_of: Annotated[IsoDateQueryValue | None, Query()] = None,
    # omit → no compare; blank/invalid → 422 (same Literal as balance-sheet routes)
    compare: Annotated[BalanceSheetCompareValue | None, Query()] = None,
    department_id: Annotated[UuidIdValue | None, Query()] = None,
    # omit → report default (stock counts stay completed; others stay unfiltered).
    # blank/unknown → 422. A status valid here but not for that report is still 422 in the service.
    status: Annotated[ReportExportStatusValue | None, Query()] = None,
    reason: Annotated[ReportExportReasonValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    await store_access_svc.assert_warehouse_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=warehouse_id,
    )
    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    from app.sales_reports import may_see_sales_cost

    content, media, filename = await report_export_svc.export_report(
        db,
        claims["tenant_id"],
        report_type,
        format,
        from_date=from_date,
        to_date=to_date,
        date=date,
        year=year,
        month=month,
        warehouse_id=warehouse_id,
        jurisdiction=jurisdiction,
        store_id=scope["store_id"],
        store_ids=scope["store_ids"],
        branch_id=branch_id or None,
        category_id=category_id or None,
        days=days,
        as_of=as_of or None,
        compare=compare or None,
        department_id=department_id or None,
        status=status or None,
        reason=reason or None,
        include_cost=may_see_sales_cost(claims),
    )
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.get("/reports/exportable")
async def reports_exportable(claims=Depends(require_permission("reports", "read"))):
    return env(
        {
            "types": sorted(report_export_svc.EXPORTABLE),
            "formats": sorted(report_export_svc.EXPORT_FORMATS),
        }
    )


@api.get("/reports/schedules")
async def report_schedules_list(
    enabled: bool | None = None,
    frequency: Annotated[ScheduleFrequencyValue | None, Query()] = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    # enabled: FastAPI bool Query (omit → all; invalid → 422).
    # frequency: ScheduleFrequencyValue rejects blank/invalid → 422; service allow-list
    # remains defense-in-depth.
    rows = await report_schedules_svc.list_schedules(
        db,
        claims["tenant_id"],
        enabled=enabled,
        frequency=frequency,
    )
    return env([report_schedules_svc.serialize_schedule(r) for r in rows])


@api.post("/reports/schedules")
async def report_schedules_create(
    payload: ReportScheduleCreate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    row = await report_schedules_svc.create_schedule(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        name=payload.name,
        report_type=payload.report_type,
        format=payload.format,
        frequency=payload.frequency,
        weekday=payload.weekday,
        hour_utc=payload.hour_utc,
        recipients=payload.recipients,
        enabled=payload.enabled,
    )
    await db.commit()
    return env(report_schedules_svc.serialize_schedule(row), "Report schedule created")


@api.patch("/reports/schedules/{schedule_id}")
async def report_schedules_patch(
    schedule_id: UuidIdValue,
    payload: ReportScheduleUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    row = await report_schedules_svc.update_schedule(
        db,
        claims["tenant_id"],
        schedule_id,
        name=data.get("name"),
        report_type=data.get("report_type"),
        format=data.get("format"),
        frequency=data.get("frequency"),
        weekday=data.get("weekday"),
        hour_utc=data.get("hour_utc"),
        recipients=data.get("recipients"),
        enabled=data.get("enabled"),
    )
    await db.commit()
    return env(report_schedules_svc.serialize_schedule(row), "Report schedule updated")


@api.delete("/reports/schedules/{schedule_id}")
async def report_schedules_delete(
    schedule_id: UuidIdValue,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    await report_schedules_svc.delete_schedule(db, claims["tenant_id"], schedule_id)
    await db.commit()
    return env({"id": schedule_id}, "Report schedule deleted")


@api.post("/reports/schedules/{schedule_id}/run")
async def report_schedules_run(
    schedule_id: UuidIdValue,
    force: bool = True,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    row = await report_schedules_svc.get_schedule(db, claims["tenant_id"], schedule_id)
    result = await report_schedules_svc.run_schedule(
        db,
        tenant_id=claims["tenant_id"],
        schedule=row,
        force=force,
    )
    await db.commit()
    if result.get("ran"):
        return env(result, "Report emailed")
    return env(result)


@api.post("/reports/schedules/run-due")
async def report_schedules_run_due(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await report_schedules_svc.run_due_schedules_for_tenant(db, claims["tenant_id"])
    await db.commit()
    return env(result)


@api.get("/reports/sales/daily")
async def report_sales_daily(
    date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Optional store ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach store lookup).
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.sales_daily(
            db,
            claims["tenant_id"],
            reports_svc.parse_date(date),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/monthly")
async def report_sales_monthly(
    # omit/`null` → current UTC year; <2000/>2100 → **422** (was free int)
    year: Annotated[int, Query(ge=2000, le=2100)] | None = None,
    # omit/`null` → current UTC month; <1/>12 → **422** (was free int)
    month: Annotated[int, Query(ge=1, le=12)] | None = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.utcnow()
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.sales_monthly(
            db,
            claims["tenant_id"],
            year or now.year,
            month or now.month,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/products")
async def report_sales_products(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    # Optional category ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach category lookup).
    category_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-14.1 — product sales with optional store / category filters."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    from app.sales_reports import may_see_sales_cost

    return env(
        await reports_svc.sales_by_product(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            category_id=category_id or None,
            include_cost=may_see_sales_cost(claims),
        )
    )


@api.get("/reports/sales/customers")
async def report_sales_customers(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    limit: int | None = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-14.1 — top customers by revenue and sale frequency."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.sales_by_customer(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            limit=limit,
        )
    )


@api.get("/reports/sales/returns")
async def report_sales_returns(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Optional customer ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach party lookup).
    customer_id: Annotated[UuidIdValue | None, Query()] = None,
    reason: Annotated[SalesReturnReportReasonValue | None, Query()] = None,
    status: Annotated[ReturnReportStatusValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-14.1 — sales return summary by reason / customer."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.sales_returns_summary(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            customer_id=customer_id or None,
            reason=reason,
            status=status,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/cashiers")
async def report_sales_cashiers(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    period: Annotated[Literal["day", "week", "month"], Query()] = "day",
    cashier_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cashier_reports as cashier_reports_svc
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=store_id
    )
    return env(
        await cashier_reports_svc.retail_performance(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            period=period,
            cashier_id=cashier_id,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/cashiers/transactions")
async def report_sales_cashier_transactions(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    cashier_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cashier_reports as cashier_reports_svc
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], store_id=store_id
    )
    return env(
        await cashier_reports_svc.retail_transactions(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            cashier_id=cashier_id,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            limit=limit,
        )
    )


@api.get("/reports/sales/salesperson")
async def report_sales_salesperson(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Optional department ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach department lookup).
    department_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.sales_by_salesperson(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            department_id=department_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/by-store")
async def report_sales_by_store(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    department_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    chosen = scope["store_id"]
    return env(
        await reports_svc.sales_by_store(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            department_id=department_id or None,
            store_ids=[chosen] if chosen else scope["store_ids"],
        )
    )


@api.get("/reports/sales/by-department")
async def report_sales_by_department(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    department_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-2.5 — sales aggregated by seller department; optional department filter."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    chosen = scope["store_id"]
    return env(
        await reports_svc.sales_by_department(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            department_id=department_id or None,
            store_ids=[chosen] if chosen else scope["store_ids"],
        )
    )


async def _sales_report_scope(db, claims, store_id):
    from app import store_access as store_access_svc

    return await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )


@api.get("/reports/sales/transactions")
async def report_sales_transactions(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import reports as reports_svc
    from app import sales_reports as sales_reports_svc

    scope = await _sales_report_scope(db, claims, store_id)
    return env(
        await sales_reports_svc.completed_sales(
            db,
            claims,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/lines")
async def report_sales_lines(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    category_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import reports as reports_svc
    from app import sales_reports as sales_reports_svc

    scope = await _sales_report_scope(db, claims, store_id)
    return env(
        await sales_reports_svc.product_lines(
            db,
            claims,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            category_id=category_id or None,
            include_cost=sales_reports_svc.may_see_sales_cost(claims),
        )
    )


@api.get("/reports/sales/payments")
async def report_sales_payments(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import reports as reports_svc
    from app import sales_reports as sales_reports_svc

    scope = await _sales_report_scope(db, claims, store_id)
    return env(
        await sales_reports_svc.payment_methods(
            db,
            claims,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/discounts")
async def report_sales_discounts(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import reports as reports_svc
    from app import sales_reports as sales_reports_svc

    scope = await _sales_report_scope(db, claims, store_id)
    return env(
        await sales_reports_svc.discount_lines(
            db,
            claims,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/pos")
async def report_sales_pos(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import reports as reports_svc
    from app import sales_reports as sales_reports_svc
    from app.industry_dashboard import assert_pos_history_for_industry

    assert_pos_history_for_industry(claims)
    scope = await _sales_report_scope(db, claims, store_id)
    return env(
        await sales_reports_svc.pos_sales(
            db,
            claims,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/sales/quotations")
async def report_sales_quotations(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import reports as reports_svc
    from app import sales_reports as sales_reports_svc

    sales_reports_svc.assert_quotation_reports(claims)
    return env(
        await sales_reports_svc.quotations_report(
            db,
            claims,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
        )
    )


@api.get("/reports/sales/credit")
async def report_sales_credit(
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import sales_reports as sales_reports_svc

    scope = await _sales_report_scope(db, claims, store_id)
    return env(
        await sales_reports_svc.credit_outstanding(
            db,
            claims,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/inventory/balance")
async def report_inventory_balance(
    # Same UuidIdValue Query honesty as low-stock / expiry location filters.
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.inventory_balance(
            db,
            claims["tenant_id"],
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/inventory/valuation")
async def report_inventory_valuation(
    method: Annotated[InventoryValuationMethodValue, Query()] = "standard",
    # Same UuidIdValue Query honesty as low-stock / expiry / balance location filters.
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.inventory_valuation(
            db,
            claims["tenant_id"],
            method=method,
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/inventory/movements")
async def report_inventory_movements(
    # Same UuidIdValue Query honesty as GET /inventory/movements.
    product_id: Annotated[UuidIdValue | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    movement_type: Annotated[MovementTypeValue | None, Query()] = None,
    created_by: Annotated[UuidIdValue | None, Query()] = None,
    reason: Annotated[StockAdjustReasonValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.inventory_movements(
            db,
            claims["tenant_id"],
            product_id=product_id,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            movement_type=movement_type or None,
            created_by=created_by or None,
            reason=reason or None,
        )
    )


@api.get("/reports/inventory/low-stock")
async def report_low_stock(
    # Optional location filters ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/
    # `http://…`/non-UUID → **422** (was free `str`; garbage could reach store/warehouse lookup).
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.inventory_low_stock(
            db,
            claims["tenant_id"],
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            warehouse_id=warehouse_id,
        )
    )


@api.get("/reports/inventory/expiry")
async def report_inventory_expiry(
    # omit → 30; 0/negative/>365 → **422** (was free int; Reports UI max was 3650)
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    # Same UuidIdValue Query honesty as low-stock location filters.
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-14.2 — batches nearing expiry (pharmacy/food)."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.inventory_expiry(
            db,
            claims["tenant_id"],
            within_days=days,
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/pharmacy/rx-activity")
async def report_pharmacy_rx_activity(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    return env(
        await reports_svc.pharmacy_rx_activity(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date),
        )
    )


@api.get("/reports/inventory/transfers")
async def report_inventory_transfers(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    status: Annotated[TransferReportStatusValue | None, Query()] = None,
    # Optional store filters ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/
    # non-UUID → **422** (was free `str`; garbage could reach store lookup).
    from_store_id: Annotated[UuidIdValue | None, Query()] = None,
    to_store_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-13.2 — inter-store transfer history and aggregates."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.inventory_transfers(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            status=status,
            from_store_id=from_store_id or None,
            to_store_id=to_store_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/inventory/stock-counts")
async def report_inventory_stock_counts(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Same UuidIdValue Query honesty as other inventory report location filters.
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    variance_only: bool = True,
    status: Annotated[StockCountReportStatusValue, Query()] = "completed",
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-5.2 — physical stock count variance report."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.inventory_stock_counts(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
            variance_only=variance_only,
            status=status,
        )
    )


@api.get("/reports/purchases/summary")
async def report_purchases_summary(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Optional location ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach warehouse/store lookup).
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.purchases_summary(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/purchases/suppliers")
async def report_purchases_suppliers(
    # Optional supplier ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach party lookup).
    supplier_id: Annotated[UuidIdValue | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.purchases_by_supplier(
            db,
            claims["tenant_id"],
            supplier_id=supplier_id,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/purchases/pending-orders")
async def report_purchases_pending_orders(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    supplier_id: Annotated[UuidIdValue | None, Query()] = None,
    status: Annotated[PendingPoReportStatusValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-14.3 — POs not yet fully received (draft/sent/partially_received)."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.purchases_pending_orders(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            supplier_id=supplier_id or None,
            status=status,
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/purchases/returns")
async def report_purchases_returns(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    supplier_id: Annotated[UuidIdValue | None, Query()] = None,
    reason: Annotated[PurchaseReturnReportReasonValue | None, Query()] = None,
    status: Annotated[ReturnReportStatusValue | None, Query()] = None,
    warehouse_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-14.3 — purchase return summary by reason / supplier."""
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.purchases_returns_summary(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            supplier_id=supplier_id or None,
            reason=reason,
            status=status,
            warehouse_id=warehouse_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/expenses/summary")
async def report_expenses_summary(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Optional filters ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach category/branch/department/store lookup).
    category_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    department_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.expenses_summary(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            category_id=category_id or None,
            branch_id=branch_id or None,
            department_id=department_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/expenses/budget-vs-actual")
async def report_expenses_budget_vs_actual(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    category_id: Annotated[UuidIdValue | None, Query()] = None,
    branch_id: Annotated[UuidIdValue | None, Query()] = None,
    department_id: Annotated[UuidIdValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await reports_svc.budget_vs_actual(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            category_id=category_id or None,
            branch_id=branch_id or None,
            department_id=department_id or None,
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/credit/aging")
async def credit_aging(
    kind: Annotated[CreditAgingKindValue, Query()] = "receivable",
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    # Schema CreditAgingKindValue rejects blank/invalid → 422 (no silent AR for "Payable"/garbage).
    if kind == "payable":
        # credit:write implies credit:read in has_permission; cashiers use write at the till
        # and must not see supplier AP aging.
        role = claims.get("role") or ""
        overrides = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
        credit_overrides = {"credit": overrides["credit"]} if overrides and "credit" in overrides else overrides
        if not has_explicit_permission(role, "credit", "read", overrides=credit_overrides):
            raise HTTPException(status_code=403, detail="Missing permission: credit:read")
        return env(await credit_svc.ap_aging(db, claims["tenant_id"]))
    return env(await credit_svc.ar_aging(db, claims["tenant_id"]))


@api.get("/credit/settings")
async def credit_settings(
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(credit_svc.early_pay_settings(tenant))


@api.patch("/credit/settings")
async def update_credit_settings(
    payload: EarlyPaySettingsUpdate,
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    tenant.early_pay_discount_pct = payload.early_pay_discount_pct
    tenant.early_pay_discount_days = payload.early_pay_discount_days
    await db.commit()
    return env(credit_svc.early_pay_settings(tenant), "Early payment terms updated")


@api.get("/credit/exchange-rates")
async def list_exchange_rates(
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import fx as fx_svc

    tenant = (
        await db.execute(select(m.Tenant).where(m.Tenant.id == claims["tenant_id"]))
    ).scalar_one()
    base = await fx_svc.get_base_currency(db, claims["tenant_id"])
    rows = await fx_svc.list_rates(db, claims["tenant_id"])
    return env(
        {
            "base_currency": base,
            "fx_auto_refresh": bool(getattr(tenant, "fx_auto_refresh", True)),
            "fx_provider": settings.FX_PROVIDER,
            "rates": [fx_svc.serialize_rate(r) for r in rows],
        }
    )


@api.post("/credit/exchange-rates/refresh")
async def refresh_exchange_rates(
    payload: ExchangeRateRefresh = ExchangeRateRefresh(),
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import fx as fx_svc

    result = await fx_svc.refresh_tenant_rates(
        db,
        tenant_id=claims["tenant_id"],
        currencies=payload.currencies,
        create_missing=True,
    )
    await db.commit()
    return env(result, "Exchange rates refreshed from live feed")


@api.patch("/credit/exchange-rates/settings")
async def update_fx_auto_refresh(
    payload: FxAutoRefreshUpdate,
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    tenant = (
        await db.execute(select(m.Tenant).where(m.Tenant.id == claims["tenant_id"]))
    ).scalar_one()
    tenant.fx_auto_refresh = bool(payload.fx_auto_refresh)
    await db.commit()
    return env(
        {"fx_auto_refresh": bool(tenant.fx_auto_refresh)},
        "FX auto-refresh updated",
    )


@api.put("/credit/exchange-rates/{currency_code}")
async def upsert_exchange_rate(
    # Path + body CurrencyCodeValue → 422 on blank/non-ISO (was late service **400**)
    currency_code: Annotated[CurrencyCodeValue, Path()],
    payload: ExchangeRateUpsert,
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import fx as fx_svc

    row = await fx_svc.upsert_rate(
        db,
        tenant_id=claims["tenant_id"],
        currency_code=payload.currency_code or currency_code,
        rate_to_base=payload.rate_to_base,
        source="manual",
    )
    await db.commit()
    return env(fx_svc.serialize_rate(row), "Exchange rate saved")


@api.delete("/credit/exchange-rates/{currency_code}")
async def delete_exchange_rate(
    currency_code: Annotated[CurrencyCodeValue, Path()],
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import fx as fx_svc

    await fx_svc.delete_rate(db, claims["tenant_id"], currency_code)
    await db.commit()
    return env({"currency_code": currency_code.upper()}, "Exchange rate deleted")


@api.get("/credit/invoices/{invoice_id}/early-discount")
async def invoice_early_discount_quote(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    ep = credit_svc.early_pay_settings(tenant)
    inv = await sales_svc.get_invoice(db, claims["tenant_id"], invoice_id)
    quote = credit_svc.invoice_early_discount(
        inv,
        pct=ep["early_pay_discount_pct"],
        days=ep["early_pay_discount_days"],
    )
    return env({"invoice_id": inv.id, "invoice_number": inv.invoice_number, **quote})


@api.get("/credit/purchase-invoices/{invoice_id}/early-discount")
async def purchase_invoice_early_discount_quote(
    invoice_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    ep = credit_svc.early_pay_settings(tenant)
    inv = await purchasing_svc.get_purchase_invoice(db, claims["tenant_id"], invoice_id)
    quote = credit_svc.purchase_invoice_early_discount(
        inv,
        pct=ep["early_pay_discount_pct"],
        days=ep["early_pay_discount_days"],
    )
    return env({"invoice_id": inv.id, "invoice_number": inv.invoice_number, **quote})


@api.get("/credit/customers/{customer_id}/statement")
async def customer_credit_statement(
    customer_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await credit_svc.customer_statement(db, claims["tenant_id"], customer_id))


@api.get("/credit/customers/{customer_id}/statement/print")
async def print_customer_credit_statement(
    customer_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Printable statement of account (HTML, or A4 PDF with format=pdf)."""
    from app.document_print import build_customer_statement_print, print_response

    statement = await credit_svc.customer_statement(db, claims["tenant_id"], customer_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    payload = build_customer_statement_print(statement, tenant=tenant)
    name = str((statement.get("customer") or {}).get("name") or customer_id).replace(" ", "_")
    return print_response(payload, tenant=tenant, fmt=format, filename=f"statement_{name}.pdf")


@api.post("/credit/customers/{customer_id}/statement/send")
async def send_customer_credit_statement(
    customer_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Email the statement of account with the PDF attached. Optional Query `to` ∈ EmailStr; omit → customer email."""
    from app import document_email as document_email_svc

    statement, delivery = await document_email_svc.send_customer_statement(
        db, tenant_id=claims["tenant_id"], customer_id=customer_id, to=str(to) if to is not None else None
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="credit",
        action="customer_statement_email",
        entity="party",
        entity_id=customer_id,
        details=delivery,
    )
    await db.commit()
    return env(
        {"customer_id": customer_id, "outstanding_balance": statement.get("outstanding_balance"), "delivery": delivery},
        f"Statement emailed to {delivery['to']}",
    )


@api.get("/customers/{customer_id}/history")
async def customer_history(
    customer_id: UuidIdValue,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-7.1 — customer purchase / return / payment history."""
    return env(
        await credit_svc.customer_history(
            db,
            claims["tenant_id"],
            customer_id,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
        )
    )


@api.get("/credit/suppliers/{supplier_id}/statement")
async def supplier_credit_statement(
    supplier_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await credit_svc.supplier_statement(db, claims["tenant_id"], supplier_id))


@api.get("/suppliers/{supplier_id}/history")
async def supplier_history(
    supplier_id: UuidIdValue,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-6.1 — supplier purchase / return / payment history."""
    return env(
        await credit_svc.supplier_history(
            db,
            claims["tenant_id"],
            supplier_id,
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
        )
    )


@api.patch("/customers/{customer_id}/credit-limit")
async def update_customer_credit_limit(
    customer_id: UuidIdValue,
    payload: CreditLimitUpdate,
    claims=Depends(require_permission("credit", "approve")),
    db: AsyncSession = Depends(get_db),
):
    customer = (
        await db.execute(
            select(m.Party).where(
                m.Party.id == customer_id,
                m.Party.tenant_id == claims["tenant_id"],
                m.Party.kind == "customer",
            )
        )
    ).scalar_one_or_none()
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    customer.credit_limit = payload.credit_limit
    if payload.payment_terms_days is not None:
        customer.payment_terms_days = payload.payment_terms_days
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="credit",
        action="credit_limit_update",
        entity="customer",
        entity_id=customer.id,
        details={
            "credit_limit": money_json(customer.credit_limit),
            "payment_terms_days": int(customer.payment_terms_days or 30),
        },
    )
    await db.commit()
    return env(
        {
            "id": customer.id,
            "name": customer.name,
            "credit_limit": money_json(customer.credit_limit),
            "payment_terms_days": int(customer.payment_terms_days or 30),
            "balance": money_json(customer.balance),
        }
    )


@api.get("/customers/{customer_id}/credit")
async def customer_credit(
    customer_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-7.1 — customer balance + credit limit + open credit sales."""
    return env(await credit_svc.customer_credit_info(db, claims["tenant_id"], customer_id))


@api.get("/customers/{customer_id}/outstanding")
async def customer_outstanding(
    customer_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    invoices = (
        await db.execute(
            select(m.SalesInvoice).where(
                m.SalesInvoice.tenant_id == claims["tenant_id"],
                m.SalesInvoice.customer_id == customer_id,
                m.SalesInvoice.status.in_(["posted", "sent", "partial", "overdue"]),
            )
        )
    ).scalars().all()
    rows = []
    for inv in invoices:
        due = max(money_json(inv.total_amount) - money_json(inv.paid_amount or 0), 0)
        if due <= 0:
            continue
        rows.append(
            {
                "invoice_id": inv.id,
                "invoice_number": inv.invoice_number,
                "amount": money_json(due),
                "due_date": inv.due_date,
                "status": inv.status,
            }
        )
    return env(rows)


@api.post("/customers/{customer_id}/payments")
@idempotent("/customers/{id}/payments")
async def customer_payment_alias(
    customer_id: UuidIdValue,
    payload: CustomerPaymentCreate,
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    payment = await sales_svc.record_customer_payment(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        customer_id=customer_id,
        amount=payload.amount,
        sales_invoice_id=payload.sales_invoice_id,
        payment_method=payload.payment_method,
        reference=payload.reference,
        notes=payload.notes,
        cheque_number=payload.cheque_number,
        bank_name=payload.bank_name,
        cheque_date=reports_svc.parse_date(payload.cheque_date),
        apply_early_discount=payload.apply_early_discount,
        liquid_account_id=payload.liquid_account_id,
        currency=payload.currency,
        exchange_rate=payload.exchange_rate,
    )
    await db.commit()
    return env(
        {
            "id": payment.id,
            "payment_number": payment.payment_number,
            "amount": money_json(payment.amount),
            "currency": getattr(payment, "currency", None) or "",
            "exchange_rate": money_json(getattr(payment, "exchange_rate", None), default=1),
            "fx_gain_loss": money_json(getattr(payment, "fx_gain_loss", 0) or 0),
        },
        "Payment recorded",
    )


@api.get("/suppliers/{supplier_id}/credit")
async def supplier_credit(
    supplier_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-6.1 — supplier outstanding payable balance + open bills."""
    return env(await credit_svc.supplier_credit_info(db, claims["tenant_id"], supplier_id))


@api.get("/suppliers/{supplier_id}/outstanding")
async def supplier_outstanding(
    supplier_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    orders = (
        await db.execute(
            select(m.PurchaseOrder).where(
                m.PurchaseOrder.tenant_id == claims["tenant_id"],
                m.PurchaseOrder.supplier_id == supplier_id,
                m.PurchaseOrder.status.in_(["sent", "partially_received", "received"]),
            )
        )
    ).scalars().all()
    invoices = (
        await db.execute(
            select(m.PurchaseInvoice).where(
                m.PurchaseInvoice.tenant_id == claims["tenant_id"],
                m.PurchaseInvoice.supplier_id == supplier_id,
                m.PurchaseInvoice.status.in_(["unpaid", "partial", "overdue"]),
            )
        )
    ).scalars().all()
    out = []
    for inv in invoices:
        due = max(money_json(inv.total_amount) - money_json(inv.paid_amount or 0), 0)
        if due <= 0:
            continue
        out.append(
            {
                "purchase_invoice_id": inv.id,
                "invoice_number": inv.invoice_number,
                "purchase_order_id": inv.purchase_order_id,
                "amount": money_json(due),
                "due_date": inv.due_date,
                "status": inv.status,
                "document_type": "purchase_invoice",
            }
        )
    invoiced_pos = {i.purchase_order_id for i in invoices if i.purchase_order_id}
    for po in orders:
        if po.id in invoiced_pos:
            continue
        due = max(money_json(po.total_amount) - money_json(po.paid_amount or 0), 0)
        if due <= 0:
            continue
        out.append(
            {
                "purchase_order_id": po.id,
                "po_number": po.po_number,
                "amount": money_json(due),
                "due_date": po.due_date,
                "status": po.status,
                "document_type": "purchase_order",
            }
        )
    return env(out)


@api.get("/suppliers/{supplier_id}/payment-schedule")
async def supplier_payment_schedule(
    supplier_id: UuidIdValue,
    claims=Depends(require_permission("credit", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import credit as credit_svc

    data = await credit_svc.supplier_payment_schedule(
        db, claims["tenant_id"], supplier_id
    )
    await db.commit()
    return env(data)


@api.post("/suppliers/{supplier_id}/payments")
@idempotent("/suppliers/{id}/payments")
async def supplier_payment(
    supplier_id: UuidIdValue,
    payload: SupplierPaymentCreate,
    claims=Depends(require_permission("credit", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.rbac import has_explicit_permission

    role = claims.get("role", "")
    overrides = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    # Till credit is credit:write only. Supplier payments also need credit:read.
    if not has_explicit_permission(role, "credit", "read", overrides=overrides):
        raise HTTPException(status_code=403, detail="Missing permission: credit:read")
    payment = await purchasing_svc.record_supplier_payment(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        supplier_id=supplier_id,
        amount=payload.amount,
        purchase_order_id=payload.purchase_order_id,
        purchase_invoice_id=payload.purchase_invoice_id,
        payment_method=payload.payment_method,
        reference=payload.reference,
        notes=payload.notes,
        cheque_number=payload.cheque_number,
        bank_name=payload.bank_name,
        cheque_date=reports_svc.parse_date(payload.cheque_date),
        liquid_account_id=payload.liquid_account_id,
        apply_early_discount=payload.apply_early_discount,
        currency=payload.currency,
        exchange_rate=payload.exchange_rate,
    )
    await db.commit()
    return env(
        {
            "id": payment.id,
            "payment_number": payment.payment_number,
            "amount": money_json(payment.amount),
            "early_payment_discount": money_json(
                getattr(payment, "early_payment_discount", 0) or 0
            ),
            "currency": getattr(payment, "currency", None) or "",
            "exchange_rate": money_json(getattr(payment, "exchange_rate", None), default=1),
            "fx_gain_loss": money_json(getattr(payment, "fx_gain_loss", 0) or 0),
        },
        "Supplier payment recorded",
    )


@api.get("/purchasing/payments/{payment_id}/print")
async def print_supplier_payment(
    payment_id: UuidIdValue,
    format: Annotated[DocumentPrintFormatValue | None, Query()] = None,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    """Printable supplier payment receipt HTML or A4 PDF."""
    from app.document_print import (
        build_supplier_payment_print,
        get_supplier_payment,
        print_response,
    )
    from app.rbac import has_permission

    role = claims.get("role", "")
    perms = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    if not (
        has_permission(role, "purchasing", "read", overrides=perms)
        or has_permission(role, "credit", "read", overrides=perms)
    ):
        raise HTTPException(
            status_code=403, detail="Missing permission: purchasing:read or credit:read"
        )
    payment = await get_supplier_payment(db, claims["tenant_id"], payment_id)
    assert_record_access(claims, payment.created_by)
    supplier = await purchasing_svc.get_supplier(db, claims["tenant_id"], payment.supplier_id)
    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    bill_number = ""
    if payment.purchase_invoice_id:
        bill = await db.get(m.PurchaseInvoice, payment.purchase_invoice_id)
        if bill and bill.tenant_id == claims["tenant_id"]:
            bill_number = bill.invoice_number or ""
    payload = build_supplier_payment_print(
        payment, tenant=tenant, supplier=supplier, bill_number=bill_number
    )
    return print_response(
        payload,
        tenant=tenant,
        fmt=format,
        filename=f"supplier_payment_{payment.payment_number or payment_id}.pdf",
    )


@api.post("/purchasing/payments/{payment_id}/send")
async def send_supplier_payment(
    payment_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    """Email supplier payment receipt. Optional Query `to` ∈ EmailStr; omit → supplier email."""
    from app import document_email as document_email_svc
    from app.document_print import get_supplier_payment
    from app.rbac import has_explicit_permission, has_permission

    role = claims.get("role", "")
    perms = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    if not (
        has_permission(role, "purchasing", "write", overrides=perms)
        or (
            has_permission(role, "credit", "write", overrides=perms)
            and has_explicit_permission(role, "credit", "read", overrides=perms)
        )
    ):
        raise HTTPException(
            status_code=403, detail="Missing permission: purchasing:write or credit:read"
        )
    existing = await get_supplier_payment(db, claims["tenant_id"], payment_id)
    assert_record_access(claims, existing.created_by)
    payment, delivery = await document_email_svc.send_supplier_payment(
        db,
        tenant_id=claims["tenant_id"],
        payment_id=payment_id,
        to=str(to) if to is not None else None,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="credit",
        action="supplier_payment_email",
        entity="supplier_payment",
        entity_id=payment.id,
        details=delivery,
    )
    await db.commit()
    return env(
        {
            "id": payment.id,
            "payment_number": payment.payment_number,
            "amount": money_json(payment.amount),
            "delivery": delivery,
        },
        f"Supplier payment emailed to {delivery['to']}",
    )


@api.get("/tax/rates")
async def taxes(
    is_active: bool | None = None,
    claims=Depends(require_permission("tax", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List tax rates. Optional is_active filters soft-deactivated rows (Tax manage UI)."""
    stmt = (
        select(m.TaxRate)
        .where(m.TaxRate.tenant_id == claims["tenant_id"])
        .order_by(m.TaxRate.name)
    )
    if is_active is not None:
        stmt = stmt.where(m.TaxRate.is_active.is_(bool(is_active)))
    rows = (await db.execute(stmt)).scalars().all()
    return env([tax_svc.serialize_tax_rate(r) for r in rows])


@api.post("/tax/rates")
async def add_tax(
    payload: TaxCreate,
    claims=Depends(require_permission("tax", "write")),
    db: AsyncSession = Depends(get_db),
):
    if payload.is_default:
        await tax_svc.clear_default_flags(db, claims["tenant_id"])
    data = payload.model_dump()
    data["tax_type"] = tax_svc.normalize_tax_type(data.get("tax_type"))
    data["pricing_mode"] = tax_svc.normalize_pricing_mode(data.get("pricing_mode"))
    comps = tax_svc.normalize_components(data.pop("components", None))
    if comps:
        data["components"] = comps
        data["rate"] = tax_svc.effective_rate_from_components(comps, data.get("rate") or 0)
    else:
        data["components"] = None
    data["name"] = require_honest_narrative(
        data.get("name"), label="tax rate name", max_length=80
    )
    tax = m.TaxRate(tenant_id=claims["tenant_id"], **data)
    db.add(tax)
    await db.commit()
    return env(tax_svc.serialize_tax_rate(tax), "Tax rate created")


@api.get("/tax/rates/{rate_id}")
async def get_tax_rate(
    rate_id: UuidIdValue,
    claims=Depends(require_permission("tax", "read")),
    db: AsyncSession = Depends(get_db),
):
    rate = await tax_svc.get_tax_rate(db, claims["tenant_id"], rate_id)
    return env(tax_svc.serialize_tax_rate(rate))


@api.patch("/tax/rates/{rate_id}")
async def patch_tax_rate(
    rate_id: UuidIdValue,
    payload: TaxUpdate,
    claims=Depends(require_permission("tax", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    if not data:
        rate = await tax_svc.get_tax_rate(db, claims["tenant_id"], rate_id)
        return env(tax_svc.serialize_tax_rate(rate), "No changes")
    clear_components = "components" in data and data.get("components") is None
    rate = await tax_svc.update_tax_rate(
        db,
        tenant_id=claims["tenant_id"],
        rate_id=rate_id,
        name=data.get("name"),
        rate=data.get("rate"),
        tax_type=data.get("tax_type"),
        pricing_mode=data.get("pricing_mode"),
        components=data.get("components") if "components" in data else None,
        clear_components=clear_components,
        is_reverse_charge=data.get("is_reverse_charge"),
        is_active=data.get("is_active"),
    )
    await db.commit()
    await db.refresh(rate)
    return env(tax_svc.serialize_tax_rate(rate), "Tax rate updated")


@api.post("/tax/rates/{rate_id}/default")
async def set_default_tax(
    rate_id: UuidIdValue,
    claims=Depends(require_permission("tax", "write")),
    db: AsyncSession = Depends(get_db),
):
    rate = await tax_svc.get_tax_rate(db, claims["tenant_id"], rate_id)
    if not rate.is_active:
        raise HTTPException(status_code=400, detail="Cannot set inactive tax rate as default")
    await tax_svc.clear_default_flags(db, claims["tenant_id"])
    rate.is_default = True
    rate.is_active = True
    await db.commit()
    return env(tax_svc.serialize_tax_rate(rate), "Default tax rate updated")


@api.post("/tax/calculate")
async def calculate_tax(
    payload: TaxCalculateRequest,
    claims=Depends(require_permission("tax", "read")),
    db: AsyncSession = Depends(get_db),
):
    mode = payload.pricing_mode
    rate_pct = payload.rate
    components = payload.components
    is_rc = bool(payload.is_reverse_charge) if payload.is_reverse_charge is not None else False
    if payload.tax_rate_id:
        row = await tax_svc.get_tax_rate(db, claims["tenant_id"], payload.tax_rate_id)
        rate_pct = money_json(row.rate)
        mode = payload.pricing_mode or row.pricing_mode
        if components is None:
            components = row.components
        if payload.is_reverse_charge is None:
            is_rc = bool(row.is_reverse_charge)
    if rate_pct is None and not components:
        default = await tax_svc.get_default_tax_rate(db, claims["tenant_id"])
        if not default:
            raise HTTPException(status_code=400, detail="No tax rate available")
        rate_pct = money_json(default.rate)
        mode = payload.pricing_mode or default.pricing_mode
        if components is None:
            components = default.components
        if payload.is_reverse_charge is None:
            is_rc = bool(default.is_reverse_charge)
    if rate_pct is None:
        rate_pct = tax_svc.effective_rate_from_components(
            tax_svc.normalize_components(components), 0
        )
    mode = tax_svc.normalize_pricing_mode(mode)
    detail = tax_svc.compute_tax_breakdown(
        payload.amount,
        rate_pct,
        mode,
        components=components,
        is_reverse_charge=is_rc,
    )
    return env(
        {
            "net": detail["net"],
            "tax": detail["tax"],
            "gross": detail["gross"],
            "rate": detail["effective_rate"],
            "pricing_mode": mode,
            "is_reverse_charge": detail["is_reverse_charge"],
            "components": detail["components"],
        }
    )


@api.get("/reports/tax")
async def reports_tax(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # Optional store ∈ UuidIdValue; omit/`null` → all; blank/`!!!`/`http://…`/non-UUID → **422**
    # (was free `str`; garbage could reach store lookup).
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    return env(
        await tax_svc.tax_report(
            db,
            claims["tenant_id"],
            from_date=reports_svc.parse_date(from_date),
            to_date=reports_svc.parse_date(to_date, end_of_day=True),
            store_id=scope["store_id"],
            store_ids=scope["store_ids"],
        )
    )


@api.get("/reports/tax/filing")
async def reports_tax_filing(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # omit → tenant tax_jurisdiction (neutral pack if unsupported); blank/unsupported → 422
    jurisdiction: Annotated[TaxFilingJurisdictionValue | None, Query()] = None,
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    claims=Depends(require_permission("tax", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import tax_filings as tax_filings_svc
    from app import store_access as store_access_svc

    # Schema TaxFilingJurisdictionValue rejects blank/unknown → 422 (blank was silent omit).
    fd = reports_svc.parse_date(from_date)
    td = reports_svc.parse_date(to_date, end_of_day=True)
    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    sid = scope["store_id"]
    sids = scope["store_ids"]
    if jurisdiction:
        return env(
            await tax_filings_svc.government_filing_pack(
                db,
                claims["tenant_id"],
                from_date=fd,
                to_date=td,
                jurisdiction=jurisdiction,
                store_id=sid,
                store_ids=sids,
            )
        )
    # Default: neutral pack + government section for tenant jurisdiction when supported
    tenant = await db.get(m.Tenant, claims["tenant_id"])
    juris = (getattr(tenant, "tax_jurisdiction", None) or "GH").upper() if tenant else "GH"
    try:
        return env(
            await tax_filings_svc.government_filing_pack(
                db,
                claims["tenant_id"],
                from_date=fd,
                to_date=td,
                jurisdiction=juris,
                store_id=sid,
                store_ids=sids,
            )
        )
    except HTTPException as exc:
        if exc.status_code == 400:
            pack = await tax_svc.tax_filing_pack(
                db,
                claims["tenant_id"],
                from_date=fd,
                to_date=td,
                store_id=sid,
                store_ids=sids,
            )
            pack["jurisdiction"] = juris
            pack["government"] = None
            pack["supported_jurisdictions"] = tax_filings_svc.list_supported()
            return env(pack)
        raise


@api.get("/taxes/rates")
async def taxes_alias(
    is_active: bool | None = None,
    claims=Depends(require_permission("tax", "read")),
    db: AsyncSession = Depends(get_db),
):
    return await taxes(is_active=is_active, claims=claims, db=db)


@api.get("/stores/entitlement")
async def stores_entitlement(
    claims=Depends(require_permission("stores", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Store usage + subscription entitlement for Multi-Store UI."""
    from app import store_entitlements as store_ent_svc

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(await store_ent_svc.get_store_usage(db, tenant))


@api.get("/stores")
async def stores(
    is_active: bool | None = None,
    claims=Depends(require_permission("stores", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List stores. Optional is_active filters soft-deactivated rows (Multi-Store manage UI)."""
    from app import cash_drawer as cash_drawer_svc
    from app import store_access as store_access_svc

    stmt = select(m.Store).where(m.Store.tenant_id == claims["tenant_id"])
    if is_active is not None:
        stmt = stmt.where(m.Store.is_active.is_(bool(is_active)))
    rows = list((await db.execute(stmt)).scalars().all())
    rows = await store_access_svc.filter_stores_for_user(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], stores=rows
    )
    return env(
        [
            stores_svc.serialize_store(
                s,
                drawer=cash_drawer_svc.serialize_drawer_settings(s),
            )
            for s in rows
        ]
    )


@api.post("/stores")
async def add_store(
    payload: StoreCreate,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_drawer as cash_drawer_svc
    from app import store_entitlements as store_ent_svc

    async with store_ent_svc.tenant_store_quota_guard(claims["tenant_id"]):
        try:
            store = await stores_svc.create_store(
                db,
                tenant_id=claims["tenant_id"],
                name=payload.name,
                code=payload.code,
                address=payload.address,
                phone=payload.phone,
                manager_id=payload.manager_id,
                branch_id=payload.branch_id,
                operating_hours=(
                    payload.operating_hours.model_dump(exclude_none=True)
                    if payload.operating_hours is not None
                    else None
                ),
            )
        except HTTPException as exc:
            if (
                isinstance(exc.detail, dict)
                and exc.detail.get("code") == store_ent_svc.STORE_LIMIT_REACHED
            ):
                await audit_svc.record_event(
                    db,
                    tenant_id=claims["tenant_id"],
                    user_id=claims["sub"],
                    module="stores",
                    action="create_rejected_limit",
                    entity="store",
                    entity_id=None,
                    details=dict(exc.detail),
                )
                await db.commit()
            raise
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="stores",
            action="create",
            entity="store",
            entity_id=store.id,
            details={"code": store.code, "name": store.name},
        )
        await db.commit()
        await db.refresh(store)
        return env(
            stores_svc.serialize_store(
                store,
                drawer=cash_drawer_svc.serialize_drawer_settings(store),
            ),
            "Store created with warehouse",
        )


@api.patch("/stores/{store_id}")
async def patch_store(
    store_id: UuidIdValue,
    payload: StoreUpdate,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_drawer as cash_drawer_svc

    data = payload.model_dump(exclude_unset=True)
    prev = await stores_svc.get_store(db, claims["tenant_id"], store_id)
    prev_active = bool(prev.is_active)
    store = await stores_svc.update_store(
        db,
        tenant_id=claims["tenant_id"],
        store_id=store_id,
        name=data.get("name"),
        address=data.get("address"),
        phone=data.get("phone"),
        manager_id=data.get("manager_id"),
        clear_manager=bool(data.get("clear_manager")),
        branch_id=data.get("branch_id"),
        clear_branch=bool(data.get("clear_branch")),
        is_active=data.get("is_active"),
        operating_hours=data.get("operating_hours"),
        set_operating_hours="operating_hours" in data,
    )
    if "is_active" in data and bool(store.is_active) != prev_active:
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="stores",
            action="activate" if store.is_active else "deactivate",
            entity="store",
            entity_id=store.id,
            details={"code": store.code, "old": prev_active, "new": bool(store.is_active)},
        )
    await db.commit()
    await db.refresh(store)
    return env(
        stores_svc.serialize_store(
            store,
            drawer=cash_drawer_svc.serialize_drawer_settings(store),
        ),
        "Store updated",
    )


@api.patch("/stores/{store_id}/drawer")
async def update_store_drawer(
    store_id: UuidIdValue,
    payload: StoreDrawerSettingsUpdate,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_drawer as cash_drawer_svc

    store = await stores_svc.get_store(db, claims["tenant_id"], store_id)
    data = payload.model_dump(exclude_unset=True)
    if "drawer_mode" in data and data["drawer_mode"] is not None:
        store.drawer_mode = cash_drawer_svc.normalize_mode(data["drawer_mode"])
    if "drawer_host" in data:
        raw_host = data["drawer_host"]
        if raw_host is None or not str(raw_host).strip():
            store.drawer_host = None
        else:
            # OpenAPI SmtpHostValue → 422; service defense-in-depth → 400.
            from app.schemas import validate_smtp_host_value

            try:
                store.drawer_host = validate_smtp_host_value(str(raw_host).strip())
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
    if "drawer_port" in data and data["drawer_port"] is not None:
        store.drawer_port = int(data["drawer_port"])
    if "drawer_open_on_cash" in data and data["drawer_open_on_cash"] is not None:
        store.drawer_open_on_cash = bool(data["drawer_open_on_cash"])
    if store.drawer_mode == "network" and not store.drawer_host:
        raise HTTPException(status_code=400, detail="drawer_host is required for network mode")
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="stores",
        action="drawer_settings_update",
        entity="store",
        entity_id=store.id,
        details=cash_drawer_svc.serialize_drawer_settings(store),
    )
    await db.commit()
    return env(
        {
            "id": store.id,
            **{k: v for k, v in cash_drawer_svc.serialize_drawer_settings(store).items() if k != "source"},
        },
        "Cash drawer settings updated",
    )


@api.get("/stores/{store_id}/inventory")
async def store_inventory(
    store_id: UuidIdValue,
    include_zero: bool = False,
    claims=Depends(require_permission("stores", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await stores_svc.store_inventory(
            db, claims["tenant_id"], store_id, include_zero=include_zero
        )
    )


@api.put("/stores/{store_id}/reorder-policy")
async def set_store_reorder_policy(
    store_id: UuidIdValue,
    payload: StoreReorderPolicyUpdate,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await stores_svc.set_store_reorder_policy(
        db,
        tenant_id=claims["tenant_id"],
        store_id=store_id,
        product_id=payload.product_id,
        reorder_level=payload.reorder_level,
        reorder_qty=payload.reorder_qty,
    )
    await db.commit()
    return env(row, "Store reorder policy saved")


@api.get("/inventory/settings")
async def inventory_settings(
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import numbering_settings

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    return env(
        {
            "fefo_strict_warehouse": bool(getattr(tenant, "fefo_strict_warehouse", False)),
            "stock_transfer_numbering": numbering_settings(tenant, "stock_transfer"),
            "stock_count_numbering": numbering_settings(tenant, "stock_count"),
            "opening_stock_numbering": numbering_settings(tenant, "opening_stock"),
        }
    )


@api.patch("/inventory/settings")
async def update_inventory_settings(
    payload: InventoryFefoSettingsUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app.doc_numbers import apply_numbering_update, numbering_settings

    tenant = await tenants_svc.get_tenant(db, claims["tenant_id"])
    if (
        payload.fefo_strict_warehouse is None
        and payload.stock_transfer_numbering is None
        and payload.stock_count_numbering is None
        and payload.opening_stock_numbering is None
    ):
        raise HTTPException(status_code=400, detail="No inventory settings to update")
    if payload.fefo_strict_warehouse is not None:
        tenant.fefo_strict_warehouse = bool(payload.fefo_strict_warehouse)
    if payload.stock_transfer_numbering is not None:
        apply_numbering_update(
            tenant,
            "stock_transfer",
            prefix=payload.stock_transfer_numbering.prefix,
            next_number=payload.stock_transfer_numbering.next_number,
        )
    if payload.stock_count_numbering is not None:
        apply_numbering_update(
            tenant,
            "stock_count",
            prefix=payload.stock_count_numbering.prefix,
            next_number=payload.stock_count_numbering.next_number,
        )
    if payload.opening_stock_numbering is not None:
        apply_numbering_update(
            tenant,
            "opening_stock",
            prefix=payload.opening_stock_numbering.prefix,
            next_number=payload.opening_stock_numbering.next_number,
        )
    await db.commit()
    return env(
        {
            "fefo_strict_warehouse": bool(getattr(tenant, "fefo_strict_warehouse", False)),
            "stock_transfer_numbering": numbering_settings(tenant, "stock_transfer"),
            "stock_count_numbering": numbering_settings(tenant, "stock_count"),
            "opening_stock_numbering": numbering_settings(tenant, "opening_stock"),
        },
        "Inventory settings updated",
    )


@api.get("/stores/transfers")
async def list_transfers(
    status: Annotated[TransferReportStatusValue | None, Query()] = None,
    claims=Depends(require_permission("stores", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await stores_svc.list_transfers(
        db, claims["tenant_id"], status=status
    )
    return env([await stores_svc.serialize_transfer(db, t) for t in rows])


@api.post("/stores/transfers")
async def create_transfer(
    payload: StockTransferCreate,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.create_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        from_store_id=payload.from_store_id,
        to_store_id=payload.to_store_id,
        from_warehouse_id=payload.from_warehouse_id,
        to_warehouse_id=payload.to_warehouse_id,
        items=[i.model_dump() for i in payload.items],
        notes=payload.notes,
        submit=payload.submit,
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer created")


@api.get("/stores/transfers/{transfer_id}")
async def get_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("stores", "read")),
    db: AsyncSession = Depends(get_db),
):
    # Transfers are operationally shared (ship/receive); record scope is not applied.
    transfer = await stores_svc.get_transfer(db, claims["tenant_id"], transfer_id)
    return env(await stores_svc.serialize_transfer(db, transfer))


@api.post("/stores/transfers/{transfer_id}/submit")
async def submit_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.submit_transfer(
        db, tenant_id=claims["tenant_id"], transfer_id=transfer_id
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer requested")


@api.post("/stores/transfers/{transfer_id}/approve")
async def approve_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.approve_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        transfer_id=transfer_id,
        actor_role=claims.get("role"),
    )
    await db.commit()
    data = await stores_svc.serialize_transfer(db, transfer)
    if data.get("fully_approved"):
        msg = "Transfer fully approved; ready to ship"
    elif data.get("awaiting_approval") == "dest":
        msg = "Source approved; awaiting destination manager"
    else:
        msg = "Transfer approved"
    return env(data, msg)


@api.post("/stores/transfers/{transfer_id}/reject")
async def reject_transfer(
    transfer_id: UuidIdValue,
    payload: StockTransferReject,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.reject_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        transfer_id=transfer_id,
        reason=payload.reason,
        actor_role=claims.get("role"),
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer rejected")


@api.post("/stores/transfers/{transfer_id}/ship")
async def ship_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.ship_transfer(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], transfer_id=transfer_id
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer shipped")


@api.post("/stores/transfers/{transfer_id}/receive")
async def receive_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.receive_transfer(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], transfer_id=transfer_id
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer received")


@api.post("/stores/transfers/{transfer_id}/cancel")
async def cancel_transfer(
    transfer_id: UuidIdValue,
    payload: StockTransferReject,
    claims=Depends(require_permission("stores", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.cancel_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        transfer_id=transfer_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer cancelled")


# --- Inventory aliases for stock transfers (BR-5.2 / BR-5.4) ---


@api.get("/inventory/stock-transfers")
async def inventory_list_transfers(
    status: Annotated[TransferReportStatusValue | None, Query()] = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await stores_svc.list_transfers(
        db, claims["tenant_id"], status=status
    )
    return env([await stores_svc.serialize_transfer(db, t) for t in rows])


@api.post("/inventory/stock-transfers")
async def inventory_create_transfer(
    payload: StockTransferCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.create_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        from_store_id=payload.from_store_id,
        to_store_id=payload.to_store_id,
        from_warehouse_id=payload.from_warehouse_id,
        to_warehouse_id=payload.to_warehouse_id,
        items=[i.model_dump() for i in payload.items],
        notes=payload.notes,
        submit=payload.submit,
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer created")


@api.get("/inventory/stock-transfers/{transfer_id}")
async def inventory_get_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.get_transfer(db, claims["tenant_id"], transfer_id)
    return env(await stores_svc.serialize_transfer(db, transfer))


@api.post("/inventory/stock-transfers/{transfer_id}/submit")
async def inventory_submit_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.submit_transfer(
        db, tenant_id=claims["tenant_id"], transfer_id=transfer_id
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer requested")


@api.post("/inventory/stock-transfers/{transfer_id}/approve")
async def inventory_approve_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.approve_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        transfer_id=transfer_id,
        actor_role=claims.get("role"),
    )
    await db.commit()
    data = await stores_svc.serialize_transfer(db, transfer)
    if data.get("fully_approved"):
        msg = "Transfer fully approved; ready to ship"
    elif data.get("awaiting_approval") == "dest":
        msg = "Source approved; awaiting destination manager"
    else:
        msg = "Transfer approved"
    return env(data, msg)


@api.post("/inventory/stock-transfers/{transfer_id}/reject")
async def inventory_reject_transfer(
    transfer_id: UuidIdValue,
    payload: StockTransferReject,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.reject_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        transfer_id=transfer_id,
        reason=payload.reason,
        actor_role=claims.get("role"),
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer rejected")


@api.post("/inventory/stock-transfers/{transfer_id}/ship")
async def inventory_ship_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.ship_transfer(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], transfer_id=transfer_id
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer shipped")


@api.post("/inventory/stock-transfers/{transfer_id}/receive")
async def inventory_receive_transfer(
    transfer_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.receive_transfer(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"], transfer_id=transfer_id
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer received")


@api.post("/inventory/stock-transfers/{transfer_id}/cancel")
async def inventory_cancel_transfer(
    transfer_id: UuidIdValue,
    payload: StockTransferReject,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    transfer = await stores_svc.cancel_transfer(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        transfer_id=transfer_id,
        reason=payload.reason,
    )
    await db.commit()
    return env(await stores_svc.serialize_transfer(db, transfer), "Transfer cancelled")


@api.get("/stores/{store_id}")
async def get_store(
    store_id: UuidIdValue,
    claims=Depends(require_permission("stores", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import cash_drawer as cash_drawer_svc

    store = await stores_svc.get_store(db, claims["tenant_id"], store_id)
    return env(
        stores_svc.serialize_store(
            store,
            drawer=cash_drawer_svc.serialize_drawer_settings(store),
        )
    )


@api.get("/warehouses")
async def warehouses(
    is_active: bool | None = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List warehouses. Optional is_active filters soft-deactivated rows (Multi-Store manage UI)."""
    from app import warehouses as warehouses_svc
    from app import store_access as store_access_svc

    stmt = select(m.Warehouse).where(m.Warehouse.tenant_id == claims["tenant_id"])
    if is_active is not None:
        stmt = stmt.where(m.Warehouse.is_active.is_(bool(is_active)))
    rows = list((await db.execute(stmt)).scalars().all())
    allowed = await store_access_svc.assigned_store_ids(
        db, tenant_id=claims["tenant_id"], user_id=claims["sub"]
    )
    if allowed is not None:
        allow = set(allowed)
        rows = [r for r in rows if not r.store_id or r.store_id in allow]
    return env([warehouses_svc.serialize_warehouse(r) for r in rows])


@api.get("/warehouses/{warehouse_id}")
async def get_warehouse(
    warehouse_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    from app import warehouses as warehouses_svc
    from app import store_access as store_access_svc

    row = await warehouses_svc.get_warehouse(db, claims["tenant_id"], warehouse_id)
    await store_access_svc.assert_warehouse_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        warehouse_id=row.id,
    )
    return env(warehouses_svc.serialize_warehouse(row))


@api.post("/warehouses")
async def add_warehouse(
    payload: WarehouseCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import warehouses as warehouses_svc
    from app import store_access as store_access_svc

    await store_access_svc.assert_store_access(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=payload.store_id,
    )
    warehouse = await warehouses_svc.create_warehouse(
        db,
        tenant_id=claims["tenant_id"],
        name=payload.name,
        code=payload.code,
        store_id=payload.store_id,
        warehouse_type=payload.warehouse_type,
        manager_id=payload.manager_id,
        address=payload.address,
        capacity=payload.capacity,
    )
    await db.commit()
    await db.refresh(warehouse)
    return env(warehouses_svc.serialize_warehouse(warehouse), "Warehouse created")


@api.patch("/warehouses/{warehouse_id}")
async def patch_warehouse(
    warehouse_id: UuidIdValue,
    payload: WarehouseUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    from app import warehouses as warehouses_svc

    warehouse = await warehouses_svc.update_warehouse(
        db,
        tenant_id=claims["tenant_id"],
        warehouse_id=warehouse_id,
        name=payload.name,
        store_id=payload.store_id,
        clear_store=payload.clear_store,
        warehouse_type=payload.warehouse_type,
        manager_id=payload.manager_id,
        clear_manager=payload.clear_manager,
        address=payload.address,
        capacity=payload.capacity,
        clear_capacity=payload.clear_capacity,
        is_active=payload.is_active,
    )
    await db.commit()
    await db.refresh(warehouse)
    return env(warehouses_svc.serialize_warehouse(warehouse), "Warehouse updated")


@api.get("/reports/summary")
async def report(
    store_id: Annotated[UuidIdValue | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Tenant-scoped summary. Company == tenant in this schema (no separate company_id).

    Do not call the ``/dashboard`` FastAPI route: its first argument is ``store_id``,
    so ``dashboard(claims, db)`` shifts args and raises (caught as a generic 500).
    """
    from app.dashboard import build_dashboard
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=store_id,
    )
    sid = scope["store_id"]
    sids = scope["store_ids"]
    dash = await build_dashboard(
        db, claims["tenant_id"], store_id=sid, store_ids=sids
    )
    day = reports_svc.parse_date(to_date or from_date) or datetime.utcnow()
    daily = await reports_svc.sales_daily(
        db, claims["tenant_id"], day, store_id=sid, store_ids=sids
    )
    monthly = await reports_svc.sales_monthly(
        db, claims["tenant_id"], day.year, day.month, store_id=sid, store_ids=sids
    )
    low = await reports_svc.inventory_low_stock(
        db, claims["tenant_id"], store_id=sid, store_ids=sids
    )
    expenses = await reports_svc.expenses_summary(
        db,
        claims["tenant_id"],
        from_date=reports_svc.parse_date(from_date),
        to_date=reports_svc.parse_date(to_date, end_of_day=True),
        store_id=sid,
        store_ids=sids,
    )
    prod_from = reports_svc.parse_date(from_date)
    prod_to = reports_svc.parse_date(to_date, end_of_day=True)
    if prod_from is None and prod_to is None:
        prod_from, prod_to = reports_svc.month_bounds(day.year, day.month)
    from app.sales_reports import may_see_sales_cost

    products_sold = await reports_svc.sales_by_product(
        db,
        claims["tenant_id"],
        from_date=prod_from,
        to_date=prod_to,
        store_id=sid,
        store_ids=sids,
        include_cost=may_see_sales_cost(claims),
    )
    return env(
        {
            **(dash if isinstance(dash, dict) else {}),
            "today_sales": daily,
            "month_sales": {
                "total_revenue": monthly["total_revenue"],
                "change_pct": monthly["change_pct"],
                "invoice_count": monthly["invoice_count"],
                "pos_count": monthly["pos_count"],
            },
            "products_sold": products_sold,
            "low_stock_report": low,
            "expenses_summary": {
                "total_amount": expenses["total_amount"],
                "count": expenses["count"],
            },
        }
    )


@api.get("/notifications")
async def notifications(
    # omit → all statuses; blank/invalid → 422 (was free str; garbage silently empty list)
    status: Annotated[NotificationStatusValue | None, Query()] = None,
    # omit → all categories; blank/invalid → 422
    category: Annotated[NotificationCategoryValue | None, Query()] = None,
    # omit → 100; 0/negative/>200 → **422** (was free int; API silently clamped 1–200)
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    claims=Depends(require_permission("notifications", "read")),
    db: AsyncSession = Depends(get_db),
):
    lim = max(1, min(int(limit or 100), 200))
    audience = notifications_svc.audience_for_role(claims.get("role"))
    rows = await notifications_svc.list_notifications(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        status=status,
        category=category,
        limit=lim,
        audience=audience,
    )
    return env([notifications_svc.serialize_notification(n) for n in rows])


@api.get("/notifications/unread-count")
async def notifications_unread_count(
    claims=Depends(require_permission("notifications", "read")),
    db: AsyncSession = Depends(get_db),
):
    count = await notifications_svc.unread_count(
        db,
        claims["tenant_id"],
        claims["sub"],
        audience=notifications_svc.audience_for_role(claims.get("role")),
    )
    return env({"count": count})


@api.patch("/notifications/{nid}/read")
async def notification_read(
    nid: UuidIdValue,
    claims=Depends(require_permission("notifications", "write")),
    db: AsyncSession = Depends(get_db),
):
    note = await notifications_svc.mark_read(
        db,
        tenant_id=claims["tenant_id"],
        notification_id=nid,
        user_id=claims["sub"],
        audience=notifications_svc.audience_for_role(claims.get("role")),
    )
    await db.commit()
    return env(notifications_svc.serialize_notification(note), "Marked read")


@api.patch("/notifications/{nid}/unread")
async def notification_unread(
    nid: UuidIdValue,
    claims=Depends(require_permission("notifications", "write")),
    db: AsyncSession = Depends(get_db),
):
    note = await notifications_svc.mark_unread(
        db,
        tenant_id=claims["tenant_id"],
        notification_id=nid,
        user_id=claims["sub"],
        audience=notifications_svc.audience_for_role(claims.get("role")),
    )
    await db.commit()
    return env(notifications_svc.serialize_notification(note), "Marked unread")


@api.post("/notifications/read-all")
async def notifications_read_all(
    claims=Depends(require_permission("notifications", "write")),
    db: AsyncSession = Depends(get_db),
):
    count = await notifications_svc.mark_all_read(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        audience=notifications_svc.audience_for_role(claims.get("role")),
    )
    await db.commit()
    return env({"marked": count}, "All notifications marked read")


@api.get("/notifications/settings")
async def notification_settings(
    claims=Depends(require_permission("notifications", "read")),
    db: AsyncSession = Depends(get_db),
):
    prefs = await notifications_svc.get_preferences(db, claims["tenant_id"], claims["sub"])
    return env(prefs)


@api.patch("/notifications/settings")
async def update_notification_settings(
    payload: NotificationPreferencesUpdate,
    claims=Depends(require_permission("notifications", "write")),
    db: AsyncSession = Depends(get_db),
):
    prefs = await notifications_svc.update_preferences(
        db,
        claims["tenant_id"],
        claims["sub"],
        payload.preferences.model_dump(exclude_none=True),
    )
    await db.commit()
    return env(prefs, "Notification preferences updated")


@api.post("/notifications/scan-due")
async def scan_due_notifications(
    claims=Depends(require_permission("notifications", "write")),
    db: AsyncSession = Depends(get_db),
):
    payment_due = await notifications_svc.scan_payment_due(db, claims["tenant_id"])
    quotation_expiry = await notifications_svc.scan_quotation_expiry(db, claims["tenant_id"])
    batch_expiry = await notifications_svc.scan_batch_expiry(db, claims["tenant_id"])
    recurring_expense_due = await notifications_svc.scan_recurring_expense_due(
        db, claims["tenant_id"]
    )
    await db.commit()
    total = (
        int(payment_due)
        + int(quotation_expiry)
        + int(batch_expiry)
        + int(recurring_expense_due)
    )
    return env(
        {
            "created": total,
            "payment_due": payment_due,
            "quotation_expiry": quotation_expiry,
            "batch_expiry": batch_expiry,
            "recurring_expense_due": recurring_expense_due,
        },
        f"Created {total} due notification(s)",
    )


@api.get("/jobs")
async def list_jobs(
    claims=Depends(require_platform_permission("platform", "read")),
):
    from app.config import settings as app_settings
    from app import jobs as jobs_svc
    from app import ops_status

    # Last outcome per job (counts and times only, never error text). Best effort.
    try:
        results = {
            row["name"]: {
                "last_run_at": row.get("last_run_at"),
                "last_failure_at": row.get("last_failure_at"),
                "failures_in_a_row": int(row.get("failures_in_a_row") or 0),
                "failed_companies": int(row.get("failed_companies") or 0),
            }
            for row in await ops_status.job_report()
        }
    except Exception:
        results = {}

    return env(
        {
            "results": results,
            "celery_enabled": bool(app_settings.CELERY_ENABLED),
            "broker_configured": bool(app_settings.celery_broker_url),
            "result_backend_configured": bool(app_settings.celery_result_backend),
            "task_always_eager": bool(app_settings.CELERY_TASK_ALWAYS_EAGER),
            "jobs": sorted(jobs_svc.JOB_HANDLERS.keys()),
            "beat": {
                "scan_low_stock_minutes": app_settings.CELERY_LOW_STOCK_INTERVAL_MINUTES,
                "scan_payment_due_minutes": app_settings.CELERY_PAYMENT_DUE_INTERVAL_MINUTES,
                "scan_quotation_expiry_minutes": app_settings.CELERY_QUOTATION_EXPIRY_INTERVAL_MINUTES,
                "scan_batch_expiry_minutes": app_settings.CELERY_BATCH_EXPIRY_INTERVAL_MINUTES,
                "scan_recurring_expense_due_minutes": app_settings.CELERY_RECURRING_NOTIFY_INTERVAL_MINUTES,
                "generate_recurring_expenses_minutes": app_settings.CELERY_RECURRING_INTERVAL_MINUTES,
                "run_due_backups_minutes": app_settings.CELERY_BACKUP_INTERVAL_MINUTES,
                "scan_trial_lifecycle_minutes": app_settings.CELERY_TRIAL_INTERVAL_MINUTES,
                "process_subscription_renewals_minutes": app_settings.CELERY_BILLING_INTERVAL_MINUTES,
                "run_due_report_emails_minutes": app_settings.CELERY_REPORT_EMAIL_INTERVAL_MINUTES,
                "refresh_fx_rates_minutes": app_settings.CELERY_FX_INTERVAL_MINUTES,
                "sync_bank_feeds_minutes": app_settings.CELERY_BANK_FEED_INTERVAL_MINUTES,
                "archive_cold_audit_logs_minutes": app_settings.CELERY_AUDIT_ARCHIVE_INTERVAL_MINUTES,
                "retry_due_webhooks_seconds": app_settings.CELERY_WEBHOOK_RETRY_INTERVAL_SECONDS,
                "scan_ai_security_alerts_minutes": app_settings.CELERY_AI_SECURITY_INTERVAL_MINUTES,
                "send_weekly_ai_insight_digest_schedule": "Monday 07:00 UTC",
            },
        }
    )


@api.post("/jobs/{job_name}/run")
async def run_job_now(
    job_name: Annotated[JobNameValue, Path()],
    enqueue: bool = False,
    claims=Depends(require_platform_permission("platform", "write")),
):
    """Run a scheduled job immediately (sync) or enqueue to Celery (owner only)."""
    if (claims.get("role") or "") not in {"super_admin", "platform_owner"}:
        raise HTTPException(status_code=403, detail="Insufficient permission")
    from app import jobs as jobs_svc
    from app.config import settings as app_settings

    # Schema JobNameValue rejects unknown/blank path → 422 (was late **404**).
    # Keep allow-list defense-in-depth if Literal and JOB_HANDLERS drift.
    if job_name not in jobs_svc.JOB_HANDLERS:
        raise HTTPException(status_code=422, detail="Unknown job")

    if enqueue:
        if not app_settings.CELERY_ENABLED:
            raise HTTPException(status_code=503, detail="Background processing is not available.")
        from app.tasks import run_named_job

        async_result = run_named_job.delay(job_name)
        return env(
            {"job": job_name, "enqueued": True, "task_id": async_result.id},
            "Job enqueued",
        )

    result = await jobs_svc.run_job(job_name)
    return env(result, f"Job {job_name} completed")


@api.get("/audit-logs")
async def audit_logs(
    user_id: Annotated[UuidIdValue | None, Query()] = None,
    module: Annotated[AuditModuleValue | None, Query()] = None,
    action: Annotated[AuditActionValue | None, Query()] = None,
    entity: Annotated[AuditEntityValue | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    # omit → 200; 0/negative/>1000 → **422** (was free int; service only capped at 1000)
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    claims=Depends(require_permission("audit", "read")),
    db: AsyncSession = Depends(get_db),
):
    role = claims.get("role", "")
    scoped_user = user_id
    if role not in {"super_admin", "company_admin", "store_manager", "accountant"}:
        scoped_user = claims["sub"]
    rows = await audit_svc.query_logs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=scoped_user,
        module=module,
        action=action,
        entity=entity,
        from_date=reports_svc.parse_date(from_date),
        to_date=reports_svc.parse_date(to_date, end_of_day=True),
        limit=limit,
    )
    return env([audit_svc.serialize_audit(r) for r in rows])


@api.get("/audit-logs/retention")
async def audit_logs_retention(
    claims=Depends(require_permission("audit", "read")),
):
    return env(audit_svc.retention_policy())


@api.get("/audit-logs/archives")
async def audit_logs_archives(
    # omit → 50; 0/negative/>200 → **422** (was free int; service capped at 200)
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    rows = await audit_svc.list_cold_archives(
        db, tenant_id=claims["tenant_id"], limit=limit
    )
    return env([audit_svc.serialize_cold_archive(r) for r in rows])


@api.post("/audit-logs/archive-cold")
async def audit_logs_archive_cold(
    # omit/`null` → retention policy days; 0/negative/>3650 → **422** (was free int; service max(1, days))
    older_than_days: Annotated[int, Query(ge=1, le=3650)] | None = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    result = await audit_svc.archive_cold_logs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        older_than_days=older_than_days,
    )
    await db.commit()
    msg = (
        f"Cold-archived {result['archived']} audit event(s)"
        if result.get("archived")
        else "No aged audit events to archive"
    )
    return env(result, msg)


@api.get("/audit-logs/export")
async def audit_logs_export(
    user_id: Annotated[UuidIdValue | None, Query()] = None,
    module: Annotated[AuditModuleValue | None, Query()] = None,
    action: Annotated[AuditActionValue | None, Query()] = None,
    entity: Annotated[AuditEntityValue | None, Query()] = None,
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("audit", "read")),
    db: AsyncSession = Depends(get_db),
):
    role = claims.get("role", "")
    scoped_user = user_id
    if role not in {"super_admin", "company_admin", "store_manager", "accountant"}:
        scoped_user = claims["sub"]
    rows = await audit_svc.query_logs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=scoped_user,
        module=module,
        action=action,
        entity=entity,
        from_date=reports_svc.parse_date(from_date),
        to_date=reports_svc.parse_date(to_date, end_of_day=True),
        limit=1000,
    )
    # Reverse for chronological CSV
    csv_text = audit_svc.to_csv(list(reversed(rows)))
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit-logs.csv"},
    )


@api.get("/audit-logs/verify")
async def audit_logs_verify(
    claims=Depends(require_permission("audit", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await audit_svc.verify_chain(db, claims["tenant_id"]))


@api.delete("/audit-logs/{log_id}")
async def audit_logs_delete_blocked(
    log_id: UuidIdValue,
    claims=Depends(require_permission("audit", "read")),
):
    audit_svc.reject_mutation()


@api.patch("/audit-logs/{log_id}")
async def audit_logs_patch_blocked(
    log_id: UuidIdValue,
    claims=Depends(require_permission("audit", "read")),
):
    audit_svc.reject_mutation()


@api.get("/backup/settings")
async def backup_settings_get(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    row = await backup_svc.get_or_create_settings(db, claims["tenant_id"])
    await db.commit()
    return env(backup_svc.serialize_settings(row))


@api.patch("/backup/settings")
async def backup_settings_patch(
    payload: BackupSettingsUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    row = await backup_svc.update_settings(
        db,
        claims["tenant_id"],
        enabled=data.get("enabled"),
        frequency=data.get("frequency"),
        retention_count=data.get("retention_count"),
        hour_utc=data.get("hour_utc"),
    )
    await db.commit()
    return env(backup_svc.serialize_settings(row), "Backup settings updated")


@api.get("/backup")
async def backup_list(
    status: Annotated[BackupJobStatusFilterValue | None, Query()] = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    rows = await backup_svc.list_backups(db, claims["tenant_id"], status=status)
    return env([backup_svc.serialize_job(r) for r in rows])


@api.post("/backup")
async def backup_create(
    request: Request,
    payload: BackupCreateBody | None = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    backup_svc.ensure_backup_dir_writable()
    # Schema BackupCreateBody rejects unknown keys → 422.
    body = payload or BackupCreateBody()
    job = await backup_svc.create_backup(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        notes=body.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="backup",
        action="create",
        entity="backup_job",
        entity_id=job.id,
        details={"filename": job.filename, "size_bytes": job.size_bytes, "checksum": job.checksum_sha256},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    serialized = backup_svc.serialize_job(job)
    if job.status != "completed":
        return env(
            serialized,
            f"Backup job {job.status}; download is available only after completed",
        )
    return env(serialized, "Backup created")


@api.post("/backup/run-due")
async def backup_run_due(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Run a backup when schedule is enabled and due (manual/cron trigger)."""
    result = await backup_svc.run_scheduled_backup_if_due(
        db, tenant_id=claims["tenant_id"], user_id=claims.get("sub")
    )
    await db.commit()
    if result.get("ran") and result.get("reason") == "created":
        return env(result, "Scheduled backup created")
    if result.get("ran"):
        return env(result, "Scheduled backup ran")
    return env(result, result.get("reason") or "Scheduled backup did not run")


@api.get("/backup/{backup_id}")
async def backup_get(
    backup_id: UuidIdValue,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    job = await backup_svc.get_backup(db, claims["tenant_id"], backup_id)
    return env(backup_svc.serialize_job(job))


@api.get("/backup/{backup_id}/download")
async def backup_download(
    backup_id: UuidIdValue,
    request: Request,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    job = await backup_svc.get_backup(db, claims["tenant_id"], backup_id)
    data = await backup_svc.read_backup_bytes(job)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="backup",
        action="download",
        entity="backup_job",
        entity_id=job.id,
        details={"filename": job.filename, "checksum": job.checksum_sha256},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{job.filename}"',
            "X-Checksum-SHA256": job.checksum_sha256,
        },
    )


@api.post("/backup/{backup_id}/verify")
async def backup_verify(
    backup_id: UuidIdValue,
    request: Request,
    payload: BackupVerifyBody | None = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Decrypt backup and prove field match against live tenant data."""
    # Schema BackupVerifyBody rejects unknown keys / bad sample_limit → 422.
    body = payload or BackupVerifyBody()
    report = await backup_svc.verify_backup(
        db,
        tenant_id=claims["tenant_id"],
        backup_id=backup_id,
        sample_limit=body.sample_limit,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="backup",
        action="restore_verify",
        entity="backup_job",
        entity_id=backup_id,
        details={
            "proof_ok": (report.get("proof") or {}).get("ok"),
            "checked": (report.get("proof") or {}).get("checked"),
            "mismatch_count": (report.get("proof") or {}).get("mismatch_count"),
        },
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    msg = (
        "Backup verify passed"
        if (report.get("proof") or {}).get("ok")
        else "Backup verify found mismatches"
    )
    return env(report, msg)


@api.post("/backup/{backup_id}/restore")
async def backup_restore(
    backup_id: UuidIdValue,
    request: Request,
    payload: BackupRestoreBody | None = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    # Schema BackupRestoreBody rejects unknown keys / bad confirm_text → 422
    # (destructive apply without confirm_text="RESTORE" was late route 400).
    body = payload or BackupRestoreBody()
    dry_run = bool(body.dry_run)
    confirm = bool(body.confirm)
    # Tenant-scoped logical upsert only (claims.tenant_id + archive tenant_id).
    # company_admin / super_admin may apply to their own tenant after confirm_text=RESTORE.
    report = await backup_svc.restore_backup(
        db,
        tenant_id=claims["tenant_id"],
        backup_id=backup_id,
        dry_run=dry_run or not confirm,
        confirm=confirm and not dry_run,
        user_id=claims.get("sub"),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="backup",
        action="restore_dry_run" if report.get("dry_run") else "restore_apply",
        entity="backup_job",
        entity_id=backup_id,
        details={
            "applied": report.get("applied"),
            "counts": report.get("record_counts"),
            "proof_ok": (report.get("proof") or {}).get("ok"),
        },
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    msg = "Restore dry-run completed" if report.get("dry_run") else "Restore applied"
    return env(report, msg)


@api.get("/api-keys")
async def api_keys_list(
    status: Annotated[ApiKeyStatusFilterValue | None, Query()] = None,
    active_only: bool = False,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    rows = await api_keys_svc.list_keys(
        db, claims["tenant_id"], status=status, active_only=active_only
    )
    return env([api_keys_svc.serialize_key(r) for r in rows])


@api.post("/api-keys")
async def api_keys_create(
    request: Request,
    payload: ApiKeyCreate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    # Schema ApiKeyCreate rejects unknown keys / bad name / expires_at / modules → 422.
    row, raw = await api_keys_svc.create_key(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        name=payload.name,
        permissions=payload.permissions,
        expires_at=reports_svc.parse_datetime(payload.expires_at),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="security",
        action="api_key_create",
        entity="api_key",
        entity_id=row.id,
        details={"name": row.name, "key_prefix": row.key_prefix, "permissions": row.permissions},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env(
        api_keys_svc.serialize_key(row, include_secret=raw),
        "API key created — store the secret now",
    )


@api.get("/api-keys/{key_id}")
async def api_keys_get(
    key_id: UuidIdValue,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    row = await api_keys_svc.get_key(db, claims["tenant_id"], key_id)
    return env(api_keys_svc.serialize_key(row))


@api.get("/api-keys/{key_id}/usage")
async def api_keys_usage(
    key_id: UuidIdValue,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    return env(await api_keys_svc.usage_stats(db, claims["tenant_id"], key_id))


@api.delete("/api-keys/{key_id}")
async def api_keys_revoke(
    key_id: UuidIdValue,
    request: Request,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    from app import tenants as tenants_svc

    tenants_svc.assert_writable(claims)
    row = await api_keys_svc.revoke_key(db, claims["tenant_id"], key_id)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="security",
        action="api_key_revoke",
        entity="api_key",
        entity_id=row.id,
        details={"name": row.name, "key_prefix": row.key_prefix},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env(api_keys_svc.serialize_key(row), "API key revoked")


@api.get("/webhooks")
async def webhooks_list(
    active_only: bool = False,
    is_active: bool | None = None,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    rows = await webhooks_svc.list_endpoints(
        db,
        claims["tenant_id"],
        active_only=active_only,
        is_active=is_active,
    )
    return env([webhooks_svc.serialize_endpoint(r) for r in rows])


@api.post("/webhooks")
async def webhooks_create(
    request: Request,
    payload: WebhookCreate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    row, secret = await webhooks_svc.create_endpoint(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        url=payload.url,
        events=payload.events,
        secret=payload.secret,
        description=payload.description,
        is_active=payload.is_active,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="security",
        action="webhook_create",
        entity="webhook",
        entity_id=row.id,
        details={"url": row.url, "events": row.events},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env(
        webhooks_svc.serialize_endpoint(row, include_secret=secret),
        "Webhook created — store the signing secret now",
    )


@api.get("/webhooks/{webhook_id}")
async def webhooks_get(
    webhook_id: UuidIdValue,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    row = await webhooks_svc.get_endpoint(db, claims["tenant_id"], webhook_id)
    return env(webhooks_svc.serialize_endpoint(row))


@api.patch("/webhooks/{webhook_id}")
async def webhooks_patch(
    webhook_id: UuidIdValue,
    request: Request,
    payload: WebhookUpdate,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    data = payload.model_dump(exclude_unset=True)
    row, new_secret = await webhooks_svc.update_endpoint(
        db,
        claims["tenant_id"],
        webhook_id,
        url=data.get("url"),
        events=data.get("events"),
        description=data.get("description"),
        is_active=data.get("is_active"),
        rotate_secret=bool(data.get("rotate_secret")),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="security",
        action="webhook_update",
        entity="webhook",
        entity_id=row.id,
        details={"url": row.url, "events": row.events, "rotated_secret": bool(new_secret)},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env(
        webhooks_svc.serialize_endpoint(row, include_secret=new_secret),
        "Webhook updated",
    )


@api.delete("/webhooks/{webhook_id}")
async def webhooks_delete(
    webhook_id: UuidIdValue,
    request: Request,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    await webhooks_svc.delete_endpoint(db, claims["tenant_id"], webhook_id)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="security",
        action="webhook_delete",
        entity="webhook",
        entity_id=webhook_id,
        details={},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env({"id": webhook_id}, "Webhook deleted")


@api.post("/webhooks/{webhook_id}/test")
async def webhooks_test_delivery(
    webhook_id: UuidIdValue,
    request: Request,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Send a signed webhook.test event to the endpoint (delivery proof)."""
    tenants_svc.assert_writable(claims)
    endpoint = await webhooks_svc.get_endpoint(db, claims["tenant_id"], webhook_id)
    delivery = await webhooks_svc.deliver_to_endpoint(
        db,
        endpoint,
        event="webhook.test",
        data={"message": "RIBDIGI webhook test ping"},
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="security",
        action="webhook_test",
        entity="webhook",
        entity_id=webhook_id,
        details={"delivery_id": delivery.id, "status": delivery.status},
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env(webhooks_svc.serialize_delivery(delivery), "Webhook test attempted")


@api.get("/webhooks/{webhook_id}/deliveries")
async def webhooks_list_deliveries(
    webhook_id: UuidIdValue,
    status: Annotated[WebhookDeliveryStatusFilterValue | None, Query()] = None,
    # omit → 50; 0/negative/>200 → **422** (was free int; service silently clamped 1–200)
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Recent outbound delivery attempts for one webhook (Integrations UI)."""
    rows = await webhooks_svc.list_deliveries(
        db, claims["tenant_id"], webhook_id, status=status, limit=limit
    )
    return env([webhooks_svc.serialize_delivery(r) for r in rows])


@api.post("/webhooks/{webhook_id}/deliveries/{delivery_id}/retry")
async def webhooks_retry_delivery(
    webhook_id: UuidIdValue,
    delivery_id: UuidIdValue,
    request: Request,
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Manually retry a pending_retry or failed delivery."""
    tenants_svc.assert_writable(claims)
    delivery = await webhooks_svc.get_delivery(
        db, claims["tenant_id"], webhook_id, delivery_id
    )
    updated = await webhooks_svc.retry_delivery(db, delivery)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        module="security",
        action="webhook_delivery_retry",
        entity="webhook_delivery",
        entity_id=delivery_id,
        details={
            "webhook_id": webhook_id,
            "status": updated.status,
            "attempt_count": updated.attempt_count,
            "response_status": updated.response_status,
        },
        ip_address=client_ip_from_request(request),
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    return env(webhooks_svc.serialize_delivery(updated), "Webhook delivery retry attempted")


@api.get("/onboarding/checklist")
async def onboarding_checklist_get(
    claims=Depends(current_claims),
    db: AsyncSession = Depends(get_db),
):
    """Tenant onboarding checklist with auto-detected progress."""
    data = await onboarding_svc.build_checklist(db, claims["tenant_id"])
    return env(data)


@api.post("/onboarding/checklist/steps/{step_id}/skip")
async def onboarding_checklist_skip(
    step_id: Annotated[OnboardingStepIdValue, Path()],
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    # Schema OnboardingStepIdValue rejects blank/unknown → 422 (was late service **400**).
    tenants_svc.assert_writable(claims)
    data = await onboarding_svc.skip_step(db, claims["tenant_id"], step_id)
    await db.commit()
    return env(data, "Step skipped")


@api.post("/onboarding/checklist/steps/{step_id}/unskip")
async def onboarding_checklist_unskip(
    step_id: Annotated[OnboardingStepIdValue, Path()],
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    data = await onboarding_svc.unskip_step(db, claims["tenant_id"], step_id)
    await db.commit()
    return env(data, "Step restored")


@api.post("/onboarding/checklist/dismiss")
async def onboarding_checklist_dismiss(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    """Dismiss banner when progress ≥ 80% (or 100% complete)."""
    tenants_svc.assert_writable(claims)
    data = await onboarding_svc.dismiss(db, claims["tenant_id"])
    await db.commit()
    return env(data, "Onboarding checklist dismissed")


@api.post("/onboarding/checklist/restore")
async def onboarding_checklist_restore(
    claims=Depends(require_roles("company_admin", "super_admin")),
    db: AsyncSession = Depends(get_db),
):
    tenants_svc.assert_writable(claims)
    data = await onboarding_svc.restore(db, claims["tenant_id"])
    await db.commit()
    return env(data, "Onboarding checklist restored")


@api.get("/ai/status")
async def ai_status(claims=Depends(require_permission("ai", "read"))):
    """Operator-visible AI packaging status (never returns API keys)."""
    payload = ai_svc.status_payload()
    payload["security_monitor_enabled"] = ai_security_svc.monitor_enabled()
    payload["security_alert_threshold"] = ai_security_svc.alert_threshold()
    return env(payload)


@api.get("/ai/queries")
async def ai_queries(
    # omit → 50; 0/negative/>200 → **422** (was free int; service silently clamped 1–200)
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await ai_svc.list_queries(db, tenant_id=claims["tenant_id"], limit=limit)
    return env([ai_svc.serialize_query(r) for r in rows])


@api.get("/ai/security/alerts")
async def ai_security_alerts(
    # omit → 50; 0/negative/>200 → **422** (was free int; service silently clamped 1–200)
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    # omit/`null` → no floor; <0/>100 → **422** (was free int)
    min_score: Annotated[int, Query(ge=0, le=100)] | None = None,
    scan: bool = False,
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    """List tenant-scoped AI Security Monitor alerts (BR-21.10)."""
    summary = None
    if scan:
        summary = await ai_security_svc.scan_tenant(
            db,
            tenant_id=claims["tenant_id"],
            actor_user_id=claims.get("sub"),
            notify=True,
        )
        await db.commit()
    rows = await ai_security_svc.list_alerts(
        db, tenant_id=claims["tenant_id"], limit=limit, min_score=min_score
    )
    return env(
        {
            "alerts": [ai_security_svc.serialize_alert(r) for r in rows],
            "scan": summary,
            "threshold": ai_security_svc.alert_threshold(),
            "enabled": ai_security_svc.monitor_enabled(),
        }
    )


@api.post("/ai/security/scan")
async def ai_security_scan(
    claims=Depends(require_permission("ai", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Run rule-based security detectors for the current tenant."""
    summary = await ai_security_svc.scan_tenant(
        db,
        tenant_id=claims["tenant_id"],
        actor_user_id=claims.get("sub"),
        notify=True,
    )
    await db.commit()
    return env(summary, "AI security scan completed")


@api.post("/ai/chat")
async def ai_chat(
    payload: AiChatBody,
    claims=Depends(require_permission("ai", "write")),
    db: AsyncSession = Depends(get_db),
):
    # Schema AiChatBody rejects unknown keys / blank message|prompt → 422.
    data = await ai_svc.handle_chat(db, claims=claims, payload=payload.model_dump())
    return env(data)


@api.get("/ai/insights")
async def insights(claims=Depends(require_permission("ai", "read")), db: AsyncSession = Depends(get_db)):
    from app.dashboard import build_dashboard
    from app import store_access as store_access_svc

    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=None,
    )
    dash = await build_dashboard(
        db,
        claims["tenant_id"],
        store_id=scope["store_id"],
        store_ids=scope["store_ids"],
    )
    data = await ai_svc.handle_insights(db, claims=claims, dash=dash)
    # Insights are composed from sales/expense/stock figures; show only what the caller
    # could read through those modules directly (ai:read must not widen access).
    from app.rbac import has_permission

    overrides = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    role = str(claims.get("role") or "")
    needs = {"expense_anomaly": "expenses", "sales_spike": "sales", "sales_drop": "sales", "stock": "inventory", "action": "inventory"}
    neutral = {"info"}  # anything else must be mapped to a module the caller can read

    def _visible(sg: dict) -> bool:
        kind = str(sg.get("kind"))
        if kind in neutral:
            return True
        module = needs.get(kind)
        return module is not None and has_permission(role, module, "read", overrides=overrides)

    allowed = [sg for sg in data.get("signals") or [] if _visible(sg)]
    if len(allowed) != len(data.get("signals") or []):
        data["signals"] = allowed
        data["insights"] = [
            sg["headline"] if not sg.get("detail") else f"{sg['headline']} — {sg['detail']}" for sg in allowed
        ]
    return env(data)


@api.post("/ai/insights/digest")
async def send_insight_digest(
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    """Email the current user a tenant-scoped preview of the weekly digest."""
    user_id = claims.get("sub") or claims.get("user_id")
    data = await ai_digest_svc.send_tenant_digest(
        db,
        tenant_id=claims["tenant_id"],
        actor_user_id=user_id,
        recipient_user_ids=[user_id] if user_id else [],
    )
    await db.commit()
    return env(data, f"Insight digest emailed to {data['sent']} recipient(s)")


@api.get("/ai/inventory/predictions", dependencies=[Depends(require_permission("inventory", "read"))])
async def ai_inventory_predictions(
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-21.3 rule-based demand / reorder / dead-stock intelligence."""
    data = await ai_inventory_svc.inventory_predictions(
        db, tenant_id=claims["tenant_id"], actor_user_id=claims.get("sub")
    )
    return env(data)


@api.get("/ai/inventory/low-stock-prediction", dependencies=[Depends(require_permission("inventory", "read"))])
async def ai_low_stock_prediction(
    # omit → 14; 0/negative/>90 → **422** (was free int; service silently clamped 1–90)
    days_ahead: Annotated[int, Query(ge=1, le=90)] = 14,
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-21.4 predictive stockout list with confidence scores."""
    data = await ai_inventory_svc.low_stock_prediction(
        db,
        tenant_id=claims["tenant_id"],
        days_ahead=days_ahead,
        actor_user_id=claims.get("sub"),
    )
    return env(data)


@api.post("/ai/inventory/low-stock-prediction/requests")
async def ai_low_stock_prediction_requests(
    payload: AiLowStockPredictionRequestsBody | None = None,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Auto-generate draft purchase requests from prediction rows (BR-21.4)."""
    # Schema AiLowStockPredictionRequestsBody rejects unknown keys /
    # bad days_ahead|min_confidence → 422. Nested AiLowStockPredictionLine
    # rejects unknown line keys / blank product_id / bad qty|confidence → 422.
    body = payload or AiLowStockPredictionRequestsBody()
    lines: list = body.lines or []
    if not lines:
        pred = await ai_inventory_svc.low_stock_prediction(
            db,
            tenant_id=claims["tenant_id"],
            days_ahead=body.days_ahead,
            actor_user_id=claims.get("sub"),
        )
        lines = pred.get("at_risk") or []
    else:
        lines = [ln.model_dump() for ln in lines]
    from app import purchase_suggestions as purchase_suggestions_svc

    result = await purchase_suggestions_svc.create_requests_from_predictions(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        at_risk_lines=lines,
        notes=body.notes,
        min_confidence=body.min_confidence,
        include_open=body.include_open,
    )
    await db.commit()
    return env(result, f"Created {result.get('created_count', 0)} draft purchase request(s)")


@api.get("/ai/sales/analysis", dependencies=[Depends(require_permission("sales", "read"))])
async def ai_sales_analysis(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-21.5 rule-based sales analysis (trend, RFM, affinity, peaks)."""
    data = await ai_sales_svc.sales_analysis(
        db,
        tenant_id=claims["tenant_id"],
        from_date=from_date,
        to_date=to_date,
        actor_user_id=claims.get("sub"),
    )
    return env(data)


@api.get("/ai/expenses/analysis", dependencies=[Depends(require_permission("expenses", "read"))])
async def ai_expenses_analysis(
    from_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    to_date: Annotated[IsoDateQueryValue | None, Query()] = None,
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-21.6 rule-based expense analysis (budget, unusual, optimization)."""
    data = await ai_expenses_svc.expense_analysis(
        db,
        tenant_id=claims["tenant_id"],
        from_date=from_date,
        to_date=to_date,
        actor_user_id=claims.get("sub"),
    )
    return env(data)


@api.post("/ai/customer/assist", dependencies=[Depends(require_permission("sales", "read"))])
async def ai_customer_assist(
    payload: AiCustomerAssistBody | None = None,
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    """BR-21.9 rule-based customer assistant (churn, best, promos, balance)."""
    # Schema AiCustomerAssistBody rejects unknown keys → 422.
    body = payload or AiCustomerAssistBody()
    data = await ai_customer_svc.customer_assist(
        db,
        tenant_id=claims["tenant_id"],
        actor_user_id=claims.get("sub"),
        customer_id=body.customer_id,
        query=body.query or body.message,
    )
    return env(data)


@api.post("/ai/documents/analyze")
async def ai_documents_analyze(
    request: Request,
    file: UploadFile = File(...),
    # None default (not "auto"): empty Form "" must 422, not silently become auto.
    document_type: Annotated[AiDocumentTypeValue | None, Form()] = None,
    # omit/`null` → no expected amount; nan/inf/out-of-range → **422** (was free float)
    expected_amount: Annotated[FiniteMoneyValue | None, Form()] = None,
    claims=Depends(require_permission("ai", "write")),
    db: AsyncSession = Depends(get_db),
):
    """BR-21.8 rule-based document OCR + party/PO match + discrepancy flags."""
    # FastAPI treats an empty form field as missing; a sent-but-blank document_type is still an error.
    form = await request.form()
    if "document_type" in form and not str(form.get("document_type") or "").strip():
        raise HTTPException(
            status_code=422,
            detail=[{"loc": ["body", "document_type"], "msg": "document_type must not be blank", "type": "value_error"}],
        )
    data = await ai_documents_svc.analyze_upload(
        db,
        tenant_id=claims["tenant_id"],
        actor_user_id=claims.get("sub"),
        upload=file,
        document_type=document_type or "auto",
        expected_amount=expected_amount,
    )
    # OCR itself is fine for anyone with ai:write; matches against other modules' records
    # are shown only if the caller could read those records directly.
    from app.rbac import has_permission

    _ov = claims.get("permissions") if isinstance(claims.get("permissions"), dict) else None
    _role = str(claims.get("role") or "")

    def _can(module: str) -> bool:
        return has_permission(_role, module, "read", overrides=_ov)

    matches = data.get("matches") or {}
    if not _can("purchasing"):
        matches["purchase_orders"] = []
    matches["parties"] = [
        pm for pm in matches.get("parties") or []
        if _can("purchasing" if pm.get("kind") == "supplier" else "sales")
    ]
    data["matches"] = matches
    hidden_flags = set()
    if not _can("purchasing"):
        hidden_flags |= {"po_amount_mismatch", "no_po_match"}
    if not (_can("purchasing") or _can("expenses")):
        hidden_flags.add("duplicate_reference")
    if hidden_flags:
        data["discrepancies"] = [d for d in data.get("discrepancies") or [] if d.get("code") not in hidden_flags]
    return env(data, "Document analyzed — review before applying")


@api.post("/ai/documents/create-expense")
async def ai_documents_create_expense(
    payload: AiDocumentExpenseCreate,
    claims=Depends(require_permission("expenses", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create a draft/pending expense from reviewed OCR fields (BR-21.8 Save as Expense)."""
    data = await ai_documents_svc.create_expense_from_extract(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        amount=payload.amount,
        payee=payload.payee,
        description=payload.description,
        reference=payload.reference,
        category_id=payload.category_id,
        category=payload.category,
        payment_method=payload.payment_method,
        expense_date=payload.expense_date,
        store_id=payload.store_id,
        branch_id=payload.branch_id,
        department_id=payload.department_id,
    )
    await db.commit()
    return env(data, "Draft expense created from document extract")


@api.post("/ai/documents/create-purchase-invoice")
async def ai_documents_create_purchase_invoice(
    payload: AiDocumentPurchaseInvoiceCreate,
    claims=Depends(require_permission("purchasing", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Create a draft purchase invoice from reviewed OCR + matched PO (BR-21.8)."""
    data = await ai_documents_svc.create_purchase_invoice_from_extract(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        purchase_order_id=payload.purchase_order_id,
        supplier_id=payload.supplier_id,
        supplier_invoice_number=payload.supplier_invoice_number,
        notes=payload.notes,
        is_reverse_charge=payload.is_reverse_charge,
        invoice_date=payload.invoice_date,
    )
    await db.commit()
    return env(data, "Draft purchase invoice created from document extract")


@api.post("/ai/reports/generate", dependencies=[Depends(require_permission("reports", "read"))])
async def ai_reports_generate(
    payload: AiReportsGenerateBody,
    claims=Depends(require_permission("ai", "write")),
    db: AsyncSession = Depends(get_db),
):
    """BR-21.7 constrained NL / structured report generation (JSON preview)."""
    # Schema AiReportsGenerateBody rejects unknown keys / bad format|type /
    # missing prompt|template_id|report_type → 422.
    from app import store_access as store_access_svc

    raw_filters = payload.filters or payload.params
    requested_store = None
    if isinstance(raw_filters, dict):
        requested_store = raw_filters.get("store_id")
    elif raw_filters is not None:
        requested_store = getattr(raw_filters, "store_id", None)
    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=requested_store,
    )
    data = await ai_reports_svc.generate_report(
        db,
        tenant_id=claims["tenant_id"],
        actor_user_id=claims.get("sub"),
        prompt=payload.prompt,
        format=payload.format,
        template_id=payload.template_id,
        report_type=payload.report_type,
        period=payload.period,
        filters=payload.filters or payload.params,
        store_ids=scope["store_ids"],
    )
    return env(data, "Report generated")


@api.post("/ai/reports/export", dependencies=[Depends(require_permission("reports", "read"))])
async def ai_reports_export(
    payload: AiReportsExportBody,
    claims=Depends(require_permission("ai", "write")),
    db: AsyncSession = Depends(get_db),
):
    """Export a generated AI report as csv/pdf/xlsx."""
    # Schema AiReportsExportBody rejects unknown keys / bad format|type /
    # missing prompt|template_id|report_type → 422.
    from app import store_access as store_access_svc

    raw_filters = payload.params or payload.filters
    requested_store = None
    if isinstance(raw_filters, dict):
        requested_store = raw_filters.get("store_id")
    elif raw_filters is not None:
        requested_store = getattr(raw_filters, "store_id", None)
    scope = await store_access_svc.report_store_kwargs(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        store_id=requested_store,
    )
    content, media, filename, _meta = await ai_reports_svc.export_from_intent(
        db,
        tenant_id=claims["tenant_id"],
        actor_user_id=claims.get("sub"),
        prompt=payload.prompt,
        format=payload.format,
        template_id=payload.template_id,
        report_type=payload.report_type,
        period=payload.period,
        params=payload.params or payload.filters,
        store_ids=scope["store_ids"],
    )
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api.get("/ai/reports/templates")
async def ai_report_templates_list(
    # omit → 50; 0/negative/>200 → **422** (was free int; service silently clamped 1–200)
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    claims=Depends(require_permission("ai", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await ai_reports_svc.list_templates(
        db, tenant_id=claims["tenant_id"], limit=limit
    )
    return env([ai_reports_svc.serialize_template(r) for r in rows])


@api.post("/ai/reports/templates")
async def ai_report_templates_create(
    payload: AiReportTemplateCreateBody,
    claims=Depends(require_permission("ai", "write")),
    db: AsyncSession = Depends(get_db),
):
    # Schema AiReportTemplateCreateBody rejects unknown keys / blank name|prompt /
    # bad format → 422.
    row = await ai_reports_svc.create_template(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims.get("sub"),
        name=payload.name,
        prompt=payload.prompt,
        format=payload.format,
    )
    await db.commit()
    return env(ai_reports_svc.serialize_template(row), "Report template saved")


@api.delete("/ai/reports/templates/{template_id}")
async def ai_report_templates_delete(
    template_id: UuidIdValue,
    claims=Depends(require_permission("ai", "write")),
    db: AsyncSession = Depends(get_db),
):
    await ai_reports_svc.delete_template(
        db, tenant_id=claims["tenant_id"], template_id=template_id
    )
    await db.commit()
    return env({"id": template_id}, "Report template deleted")


# --- Hotel module ---


_HOTEL_STAY_PRIVATE = (
    "nightly_rate",
    "estimated_total",
    "deposit_amount",
    "deposit_method",
    "folio_balance",
    "guest_phone",
    "guest_email",
)


def _hotel_stay_view(row: dict, role: str | None) -> dict:
    """Room staff need to know who is in which room, not what they pay or how to reach them."""
    if role not in hotel_jobs_mod.NO_MONEY_ROLES:
        return row
    return {k: v for k, v in row.items() if k not in _HOTEL_STAY_PRIVATE}


@api.get("/hotel/summary")
async def hotel_summary(
    on_date: IsoDateQueryValue | None = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    data = await hotel_svc.summary(db, tenant_id=claims["tenant_id"], on_date=on_date)
    if claims.get("role") in hotel_jobs_mod.NO_MONEY_ROLES:
        data = {k: v for k, v in data.items() if not any(w in k for w in ("revenue", "payment", "balance", "adr", "revpar"))}
        data["alerts"] = [a for a in data.get("alerts", []) if a.get("code") != "unpaid_balances"]
        data["recent_reservations"] = [
            _hotel_stay_view(r, claims.get("role")) for r in data.get("recent_reservations", [])
        ]
    return env(data)


@api.get("/hotel/availability")
async def hotel_availability(
    check_in_date: IsoDateQueryValue,
    check_out_date: IsoDateQueryValue,
    room_type: Annotated[str | None, Query()] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.availability(
        db,
        tenant_id=claims["tenant_id"],
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        room_type=room_type,
    )
    return env([hotel_svc.serialize_room(r) for r in rows])


@api.get("/hotel/quote")
async def hotel_stay_quote(
    room_id: UuidIdValue,
    check_in_date: IsoDateQueryValue,
    check_out_date: IsoDateQueryValue,
    adults: Annotated[int, Query(ge=1, le=20)] = 1,
    children: Annotated[int, Query(ge=0, le=20)] = 0,
    rate_plan_id: UuidIdValue | None = None,
    discount_percent: Annotated[float, Query(ge=0, le=100)] = 0,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await hotel_svc.quote_stay(
            db,
            tenant_id=claims["tenant_id"],
            room_id=room_id,
            check_in_date=check_in_date,
            check_out_date=check_out_date,
            adults=adults,
            children=children,
            rate_plan_id=rate_plan_id,
            discount_percent=discount_percent,
        )
    )


@api.get("/hotel/rooms")
async def hotel_rooms_list(
    is_active: bool | None = None,
    status: Annotated[HotelRoomStatusValue | None, Query()] = None,
    housekeeping_status: Annotated[HotelHousekeepingStatusValue | None, Query()] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.list_rooms(
        db,
        tenant_id=claims["tenant_id"],
        is_active=is_active,
        status=status,
        housekeeping_status=housekeeping_status,
    )
    return env([hotel_svc.serialize_room(r) for r in rows])


@api.post("/hotel/rooms")
async def hotel_rooms_create(
    payload: HotelRoomCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.create_room(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        room_type=payload.room_type,
        floor=payload.floor,
        bed_type=payload.bed_type,
        max_occupancy=payload.max_occupancy,
        rate_amount=money_json(payload.rate_amount or 0),
        weekend_rate=money_json(payload.weekend_rate) if payload.weekend_rate is not None else None,
        extra_person_charge=money_json(payload.extra_person_charge or 0),
        amenities=payload.amenities,
        description=payload.description,
        status=payload.status,
        notes=payload.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="room_created",
        entity="hotel_room",
        entity_id=row.id,
        details={"code": row.code},
    )
    await db.commit()
    return env(hotel_svc.serialize_room(row), "Room created")


@api.patch("/hotel/rooms/{room_id}")
async def hotel_rooms_update(
    room_id: UuidIdValue,
    payload: HotelRoomUpdate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    row = await hotel_svc.update_room(db, tenant_id=claims["tenant_id"], room_id=room_id, **data)
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="room_updated",
        entity="hotel_room",
        entity_id=row.id,
        details={"code": row.code, "status": row.status},
    )
    await db.commit()
    return env(hotel_svc.serialize_room(row), "Room updated")


@api.get("/hotel/guests")
async def hotel_guests_list(
    is_active: bool | None = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.list_guests(
        db, tenant_id=claims["tenant_id"], is_active=is_active, q=q
    )
    return env([hotel_svc.serialize_guest(r) for r in rows])


@api.post("/hotel/guests")
async def hotel_guests_create(
    payload: HotelGuestCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.create_guest(
        db,
        tenant_id=claims["tenant_id"],
        full_name=payload.full_name,
        email=str(payload.email) if payload.email else None,
        phone=payload.phone,
        address=payload.address,
        nationality=payload.nationality,
        id_type=payload.id_type,
        id_document=payload.id_document,
        emergency_contact=payload.emergency_contact,
        company_name=payload.company_name,
        preferences=payload.preferences,
        notes=payload.notes,
        consent_marketing=payload.consent_marketing,
        travel_agent=payload.travel_agent,
        loyalty_tier=payload.loyalty_tier,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="guest_created",
        entity="hotel_guest",
        entity_id=row.id,
        details={"full_name": row.full_name},
    )
    await db.commit()
    return env(hotel_svc.serialize_guest(row), "Guest created")


@api.patch("/hotel/guests/{guest_id}")
async def hotel_guests_update(
    guest_id: UuidIdValue,
    payload: HotelGuestUpdate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"] is not None:
        data["email"] = str(data["email"])
    row = await hotel_svc.update_guest(
        db, tenant_id=claims["tenant_id"], guest_id=guest_id, **data
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="guest_updated",
        entity="hotel_guest",
        entity_id=row.id,
        details={"full_name": row.full_name},
    )
    await db.commit()
    return env(hotel_svc.serialize_guest(row), "Guest updated")


@api.get("/hotel/guests/{guest_id}/history")
async def hotel_guest_history(
    guest_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await hotel_svc.guest_history(db, tenant_id=claims["tenant_id"], guest_id=guest_id))


@api.post("/hotel/guests/{guest_id}/merge")
async def hotel_guest_merge(
    guest_id: UuidIdValue,
    payload: HotelGuestMerge,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.merge_guests(
        db,
        tenant_id=claims["tenant_id"],
        keep_guest_id=guest_id,
        source_guest_id=payload.source_guest_id,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="guest_merged",
        entity="hotel_guest",
        entity_id=row.id,
        details={"source_guest_id": payload.source_guest_id},
    )
    await db.commit()
    return env(hotel_svc.serialize_guest(row), "Guest profiles merged")


@api.get("/hotel/reservations")
async def hotel_reservations_list(
    status: Annotated[HotelReservationStatusValue | None, Query()] = None,
    list_kind: Annotated[HotelListKindValue | None, Query()] = None,
    on_date: IsoDateQueryValue | None = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.list_reservations(
        db,
        tenant_id=claims["tenant_id"],
        status=status,
        list_kind=list_kind,
        on_date=on_date,
    )
    folio_map = await hotel_svc.folio_map_for_reservations(
        db,
        tenant_id=claims["tenant_id"],
        reservation_ids=[r.id for r, _, _ in rows],
    )
    labels = await hotel_svc.group_labels(
        db,
        tenant_id=claims["tenant_id"],
        group_ids=[hotel_svc._opt(r, "group_id") for r, _, _ in rows],
    )
    cancel_hours = await hotel_svc.stored_cancellation_hours(db, tenant_id=claims["tenant_id"])
    check_in_time = await hotel_svc.stored_check_in_time(db, tenant_id=claims["tenant_id"])
    return env(
        [
            _hotel_stay_view(
                hotel_svc.serialize_reservation(
                    r,
                    room=room,
                    guest=guest,
                    folio_id=folio_map.get(r.id, (None, None))[0],
                    folio_balance=folio_map.get(r.id, (None, None))[1] if r.id in folio_map else None,
                    cancellation_hours=cancel_hours,
                    check_in_time=check_in_time,
                    group_name=labels.get(str(hotel_svc._opt(r, "group_id") or "")),
                ),
                claims.get("role"),
            )
            for r, room, guest in rows
        ]
    )


@api.post("/hotel/reservations")
async def hotel_reservations_create(
    payload: HotelReservationCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    hotel_svc.assert_discount_allowed(claims.get("role"), payload.discount_percent)
    # Hold lock through commit so overlapping concurrent bookings serialize.
    async with hotel_svc.room_booking_lock(claims["tenant_id"], payload.room_id):
        row, room, guest = await hotel_svc.create_reservation(
            db,
            tenant_id=claims["tenant_id"],
            room_id=payload.room_id,
            guest_id=payload.guest_id,
            check_in_date=payload.check_in_date,
            check_out_date=payload.check_out_date,
            adults=payload.adults,
            children=payload.children,
            nightly_rate=money_json(payload.nightly_rate) if payload.nightly_rate is not None else None,
            booking_source=payload.booking_source,
            special_requests=payload.special_requests,
            deposit_amount=money_json(payload.deposit_amount or 0),
            deposit_method=payload.deposit_method,
            notes=payload.notes,
            created_by=claims["sub"],
            walk_in=payload.walk_in,
            status=payload.status,
            rate_plan_id=payload.rate_plan_id,
            discount_percent=money_json(payload.discount_percent or 0),
            discount_authorized_by=payload.discount_authorized_by,
            bill_to_party_id=payload.bill_to_party_id,
        )
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="hotel",
            action="reservation_created",
            entity="hotel_reservation",
            entity_id=row.id,
            details={
                "reservation_number": row.reservation_number,
                "room_id": row.room_id,
                "nightly_rate": money_json(row.nightly_rate or 0),
                "rate_typed_by_staff": payload.nightly_rate is not None,
                "discount_percent": money_json(payload.discount_percent or 0),
                "discount_authorized_by": payload.discount_authorized_by,
                "deposit_amount": money_json(row.deposit_amount or 0),
            },
        )
        await db.commit()
    cancel_hours = await hotel_svc.stored_cancellation_hours(db, tenant_id=claims["tenant_id"])
    check_in_time = await hotel_svc.stored_check_in_time(db, tenant_id=claims["tenant_id"])
    return env(
        hotel_svc.serialize_reservation(
            row,
            room=room,
            guest=guest,
            cancellation_hours=cancel_hours,
            check_in_time=check_in_time,
        ),
        "Reservation created",
    )


@api.patch("/hotel/reservations/{reservation_id}")
async def hotel_reservation_update(
    reservation_id: UuidIdValue,
    payload: HotelReservationUpdate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    room_id = data.get("room_id") or None
    lock_room = room_id
    if not lock_room:
        existing, _, _ = await hotel_svc._get_reservation(
            db, claims["tenant_id"], reservation_id
        )
        lock_room = existing.room_id
    async with hotel_svc.room_booking_lock(claims["tenant_id"], lock_room):
        before, _, _ = await hotel_svc._get_reservation(db, claims["tenant_id"], reservation_id)
        rate_before = money_json(before.nightly_rate or 0)
        row, room, guest = await hotel_svc.update_reservation(
            db,
            tenant_id=claims["tenant_id"],
            reservation_id=reservation_id,
            **data,
        )
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="hotel",
            action="reservation_updated",
            entity="hotel_reservation",
            entity_id=row.id,
            details={
                "reservation_number": row.reservation_number,
                "nightly_rate_before": rate_before,
                "nightly_rate_after": money_json(row.nightly_rate or 0),
            },
        )
        await db.commit()
    return env(
        hotel_svc.serialize_reservation(row, room=room, guest=guest),
        "Reservation updated",
    )


@api.post("/hotel/reservations/{reservation_id}/check-in")
async def hotel_reservation_check_in(
    reservation_id: UuidIdValue,
    allow_dirty: bool = Query(False, description="Manager override: check in although the room is not clean"),
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    if allow_dirty and str(claims.get("role") or "") not in hotel_svc.DIRTY_OVERRIDE_ROLES:
        raise HTTPException(
            status_code=403,
            detail={"code": "ROOM_NOT_CLEAN", "message": "Only a manager can check a guest into a room that is not clean."},
        )
    row, room, guest, folio = await hotel_svc.check_in(
        db,
        tenant_id=claims["tenant_id"],
        reservation_id=reservation_id,
        created_by=claims["sub"],
        allow_dirty=allow_dirty,
    )
    if allow_dirty:
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="hotel",
            action="checked_in_room_not_clean",
            entity="hotel_reservation",
            entity_id=row.id,
            details={"reservation_number": row.reservation_number, "room": room.code},
        )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="checked_in",
        entity="hotel_reservation",
        entity_id=row.id,
        details={"reservation_number": row.reservation_number, "folio_id": folio.id},
    )
    await db.commit()
    return env(
        hotel_svc.serialize_reservation(
            row, room=room, guest=guest, folio_id=folio.id
        ),
        "Guest checked in",
    )


@api.post("/hotel/reservations/{reservation_id}/check-out")
async def hotel_reservation_check_out(
    reservation_id: UuidIdValue,
    payload: HotelCheckoutBody | None = None,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    allow = bool(payload.allow_balance) if payload else False
    row, room, guest, folio = await hotel_svc.check_out(
        db,
        tenant_id=claims["tenant_id"],
        reservation_id=reservation_id,
        allow_balance=allow,
        user_id=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="checked_out",
        entity="hotel_reservation",
        entity_id=row.id,
        details={
            "reservation_number": row.reservation_number,
            "room_id": row.room_id,
            "sales_invoice_id": getattr(folio, "sales_invoice_id", None) if folio else None,
        },
    )
    await db.commit()
    return env(
        hotel_svc.serialize_reservation(
            row, room=room, guest=guest, folio_id=folio.id if folio else None
        ),
        "Guest checked out",
    )


@api.post("/hotel/reservations/{reservation_id}/leave-early")
async def hotel_reservation_leave_early(
    reservation_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room, guest = await hotel_svc.leave_early(
        db, tenant_id=claims["tenant_id"], reservation_id=reservation_id, created_by=claims["sub"]
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="stay_left_early",
        entity="hotel_reservation",
        entity_id=row.id,
        details={"reservation_number": row.reservation_number, "check_out_date": row.check_out_date.isoformat()},
    )
    await db.commit()
    return env(hotel_svc.serialize_reservation(row, room=room, guest=guest), "Unused nights removed")


@api.post("/hotel/reservations/{reservation_id}/cancel")
async def hotel_reservation_cancel(
    reservation_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room, guest = await hotel_svc.cancel_reservation(
        db, tenant_id=claims["tenant_id"], reservation_id=reservation_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="reservation_cancelled",
        entity="hotel_reservation",
        entity_id=row.id,
        details={"reservation_number": row.reservation_number},
    )
    await db.commit()
    return env(hotel_svc.serialize_reservation(row, room=room, guest=guest), "Reservation cancelled")


@api.post("/hotel/reservations/{reservation_id}/no-show")
async def hotel_reservation_no_show(
    reservation_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room, guest = await hotel_svc.mark_no_show(
        db, tenant_id=claims["tenant_id"], reservation_id=reservation_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="reservation_no_show",
        entity="hotel_reservation",
        entity_id=row.id,
        details={"reservation_number": row.reservation_number},
    )
    await db.commit()
    return env(hotel_svc.serialize_reservation(row, room=room, guest=guest), "Marked no-show")


@api.post("/hotel/reservations/{reservation_id}/confirm")
async def hotel_reservation_confirm(
    reservation_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room, guest = await hotel_svc.confirm_reservation(
        db, tenant_id=claims["tenant_id"], reservation_id=reservation_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="reservation_confirmed",
        entity="hotel_reservation",
        entity_id=row.id,
        details={"reservation_number": row.reservation_number},
    )
    await db.commit()
    return env(hotel_svc.serialize_reservation(row, room=room, guest=guest), "Reservation confirmed")


@api.post("/hotel/reservations/{reservation_id}/duplicate")
async def hotel_reservation_duplicate(
    reservation_id: UuidIdValue,
    payload: HotelReservationDuplicate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    existing, _, _ = await hotel_svc._get_reservation(db, claims["tenant_id"], reservation_id)
    async with hotel_svc.room_booking_lock(claims["tenant_id"], existing.room_id):
        row, room, guest = await hotel_svc.duplicate_reservation(
            db,
            tenant_id=claims["tenant_id"],
            reservation_id=reservation_id,
            check_in_date=payload.check_in_date,
            check_out_date=payload.check_out_date,
            created_by=claims["sub"],
        )
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="hotel",
            action="reservation_duplicated",
            entity="hotel_reservation",
            entity_id=row.id,
            details={"from": existing.reservation_number, "to": row.reservation_number},
        )
        await db.commit()
    return env(hotel_svc.serialize_reservation(row, room=room, guest=guest), "Reservation duplicated")


@api.post("/hotel/reservations/{reservation_id}/extend")
async def hotel_reservation_extend(
    reservation_id: UuidIdValue,
    payload: HotelExtendStay,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room, guest = await hotel_svc.extend_stay(
        db,
        tenant_id=claims["tenant_id"],
        reservation_id=reservation_id,
        new_check_out_date=payload.new_check_out_date,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="stay_extended",
        entity="hotel_reservation",
        entity_id=row.id,
        details={"new_check_out_date": row.check_out_date.isoformat()},
    )
    await db.commit()
    return env(hotel_svc.serialize_reservation(row, room=room, guest=guest), "Stay extended")


@api.post("/hotel/reservations/{reservation_id}/move")
async def hotel_reservation_move(
    reservation_id: UuidIdValue,
    payload: HotelMoveRoom,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    async with hotel_svc.room_booking_lock(claims["tenant_id"], payload.new_room_id):
        row, room, guest = await hotel_svc.move_room(
            db,
            tenant_id=claims["tenant_id"],
            reservation_id=reservation_id,
            new_room_id=payload.new_room_id,
        )
        await audit_svc.record_event(
            db,
            tenant_id=claims["tenant_id"],
            user_id=claims["sub"],
            module="hotel",
            action="room_moved",
            entity="hotel_reservation",
            entity_id=row.id,
            details={"new_room_id": row.room_id},
        )
        await db.commit()
    return env(hotel_svc.serialize_reservation(row, room=room, guest=guest), "Guest moved")


@api.get("/hotel/reservations/{reservation_id}/folio")
async def hotel_reservation_folio(
    reservation_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    folio = await hotel_svc.get_folio_for_reservation(
        db, tenant_id=claims["tenant_id"], reservation_id=reservation_id
    )
    if not folio:
        raise HTTPException(status_code=404, detail="Folio not found")
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio.id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ))


@api.get("/hotel/folios/{folio_id}")
async def hotel_folio_get(
    folio_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ))


@api.patch("/hotel/folios/{folio_id}")
async def hotel_folio_notes(
    folio_id: UuidIdValue,
    payload: HotelFolioNotesUpdate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    await hotel_svc.update_folio_notes(
        db,
        tenant_id=claims["tenant_id"],
        folio_id=folio_id,
        **payload.model_dump(exclude_unset=True),
    )
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    await db.commit()
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Folio note saved")


@api.post("/hotel/folios/{folio_id}/charges")
async def hotel_folio_add_charge(
    folio_id: UuidIdValue,
    payload: HotelFolioChargeCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    if payload.charge_type == "discount":
        hotel_svc.assert_discount_allowed(claims.get("role"), payload.unit_amount)
    row = await hotel_svc.add_folio_charge(
        db,
        tenant_id=claims["tenant_id"],
        folio_id=folio_id,
        charge_type=payload.charge_type,
        description=payload.description,
        quantity=payload.quantity,
        unit_amount=money_json(payload.unit_amount or 0),
        tax_amount=money_json(payload.tax_amount or 0),
        discount_amount=money_json(payload.discount_amount or 0),
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="folio_charge_added",
        entity="hotel_folio_charge",
        entity_id=row.id,
        details={"folio_id": folio_id, "line_total": float(row.line_total or 0)},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Charge posted")


@api.post("/hotel/folios/{folio_id}/timing-fee")
async def hotel_folio_timing_fee(
    folio_id: UuidIdValue,
    payload: HotelTimingFeeBody,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.post_timing_fee(
        db,
        tenant_id=claims["tenant_id"],
        folio_id=folio_id,
        kind=payload.kind,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="folio_timing_fee",
        entity="hotel_folio_charge",
        entity_id=row.id,
        details={"folio_id": folio_id, "kind": payload.kind, "line_total": float(row.line_total or 0)},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Fee posted")


@api.post("/hotel/folios/{folio_id}/service-charge")
async def hotel_folio_service_charge(
    folio_id: UuidIdValue,
    payload: HotelServiceChargeBody,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.post_service_charge(
        db,
        tenant_id=claims["tenant_id"],
        folio_id=folio_id,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="folio_service_charge",
        entity="hotel_folio_charge",
        entity_id=row.id,
        details={"folio_id": folio_id, "line_total": float(row.line_total or 0)},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Service charge posted")


@api.post("/hotel/reservations/{reservation_id}/close-bill")
async def hotel_reservation_close_bill(
    reservation_id: UuidIdValue,
    payload: HotelCloseBill,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    folio = await hotel_svc.close_unused_bill(
        db,
        tenant_id=claims["tenant_id"],
        reservation_id=reservation_id,
        leftover=payload.leftover,
        reason=payload.reason,
        user_id=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="unused_bill_closed",
        entity="hotel_folio",
        entity_id=folio.id,
        details={"reservation_id": reservation_id, "leftover": payload.leftover, "reason": payload.reason},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio.id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Bill closed")


@api.post("/hotel/reservations/{reservation_id}/no-show-fee")
async def hotel_reservation_no_show_fee(
    reservation_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    folio = await hotel_svc.post_no_show_fee(
        db,
        tenant_id=claims["tenant_id"],
        reservation_id=reservation_id,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="no_show_fee",
        entity="hotel_folio",
        entity_id=folio.id,
        details={"reservation_id": reservation_id},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio.id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "No-show fee posted")


@api.post("/hotel/folios/{folio_id}/charges/{charge_id}/void")
async def hotel_folio_void_charge(
    folio_id: UuidIdValue,
    charge_id: UuidIdValue,
    payload: HotelFolioChargeVoid,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.void_folio_charge(
        db,
        tenant_id=claims["tenant_id"],
        charge_id=charge_id,
        void_reason=payload.void_reason,
        user_id=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="folio_charge_voided",
        entity="hotel_folio_charge",
        entity_id=row.id,
        details={"folio_id": folio_id, "void_reason": payload.void_reason},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Charge voided")


@api.post("/hotel/folios/{folio_id}/charges/{charge_id}/transfer")
async def hotel_folio_transfer_charge(
    folio_id: UuidIdValue,
    charge_id: UuidIdValue,
    payload: HotelFolioChargeTransfer,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.transfer_folio_charge(
        db,
        tenant_id=claims["tenant_id"],
        charge_id=charge_id,
        target_folio_id=payload.target_folio_id,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="folio_charge_transferred",
        entity="hotel_folio_charge",
        entity_id=row.id,
        details={"from_folio_id": folio_id, "to_folio_id": payload.target_folio_id},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Charge transferred")


@api.post("/hotel/folios/{folio_id}/payments")
async def hotel_folio_add_payment(
    folio_id: UuidIdValue,
    payload: HotelFolioPaymentCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.record_folio_payment(
        db,
        tenant_id=claims["tenant_id"],
        folio_id=folio_id,
        method=payload.method,
        amount=money_json(payload.amount),
        reference=payload.reference,
        notes=payload.notes,
        recorded_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="folio_payment_recorded",
        entity="hotel_folio_payment",
        entity_id=row.id,
        details={"folio_id": folio_id, "amount": float(row.amount or 0), "method": row.method},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(
        await hotel_svc.present_folio(
            db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
        ),
        "Payment information recorded",
    )


@api.post("/hotel/folios/{folio_id}/payments/{payment_id}/refund")
async def hotel_folio_refund_payment(
    folio_id: UuidIdValue,
    payment_id: UuidIdValue,
    payload: HotelFolioPaymentRefund,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.refund_folio_payment(
        db,
        tenant_id=claims["tenant_id"],
        folio_id=folio_id,
        payment_id=payment_id,
        amount=payload.amount,
        reason=payload.reason,
        recorded_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="folio_payment_refunded",
        entity="hotel_folio_payment",
        entity_id=row.id,
        details={"folio_id": folio_id, "amount": float(row.amount or 0), "reason": payload.reason},
    )
    await db.commit()
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    return env(
        await hotel_svc.present_folio(
            db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
        ),
        "Payment refunded",
    )


@api.get("/hotel/housekeeping")
async def hotel_housekeeping_list(
    status: Annotated[str | None, Query(max_length=20)] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.list_housekeeping(db, tenant_id=claims["tenant_id"], status=status)
    return env(
        [
            hotel_svc.serialize_hk_task(t, room_code=room.code if room else None)
            for t, room in rows
        ]
    )


@api.post("/hotel/housekeeping")
async def hotel_housekeeping_create(
    payload: HotelHousekeepingCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room = await hotel_svc.create_housekeeping_task(
        db,
        tenant_id=claims["tenant_id"],
        room_id=payload.room_id,
        task_type=payload.task_type,
        priority=payload.priority,
        assigned_to=payload.assigned_to,
        notes=payload.notes,
        due_at=payload.due_at,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="housekeeping_task_created",
        entity="hotel_housekeeping_task",
        entity_id=row.id,
        details={"room_id": room.id},
    )
    await db.commit()
    return env(
        hotel_svc.serialize_hk_task(row, room_code=room.code),
        "Housekeeping task created",
    )


@api.post("/hotel/housekeeping/{task_id}/complete")
async def hotel_housekeeping_complete(
    task_id: UuidIdValue,
    payload: HotelHousekeepingComplete | None = None,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    mark = bool(payload.mark_inspected) if payload else False
    row, room = await hotel_svc.complete_housekeeping_task(
        db,
        tenant_id=claims["tenant_id"],
        task_id=task_id,
        mark_inspected=mark,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="housekeeping_task_completed",
        entity="hotel_housekeeping_task",
        entity_id=row.id,
        details={"room_id": room.id, "housekeeping_status": room.housekeeping_status},
    )
    await db.commit()
    return env(
        hotel_svc.serialize_hk_task(row, room_code=room.code),
        "Housekeeping task completed",
    )


@api.get("/hotel/maintenance")
async def hotel_maintenance_list(
    status: Annotated[str | None, Query(max_length=20)] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.list_maintenance(db, tenant_id=claims["tenant_id"], status=status)
    return env(
        [
            hotel_svc.serialize_maint(t, room_code=room.code if room else None)
            for t, room in rows
        ]
    )


@api.post("/hotel/maintenance")
async def hotel_maintenance_create(
    payload: HotelMaintenanceCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room = await hotel_svc.create_maintenance_ticket(
        db,
        tenant_id=claims["tenant_id"],
        room_id=payload.room_id,
        title=payload.title,
        priority=payload.priority,
        block_room=payload.block_room,
        assigned_to=payload.assigned_to,
        notes=payload.notes,
        created_by=claims["sub"],
        ooo_starts_on=payload.ooo_starts_on,
        ooo_ends_on=payload.ooo_ends_on,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="maintenance_ticket_created",
        entity="hotel_maintenance_ticket",
        entity_id=row.id,
        details={"room_id": room.id, "block_room": row.block_room},
    )
    await db.commit()
    return env(
        hotel_svc.serialize_maint(row, room_code=room.code),
        "Maintenance ticket created",
    )


@api.post("/hotel/maintenance/{ticket_id}/complete")
async def hotel_maintenance_complete(
    ticket_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row, room = await hotel_svc.complete_maintenance_ticket(
        db, tenant_id=claims["tenant_id"], ticket_id=ticket_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="maintenance_ticket_completed",
        entity="hotel_maintenance_ticket",
        entity_id=row.id,
        details={"room_id": room.id, "room_status": room.status},
    )
    await db.commit()
    return env(
        hotel_svc.serialize_maint(row, room_code=room.code),
        "Maintenance ticket completed",
    )


@api.get("/hotel/rate-plans")
async def hotel_rate_plans_list(
    is_active: bool | None = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_pms_svc.list_rate_plans(
        db, tenant_id=claims["tenant_id"], is_active=is_active
    )
    return env([hotel_pms_svc.serialize_rate_plan(r) for r in rows])


@api.post("/hotel/rate-plans")
async def hotel_rate_plans_create(
    payload: HotelRatePlanCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.create_rate_plan(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        amount=money_json(payload.amount or 0),
        room_type=payload.room_type,
        weekday_only=payload.weekday_only,
        weekend_only=payload.weekend_only,
        min_nights=payload.min_nights,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_rate_plan(row), "Rate plan created")


@api.patch("/hotel/rate-plans/{plan_id}")
async def hotel_rate_plans_update(
    plan_id: UuidIdValue,
    payload: HotelRatePlanUpdate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.update_rate_plan(
        db,
        tenant_id=claims["tenant_id"],
        plan_id=plan_id,
        **payload.model_dump(exclude_unset=True),
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_rate_plan(row), "Rate plan saved")


@api.get("/hotel/guest-requests")
async def hotel_guest_requests_list(
    status: Annotated[str | None, Query(max_length=20)] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_pms_svc.list_guest_requests(
        db, tenant_id=claims["tenant_id"], status=status
    )
    return env([hotel_pms_svc.serialize_guest_request(r) for r in rows])


@api.post("/hotel/guest-requests")
async def hotel_guest_requests_create(
    payload: HotelGuestRequestCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.create_guest_request(
        db,
        tenant_id=claims["tenant_id"],
        title=payload.title,
        kind=payload.kind,
        reservation_id=payload.reservation_id,
        room_id=payload.room_id,
        notes=payload.notes,
        due_at=payload.due_at,
        created_by=claims["sub"],
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_guest_request(row), "Guest request recorded")


@api.post("/hotel/guest-requests/{request_id}/complete")
async def hotel_guest_requests_complete(
    request_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.complete_guest_request(
        db, tenant_id=claims["tenant_id"], request_id=request_id
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_guest_request(row), "Request completed")


@api.get("/hotel/lost-found")
async def hotel_lost_found_list(
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_pms_svc.list_lost_found(db, tenant_id=claims["tenant_id"])
    return env([hotel_pms_svc.serialize_lost_found(r) for r in rows])


@api.post("/hotel/lost-found")
async def hotel_lost_found_create(
    payload: HotelLostFoundCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.create_lost_found(
        db,
        tenant_id=claims["tenant_id"],
        description=payload.description,
        kind=payload.kind,
        room_id=payload.room_id,
        notes=payload.notes,
        created_by=claims["sub"],
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_lost_found(row), "Record saved")


@api.post("/hotel/lost-found/{item_id}/close")
async def hotel_lost_found_close(
    item_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.close_lost_found(db, tenant_id=claims["tenant_id"], item_id=item_id)
    await db.commit()
    return env(hotel_pms_svc.serialize_lost_found(row), "Record closed")


@api.get("/hotel/cashier/shift")
async def hotel_cashier_shift_get(
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await hotel_pms_svc.live_shift(db, tenant_id=claims["tenant_id"]))


@api.post("/hotel/cashier/shift/open")
async def hotel_cashier_shift_open(
    payload: HotelCashierShiftOpen,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.open_shift(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        opening_float=money_json(payload.opening_float or 0),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="cashier_shift_opened",
        entity="hotel_cashier_shift",
        entity_id=row.id,
        details={},
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_shift(row), "Cashier shift opened")


@api.post("/hotel/cashier/shift/close")
async def hotel_cashier_shift_close(
    payload: HotelCashierShiftClose,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.close_shift(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        closing_float=money_json(payload.closing_float or 0),
        notes=payload.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="cashier_shift_closed",
        entity="hotel_cashier_shift",
        entity_id=row.id,
        details={"payments_total": float(row.payments_total or 0)},
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_shift(row), "Cashier shift closed")


@api.get("/hotel/cashier/shifts")
async def hotel_cashier_shifts_list(
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_pms_svc.list_closed_shifts(db, tenant_id=claims["tenant_id"])
    return env([hotel_pms_svc.serialize_shift(r) for r in rows])


@api.get("/hotel/night-audits")
async def hotel_night_audits_list(
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_pms_svc.list_night_audits(db, tenant_id=claims["tenant_id"])
    return env([hotel_pms_svc.serialize_night_audit(r) for r in rows])


@api.post("/hotel/night-audits")
async def hotel_night_audits_run(
    payload: HotelNightAuditRun | None = None,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    snapshot = await hotel_svc.summary(db, tenant_id=claims["tenant_id"])
    snapshot["day_closed"] = True
    snapshot["room_charges_reposted"] = False
    notes = None if payload is None else payload.notes
    if notes is not None:
        if not str(notes).strip():
            raise HTTPException(status_code=422, detail="Night audit notes cannot be blank")
        snapshot["note"] = optional_honest_narrative(notes, label="notes", max_length=500)
    row = await hotel_pms_svc.run_night_audit(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        snapshot=snapshot,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="night_audit_posted",
        entity="hotel_night_audit",
        entity_id=row.id,
        details={"business_date": row.business_date.isoformat()},
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_night_audit(row), "Night audit posted")


@api.get("/hotel/events")
async def hotel_events_list(
    status: Annotated[str | None, Query(max_length=20)] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_pms_svc.list_events(db, tenant_id=claims["tenant_id"], status=status)
    return env([hotel_pms_svc.serialize_event(r) for r in rows])


@api.post("/hotel/events")
async def hotel_events_create(
    payload: HotelEventCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.create_event(
        db,
        tenant_id=claims["tenant_id"],
        title=payload.title,
        space_name=payload.space_name,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        expected_guests=payload.expected_guests,
        room_id=payload.room_id,
        guest_id=payload.guest_id,
        deposit_amount=money_json(payload.deposit_amount or 0),
        notes=payload.notes,
        status=payload.status,
        created_by=claims["sub"],
    )
    deposit_folio_id = await hotel_svc.apply_event_deposit(
        db,
        tenant_id=claims["tenant_id"],
        event_id=row.id,
        guest_id=row.guest_id,
        amount=money_json(row.deposit_amount or 0),
        recorded_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="event_created",
        entity="hotel_event",
        entity_id=row.id,
        details={"title": row.title, "status": row.status},
    )
    await db.commit()
    body = hotel_pms_svc.serialize_event(row)
    body["deposit_folio_id"] = deposit_folio_id
    return env(body, "Event booked")


@api.post("/hotel/events/{event_id}/confirm")
async def hotel_events_confirm(
    event_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.set_event_status(
        db, tenant_id=claims["tenant_id"], event_id=event_id, status="confirmed"
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_event(row), "Event confirmed")


@api.post("/hotel/events/{event_id}/cancel")
async def hotel_events_cancel(
    event_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_pms_svc.set_event_status(
        db, tenant_id=claims["tenant_id"], event_id=event_id, status="cancelled"
    )
    await db.commit()
    return env(hotel_pms_svc.serialize_event(row), "Event cancelled")


@api.get("/fmcg/summary")
async def fmcg_summary(
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await fmcg_svc.summary(db, tenant_id=claims["tenant_id"]))


@api.post("/fmcg/pack-convert")
async def fmcg_pack_convert(
    payload: fmcg_svc.FmcgPackConvert,
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await fmcg_svc.convert_pack(
            db,
            tenant_id=claims["tenant_id"],
            product_id=payload.product_id,
            from_unit_id=payload.from_unit_id,
            quantity=payload.quantity,
        )
    )


@api.get("/fmcg/expiring")
async def fmcg_expiring(
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await fmcg_svc.list_near_expiry(db, tenant_id=claims["tenant_id"], within_days=days))


@api.get("/fmcg/routes/performance")
async def fmcg_routes_performance(
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await fmcg_svc.route_performance(db, tenant_id=claims["tenant_id"]))


@api.get("/fmcg/schemes")
async def fmcg_schemes_list(
    is_active: bool | None = None,
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await fmcg_svc.list_schemes(
        db, tenant_id=claims["tenant_id"], is_active=is_active
    )
    return env([fmcg_svc.serialize_scheme(r) for r in rows])


@api.post("/fmcg/schemes")
async def fmcg_schemes_create(
    payload: FmcgTradeSchemeCreate,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "correct")
    row = await fmcg_svc.create_scheme(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        scheme_type=payload.scheme_type,
        value=float(payload.value or 0),
        buy_qty=payload.buy_qty,
        get_qty=payload.get_qty,
        product_id=payload.product_id,
        category_id=payload.category_id,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        notes=payload.notes,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="scheme_created",
        entity="fmcg_trade_scheme",
        entity_id=row.id,
        details={"code": row.code, "scheme_type": row.scheme_type},
    )
    await db.commit()
    return env(fmcg_svc.serialize_scheme(row), "Trade scheme created")


@api.patch("/fmcg/schemes/{scheme_id}")
async def fmcg_schemes_set_active(
    scheme_id: UuidIdValue,
    payload: FmcgTradeSchemeActiveUpdate,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "correct")
    row = await fmcg_svc.set_scheme_active(
        db,
        tenant_id=claims["tenant_id"],
        scheme_id=scheme_id,
        is_active=payload.is_active,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="scheme_activated" if row.is_active else "scheme_deactivated",
        entity="fmcg_trade_scheme",
        entity_id=row.id,
        details={"code": row.code, "is_active": row.is_active},
    )
    await db.commit()
    return env(
        fmcg_svc.serialize_scheme(row),
        "Trade scheme activated" if row.is_active else "Trade scheme deactivated",
    )


@api.post("/fmcg/schemes/preview")
async def fmcg_schemes_preview(
    payload: FmcgSchemePreview,
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await fmcg_svc.preview_active_schemes(
        db,
        tenant_id=claims["tenant_id"],
        line_qty=payload.line_qty,
        line_amount=float(payload.line_amount or 0),
        product_id=payload.product_id,
    )
    return env(rows)


@api.get("/fmcg/routes")
async def fmcg_routes_list(
    is_active: bool | None = None,
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await fmcg_svc.list_routes(
        db, tenant_id=claims["tenant_id"], is_active=is_active
    )
    return env([fmcg_svc.serialize_route(route, stop_count=count) for route, count in rows])


@api.post("/fmcg/routes")
async def fmcg_routes_create(
    payload: FmcgRouteCreate,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "correct")
    row = await fmcg_svc.create_route(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        driver_name=payload.driver_name,
        vehicle=payload.vehicle,
        notes=payload.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="route_created",
        entity="fmcg_route",
        entity_id=row.id,
        details={"code": row.code},
    )
    await db.commit()
    return env(fmcg_svc.serialize_route(row, stop_count=0), "Route created")


@api.get("/fmcg/routes/{route_id}/stops")
async def fmcg_route_stops_list(
    route_id: UuidIdValue,
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await fmcg_svc.list_stops(
        db, tenant_id=claims["tenant_id"], route_id=route_id
    )
    return env(
        [fmcg_svc.serialize_stop(stop, customer_name=name) for stop, name in rows]
    )


@api.post("/fmcg/routes/{route_id}/stops")
async def fmcg_route_stops_create(
    route_id: UuidIdValue,
    payload: FmcgRouteStopCreate,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "correct")
    row, customer_name = await fmcg_svc.add_stop(
        db,
        tenant_id=claims["tenant_id"],
        route_id=route_id,
        customer_id=payload.customer_id,
        sequence=payload.sequence,
        visit_day=payload.visit_day,
        notes=payload.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="route_stop_added",
        entity="fmcg_route_stop",
        entity_id=row.id,
        details={"route_id": route_id, "customer_id": row.customer_id},
    )
    await db.commit()
    return env(
        fmcg_svc.serialize_stop(row, customer_name=customer_name),
        "Route stop added",
    )


@api.patch("/fmcg/stops/{stop_id}/delivery")
async def fmcg_stop_delivery_update(
    stop_id: UuidIdValue,
    payload: FmcgRouteStopDeliveryUpdate,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "deliver")
    row, customer_name = await fmcg_svc.update_stop_delivery(
        db,
        tenant_id=claims["tenant_id"],
        stop_id=stop_id,
        delivery_status=payload.delivery_status,
        fail_reason=payload.fail_reason,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="stop_delivery_updated",
        entity="fmcg_route_stop",
        entity_id=row.id,
        details={"delivery_status": row.delivery_status},
    )
    await db.commit()
    return env(
        fmcg_svc.serialize_stop(row, customer_name=customer_name),
        "Delivery status updated",
    )



@api.get("/hotel/settings")
async def hotel_settings_get(
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    payload = await hotel_svc.settings_payload(db, tenant_id=claims["tenant_id"])
    await db.commit()
    return env(payload)


@api.patch("/hotel/settings")
async def hotel_settings_update(
    payload: HotelSettingsUpdate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.update_settings(
        db, tenant_id=claims["tenant_id"], **payload.model_dump(exclude_unset=True)
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="settings_updated",
        entity="hotel_settings",
        entity_id=row.id,
        details={},
    )
    await db.commit()
    return env(hotel_svc.serialize_settings(row), "Hotel settings updated")


@api.get("/hotel/services")
async def hotel_services_list(
    is_active: bool | None = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.list_services(
        db, tenant_id=claims["tenant_id"], is_active=is_active
    )
    return env([hotel_svc.serialize_service(r) for r in rows])


@api.post("/hotel/services")
async def hotel_services_create(
    payload: HotelServiceCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.create_service(
        db,
        tenant_id=claims["tenant_id"],
        code=payload.code,
        name=payload.name,
        category=payload.category,
        unit_amount=money_json(payload.unit_amount or 0),
        tax_percent=money_json(payload.tax_percent or 0),
        notes=payload.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="service_created",
        entity="hotel_service",
        entity_id=row.id,
        details={"code": row.code},
    )
    await db.commit()
    return env(hotel_svc.serialize_service(row), "Hotel service created")


@api.patch("/hotel/services/{service_id}")
async def hotel_services_update(
    service_id: UuidIdValue,
    payload: HotelServiceUpdate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    row = await hotel_svc.update_service(
        db,
        tenant_id=claims["tenant_id"],
        service_id=service_id,
        **payload.model_dump(exclude_unset=True),
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="service_updated",
        entity="hotel_service",
        entity_id=row.id,
        details={"code": row.code},
    )
    await db.commit()
    return env(hotel_svc.serialize_service(row), "Hotel service updated")


@api.get("/hotel/folios")
async def hotel_folios_list(
    status: Annotated[str | None, Query()] = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await hotel_svc.list_folios(
        db, tenant_id=claims["tenant_id"], status=status
    )
    out = []
    for folio, _reservation, _guest in rows:
        payload = await hotel_svc.present_folio(
            db, tenant_id=claims["tenant_id"], folio=folio
        )
        charges_total, payments_total, balance = await hotel_svc.folio_totals(
            db, tenant_id=claims["tenant_id"], folio_id=folio.id
        )
        payload["charges_total"] = charges_total
        payload["payments_total"] = payments_total
        payload["balance"] = balance
        out.append(payload)
    return env(out)


@api.post("/hotel/folios/{folio_id}/service-charges")
async def hotel_folio_service_charge(
    folio_id: UuidIdValue,
    payload: HotelFolioServiceChargeCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    await hotel_svc.post_service_to_folio(
        db,
        tenant_id=claims["tenant_id"],
        folio_id=folio_id,
        service_id=payload.service_id,
        quantity=money_json(payload.quantity or 1),
        created_by=claims["sub"],
    )
    folio, charges, payments = await hotel_svc.get_folio_detail(
        db, tenant_id=claims["tenant_id"], folio_id=folio_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="service_charged",
        entity="hotel_folio",
        entity_id=folio.id,
        details={"service_id": payload.service_id},
    )
    await db.commit()
    return env(await hotel_svc.present_folio(
        db, tenant_id=claims["tenant_id"], folio=folio, charges=charges, payments=payments
    ), "Service posted")


@api.post("/hotel/reservation-groups")
async def hotel_group_create(
    payload: HotelGroupReservationCreate,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    hotel_svc.assert_discount_allowed(claims.get("role"), payload.discount_percent)
    group, created = await hotel_svc.create_group_reservation(
        db,
        tenant_id=claims["tenant_id"],
        guest_id=payload.guest_id,
        room_ids=list(payload.room_ids),
        check_in_date=payload.check_in_date,
        check_out_date=payload.check_out_date,
        adults=payload.adults,
        children=payload.children,
        booking_source=payload.booking_source,
        name=payload.name,
        notes=payload.notes,
        discount_percent=money_json(payload.discount_percent or 0),
        discount_authorized_by=payload.discount_authorized_by,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="group_reservation_created",
        entity="hotel_reservation_group",
        entity_id=group.id,
        details={"group_number": group.group_number, "rooms": len(created)},
    )
    await db.commit()
    reservations = [
        hotel_svc.serialize_reservation(
            r,
            room=room,
            guest=guest,
            group_name=(group.name or "").strip() or group.group_number,
        )
        for r, room, guest in created
    ]
    return env(hotel_svc.serialize_group(group, reservations=reservations), "Group reservation created")


@api.get("/hotel/calendar")
async def hotel_calendar(
    start_date: IsoDateQueryValue,
    end_date: IsoDateQueryValue,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await hotel_svc.calendar(
            db,
            tenant_id=claims["tenant_id"],
            start_date=start_date,
            end_date=end_date,
        )
    )


@api.get("/hotel/reports")
async def hotel_reports(
    start_date: IsoDateQueryValue | None = None,
    end_date: IsoDateQueryValue | None = None,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(
        await hotel_svc.reports(
            db,
            tenant_id=claims["tenant_id"],
            start_date=start_date,
            end_date=end_date,
        )
    )


def _hotel_print(doc: dict) -> dict:
    from app.document_print import render_document_print_html

    return {
        "html": render_document_print_html(
            title=doc["title"], company_name=doc["company"], body_html=doc["body"], tenant=doc["tenant"]
        )
    }


async def _hotel_send(doc: dict, to: str | None) -> dict:
    from app import emailer

    target = (to or doc["email"] or "").strip()
    if not target:
        raise HTTPException(status_code=400, detail="This guest has no email address. Add one under Guests.")
    html = emailer.render_branded_html(body_html=doc["body"], tenant=doc["tenant"], title=doc["title"])
    result = await emailer.send_email(
        to=target, subject=f"{doc['title']} from {doc['company']}", text_body=doc["title"], html_body=html, tenant=doc["tenant"]
    )
    if not result.sent:
        raise HTTPException(status_code=409, detail="Email is not set up yet. Set it up under Company settings.")
    return {"sent_to": target}


@api.get("/hotel/deposits")
async def hotel_deposits_held(
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(await hotel_svc.deposits_held(db, tenant_id=claims["tenant_id"]))


@api.post("/hotel/reservations/{reservation_id}/deposit")
async def hotel_deposit_settle(
    reservation_id: UuidIdValue,
    payload: HotelDepositSettle,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    body = await hotel_svc.settle_deposit(
        db,
        tenant_id=claims["tenant_id"],
        reservation_id=reservation_id,
        refund_amount=money_json(payload.refund_amount),
        user_id=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="hotel",
        action="deposit_settled",
        entity="hotel_reservation",
        entity_id=reservation_id,
        details=body,
    )
    await db.commit()
    return env(body, "Deposit settled")


@api.get("/hotel/reservations/{reservation_id}/print")
async def hotel_reservation_print(
    reservation_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(_hotel_print(await hotel_svc.confirmation_document(db, tenant_id=claims["tenant_id"], reservation_id=reservation_id)))


@api.post("/hotel/reservations/{reservation_id}/confirmation/send")
async def hotel_reservation_send(
    reservation_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    doc = await hotel_svc.confirmation_document(db, tenant_id=claims["tenant_id"], reservation_id=reservation_id)
    return env(await _hotel_send(doc, to), "Confirmation sent")


@api.get("/hotel/folios/{folio_id}/print")
async def hotel_folio_print(
    folio_id: UuidIdValue,
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    return env(_hotel_print(await hotel_svc.guest_bill_document(db, tenant_id=claims["tenant_id"], folio_id=folio_id)))


@api.post("/hotel/folios/{folio_id}/send")
async def hotel_folio_send(
    folio_id: UuidIdValue,
    to: Annotated[EmailStr | None, Query()] = None,
    claims=Depends(require_permission("hotel", "write")),
    db: AsyncSession = Depends(get_db),
):
    doc = await hotel_svc.guest_bill_document(db, tenant_id=claims["tenant_id"], folio_id=folio_id)
    return env(await _hotel_send(doc, to), "Bill sent")


@api.get("/hotel/reservations/{reservation_id}/confirmation")
async def hotel_reservation_confirmation(
    reservation_id: UuidIdValue,
    format: Annotated[str, Query()] = "json",
    claims=Depends(require_permission("hotel", "read")),
    db: AsyncSession = Depends(get_db),
):
    data = await hotel_svc.reservation_confirmation(
        db, tenant_id=claims["tenant_id"], reservation_id=reservation_id
    )
    fmt = (format or "json").strip().lower()
    if fmt == "text":
        return PlainTextResponse(data["text"], media_type="text/plain; charset=utf-8")
    return env(data)


@api.get("/fmcg/dispatches")
async def fmcg_dispatches_list(
    route_id: UuidIdValue | None = None,
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await fmcg_svc.list_dispatches(
        db, tenant_id=claims["tenant_id"], route_id=route_id
    )
    return env(
        [fmcg_svc.serialize_dispatch(d, route_code=code) for d, code in rows]
    )


@api.post("/fmcg/dispatches")
async def fmcg_dispatches_create(
    payload: FmcgDispatchCreate,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "dispatch")
    row = await fmcg_svc.create_dispatch(
        db,
        tenant_id=claims["tenant_id"],
        route_id=payload.route_id,
        dispatch_date=payload.dispatch_date,
        notes=payload.notes,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="dispatch_created",
        entity="fmcg_dispatch",
        entity_id=row.id,
        details={"dispatch_number": row.dispatch_number},
    )
    await db.commit()
    return env(fmcg_svc.serialize_dispatch(row), "Dispatch created")


@api.post("/fmcg/dispatches/{dispatch_id}/close")
async def fmcg_dispatches_close(
    dispatch_id: UuidIdValue,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "dispatch")
    row = await fmcg_svc.close_dispatch(
        db, tenant_id=claims["tenant_id"], dispatch_id=dispatch_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="dispatch_closed",
        entity="fmcg_dispatch",
        entity_id=row.id,
        details={"dispatch_number": row.dispatch_number},
    )
    await db.commit()
    return env(fmcg_svc.serialize_dispatch(row), "Dispatch closed")


@api.get("/fmcg/assignments")
async def fmcg_assignments_list(
    claims=Depends(require_permission("fmcg", "read")),
    db: AsyncSession = Depends(get_db),
):
    rows = await fmcg_svc.list_assignments(db, tenant_id=claims["tenant_id"])
    return env(
        [
            fmcg_svc.serialize_assignment(a, customer_name=cn, route_code=rc)
            for a, cn, rc in rows
        ]
    )


@api.post("/fmcg/assignments")
async def fmcg_assignments_upsert(
    payload: FmcgCustomerAssignmentUpsert,
    claims=Depends(require_permission("fmcg", "write")),
    db: AsyncSession = Depends(get_db),
):
    fmcg_orders_svc.job(claims, "outlets")
    row, cn, rc = await fmcg_svc.upsert_customer_assignment(
        db,
        tenant_id=claims["tenant_id"],
        customer_id=payload.customer_id,
        route_id=payload.route_id,
        salesperson_name=payload.salesperson_name,
        notes=payload.notes,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="fmcg",
        action="customer_assigned",
        entity="fmcg_customer_assignment",
        entity_id=row.id,
        details={"customer_id": row.customer_id, "route_id": row.route_id},
    )
    await db.commit()
    return env(
        fmcg_svc.serialize_assignment(row, customer_name=cn, route_code=rc),
        "Customer assignment saved",
    )


@api.get("/pharmacy/rx-products")
async def pharmacy_rx_products(
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    rows = await pharmacy_svc.list_rx_products(db, tenant_id=claims["tenant_id"])
    return env(await catalog_meta_svc.serialize_products_list(db, claims["tenant_id"], rows))


@api.get("/pharmacy/prescriptions")
async def pharmacy_prescriptions_list(
    status: str | None = None,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    rows = await pharmacy_svc.list_prescriptions(
        db, tenant_id=claims["tenant_id"], status=status
    )
    return env(rows)


@api.post("/pharmacy/prescriptions")
async def pharmacy_prescriptions_create(
    payload: PrescriptionCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    row = await pharmacy_svc.create_prescription(
        db,
        tenant_id=claims["tenant_id"],
        created_by=claims["sub"],
        customer_id=payload.customer_id,
        sale_id=payload.sale_id,
        prescriber_name=payload.prescriber_name,
        notes=payload.notes,
        items=[item.model_dump() for item in payload.items],
        refills_allowed=payload.refills_allowed,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="prescription_created",
        entity="prescription",
        entity_id=row.id,
        details={"rx_number": row.rx_number},
    )
    await db.commit()
    data = await pharmacy_svc.get_prescription(
        db, tenant_id=claims["tenant_id"], prescription_id=row.id
    )
    return env(data, "Prescription recorded")


@api.get("/pharmacy/prescriptions/{prescription_id}")
async def pharmacy_prescriptions_get(
    prescription_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    return env(
        await pharmacy_svc.get_prescription(
            db, tenant_id=claims["tenant_id"], prescription_id=prescription_id
        )
    )


@api.patch("/pharmacy/prescriptions/{prescription_id}")
async def pharmacy_prescriptions_status(
    prescription_id: UuidIdValue,
    payload: PrescriptionStatusUpdate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    row = await pharmacy_svc.transition_prescription(
        db,
        tenant_id=claims["tenant_id"],
        prescription_id=prescription_id,
        status=payload.status,
        sale_id=payload.sale_id,
        created_by=claims["sub"],
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="prescription_status",
        entity="prescription",
        entity_id=row.id,
        details={"rx_number": row.rx_number, "status": row.status},
    )
    await db.commit()
    data = await pharmacy_svc.get_prescription(
        db, tenant_id=claims["tenant_id"], prescription_id=row.id
    )
    return env(data, f"Prescription {data['status']}")


@api.post("/pharmacy/prescriptions/{prescription_id}/dispense")
async def pharmacy_prescriptions_dispense(
    prescription_id: UuidIdValue,
    payload: PrescriptionDispense,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    row = await pharmacy_svc.dispense_lines(
        db,
        tenant_id=claims["tenant_id"],
        prescription_id=prescription_id,
        items=[item.model_dump() for item in payload.items],
        user_id=claims["sub"],
        sale_id=payload.sale_id,
        skip_stock=False,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="prescription_dispensed",
        entity="prescription",
        entity_id=row.id,
        details={"rx_number": row.rx_number, "status": row.status},
    )
    await db.commit()
    data = await pharmacy_svc.get_prescription(
        db, tenant_id=claims["tenant_id"], prescription_id=row.id
    )
    return env(data, f"Prescription {data['status']}")


@api.post("/pharmacy/prescriptions/{prescription_id}/attachments")
async def pharmacy_prescriptions_attach(
    prescription_id: UuidIdValue,
    file: UploadFile = File(...),
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    stored = await storage_svc.save_upload(
        tenant_id=claims["tenant_id"],
        category="prescriptions",
        upload=file,
        allowed_types=storage_svc.ATTACHMENT_CONTENT_TYPES,
        max_bytes=int(settings.MEDIA_MAX_ATTACHMENT_BYTES),
    )
    row = await pharmacy_svc.add_attachment(
        db,
        tenant_id=claims["tenant_id"],
        prescription_id=prescription_id,
        storage_key=stored.key,
        content_type=stored.content_type,
        original_filename=stored.original_filename,
        created_by=claims["sub"],
    )
    await db.commit()
    return env(pharmacy_svc.serialize_attachment(row), "Attachment saved")


@api.get("/pharmacy/prescriptions/{prescription_id}/attachments/{attachment_id}")
async def pharmacy_prescriptions_attachment_get(
    prescription_id: UuidIdValue,
    attachment_id: UuidIdValue,
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    row = await pharmacy_svc.get_attachment(
        db,
        tenant_id=claims["tenant_id"],
        prescription_id=prescription_id,
        attachment_id=attachment_id,
    )
    return storage_svc.media_response(row.storage_key, tenant_id=claims["tenant_id"])


@api.get("/pharmacy/batch-holds")
async def pharmacy_batch_holds_list(
    status: str | None = "open",
    claims=Depends(require_permission("inventory", "read")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    rows = await pharmacy_svc.list_holds(
        db, tenant_id=claims["tenant_id"], status=status
    )
    return env(rows)


@api.post("/pharmacy/batch-holds")
async def pharmacy_batch_holds_create(
    payload: BatchHoldCreate,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    row = await pharmacy_svc.create_hold(
        db,
        tenant_id=claims["tenant_id"],
        created_by=claims["sub"],
        batch_id=payload.batch_id,
        hold_type=payload.hold_type,
        reason=payload.reason,
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="batch_hold_created",
        entity="batch_hold",
        entity_id=row.id,
        details={"batch_id": row.batch_id, "hold_type": row.hold_type},
    )
    await db.commit()
    holds = await pharmacy_svc.list_holds(db, tenant_id=claims["tenant_id"], status=None)
    data = next((h for h in holds if h["id"] == row.id), pharmacy_svc.serialize_hold(row))
    return env(data, "Lot hold saved")


@api.patch("/pharmacy/batch-holds/{hold_id}")
async def pharmacy_batch_holds_release(
    hold_id: UuidIdValue,
    payload: BatchHoldRelease,
    claims=Depends(require_permission("inventory", "write")),
    db: AsyncSession = Depends(get_db),
):
    pharmacy_svc.assert_pharmacy_industry(claims)
    if payload.status != "released":
        raise HTTPException(status_code=422, detail="status must be released")
    row = await pharmacy_svc.release_hold(
        db, tenant_id=claims["tenant_id"], hold_id=hold_id
    )
    await audit_svc.record_event(
        db,
        tenant_id=claims["tenant_id"],
        user_id=claims["sub"],
        module="inventory",
        action="batch_hold_released",
        entity="batch_hold",
        entity_id=row.id,
        details={"batch_id": row.batch_id},
    )
    await db.commit()
    holds = await pharmacy_svc.list_holds(db, tenant_id=claims["tenant_id"], status=None)
    data = next((h for h in holds if h["id"] == row.id), pharmacy_svc.serialize_hold(row))
    return env(data, "Lot hold released")

