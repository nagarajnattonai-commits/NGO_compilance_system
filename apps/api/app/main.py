from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
import os
import time

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .database import Base, SessionLocal, engine
from .auth import ALLOWED_ORIGINS, AdminUser, CurrentUser, get_db, router as auth_router, tenant_context as get_tenant_id
from .models import (
    AutomationReceipt,
    AuditEvent,
    Compliance,
    ComplianceComment,
    ComplianceDefinition,
    Document,
    DocumentVersion,
    IntegrationConnection,
    Membership,
    Notification,
    Organization,
    PortfolioRecord,
    Submission,
    Subscription,
    Task,
    TenantLocale,
    TranslationOverride,
    UserPreference,
)
from .schemas import (
    AssistantInput,
    AuditOut,
    ComplianceCommentCreate,
    ComplianceCommentOut,
    ComplianceCreate,
    ComplianceDefinitionOut,
    ComplianceOut,
    ComplianceTransition,
    ComplianceUpdate,
    DocumentCreate,
    DocumentOut,
    DocumentVersionCreate,
    DocumentVersionOut,
    IntegrationOut,
    IntegrationUpdate,
    LocalizationSettingsOut,
    MembershipCreate,
    MembershipOut,
    MembershipUpdate,
    NotificationOut,
    OrganizationCreate,
    OrganizationOnboardingOut,
    OrganizationOut,
    OrganizationUpdate,
    PortfolioRecordCreate,
    PortfolioRecordOut,
    PortfolioRecordUpdate,
    SubscriptionOut,
    TenantLocaleInput,
    TenantLocaleOut,
    TaskCreate,
    TaskOut,
    TaskUpdate,
    TranslationOverrideInput,
    TranslationOverrideOut,
    UserPreferenceOut,
    UserPreferenceUpdate,
)
from .auth_experience import router as auth_experience_router
from .auth_oauth import router as auth_oauth_router
from .integration_api import router as integration_router
from .developer_api import router as developer_router
from .document_api import router as document_router
from .document_limits import DocumentUploadLimit
from .features import can_use_feature, plan_catalog_payload, plan_definition, require_plan_capacity, subscription_usage
from .onboarding import router as onboarding_router
from .organization_profile import router as organization_profile_router
from .seed import seed_demo_data
from .branding import router as branding_router
from .brand_outputs import router as brand_outputs_router
from .compliance_master import router as compliance_master_router
from .compliance_engine import dispatch_master_reminders, enforce_snapshot_transition, generate_master_plan, published_templates
from .models import ComplianceMaster, ComplianceSnapshot, ComplianceTemplateVersion
from .compliance_states import CLOSED_STATES, counts_toward_completion, is_open
from .compliance_template_schema import GeneratePlanInput, TemplateConfiguration
from .notification_service import mark_read, notification_inbox
from .organization_access import accessible_organization_ids, require_organization_access
from .phase8_api import eligible_users, notify_task, router as phase8_router
from .phase9_api import router as phase9_router
from .phase10_api import router as phase10_router
from .reporting_api import router as reporting_router
from .subscription_api import router as subscription_router
from .phase13_api import router as phase13_router
from .phase14_api import router as phase14_router
from .ai_api import router as ai_router
from .ai_assistant_api import router as ai_assistant_router
from .phase19_api import router as phase19_router
from .phase20_api import router as phase20_router
from .document_intelligence_api import router as document_intelligence_router
from .csr_api import router as csr_router
from .donation_api import router as donation_router
from .access_profile import router as access_router
from .grant_api import router as grant_router
from .communication_api import router as communication_router
from .mfa import router as mfa_router
from . import process_health as _process_health  # noqa: F401 - register heartbeat table
from .production_security import (BoundedSensitiveBody, limit_expensive, ready_database, security_headers,
                                  build_metadata, validate_production_configuration, validate_production_schema)
from .production_observability import access_record, logger as access_logger, request_id


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_production_configuration()
    from .malware_scanner import configure_from_environment
    configure_from_environment()
    if os.getenv("APP_ENV") == "production":
        validate_production_schema(engine, Base.metadata)
    else:
        Base.metadata.create_all(bind=engine)
        from .migrate_phase28 import apply as add_phase28_columns
        add_phase28_columns(engine)  # idempotent; adds new columns to existing development databases
        from .migrate_phase29 import apply as add_phase29_tables
        add_phase29_tables(engine)  # idempotent; creates the donation register tables
        from .migrate_phase31 import apply as add_phase31_columns
        add_phase31_columns(engine)
        from .migrate_phase32 import apply as add_phase32_tables
        add_phase32_tables(engine)
        with SessionLocal() as db:
            seed_demo_data(db)
    yield


app = FastAPI(
    title="Setu NGO Compliance API",
    version="0.25.0",
    description="Tenant-scoped compliance operations API derived from the approved product documents.",
    lifespan=lifespan,
)
app.add_middleware(BoundedSensitiveBody)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(ALLOWED_ORIGINS),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(auth_router)
app.include_router(auth_experience_router)
app.include_router(auth_oauth_router)
app.include_router(branding_router)
app.include_router(brand_outputs_router)
app.include_router(compliance_master_router)
app.include_router(integration_router)
app.include_router(developer_router)
app.include_router(organization_profile_router)
app.include_router(onboarding_router)
app.include_router(document_router)
from .runtime_api import router as runtime_router
app.include_router(runtime_router)
from .automation_api import router as automation_router
app.include_router(automation_router)
from .notification_api import router as notification_router
app.include_router(notification_router)
app.include_router(phase8_router)
app.include_router(phase9_router)
app.include_router(phase10_router)
app.include_router(reporting_router)
app.include_router(subscription_router)
app.include_router(phase13_router)
app.include_router(phase14_router)
app.include_router(ai_router)
app.include_router(ai_assistant_router)
app.include_router(phase19_router)
app.include_router(phase20_router)
app.include_router(document_intelligence_router)
app.include_router(csr_router)
app.include_router(donation_router)
app.include_router(access_router)
app.include_router(grant_router)
app.include_router(communication_router)
app.include_router(mfa_router)
app.add_middleware(DocumentUploadLimit)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_, error: RequestValidationError):
    # Do not echo passwords, tokens, or other submitted values in validation errors.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
        for item in error.errors()
    ]})


@app.middleware("http")
async def private_api_responses(request, call_next):
    started = time.monotonic()
    request.state.request_id = request_id(request.headers.get("x-request-id"))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    security_headers(response, production=os.getenv("APP_ENV") == "production")
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    if os.getenv("APP_ENV") == "production":
        access_logger.info(access_record(request, response, started))
    return response


DB = Annotated[Session, Depends(get_db)]
Tenant = Annotated[str, Depends(get_tenant_id)]


def audit(db: Session, tenant_id: str, action: str, entity_type: str, entity_id: str, summary: str) -> None:
    from .integration_service import enqueue_event, EVENT_ACTIONS
    event_types = [EVENT_ACTIONS[action]] if action in EVENT_ACTIONS else []
    if action == "STATUS_CHANGED":
        instance = db.get(Compliance, entity_id)
        event_types.append("compliance.status_changed")
        if instance and instance.status in {"FILED", "COMPLETED"}:
            event_types.append("compliance.filed" if instance.status == "FILED" else "compliance.completed")
    if action == "TASK_UPDATED":
        task = db.get(Task, entity_id)
        if task and task.status == "DONE": event_types.append("task.completed")
    entity = db.get({"Compliance": Compliance, "Task": Task, "Document": Document}.get(entity_type), entity_id) if entity_type in {"Compliance", "Task", "Document"} else None
    organization_id = getattr(entity, "organization_id", None)

    event = AuditEvent(tenant_id=tenant_id, actor_name=db.info.get("actor_name", "System"), action=action,
                       entity_type=entity_type, entity_id=entity_id, summary=summary)
    db.add(event); db.flush()
    for event_type in event_types:
        enqueue_event(db, tenant_id, event_type, entity_id,
                      event_id=f"audit:{event.id}:{event_type}", organization_id=organization_id)
    trigger = {
        "COMPLIANCE_CREATED": "COMPLIANCE_CREATED", "COMPLIANCE_GENERATED": "COMPLIANCE_CREATED",
        "STATUS_CHANGED": "COMPLIANCE_STATUS_CHANGED", "COMPLIANCE_OVERDUE": "COMPLIANCE_STATUS_CHANGED",
        "TASK_CREATED": "TASK_CREATED", "TASK_UPDATED": "TASK_STATUS_CHANGED",
        "DOCUMENT_UPLOADED": "DOCUMENT_UPLOADED", "DOCUMENT_VERSION_CREATED": "DOCUMENT_UPLOADED",
    }.get(action)
    if action == "STATUS_CHANGED" and isinstance(entity, Compliance) and entity.status == "FILED":
        trigger = "FILING_COMPLETED"
    if trigger and entity:
        from .workflow_service import queue_workflow_event
        queue_workflow_event(db, tenant_id, trigger, entity_type, entity_id, organization_id, f"audit:{event.id}")


