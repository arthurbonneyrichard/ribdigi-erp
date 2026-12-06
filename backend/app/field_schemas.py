"""Request bodies for field marketing. Unknown keys are refused."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.field_core import MARKETER_STATUSES, WEEKDAYS
from app.schemas import UsernameValue, UuidIdValue, UserPasswordValue

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Long = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
PhoneText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=30)]
NameText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]

StatusValue = Literal["new", "contacted", "interested", "follow_up", "demo_scheduled", "proposal_sent", "negotiation", "converted", "not_interested", "lost"]
MarketerStatusValue = Literal["new", "contacted", "interested", "follow_up", "demo_scheduled", "proposal_sent", "negotiation", "not_interested", "lost"]
assert set(MarketerStatusValue.__args__) == set(MARKETER_STATUSES)
SizeValue = Literal["micro", "small", "medium", "large"]
PriorityValue = Literal["low", "medium", "high"]
PotentialValue = Literal["low", "medium", "high"]
IndustryValue = Literal["retail", "wholesale", "hotel", "restaurant", "pharmacy", "mart", "fmcg", "bakery", "gym", "hrm", "other"]
CompanyIndustryValue = Literal["retail", "wholesale", "hotel", "restaurant", "pharmacy", "mart", "fmcg", "bakery", "gym", "hrm"]
ErpValue = Literal["retail", "wholesale", "hotel", "restaurant", "pharmacy", "mart", "fmcg", "bakery", "gym", "hrm", "website", "other_service"]
SourceValue = Literal["field_visit", "referral", "walk_in", "phone", "social_media", "website", "event", "other"]
PackageValue = Literal["starter", "professional", "enterprise"]
TaskKindValue = Literal["follow_up", "demo", "meeting"]
OutcomeValue = Literal["interested", "follow_up_required", "demo_requested", "proposal_requested", "not_interested", "owner_absent", "business_closed", "other"]
MetricValue = Literal["visits", "registrations", "qualified_leads", "demos", "conversions", "revenue"]
PeriodValue = Literal["daily", "weekly", "monthly"]
ReportStatusValue = Literal["submitted", "approved", "rejected", "changes_requested"]
ClockValue = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Money = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Location(Body):
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
    accuracy_m: Annotated[float, Field(ge=0, le=100000, allow_inf_nan=False)] | None = None
    captured_at: datetime | None = None


class Ping(Location):
    captured_at: datetime


class Pings(Body):
    points: list[Ping] = Field(min_length=1, max_length=50)


class DutyPress(Body):
    location: Location | None = None
    # True when the phone refused permission, as opposed to having no signal.
    location_denied: bool = False


class VisitStart(DutyPress):
    prospect_id: UuidIdValue


class VisitEnd(DutyPress):
    outcome: OutcomeValue
    notes: Long | None = None
    follow_up_at: datetime | None = None
    follow_up_note: Line | None = None


class SharingBody(Body):
    enabled: bool


class ProspectFields(Body):
    category: Short | None = None
    industry: IndustryValue | None = None
    business_size: SizeValue | None = None
    location: Short | None = None
    digital_address: Short | None = None
    physical_address: Line | None = None
    region: Short | None = None
    district: Short | None = None
    contact_name: Short | None = None
    contact_position: Short | None = None
    phone: PhoneText | None = None
    whatsapp: PhoneText | None = None
    alt_phone: PhoneText | None = None
    email: EmailStr | None = None
    website: Short | None = None
    social_links: Line | None = None
    interested_in: Line | None = None
    erp_interest: ErpValue | None = None
    branch_count: Annotated[int, Field(ge=1, le=10000)] | None = None
    current_software: Short | None = None
    challenges: Long | None = None
    requirements: Long | None = None
    potential: PotentialValue | None = None
    potential_value: Money | None = None
    source: SourceValue | None = None
    priority: PriorityValue | None = None
    coordinates: Location | None = None

    @field_validator("email", mode="before")
    @classmethod
    def _blank_email(cls, value):
        return None if isinstance(value, str) and not value.strip() else value


class ProspectCreate(ProspectFields):
    business_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=180)]
    status: MarketerStatusValue = "new"
    note: Long | None = None
    next_follow_up_at: datetime | None = None
    # Set after the person has seen that a business with the same name exists.
    confirm_not_duplicate: bool = False


class AdminProspectCreate(ProspectCreate):
    assigned_to: UuidIdValue | None = None
    territory_id: UuidIdValue | None = None


class ProspectUpdate(ProspectFields):
    business_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=180)] | None = None


class AdminProspectUpdate(ProspectUpdate):
    territory_id: UuidIdValue | None = None


class StatusBody(Body):
    status: MarketerStatusValue
    note: Long | None = None


class InteractionBody(Body):
    kind: Literal["note", "call", "conversation", "objection", "interest", "meeting"]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=4000)]
    important: bool = False


class WonBody(Body):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=4000)]


class TaskCreate(Body):
    prospect_id: UuidIdValue
    kind: TaskKindValue = "follow_up"
    due_at: datetime
    notes: Line | None = None


class TaskClose(Body):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=4000)]


class TaskMove(Body):
    due_at: datetime


class PlanBody(Body):
    visit_date: date
    prospect_ids: list[UuidIdValue] = Field(min_length=1, max_length=50)
    notes: Line | None = None


class AdminPlanBody(PlanBody):
    user_id: UuidIdValue


class OptimiseBody(Body):
    visit_date: date
    start: Location | None = None


class ReportBody(Body):
    report_date: date | None = None
    challenges: Long
    feedback: Long
    observations: Long
    next_day_plan: Long


class ReviewBody(Body):
    decision: Literal["approve", "reject", "request_changes"]
    note: Long | None = None


class MarketerFields(Body):
    phone: PhoneText | None = None
    region: Short | None = None
    home_address: Line | None = None
    emergency_contact: Short | None = None
    started_on: date | None = None
    notes: Long | None = None


class MarketerCreate(MarketerFields):
    full_name: NameText
    email: EmailStr
    username: UsernameValue
    password: UserPasswordValue
    territory_ids: list[UuidIdValue] = Field(default_factory=list, max_length=50)


class MarketerUpdate(MarketerFields):
    full_name: NameText | None = None
    email: EmailStr | None = None
    username: UsernameValue | None = None
    territory_ids: list[UuidIdValue] | None = Field(default=None, max_length=50)


class ActiveBody(Body):
    is_active: bool


class PasswordBody(Body):
    password: UserPasswordValue


class TerritoryBody(Body):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    regions: list[Short] = Field(default_factory=list, max_length=30)
    districts: list[Short] = Field(default_factory=list, max_length=200)
    notes: Long | None = None
    is_active: bool = True
    marketer_ids: list[UuidIdValue] | None = Field(default=None, max_length=200)


class AssignBody(Body):
    prospect_ids: list[UuidIdValue] = Field(min_length=1, max_length=200)
    to_user_id: UuidIdValue | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class ConvertBody(Body):
    converted_by: UuidIdValue | None = None
    converted_on: date | None = None
    industry: CompanyIndustryValue
    package_code: PackageValue
    billing_interval: Literal["month", "year"]
    value: Annotated[float, Field(gt=0, le=1e12, allow_inf_nan=False)]
    # The registered company's code or id, once it exists.
    customer_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)] | None = None
    notes: Long | None = None


class LinkBody(Body):
    customer_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


class ReasonBody(Body):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class TargetBody(Body):
    user_ids: list[UuidIdValue] = Field(min_length=1, max_length=200)
    metric: MetricValue
    period: PeriodValue
    value: Annotated[float, Field(gt=0, le=1e12, allow_inf_nan=False)]


class SettingsBody(Body):
    timezone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    work_start: ClockValue
    work_end: ClockValue
    work_days: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] = Field(min_length=1, max_length=7)
    tracking_enabled: bool
    far_distance_m: Annotated[int, Field(ge=50, le=5000)]
    rough_accuracy_m: Annotated[int, Field(ge=20, le=2000)]
    short_visit_minutes: Annotated[int, Field(ge=0, le=60)]
    ping_retention_days: Annotated[int, Field(ge=1, le=90)]
    location_retention_days: Annotated[int, Field(ge=30, le=1095)]
    report_required_before_check_in: bool

    @field_validator("work_days")
    @classmethod
    def _ordered(cls, value):
        return [d for d in WEEKDAYS if d in value]


class AnnounceBody(Body):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=900)]
    user_ids: list[UuidIdValue] | None = Field(default=None, max_length=200)


class EraseBody(Body):
    before: date
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]