def verify_org(db: Session, tenant_id: str, organization_id: str) -> Organization:
    org = db.scalar(select(Organization).where(Organization.id == organization_id, Organization.tenant_id == tenant_id))
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found in this tenant")
    require_organization_access(db, tenant_id, organization_id)
    return org


def person_initials(name: str) -> str:
    return "".join(part[0] for part in name.split() if part)[:3].upper()


def generate_compliance_plan(db: Session, tenant_id: str, organization: Organization, event_date: date | None = None) -> list[Compliance]:
    today = date.today()
    definitions = db.scalars(
        select(ComplianceDefinition).where(
            ComplianceDefinition.tenant_id == tenant_id,
            ComplianceDefinition.status == "ACTIVE",
        ).order_by(ComplianceDefinition.code)
    ).all()
    generated, review = generate_master_plan(db, tenant_id, organization, event_date=event_date)
    for warning in review:
        audit(db, tenant_id, "COMPLIANCE_REQUIRES_REVIEW", "Organization", organization.id, f"{warning['code']}: {warning['reason']}"[:280])
    global_codes = set(db.scalars(select(ComplianceMaster.code).join(ComplianceTemplateVersion, ComplianceTemplateVersion.definition_id == ComplianceMaster.id)
        .where(ComplianceTemplateVersion.published_at.is_not(None)).distinct()).all())
    for definition in definitions:
        if definition.code in global_codes:
            continue
        legal_types = {value.strip() for value in definition.applicable_legal_types.split(",")}
        if "ALL" not in legal_types and organization.legal_type not in legal_types:
            continue
        if definition.requires_fcra and not organization.fcra_active:
            continue
        deadline = date(today.year, definition.deadline_month, definition.deadline_day)
        if deadline < today:
            deadline = date(today.year + 1, definition.deadline_month, definition.deadline_day)
        period = f"Cycle {deadline.year}"
        existing = db.scalar(select(Compliance.id).where(
            Compliance.tenant_id == tenant_id,
            Compliance.organization_id == organization.id,
            Compliance.code == definition.code,
            Compliance.period == period,
        ))
        if existing:
            continue
        item = Compliance(
            tenant_id=tenant_id,
            organization_id=organization.id,
            code=definition.code,
            title=definition.title,
            category=definition.category,
            period=period,
            statutory_deadline=deadline,
            internal_target=deadline - timedelta(days=definition.internal_lead_days),
            status="PLANNED",
            priority=definition.priority,
            owner_name="Unassigned",
            owner_initials="",
            progress=0,
            legal_reference=f"{definition.legal_reference} (rule v{definition.rule_version})",
            risk_note="Assign an accountable owner and validate the configured deadline.",
        )
        db.add(item)
        db.flush()
        audit(db, tenant_id, "COMPLIANCE_GENERATED", "Compliance", item.id, f"Generated {item.title} from rule {definition.code} v{definition.rule_version}")
        generated.append(item)
    return generated


ALLOWED_TRANSITIONS = {
    "DRAFT": {"PLANNED", "IN_PROGRESS", "CANCELLED"},
    "PLANNED": {"IN_PROGRESS", "NOT_APPLICABLE", "ON_HOLD"},
    "NOT_STARTED": {"IN_PROGRESS", "NOT_APPLICABLE", "ON_HOLD"},
    "IN_PROGRESS": {"UNDER_REVIEW", "ON_HOLD"},
    "UNDER_REVIEW": {"CHANGES_REQUESTED", "READY_TO_FILE"},
    "CHANGES_REQUESTED": {"IN_PROGRESS", "ON_HOLD"},
    "READY_TO_FILE": {"FILED", "CHANGES_REQUESTED"},
    "FILED": {"COMPLETED"},
    "COMPLETED": {"IN_PROGRESS"},
    "ON_HOLD": {"IN_PROGRESS", "CANCELLED"},
    "NOT_APPLICABLE": {"IN_PROGRESS"},
    "OVERDUE": {"IN_PROGRESS", "UNDER_REVIEW", "ON_HOLD"},
}


def apply_compliance_transition(
    db: Session,
    tenant_id: str,
    item: Compliance,
    target_status: str,
    reason: str | None = None,
    submission_reference: str | None = None,
    proof_document_id: str | None = None,
    proof_type: str = "ACKNOWLEDGEMENT",
    filing_channel: str = "PORTAL",
    filing_notes: str = "",
) -> None:
    configured_edge = enforce_snapshot_transition(db, tenant_id, item, target_status, proof_document_id)
    if configured_edge is None and target_status not in ALLOWED_TRANSITIONS.get(item.status, set()):
        raise HTTPException(status_code=409, detail=f"Cannot move compliance from {item.status} to {target_status}")
    if target_status in {"CHANGES_REQUESTED", "NOT_APPLICABLE", "ON_HOLD", "CANCELLED"} or item.status in CLOSED_STATES:
        if not reason or len(reason.strip()) < 3:
            raise HTTPException(status_code=422, detail="A reason is required for this transition")
    from .phase9_service import before_transition
    before_transition(
        db, item, target_status, configured_edge, reason=reason,
        submission_reference=submission_reference, proof_document_id=proof_document_id,
        proof_type=proof_type,
    )
    if proof_document_id:
        from .document_service import genuine_file, attach_link
        from .models import User
        proof = db.scalar(select(Document).where(Document.id == proof_document_id, Document.tenant_id == tenant_id, Document.organization_id == item.organization_id))
        if not proof: raise HTTPException(404, "Proof document not found for this organization")
        proof_blob = genuine_file(db, proof)
        if not proof_blob: raise HTTPException(422, "Filing evidence requires an available original file")
        actor = db.get(User, db.info["actor_id"])
        attach_link(db, tenant_id, item.organization_id, proof, proof_blob, actor, "compliance", item.id)
    if target_status == "FILED":
        if not submission_reference and not proof_document_id:
            raise HTTPException(status_code=422, detail="A submission reference or proof document is required to mark this compliance filed")
        submission = Submission(
            tenant_id=tenant_id,
            compliance_id=item.id,
            acknowledgement_ref=submission_reference or "Proof document attached",
            proof_document_id=proof_document_id,
            proof_version_id=proof_blob.version_id if proof_document_id else None,
            proof_type=proof_type.upper(),
            filing_channel=filing_channel,
            notes=filing_notes,
            filed_by=db.info.get("actor_id"),
            filed_at=datetime.now(timezone.utc),
        )
        db.add(submission); db.flush()
        if proof_document_id: attach_link(db, tenant_id, item.organization_id, proof, proof_blob, actor, "submission", submission.id)
    requires_filing = configured_edge is None or any(stage.state == "FILED" for stage in TemplateConfiguration.model_validate_json(db.get(ComplianceSnapshot, item.id).configuration).workflow.stages)
    if target_status == "COMPLETED" and requires_filing and not db.scalar(select(Submission.id).where(
        Submission.tenant_id == tenant_id,
        Submission.compliance_id == item.id,
    )):
        raise HTTPException(status_code=422, detail="Filing proof is required before completion")
    previous = item.status
    item.status = target_status
    item.updated_at = datetime.now(timezone.utc)
    progress_by_status = {
        "PLANNED": 5,
        "IN_PROGRESS": max(item.progress, 20),
        "UNDER_REVIEW": max(item.progress, 70),
        "CHANGES_REQUESTED": max(item.progress, 60),
        "READY_TO_FILE": max(item.progress, 90),
        "FILED": max(item.progress, 96),
        "COMPLETED": 100,
    }
    if target_status in progress_by_status:
        item.progress = progress_by_status[target_status]
    summary = f"Moved {item.title}: {previous} -> {target_status}"
    if reason:
        summary += f"; reason: {reason.strip()}"
    audit(db, tenant_id, "STATUS_CHANGED", "Compliance", item.id, summary)
    from .phase9_service import after_transition
    after_transition(db, item, previous, target_status)
    from .calendar_service import queue_entity_sync
    queue_entity_sync(db, item)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "ngo-compliance-api", **build_metadata()}


@app.get("/ready")
def ready(response: Response) -> dict[str, str]:
    if not ready_database(engine):
        response.status_code = 503
        return {"status": "unavailable"}
    return {"status": "ready"}


@app.get("/api/v1/organizations", response_model=list[OrganizationOut])
def organizations(db: DB, tenant_id: Tenant):
    filters = [Organization.tenant_id == tenant_id, Organization.status != "ARCHIVED"]
    allowed = accessible_organization_ids(db, tenant_id)
    if allowed is not None:
        filters.append(Organization.id.in_(allowed))
    return db.scalars(select(Organization).where(*filters).order_by(Organization.name)).all()


@app.post("/api/v1/organizations", response_model=OrganizationOnboardingOut, status_code=status.HTTP_201_CREATED)
def create_organization(payload: OrganizationCreate, db: DB, tenant_id: Tenant):
    require_plan_capacity(db,tenant_id,"organizations")
    duplicate_checks = [func.lower(Organization.registration_number) == payload.registration_number.lower()]
    if payload.pan:
        duplicate_checks.append(func.lower(Organization.pan) == payload.pan.lower())
    duplicate = db.scalar(select(Organization.id).where(
        Organization.tenant_id == tenant_id,
        or_(*duplicate_checks),
    ).limit(1))
    if duplicate:
        raise HTTPException(status_code=409, detail="An organization with this registration number or PAN already exists")
    values = payload.model_dump(exclude={"generate_compliance_plan"})
    item = Organization(tenant_id=tenant_id, status="ACTIVE", **values)
    db.add(item)
    db.flush()
    audit(db, tenant_id, "ORGANIZATION_CREATED", "Organization", item.id, f"Created {item.name}")
    generated = generate_compliance_plan(db, tenant_id, item) if payload.generate_compliance_plan else []
    db.commit()
    db.refresh(item)
    for compliance in generated:
        db.refresh(compliance)
    return {"organization": item, "generated_compliances": generated}


@app.patch("/api/v1/organizations/{organization_id}", response_model=OrganizationOut)
def update_organization(organization_id: str, payload: OrganizationUpdate, db: DB, tenant_id: Tenant):
    item = verify_org(db, tenant_id, organization_id)
    values = payload.model_dump(exclude_unset=True)
    checks = []
    if "registration_number" in values: checks.append(func.lower(Organization.registration_number) == values["registration_number"].lower())
    if values.get("pan"): checks.append(func.lower(Organization.pan) == values["pan"].lower())
    if checks and db.scalar(select(Organization.id).where(Organization.tenant_id == tenant_id, Organization.id != item.id, or_(*checks)).limit(1)):
        raise HTTPException(409, "Registration number or PAN already exists in this workspace")
    for field, value in values.items(): setattr(item, field, value)
    audit(db, tenant_id, "ORGANIZATION_UPDATED", "Organization", item.id, "Updated organization fields: " + ", ".join(sorted(values)))
    db.commit()
    db.refresh(item)
    return item


@app.post("/api/v1/organizations/{organization_id}/generate-plan", response_model=list[ComplianceOut])
def generate_organization_plan(organization_id: str, db: DB, tenant_id: Tenant, payload: GeneratePlanInput | None = None):
    organization = verify_org(db, tenant_id, organization_id)
    generated = generate_compliance_plan(db, tenant_id, organization, event_date=payload.event_date if payload else None)
    db.commit()
    for compliance in generated:
        db.refresh(compliance)
    return generated


@app.get("/api/v1/compliance-definitions", response_model=list[ComplianceDefinitionOut])
def compliance_definitions(db: DB, tenant_id: Tenant):
    claimed_codes = set(db.scalars(select(ComplianceMaster.code).join(ComplianceTemplateVersion, ComplianceTemplateVersion.definition_id == ComplianceMaster.id)
        .where(ComplianceTemplateVersion.published_at.is_not(None)).distinct()).all())
    legacy = list(db.scalars(select(ComplianceDefinition).where(
        ComplianceDefinition.tenant_id == tenant_id,
        ComplianceDefinition.status == "ACTIVE",
    ).order_by(ComplianceDefinition.category, ComplianceDefinition.title)).all())
    result = [item for item in legacy if item.code not in claimed_codes]
    for master, version in published_templates(db):
        config = TemplateConfiguration.model_validate_json(version.configuration)
        definition = db.get(ComplianceDefinition, master.id)
        result.append({"id": master.id, "code": master.code, "title": config.name, "category": definition.category,
            "legal_reference": config.legal_reference, "applicable_legal_types": version.organization_types, "requires_fcra": False,
            "deadline_month": config.deadline.fixed_date.month if config.deadline.strategy == "FIXED_DATE" else None,
            "deadline_day": config.deadline.fixed_date.day if config.deadline.strategy == "FIXED_DATE" else None,
            "internal_lead_days": config.deadline.internal_lead_days, "priority": config.priority, "rule_version": version.version, "status": "PUBLISHED"})
    return result


@app.get("/api/v1/dashboard")
def dashboard(db: DB, tenant_id: Tenant, organization_id: str | None = None):
    filters = [Compliance.tenant_id == tenant_id]
    task_filters = [Task.tenant_id == tenant_id]
    doc_filters = [Document.tenant_id == tenant_id]
    if organization_id:
        verify_org(db, tenant_id, organization_id)
        filters.append(Compliance.organization_id == organization_id)
        task_filters.append(Task.organization_id == organization_id)
        doc_filters.append(Document.organization_id == organization_id)
    else:
        allowed = accessible_organization_ids(db, tenant_id)
        if allowed is not None:
            filters.append(Compliance.organization_id.in_(allowed))
            task_filters.append(Task.organization_id.in_(allowed))
            doc_filters.append(Document.organization_id.in_(allowed))

    compliances = list(db.scalars(select(Compliance).where(*filters)).all())
    tasks = list(db.scalars(select(Task).where(*task_filters).order_by(Task.due_at).limit(6)).all())
    documents = list(db.scalars(select(Document).where(*doc_filters).order_by(Document.expiry_at).limit(5)).all())
    active = [item for item in compliances if is_open(item.status)]
    eligible = [item for item in compliances if counts_toward_completion(item.status)]
    completed = [item for item in compliances if item.status == "COMPLETED"]
    high_risk = [item for item in active if item.priority in {"HIGH", "CRITICAL"}]
    return {
        "summary": {
            "total": len(compliances),
            "completed": len(completed),
            "in_progress": len([item for item in active if item.status in {"IN_PROGRESS", "UNDER_REVIEW", "READY_TO_FILE"}]),
            "high_risk": len(high_risk),
            "open": len(active),
            "cancelled": sum(item.status == "CANCELLED" for item in compliances),
            "not_applicable": sum(item.status == "NOT_APPLICABLE" for item in compliances),
            "overdue": sum(item.statutory_deadline < date.today() for item in active),
            "completion_rate": round(len(completed) / len(eligible) * 100) if eligible else 0,
        },
        "compliances": compliances,
        "tasks": tasks,
        "documents": documents,
    }


@app.get("/api/v1/compliances", response_model=list[ComplianceOut])
def compliances(
    db: DB,
    tenant_id: Tenant,
    organization_id: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    search: str | None = None,
):
    filters = [Compliance.tenant_id == tenant_id]
    if organization_id:
        verify_org(db, tenant_id, organization_id)
        filters.append(Compliance.organization_id == organization_id)
    else:
        allowed = accessible_organization_ids(db, tenant_id)
        if allowed is not None:
            filters.append(Compliance.organization_id.in_(allowed))
    if status_filter:
        filters.append(Compliance.status == status_filter)
    if search:
        filters.append(func.lower(Compliance.title).contains(search.lower()))
    return db.scalars(select(Compliance).where(*filters).order_by(Compliance.statutory_deadline)).all()


@app.post("/api/v1/compliances", response_model=ComplianceOut, status_code=status.HTTP_201_CREATED)
def create_compliance(payload: ComplianceCreate, db: DB, tenant_id: Tenant):
    verify_org(db, tenant_id, payload.organization_id)
    require_organization_access(db, tenant_id, payload.organization_id, write=True)
    item = Compliance(tenant_id=tenant_id, **payload.model_dump(), status="NOT_STARTED", progress=0)
    db.add(item)
    db.flush()
    audit(db, tenant_id, "COMPLIANCE_CREATED", "Compliance", item.id, f"Created {item.title}")
    from .calendar_service import queue_entity_sync
    queue_entity_sync(db, item)
    db.commit()
    db.refresh(item)
    return item


@app.patch("/api/v1/compliances/{compliance_id}", response_model=ComplianceOut)
def update_compliance(compliance_id: str, payload: ComplianceUpdate, db: DB, tenant_id: Tenant):
    item = db.scalar(select(Compliance).where(Compliance.id == compliance_id, Compliance.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Compliance not found")
    require_organization_access(db, tenant_id, item.organization_id, write=True)
    values = payload.model_dump(exclude_unset=True)
    target_status = values.pop("status", None)
    if target_status:
        apply_compliance_transition(db, tenant_id, item, target_status)
    for field, value in values.items():
        setattr(item, field, value)
    item.updated_at = datetime.now(timezone.utc)
    if values:
        audit(db, tenant_id, "COMPLIANCE_UPDATED", "Compliance", item.id, f"Updated {item.title}")
        from .calendar_service import queue_entity_sync
        queue_entity_sync(db, item)
    db.commit()
    db.refresh(item)
    return item


@app.post("/api/v1/compliances/{compliance_id}/transitions", response_model=ComplianceOut)
def transition_compliance(compliance_id: str, payload: ComplianceTransition, db: DB, tenant_id: Tenant):
    item = db.scalar(select(Compliance).where(Compliance.id == compliance_id, Compliance.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Compliance not found")
    require_organization_access(db, tenant_id, item.organization_id, write=True)
    apply_compliance_transition(
        db, tenant_id, item, payload.target_status, payload.reason,
        payload.submission_reference, payload.proof_document_id,
        payload.proof_type, payload.filing_channel, payload.filing_notes,
    )
    db.commit()
    db.refresh(item)
    return item


@app.get("/api/v1/tasks", response_model=list[TaskOut])
def tasks(
    db: DB,
    tenant_id: Tenant,
    user: CurrentUser,
    organization_id: str | None = None,
    compliance_id: str | None = None,
    assignee_user_id: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    priority: str | None = None,
    search: str | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
    overdue: bool = False,
    mine: bool = False,
    include_archived: bool = False,
):
    filters = [Task.tenant_id == tenant_id]
    if not include_archived:
        filters.append(Task.archived_at.is_(None))
    if organization_id:
        verify_org(db, tenant_id, organization_id)
        filters.append(Task.organization_id == organization_id)
    else:
        allowed = accessible_organization_ids(db, tenant_id, user.id)
        if allowed is not None:
            filters.append(Task.organization_id.in_(allowed))
    if compliance_id:
        filters.append(Task.compliance_id == compliance_id)
    if assignee_user_id:
        filters.append(Task.assignee_user_id == assignee_user_id)
    if mine:
        filters.append(Task.assignee_user_id == user.id)
    if status_filter:
        filters.append(Task.status == status_filter)
    if priority:
        filters.append(Task.priority == priority)
    if search:
        filters.append(func.lower(Task.title).contains(search.strip().lower()))
    if due_from:
        filters.append(Task.due_at >= due_from)
    if due_to:
        filters.append(Task.due_at <= due_to)
    if overdue:
        filters.extend((Task.due_at < date.today(), Task.status != "DONE"))
    return db.scalars(select(Task).where(*filters).order_by(Task.status, Task.due_at, Task.created_at)).all()


@app.post("/api/v1/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate, db: DB, tenant_id: Tenant, user: CurrentUser):
    verify_org(db, tenant_id, payload.organization_id)
    require_organization_access(db, tenant_id, payload.organization_id, write=True, user_id=user.id)
    if payload.compliance_id:
        linked = db.scalar(
            select(Compliance.id).where(
                Compliance.id == payload.compliance_id,
                Compliance.tenant_id == tenant_id,
                Compliance.organization_id == payload.organization_id,
            )
        )
        if not linked:
            raise HTTPException(status_code=404, detail="Linked compliance not found for this organization")
    values = payload.model_dump()
    assignee_id = values.pop("assignee_user_id", None)
    assignee = None
    if assignee_id:
        assignee = next((candidate for candidate, _ in eligible_users(db, tenant_id, payload.organization_id)
                         if candidate.id == assignee_id), None)
        if not assignee:
            raise HTTPException(422, "TASK_ASSIGNEE_NOT_AUTHORIZED")
        values["assignee_name"] = assignee.name
        values["assignee_initials"] = person_initials(assignee.name)
    elif not values["assignee_name"]:
        raise HTTPException(422, "An eligible assignee user is required")
    item = Task(tenant_id=tenant_id, **values, assignee_user_id=assignee_id,
                assigned_by=user.id, assigned_at=datetime.now(timezone.utc), status="TODO")
    db.add(item)
    db.flush()
    audit(db, tenant_id, "TASK_CREATED", "Task", item.id, f"Created task {item.title}")
    if item.assignee_user_id:
        notify_task(db, item, event_type="TASK_ASSIGNED", title="Task assigned",
                    message=f"{item.title} is due on {item.due_at.isoformat()}.", user_ids=[item.assignee_user_id])
    from .calendar_service import queue_entity_sync
    queue_entity_sync(db, item)
    db.commit()
    db.refresh(item)
    return item


@app.patch("/api/v1/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: str, payload: TaskUpdate, db: DB, tenant_id: Tenant, user: CurrentUser):
    item = db.scalar(select(Task).where(Task.id == task_id, Task.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Task not found")
    access = require_organization_access(db, tenant_id, item.organization_id, user_id=user.id)
    values = payload.model_dump(exclude_unset=True)
    only_status = set(values) <= {"status"}
    if access == "VIEWER" or user.role == "VIEWER":
        if not (only_status and item.assignee_user_id == user.id):
            raise HTTPException(403, "ORGANIZATION_ACCESS_DENIED")
    elif access not in {"CONTRIBUTOR", "MANAGER"} and item.assignee_user_id != user.id:
        raise HTTPException(403, "ORGANIZATION_ACCESS_DENIED")
    previous_assignee = item.assignee_user_id
    if "assignee_user_id" in values:
        assignee_id = values.pop("assignee_user_id")
        assignee = next((candidate for candidate, _ in eligible_users(db, tenant_id, item.organization_id)
                         if candidate.id == assignee_id), None)
        if not assignee:
            raise HTTPException(422, "TASK_ASSIGNEE_NOT_AUTHORIZED")
        item.assignee_user_id = assignee.id
        item.assignee_name = assignee.name
        item.assignee_initials = person_initials(assignee.name)
        item.assigned_by = user.id
        item.assigned_at = datetime.now(timezone.utc)
    archived = values.pop("archived", None)
    if archived is not None:
        item.archived_at = datetime.now(timezone.utc) if archived else None
    for field, value in values.items():
        if value is not None:
            setattr(item, field, value)
    if "status" in values:
        item.completed_at = datetime.now(timezone.utc) if item.status == "DONE" else None
    item.updated_at = datetime.now(timezone.utc)
    action = "TASK_REASSIGNED" if previous_assignee != item.assignee_user_id else "TASK_UPDATED"
    audit(db, tenant_id, action, "Task", item.id, f"Updated {item.title}")
    if previous_assignee != item.assignee_user_id and item.assignee_user_id:
        notify_task(db, item, event_type="TASK_REASSIGNED", title="Task reassigned",
                    message=f"{item.title} is now assigned to you.", user_ids=[item.assignee_user_id])
    from .calendar_service import queue_entity_sync
    queue_entity_sync(db, item)
    db.commit()
    db.refresh(item)
    return item


@app.get("/api/v1/documents", response_model=list[DocumentOut])
def documents(db: DB, tenant_id: Tenant, organization_id: str | None = None):
    filters = [Document.tenant_id == tenant_id]
    if organization_id:
        verify_org(db, tenant_id, organization_id)
        filters.append(Document.organization_id == organization_id)
    else:
        allowed = accessible_organization_ids(db, tenant_id)
        if allowed is not None:
            filters.append(Document.organization_id.in_(allowed))
    return db.scalars(select(Document).where(*filters).order_by(Document.created_at.desc())).all()


@app.post("/api/v1/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def create_document(payload: DocumentCreate, db: DB, tenant_id: Tenant):
    verify_org(db, tenant_id, payload.organization_id)
    require_organization_access(db, tenant_id, payload.organization_id, write=True)
    if payload.compliance_id:
        linked = db.scalar(
            select(Compliance.id).where(
                Compliance.id == payload.compliance_id,
                Compliance.tenant_id == tenant_id,
                Compliance.organization_id == payload.organization_id,
            )
        )
        if not linked:
            raise HTTPException(status_code=404, detail="Linked compliance not found for this organization")
    item = Document(tenant_id=tenant_id, **payload.model_dump())
    db.add(item)
    db.flush()
    db.add(DocumentVersion(
        tenant_id=tenant_id,
        document_id=item.id,
        version=1,
        file_type=item.file_type,
        size_label=item.size_label,
        uploaded_by=item.uploaded_by,
    ))
    audit(db, tenant_id, "DOCUMENT_UPLOADED", "Document", item.id, f"Uploaded {item.name}")
    db.commit()
    db.refresh(item)
    return item


@app.get("/api/v1/documents/{document_id}/versions", response_model=list[DocumentVersionOut])
def document_versions(document_id: str, db: DB, tenant_id: Tenant):
    document = db.scalar(select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id))
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    require_organization_access(db, tenant_id, document.organization_id)
    return db.scalars(select(DocumentVersion).where(
        DocumentVersion.document_id == document_id,
        DocumentVersion.tenant_id == tenant_id,
    ).order_by(DocumentVersion.version.desc())).all()


@app.post("/api/v1/documents/{document_id}/versions", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def create_document_version(document_id: str, payload: DocumentVersionCreate, db: DB, tenant_id: Tenant):
    from .document_models import DocumentBlob
    if db.scalar(select(DocumentBlob.version_id).where(DocumentBlob.document_id == document_id, DocumentBlob.tenant_id == tenant_id)):
        raise HTTPException(409, "Upload a real file to add a version to this evidence document")
    document = db.scalar(select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id))
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    require_organization_access(db, tenant_id, document.organization_id, write=True)
    latest = db.scalar(select(func.max(DocumentVersion.version)).where(
        DocumentVersion.document_id == document_id,
        DocumentVersion.tenant_id == tenant_id,
    )) or document.version
    next_version = latest + 1
    db.add(DocumentVersion(
        tenant_id=tenant_id,
        document_id=document.id,
        version=next_version,
        file_type=payload.file_type,
        size_label=payload.size_label,
        uploaded_by=payload.uploaded_by,
    ))
    document.version = next_version
    document.file_type = payload.file_type
    document.size_label = payload.size_label
    document.uploaded_by = payload.uploaded_by
    document.created_at = datetime.now(timezone.utc)
    audit(db, tenant_id, "DOCUMENT_VERSION_CREATED", "Document", document.id, f"Uploaded version {next_version} of {document.name}")
    db.commit()
    db.refresh(document)
    return document


@app.get("/api/v1/memberships", response_model=list[MembershipOut])
def memberships(db: DB, tenant_id: Tenant, organization_id: str | None = None):
    filters = [Membership.tenant_id == tenant_id]
    if organization_id:
        verify_org(db, tenant_id, organization_id)
        filters.append(Membership.organization_id == organization_id)
    return db.scalars(select(Membership).where(*filters).order_by(Membership.status, Membership.name)).all()


@app.post("/api/v1/memberships/invitations", response_model=MembershipOut, status_code=status.HTTP_201_CREATED)
def invite_member(payload: MembershipCreate, db: DB, tenant_id: Tenant):
    if payload.organization_id:
        verify_org(db, tenant_id, payload.organization_id)
    require_plan_capacity(db,tenant_id,"users")
    duplicate = db.scalar(select(Membership.id).where(
        Membership.tenant_id == tenant_id,
        func.lower(Membership.email) == payload.email.lower(),
        Membership.status != "INACTIVE",
    ))
    if duplicate:
        raise HTTPException(status_code=409, detail="This email already has an active or pending membership")
    item = Membership(tenant_id=tenant_id, **payload.model_dump(), status="INVITED")
    db.add(item)
    db.flush()
    audit(db, tenant_id, "MEMBER_INVITED", "Membership", item.id, f"Invited {item.email} as {item.role}")
    db.commit()
    db.refresh(item)
    return item


@app.patch("/api/v1/memberships/{membership_id}", response_model=MembershipOut)
def update_membership(membership_id: str, payload: MembershipUpdate, db: DB, tenant_id: Tenant):
    item = db.scalar(select(Membership).where(Membership.id == membership_id, Membership.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Membership not found")
    values = payload.model_dump(exclude_unset=True)
    if item.status == "INACTIVE" and values.get("status", "INACTIVE") != "INACTIVE":
        require_plan_capacity(db,tenant_id,"users")
    for field, value in values.items():
        setattr(item, field, value)
    if payload.status == "ACTIVE" and not item.accepted_at:
        item.accepted_at = datetime.now(timezone.utc)
    audit(db, tenant_id, "MEMBERSHIP_UPDATED", "Membership", item.id, f"Updated access for {item.email}")
    db.commit()
    db.refresh(item)
    return item


@app.get("/api/v1/subscription", response_model=SubscriptionOut)
def subscription(db: DB, tenant_id: Tenant, user: CurrentUser):
    if getattr(user, "_admin_audience", False):
        raise HTTPException(403, "Platform administrator sessions cannot access tenant subscriptions")
    item = db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id))
    if not item:
        # Preserve existing grandfathered core access without assigning a paid
        # plan, creating a subscription, or enabling entitlement overrides.
        keys = sorted({key for plan in plan_catalog_payload() for key in plan["entitlements"]})
        return {
            "id": None, "configured": False, "plan_name": "LEGACY", "status": "UNASSIGNED",
            "user_limit": None, "organization_limit": None, "integration_limit": None,
            "storage_limit_gb": None, "period_start": None, "period_end": None,
            "cancel_at_period_end": False, "usage": subscription_usage(db, tenant_id),
            "features": [], "feature_access": {key: False for key in keys},
            "plans": plan_catalog_payload(), "history": [],
        }
    plan = plan_definition(item.plan_name)
    keys = sorted({key for configured in plan_catalog_payload() for key in configured["entitlements"]})
    available = list(plan.features) if plan else []
    feature_access = {key: can_use_feature(db, tenant_id, key) for key in keys}
    available.extend(key for key, enabled in feature_access.items() if enabled and key not in available)
    history = db.scalars(select(AuditEvent).where(
        AuditEvent.tenant_id == tenant_id,
        AuditEvent.action == "SUBSCRIPTION_CHANGED",
    ).order_by(AuditEvent.created_at.desc()).limit(25)).all()
    return {
        "id": item.id,
        "plan_name": item.plan_name,
        "status": item.status,
        "user_limit": item.user_limit,
        "organization_limit": item.organization_limit,
        "integration_limit": item.integration_limit,
        "storage_limit_gb": item.storage_limit_gb,
        "period_start": item.period_start,
        "period_end": item.period_end,
        "cancel_at_period_end": item.cancel_at_period_end,
        "usage": subscription_usage(db, tenant_id),
        "features": available,
        "feature_access": feature_access,
        "plans": plan_catalog_payload(),
        "history": [{
            "id": event.id,
            "actor_name": event.actor_name,
            "summary": event.summary,
            "created_at": event.created_at,
        } for event in history],
    }


DEFAULT_LOCALES = [
    ("en-IN", "English", True, 1),
    ("hi-IN", "हिन्दी", False, 2),
    ("kn-IN", "ಕನ್ನಡ", False, 3),
    ("mr-IN", "मराठी", False, 4),
]


def ensure_localization(db: Session, tenant_id: str, user_id: str) -> tuple[list[TenantLocale], UserPreference, bool]:
    changed = False
    existing = {item.locale_code: item for item in db.scalars(select(TenantLocale).where(TenantLocale.tenant_id == tenant_id)).all()}
    for code, name, is_default, order in DEFAULT_LOCALES:
        if code not in existing:
            item = TenantLocale(tenant_id=tenant_id, locale_code=code, display_name=name, enabled=True, is_default=is_default, sort_order=order)
            db.add(item)
            existing[code] = item
            changed = True
    preference = db.get(UserPreference, user_id)
    if not preference:
        preference = UserPreference(user_id=user_id, tenant_id=tenant_id, locale=None, timezone="Asia/Kolkata", time_format="12h")
        db.add(preference)
        changed = True
    if changed:
        db.flush()
    return sorted(existing.values(), key=lambda item: item.sort_order), preference, changed


@app.get("/api/v1/localization/settings", response_model=LocalizationSettingsOut)
def localization_settings(db: DB, tenant_id: Tenant, user: CurrentUser):
    locales, preference, changed = ensure_localization(db, tenant_id, user.id)
    if changed:
        db.commit()
        db.refresh(preference)
    return LocalizationSettingsOut(locales=locales, preference=preference)


@app.patch("/api/v1/localization/preferences", response_model=UserPreferenceOut)
def update_localization_preference(payload: UserPreferenceUpdate, db: DB, tenant_id: Tenant, user: CurrentUser):
    locales, preference, _ = ensure_localization(db, tenant_id, user.id)
    if payload.locale and not any(item.locale_code == payload.locale and item.enabled for item in locales):
        raise HTTPException(status_code=422, detail="The selected locale is not enabled for this workspace")
    preference.locale = payload.locale
    preference.timezone = payload.timezone
    preference.time_format = payload.time_format
    preference.updated_at = datetime.now(timezone.utc)
    audit(db, tenant_id, "LOCALIZATION_PREFERENCE_UPDATED", "UserPreference", user.id, f"Updated locale preference to {payload.locale or 'workspace default'}")
    db.commit()
    db.refresh(preference)
    return preference


@app.put("/api/v1/localization/locales", response_model=list[TenantLocaleOut])
def update_tenant_locales(payload: list[TenantLocaleInput], db: DB, tenant_id: Tenant, admin: AdminUser):
    if len(payload) != len({item.locale_code for item in payload}):
        raise HTTPException(status_code=422, detail="Each locale may appear only once")
    defaults = [item for item in payload if item.is_default]
    if len(defaults) != 1 or not defaults[0].enabled:
        raise HTTPException(status_code=422, detail="Select exactly one enabled default locale")
    rows, _, _ = ensure_localization(db, tenant_id, admin.id)
    existing = {item.locale_code: item for item in rows}
    for locale_input in payload:
        item = existing.get(locale_input.locale_code)
        if not item:
            item = TenantLocale(tenant_id=tenant_id, locale_code=locale_input.locale_code)
            db.add(item)
        for field, value in locale_input.model_dump().items():
            setattr(item, field, value)
    audit(db, tenant_id, "TENANT_LOCALES_UPDATED", "TenantLocale", tenant_id, "Updated enabled languages, default locale and display order")
    db.commit()
    return db.scalars(select(TenantLocale).where(TenantLocale.tenant_id == tenant_id).order_by(TenantLocale.sort_order)).all()


@app.get("/api/v1/localization/overrides", response_model=list[TranslationOverrideOut])
def translation_overrides(db: DB, tenant_id: Tenant, _: CurrentUser, locale_code: str | None = None):
    filters = [TranslationOverride.tenant_id == tenant_id]
    if locale_code:
        filters.append(TranslationOverride.locale_code == locale_code)
    return db.scalars(select(TranslationOverride).where(*filters).order_by(TranslationOverride.translation_key)).all()


@app.put("/api/v1/localization/overrides", response_model=TranslationOverrideOut)
def upsert_translation_override(payload: TranslationOverrideInput, db: DB, tenant_id: Tenant, admin: AdminUser):
    locale = db.scalar(select(TenantLocale).where(TenantLocale.tenant_id == tenant_id, TenantLocale.locale_code == payload.locale_code))
    if not locale:
        raise HTTPException(status_code=404, detail="Locale is not configured for this workspace")
    item = db.scalar(select(TranslationOverride).where(
        TranslationOverride.tenant_id == tenant_id,
        TranslationOverride.locale_code == payload.locale_code,
        TranslationOverride.translation_key == payload.translation_key,
    ))
    if not item:
        item = TranslationOverride(tenant_id=tenant_id, locale_code=payload.locale_code, translation_key=payload.translation_key, translation_value=payload.translation_value, updated_by=admin.name)
        db.add(item)
    else:
        item.translation_value = payload.translation_value
        item.updated_by = admin.name
        item.updated_at = datetime.now(timezone.utc)
    db.flush()
    audit(db, tenant_id, "TRANSLATION_OVERRIDE_SAVED", "TranslationOverride", item.id, f"Updated {payload.translation_key} for {payload.locale_code}")
    db.commit()
    db.refresh(item)
    return item


@app.delete("/api/v1/localization/overrides/{override_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_translation_override(override_id: str, db: DB, tenant_id: Tenant, _: AdminUser):
    item = db.scalar(select(TranslationOverride).where(TranslationOverride.id == override_id, TranslationOverride.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Translation override not found")
    audit(db, tenant_id, "TRANSLATION_OVERRIDE_RESET", "TranslationOverride", item.id, f"Restored application translation for {item.translation_key}")
    db.delete(item)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/v1/notifications", response_model=list[NotificationOut])
def notifications(db: DB, tenant_id: Tenant, user: CurrentUser):
    rows = notification_inbox(db, tenant_id, user.id)
    db.commit()
    return rows


@app.patch("/api/v1/notifications/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def read_notification(notification_id: str, db: DB, tenant_id: Tenant, user: CurrentUser):
    if not mark_read(db, tenant_id, user.id, notification_id):
        raise HTTPException(status_code=404, detail="Notification not found")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/v1/audit-events", response_model=list[AuditOut])
def audit_events(db: DB, tenant_id: Tenant, user: CurrentUser, limit: int = Query(default=30, ge=1, le=100)):
    filters = [AuditEvent.tenant_id == tenant_id]
    allowed = accessible_organization_ids(db, tenant_id, user.id)
    if allowed is not None:
        compliance_ids = select(Compliance.id).where(Compliance.tenant_id == tenant_id, Compliance.organization_id.in_(allowed))
        task_ids = select(Task.id).where(Task.tenant_id == tenant_id, Task.organization_id.in_(allowed))
        document_ids = select(Document.id).where(Document.tenant_id == tenant_id, Document.organization_id.in_(allowed))
        portfolio_ids = select(PortfolioRecord.id).where(PortfolioRecord.tenant_id == tenant_id, PortfolioRecord.organization_id.in_(allowed))
        filters.append(or_(
            AuditEvent.entity_id.in_(allowed),
            AuditEvent.entity_id.in_(compliance_ids),
            AuditEvent.entity_id.in_(task_ids),
            AuditEvent.entity_id.in_(document_ids),
            AuditEvent.entity_id.in_(portfolio_ids),
            (AuditEvent.entity_type == "User") & (AuditEvent.entity_id == user.id),
        ))
    return db.scalars(select(AuditEvent).where(*filters).order_by(AuditEvent.created_at.desc()).limit(limit)).all()


@app.get("/api/v1/compliances/{compliance_id}/comments", response_model=list[ComplianceCommentOut])
def compliance_comments(compliance_id: str, db: DB, tenant_id: Tenant):
    item = db.scalar(select(Compliance).where(Compliance.id == compliance_id, Compliance.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Compliance not found")
    require_organization_access(db, tenant_id, item.organization_id)
    return db.scalars(select(ComplianceComment).where(
        ComplianceComment.tenant_id == tenant_id,
        ComplianceComment.compliance_id == compliance_id,
    ).order_by(ComplianceComment.created_at.desc())).all()


@app.post("/api/v1/compliances/{compliance_id}/comments", response_model=ComplianceCommentOut, status_code=status.HTTP_201_CREATED)
def add_compliance_comment(compliance_id: str, payload: ComplianceCommentCreate, db: DB, tenant_id: Tenant):
    item = db.scalar(select(Compliance).where(Compliance.id == compliance_id, Compliance.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Compliance not found")
    require_organization_access(db, tenant_id, item.organization_id, write=True)
    comment = ComplianceComment(
        tenant_id=tenant_id,
        compliance_id=compliance_id,
        author_name=db.info.get("actor_name", "System"),
        body=payload.body.strip(),
        kind=payload.kind,
    )
    db.add(comment)
    db.flush()
    audit(db, tenant_id, "COMPLIANCE_COMMENTED", "Compliance", item.id, f"Added {payload.kind.lower().replace('_', ' ')} to {item.title}")
    db.commit()
    db.refresh(comment)
    return comment


@app.get("/api/v1/portfolio-records", response_model=list[PortfolioRecordOut])
def portfolio_records(
    db: DB,
    tenant_id: Tenant,
    user: CurrentUser,
    organization_id: str | None = None,
    record_type: str | None = None,
):
    filters = [PortfolioRecord.tenant_id == tenant_id]
    if organization_id:
        verify_org(db, tenant_id, organization_id)
        filters.append(PortfolioRecord.organization_id == organization_id)
    else:
        allowed = accessible_organization_ids(db, tenant_id)
        if allowed is not None:
            filters.append(PortfolioRecord.organization_id.in_(allowed))
    if record_type:
        filters.append(PortfolioRecord.record_type == record_type)
    return [_portfolio_record_out(db, tenant_id, user, item) for item in
            db.scalars(select(PortfolioRecord).where(*filters).order_by(PortfolioRecord.updated_at.desc())).all()]


def _portfolio_record_out(db, tenant_id, user, item):
    from .organization_access import organization_access_role
    # Reuse organization authorization, once per organization in this request.
    access = db.info.setdefault("portfolio_edit_access", {})
    key = (tenant_id, user.id, item.organization_id)
    if key not in access:
        access[key] = user.role != "VIEWER" and organization_access_role(
            db, tenant_id, item.organization_id, user.id) in {"CONTRIBUTOR", "MANAGER"}
    writable = access[key]
    return PortfolioRecordOut.model_validate(item).model_copy(update={
        "can_edit": writable, "can_delete": writable and user.role == "ADMIN"})


@app.post("/api/v1/portfolio-records", response_model=PortfolioRecordOut, status_code=status.HTTP_201_CREATED)
def create_portfolio_record(payload: PortfolioRecordCreate, db: DB, tenant_id: Tenant, user: CurrentUser):
    verify_org(db, tenant_id, payload.organization_id)
    require_organization_access(db, tenant_id, payload.organization_id, write=True)
    item = PortfolioRecord(tenant_id=tenant_id, **payload.model_dump())
    db.add(item)
    db.flush()
    audit(db, tenant_id, f"{item.record_type}_CREATED", "PortfolioRecord", item.id, f"Created {item.title}")
    db.commit()
    db.refresh(item)
    return _portfolio_record_out(db, tenant_id, user, item)


@app.patch("/api/v1/portfolio-records/{record_id}", response_model=PortfolioRecordOut)
def update_portfolio_record(record_id: str, payload: PortfolioRecordUpdate, db: DB, tenant_id: Tenant, user: CurrentUser):
    item = db.scalar(select(PortfolioRecord).where(PortfolioRecord.id == record_id, PortfolioRecord.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Portfolio record not found")
    require_organization_access(db, tenant_id, item.organization_id, write=True)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, field, value)
    item.updated_at = datetime.now(timezone.utc)
    audit(db, tenant_id, f"{item.record_type}_UPDATED", "PortfolioRecord", item.id, f"Updated {item.title}")
    db.commit()
    db.refresh(item)
    return _portfolio_record_out(db, tenant_id, user, item)


@app.delete("/api/v1/portfolio-records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_portfolio_record(record_id: str, db: DB, tenant_id: Tenant, _: AdminUser):
    item = db.scalar(select(PortfolioRecord).where(PortfolioRecord.id == record_id, PortfolioRecord.tenant_id == tenant_id))
    if not item:
        raise HTTPException(status_code=404, detail="Portfolio record not found")
    require_organization_access(db, tenant_id, item.organization_id, write=True)
    audit(db, tenant_id, f"{item.record_type}_DELETED", "PortfolioRecord", item.id, f"Deleted {item.title}")
    db.delete(item)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/v1/integrations", response_model=list[IntegrationOut])
def integrations(db: DB, tenant_id: Tenant, user: CurrentUser):
    from .permissions import has_permission
    if not has_permission(user, "integrations.tenant.view"):
        return []
    from .integration_models import ConnectionSettings
    return db.scalars(select(IntegrationConnection).where(
        IntegrationConnection.tenant_id == tenant_id,
        IntegrationConnection.id.not_in(select(ConnectionSettings.connection_id)),
    ).order_by(IntegrationConnection.category, IntegrationConnection.provider)).all()


@app.patch("/api/v1/integrations/{integration_id}", response_model=IntegrationOut)
def update_integration(integration_id: str, payload: IntegrationUpdate, db: DB, tenant_id: Tenant, user: AdminUser):
    from .permissions import has_permission
    if not has_permission(user, "integrations.tenant.manage"):
        raise HTTPException(403, "Required integration permission is missing")
    item = db.scalar(select(IntegrationConnection).where(
        IntegrationConnection.id == integration_id,
        IntegrationConnection.tenant_id == tenant_id,
    ))
    if not item:
        raise HTTPException(status_code=404, detail="Integration not found")
    from .integration_models import ConnectionSettings
    if db.get(ConnectionSettings, item.id):
        raise HTTPException(409, "Use the managed connection test and activation workflow")
    if payload.status == "CONNECTED":
        raise HTTPException(409, "Legacy entries describe capability readiness. Configure and test a managed provider connection.")
    item.status = payload.status
    item.last_synced_at = datetime.now(timezone.utc) if payload.status == "CONNECTED" else None
    audit(db, tenant_id, "INTEGRATION_UPDATED", "Integration", item.id, f"Set {item.provider} to {item.status}")
    db.commit()
    db.refresh(item)
    return item


def create_automation_notice(db: Session, tenant_id: str, event_key: str, event_type: str, title: str, message: str, kind: str) -> bool:
    scoped_key = f"{tenant_id}:{event_key}"
    if db.scalar(select(AutomationReceipt.id).where(AutomationReceipt.event_key == scoped_key)):
        return False
    db.add(AutomationReceipt(tenant_id=tenant_id, event_key=scoped_key, event_type=event_type))
    db.add(Notification(tenant_id=tenant_id, title=title, message=message, kind=kind))
    return True


@app.post("/api/v1/automation/run")
def run_daily_automation(db: DB, tenant_id: Tenant, _: AdminUser):
    today = date.today()
    counters = {"overdue_compliances": 0, "overdue_tasks": 0, "upcoming": 0, "expiring_documents": 0, "recurring_created": 0}
    counters["template_reminders"] = dispatch_master_reminders(db, tenant_id, today)
    open_statuses = {"DRAFT", "PLANNED", "NOT_STARTED", "IN_PROGRESS", "UNDER_REVIEW", "CHANGES_REQUESTED", "READY_TO_FILE", "FILED", "ON_HOLD", "OVERDUE"}
    compliances = list(db.scalars(select(Compliance).where(Compliance.tenant_id == tenant_id)).all())
    for item in compliances:
        template_snapshot = db.get(ComplianceSnapshot, item.id)
        if template_snapshot:
            # Template reminders and recurrence replace legacy globally hard-coded behavior.
            continue
        if item.status in open_statuses and item.statutory_deadline < today:
            if item.status != "OVERDUE":
                item.status = "OVERDUE"
                item.updated_at = datetime.now(timezone.utc)
                audit(db, tenant_id, "COMPLIANCE_OVERDUE", "Compliance", item.id, f"{item.title} passed its statutory deadline")
            if create_automation_notice(db, tenant_id, f"compliance-overdue:{item.id}:{item.statutory_deadline}", "COMPLIANCE_OVERDUE", f"{item.code} is overdue", f"{item.title} was due on {item.statutory_deadline.isoformat()}.", "WARNING"):
                counters["overdue_compliances"] += 1
        elif item.status in open_statuses and 0 <= (item.statutory_deadline - today).days <= 30:
            if create_automation_notice(db, tenant_id, f"compliance-upcoming:{item.id}:{item.statutory_deadline}:30", "COMPLIANCE_UPCOMING", f"{item.code} due soon", f"{item.title} is due on {item.statutory_deadline.isoformat()}.", "REMINDER"):
                counters["upcoming"] += 1
        # Only roll forward a completed obligation once its filing/submission is
        # evidenced. This prevents prematurely recurring manually closed work.
        if item.status == "COMPLETED" and item.statutory_deadline < today and db.scalar(
            select(Submission.id).where(Submission.tenant_id == tenant_id, Submission.compliance_id == item.id)
        ):
            try:
                next_deadline = item.statutory_deadline.replace(year=item.statutory_deadline.year + 1)
            except ValueError:
                next_deadline = item.statutory_deadline.replace(year=item.statutory_deadline.year + 1, day=28)
            exists = db.scalar(select(Compliance.id).where(
                Compliance.tenant_id == tenant_id,
                Compliance.organization_id == item.organization_id,
                Compliance.code == item.code,
                Compliance.statutory_deadline == next_deadline,
            ))
            if not exists:
                rolled = Compliance(
                    tenant_id=tenant_id, organization_id=item.organization_id, code=item.code,
                    title=item.title, category=item.category, period=f"Cycle {next_deadline.year}",
                    statutory_deadline=next_deadline,
                    internal_target=next_deadline - timedelta(days=max(1, (item.statutory_deadline - item.internal_target).days)) if item.internal_target else None,
                    status="PLANNED", priority=item.priority, owner_name=item.owner_name,
                    owner_initials=item.owner_initials, progress=0, legal_reference=item.legal_reference,
                    risk_note="Rolled forward automatically; validate the configured deadline.",
                )
                db.add(rolled)
                db.flush()
                audit(db, tenant_id, "COMPLIANCE_RECURRED", "Compliance", rolled.id, f"Rolled forward {item.title} from {item.id}")
                counters["recurring_created"] += 1
    for organization in db.scalars(select(Organization).where(Organization.tenant_id == tenant_id, Organization.status == "ACTIVE")).all():
        created, review = generate_master_plan(db, tenant_id, organization, as_of=today)
        counters["recurring_created"] += len(created)
        for warning in review:
            audit(db, tenant_id, "COMPLIANCE_REQUIRES_REVIEW", "Organization", organization.id, f"{warning['code']}: {warning['reason']}"[:280])
    for task in db.scalars(select(Task).where(Task.tenant_id == tenant_id, Task.status != "DONE", Task.due_at < today)).all():
        if create_automation_notice(db, tenant_id, f"task-overdue:{task.id}:{task.due_at}", "TASK_OVERDUE", "Task overdue", f"{task.title} was due on {task.due_at.isoformat()}.", "WARNING"):
            counters["overdue_tasks"] += 1
    for document in db.scalars(select(Document).where(Document.tenant_id == tenant_id, Document.expiry_at.is_not(None))).all():
        days = (document.expiry_at - today).days
        if 0 <= days <= 90 and create_automation_notice(db, tenant_id, f"document-expiry:{document.id}:{document.expiry_at}:90", "DOCUMENT_EXPIRY", "Document expiry approaching", f"{document.name} expires on {document.expiry_at.isoformat()}.", "DOCUMENT"):
            counters["expiring_documents"] += 1
    audit(db, tenant_id, "AUTOMATION_RUN", "Automation", tenant_id, "Daily compliance automation completed")
    db.commit()
    return {"run_date": today, **counters}


@app.post("/api/v1/assistant/query")
def assistant_query(payload: AssistantInput, db: DB, tenant_id: Tenant, user: CurrentUser):
    """Compatibility endpoint backed by the same secured Phase 17 service."""
    if not payload.organization_id:
        raise HTTPException(422, "An authorized organization is required")
    limit_expensive(db, tenant_id, user.id, "ai-assistant", 12)
    from .ai_assistant_service import ask, create_conversation
    from .ai_provider import AiProviderError
    from .ai_service import public_error
    try:
        conversation = create_conversation(db, tenant_id, user, payload.organization_id)
        message = ask(db, tenant_id, user, conversation["id"], payload.question)
    except AiProviderError as error:
        raise public_error(error) from None
    sources = [
        {"type": row["type"], "id": row["id"], "label": row["label"]}
        for row in message["structured_sources"]
    ] + [
        {"type": row["type"], "id": row["chunk_id"], "label": row["document_name"]}
        for row in message["document_sources"]
    ]
    return {
        "answer": message["content"], "sources": sources,
        "disclaimer": "Advisory AI explanation only. Platform records remain authoritative; validate legal requirements with a qualified professional.",
    }

@app.middleware("http")
async def authentication_response_headers(request,call_next):
    response=await call_next(request)
    if "/auth/" in request.url.path:
        response.headers["Cache-Control"]="no-store"
        response.headers["Referrer-Policy"]="no-referrer"
    if request.url.path.endswith("/auth/google/callback"):
        # Uvicorn logs the scope after response; remove authorization code/state.
        request.scope["query_string"]=b""
    return response
