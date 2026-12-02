"""Phase B grant register API (design: NGO Operations Modules, approved 21 Nov 2026).

Members with organization access record grants; utilisation is confirmed by a
second person with the organization manager role (admins may confirm their own).
Legal thresholds are marked pending CA review and only ever produce warnings.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import CurrentUser, get_db, tenant_context
from .donation_api import (RULES_STATUS, Strict, audit, check_document, complete_task, financial_year, is_admin, make_task,
                           owned, registration, responsible, valid_year)
from .donation_models import DonationBankAccount
from .grant_models import Grant, GrantBudgetLine, GrantReport, GrantTranche, GrantUtilisation
from .models import Organization, TenantEntitlement, User, utcnow
from .organization_access import organization_access_role, require_organization_access

DB = Annotated[Session, Depends(get_db)]
Tenant = Annotated[str, Depends(tenant_context)]
router = APIRouter(prefix="/api/v1/grants", tags=["Grants"])

# Pending CA review: the FCRA cap on administrative expenses from foreign contribution.
ADMIN_COST_SHARE_LIMIT = 0.20
FUNDER_TYPES = Literal["CSR_COMPANY", "FOUNDATION", "GOVERNMENT", "FOREIGN", "INDIVIDUAL", "OTHER"]
REPORT_KINDS = Literal["NARRATIVE", "FINANCIAL", "UTILISATION_CERTIFICATE"]
TRANSITIONS = {"PROPOSED": {"SANCTIONED", "CANCELLED"}, "SANCTIONED": {"ACTIVE", "CANCELLED"},
               "ACTIVE": {"CLOSED", "CANCELLED"}, "CLOSED": set(), "CANCELLED": set()}
AMOUNT = Field(ge=0, le=10_000_000_000_00)


def organization(db, tenant_id: str, organization_id: str, *, write: bool = False) -> Organization:
    row = db.scalar(select(TenantEntitlement).where(TenantEntitlement.tenant_id == tenant_id,
                                                    TenantEntitlement.feature_key == "grant_register"))
    if row is not None and not row.enabled:
        raise HTTPException(403, "UPGRADE_REQUIRED:grant_register")
    org = db.scalar(select(Organization).where(Organization.id == organization_id, Organization.tenant_id == tenant_id))
    if not org:
        raise HTTPException(404, "Organization not found in this workspace")
    require_organization_access(db, tenant_id, organization_id, write=write)
    return org


def grant_for(db, tenant_id: str, grant_id: str, *, write: bool = False) -> Grant:
    grant = owned(db, Grant, tenant_id, grant_id, "Grant")
    organization(db, tenant_id, grant.organization_id, write=write)
    if write and grant.status in {"CLOSED", "CANCELLED"}:
        raise HTTPException(409, "This grant is closed; its records can no longer change")
    return grant


def child(db, model, tenant_id: str, record_id: str, label: str, *, write: bool = True):
    row = owned(db, model, tenant_id, record_id, label)
    return row, grant_for(db, tenant_id, row.grant_id, write=write)


def account_for(db, grant: Grant, account_id: str | None) -> DonationBankAccount | None:
    if not account_id:
        return None
    account = db.get(DonationBankAccount, account_id)
    if not account or account.tenant_id != grant.tenant_id or account.organization_id != grant.organization_id:
        raise HTTPException(404, "Bank account not found in this organization")
    return account


# ---------- summaries ----------

def totals(db, grant: Grant) -> dict:
    tranches = db.scalars(select(GrantTranche).where(GrantTranche.grant_id == grant.id)).all()
    lines = db.scalars(select(GrantBudgetLine).where(GrantBudgetLine.grant_id == grant.id)).all()
    spent = db.scalars(select(GrantUtilisation).where(GrantUtilisation.grant_id == grant.id)).all()
    reports = db.scalars(select(GrantReport).where(GrantReport.grant_id == grant.id)).all()
    received = sum(t.received_paise for t in tranches)
    confirmed = [u for u in spent if u.status == "CONFIRMED"]
    spent_total = sum(u.spent_paise for u in confirmed)
    admin_lines = {line.id for line in lines if line.is_admin_cost}
    admin_spent = sum(u.spent_paise for u in confirmed if u.budget_line_id in admin_lines)
    today = date.today()
    pending = [r for r in reports if r.status == "PENDING"]
    return {"sanctioned_paise": grant.sanctioned_paise, "received_paise": received, "budget_paise": sum(l.budget_paise for l in lines),
            "spent_paise": spent_total, "unspent_paise": received - spent_total,
            "admin_share": round(admin_spent / spent_total, 4) if spent_total else 0.0,
            "draft_utilisation": sum(u.status == "DRAFT" for u in spent),
            "reports_pending": len(pending), "reports_overdue": sum(r.due_on < today for r in pending),
            "next_report_due": min((r.due_on for r in pending), default=None)}


def warnings(db, grant: Grant, summary: dict) -> list[str]:
    found = []
    if summary["received_paise"] > grant.sanctioned_paise > 0:
        found.append("RECEIVED_ABOVE_SANCTIONED")
    if summary["budget_paise"] > grant.sanctioned_paise > 0:
        found.append("BUDGET_ABOVE_SANCTIONED")
    if summary["spent_paise"] > summary["received_paise"]:
        found.append("SPENT_ABOVE_RECEIVED")
    if grant.is_foreign_contribution and summary["admin_share"] > ADMIN_COST_SHARE_LIMIT:
        found.append("ADMIN_COST_ABOVE_LIMIT")
    if summary["reports_overdue"]:
        found.append("REPORT_OVERDUE")
    if grant.status == "ACTIVE" and grant.end_date and grant.end_date < date.today():
        found.append("PAST_END_DATE")
    if grant.is_foreign_contribution:
        accounts = db.scalars(select(DonationBankAccount.kind).join(GrantTranche, GrantTranche.bank_account_id == DonationBankAccount.id)
                              .where(GrantTranche.grant_id == grant.id)).all()
        if "DOMESTIC" in accounts:
            found.append("FOREIGN_TO_DOMESTIC_ACCOUNT")
    by_line: dict[str, int] = {}
    for u in db.scalars(select(GrantUtilisation).where(GrantUtilisation.grant_id == grant.id, GrantUtilisation.status == "CONFIRMED")).all():
        by_line[u.budget_line_id] = by_line.get(u.budget_line_id, 0) + u.spent_paise
    for line in db.scalars(select(GrantBudgetLine).where(GrantBudgetLine.grant_id == grant.id)).all():
        if by_line.get(line.id, 0) > line.budget_paise:
            found.append("LINE_OVERSPENT")
            break
    return found


def grant_out(db, grant: Grant) -> dict:
    summary = totals(db, grant)
    if summary["next_report_due"]:
        summary["next_report_due"] = summary["next_report_due"].isoformat()
    return {"id": grant.id, "organization_id": grant.organization_id, "title": grant.title, "funder_name": grant.funder_name,
            "funder_type": grant.funder_type, "reference": grant.reference, "csr_project_id": grant.csr_project_id,
            "agreement_document_id": grant.agreement_document_id, "sanctioned_paise": grant.sanctioned_paise, "currency": grant.currency,
            "start_date": grant.start_date.isoformat() if grant.start_date else None,
            "end_date": grant.end_date.isoformat() if grant.end_date else None,
            "is_foreign_contribution": grant.is_foreign_contribution, "status": grant.status, "closing_note": grant.closing_note,
            "totals": summary, "warnings": warnings(db, grant, totals(db, grant))}


def detail(db, grant: Grant) -> dict:
    lines = db.scalars(select(GrantBudgetLine).where(GrantBudgetLine.grant_id == grant.id).order_by(GrantBudgetLine.head)).all()
    utilisation = db.scalars(select(GrantUtilisation).where(GrantUtilisation.grant_id == grant.id)
                             .order_by(GrantUtilisation.period_start.desc(), GrantUtilisation.created_at.desc())).all()
    spent = {}
    for u in utilisation:
        if u.status == "CONFIRMED":
            spent[u.budget_line_id] = spent.get(u.budget_line_id, 0) + u.spent_paise
    accounts = {a.id: a for a in db.scalars(select(DonationBankAccount).where(DonationBankAccount.organization_id == grant.organization_id)).all()}
    heads = {line.id: line.head for line in lines}
    data = grant_out(db, grant)
    data |= {
        "rules_status": RULES_STATUS,
        "tranches": [{"id": t.id, "label": t.label, "expected_on": t.expected_on.isoformat() if t.expected_on else None,
                      "expected_paise": t.expected_paise, "condition": t.condition,
                      "received_on": t.received_on.isoformat() if t.received_on else None, "received_paise": t.received_paise,
                      "bank_account_label": accounts[t.bank_account_id].label if t.bank_account_id in accounts else "",
                      "bank_account_kind": accounts[t.bank_account_id].kind if t.bank_account_id in accounts else ""}
                     for t in db.scalars(select(GrantTranche).where(GrantTranche.grant_id == grant.id)
                                         .order_by(GrantTranche.expected_on, GrantTranche.label)).all()],
        "budget_lines": [{"id": l.id, "head": l.head, "budget_paise": l.budget_paise, "is_admin_cost": l.is_admin_cost,
                          "spent_paise": spent.get(l.id, 0)} for l in lines],
        "utilisation": [{"id": u.id, "budget_line_id": u.budget_line_id, "head": heads.get(u.budget_line_id, ""),
                         "period_start": u.period_start.isoformat(), "period_end": u.period_end.isoformat(),
                         "spent_paise": u.spent_paise, "description": u.description, "document_id": u.document_id,
                         "status": u.status, "entered_by_name": u.entered_by_name, "confirmed_by": u.confirmed_by,
                         "has_evidence": bool(u.document_id)} for u in utilisation],
        "reports": [{"id": r.id, "kind": r.kind, "title": r.title, "due_on": r.due_on.isoformat(), "status": r.status,
                     "submitted_on": r.submitted_on.isoformat() if r.submitted_on else None, "document_id": r.document_id,
                     "submitted_by": r.submitted_by}
                    for r in db.scalars(select(GrantReport).where(GrantReport.grant_id == grant.id).order_by(GrantReport.due_on)).all()],
    }
    return data


# ---------- grants ----------

class GrantInput(Strict):
    organization_id: str = Field(max_length=36)
    title: str = Field(min_length=2, max_length=200)
    funder_name: str = Field(min_length=2, max_length=200)
    funder_type: FUNDER_TYPES = "FOUNDATION"
    reference: str = Field(default="", max_length=120)
    csr_project_id: str | None = Field(default=None, max_length=36)
    agreement_document_id: str | None = Field(default=None, max_length=36)
    sanctioned_paise: int = AMOUNT
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    start_date: date | None = None
    end_date: date | None = None
    is_foreign_contribution: bool = False


class GrantPatch(Strict):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    funder_name: str | None = Field(default=None, min_length=2, max_length=200)
    funder_type: FUNDER_TYPES | None = None
    reference: str | None = Field(default=None, max_length=120)
    agreement_document_id: str | None = Field(default=None, max_length=36)
    sanctioned_paise: int | None = AMOUNT
    start_date: date | None = None
    end_date: date | None = None
    is_foreign_contribution: bool | None = None


class StatusInput(Strict):
    status: Literal["SANCTIONED", "ACTIVE", "CLOSED", "CANCELLED"]
    note: str = Field(default="", max_length=2000)


def check_dates(grant: Grant) -> None:
    if grant.start_date and grant.end_date and grant.end_date < grant.start_date:
        raise HTTPException(422, "The grant end date is before its start date")
    if grant.funder_type == "FOREIGN":
        grant.is_foreign_contribution = True


@router.get("")
def list_grants(organization_id: str, db: DB, tenant_id: Tenant, user: CurrentUser,
                status: Literal["PROPOSED", "SANCTIONED", "ACTIVE", "CLOSED", "CANCELLED"] | None = None):
    organization(db, tenant_id, organization_id)
    query = select(Grant).where(Grant.tenant_id == tenant_id, Grant.organization_id == organization_id)
    if status:
        query = query.where(Grant.status == status)
    return [grant_out(db, g) for g in db.scalars(query.order_by(Grant.created_at.desc()).limit(500)).all()]


@router.post("", status_code=201)
def create_grant(payload: GrantInput, db: DB, tenant_id: Tenant, user: CurrentUser):
    organization(db, tenant_id, payload.organization_id, write=True)
    check_document(db, tenant_id, payload.organization_id, payload.agreement_document_id)
    grant = Grant(tenant_id=tenant_id, created_by=user.id, **payload.model_dump())
    check_dates(grant)
    db.add(grant); db.flush()
    audit(db, tenant_id, user, "GRANT_CREATED", "Grant", grant.id, f"Grant {grant.title} from {grant.funder_name} recorded")
    db.commit()
    return detail(db, grant)


@router.get("/fcra-summary")
def fcra_summary(organization_id: str, db: DB, tenant_id: Tenant, user: CurrentUser,
                 financial_year_value: str = Query(alias="financial_year", pattern=r"^[0-9]{4}-[0-9]{2}$")):
    """Foreign contribution received and utilised in a financial year: inputs for the FC-4 return, not the return itself."""
    organization(db, tenant_id, organization_id)
    year = valid_year(financial_year_value)
    grants = {g.id: g for g in db.scalars(select(Grant).where(Grant.tenant_id == tenant_id, Grant.organization_id == organization_id,
                                                              Grant.is_foreign_contribution.is_(True))).all()}
    received = sum(t.received_paise for t in db.scalars(select(GrantTranche).where(GrantTranche.grant_id.in_(grants))).all()
                   if t.received_on and financial_year(t.received_on) == year) if grants else 0
    utilised = sum(u.spent_paise for u in db.scalars(select(GrantUtilisation).where(GrantUtilisation.grant_id.in_(grants),
                                                                                    GrantUtilisation.status == "CONFIRMED")).all()
                   if financial_year(u.period_end) == year) if grants else 0
    start = int(year[:4])
    return {"organization_id": organization_id, "financial_year": year, "rules_status": RULES_STATUS,
            "due_on": date(start + 1, 12, 31).isoformat(), "grants": len(grants),
            "received_paise": received, "utilised_paise": utilised}


@router.get("/{grant_id}")
def get_grant(grant_id: str, db: DB, tenant_id: Tenant, user: CurrentUser):
    return detail(db, grant_for(db, tenant_id, grant_id))


@router.patch("/{grant_id}")
def update_grant(grant_id: str, payload: GrantPatch, db: DB, tenant_id: Tenant, user: CurrentUser):
    grant = grant_for(db, tenant_id, grant_id, write=True)
    changes = payload.model_dump(exclude_unset=True)
    check_document(db, tenant_id, grant.organization_id, changes.get("agreement_document_id"))
    for key, value in changes.items():
        setattr(grant, key, value)
    check_dates(grant)
    grant.updated_at = utcnow()
    audit(db, tenant_id, user, "GRANT_UPDATED", "Grant", grant.id, f"Grant {grant.title} updated: {', '.join(sorted(changes))}")
    db.commit()
    return detail(db, grant)


@router.post("/{grant_id}/status")
def change_status(grant_id: str, payload: StatusInput, db: DB, tenant_id: Tenant, user: CurrentUser):
    grant = grant_for(db, tenant_id, grant_id, write=True)
    if payload.status not in TRANSITIONS[grant.status]:
        raise HTTPException(409, f"A {grant.status.lower()} grant cannot become {payload.status.lower()}")
    if payload.status in {"CLOSED", "CANCELLED"} and not is_admin(db, tenant_id, user) and \
            organization_access_role(db, tenant_id, grant.organization_id, user.id) != "MANAGER":
        raise HTTPException(403, "Closing or cancelling a grant needs the organization manager role")
    if payload.status == "ACTIVE" and not db.scalar(select(GrantBudgetLine.id).where(GrantBudgetLine.grant_id == grant.id).limit(1)):
        raise HTTPException(422, "Add at least one budget line before activating the grant")
    if payload.status == "CLOSED":
        summary = totals(db, grant)
        if summary["reports_pending"]:
            raise HTTPException(422, "Submit every funder report before closing the grant")
        if summary["draft_utilisation"]:
            raise HTTPException(422, "Confirm or delete draft utilisation before closing the grant")
        if summary["unspent_paise"] > 0 and len(payload.note.strip()) < 5:
            raise HTTPException(422, "Explain the unspent balance in the closing note")
    grant.status, grant.updated_at = payload.status, utcnow()
    if payload.note:
        grant.closing_note = payload.note
    audit(db, tenant_id, user, "GRANT_STATUS_CHANGED", "Grant", grant.id, f"Grant {grant.title} is now {payload.status}")
    db.commit()
    return detail(db, grant)


# ---------- tranches ----------

class TrancheInput(Strict):
    label: str = Field(min_length=2, max_length=120)
    expected_on: date | None = None
    expected_paise: int = AMOUNT
    condition: str = Field(default="", max_length=300)


class TrancheReceipt(Strict):
    received_on: date
    received_paise: int = Field(gt=0, le=10_000_000_000_00)
    bank_account_id: str | None = Field(default=None, max_length=36)


@router.post("/{grant_id}/tranches", status_code=201)
def add_tranche(grant_id: str, payload: TrancheInput, db: DB, tenant_id: Tenant, user: CurrentUser):
    grant = grant_for(db, tenant_id, grant_id, write=True)
    db.add(GrantTranche(tenant_id=tenant_id, grant_id=grant.id, **payload.model_dump()))
    audit(db, tenant_id, user, "GRANT_TRANCHE_ADDED", "Grant", grant.id, f"Tranche {payload.label} expected")
    db.commit()
    return detail(db, grant)


@router.post("/tranches/{tranche_id}/receive")
def receive_tranche(tranche_id: str, payload: TrancheReceipt, db: DB, tenant_id: Tenant, user: CurrentUser):
    tranche, grant = child(db, GrantTranche, tenant_id, tranche_id, "Tranche")
    if tranche.received_on:
        raise HTTPException(409, "This tranche is already recorded as received")
    if payload.received_on > date.today():
        raise HTTPException(422, "A tranche cannot be received in the future")
    account = account_for(db, grant, payload.bank_account_id)
    tranche.received_on, tranche.received_paise, tranche.recorded_by = payload.received_on, payload.received_paise, user.name
    tranche.bank_account_id = account.id if account else None
    if grant.is_foreign_contribution and (account is None or account.kind == "DOMESTIC"):
        owner = responsible(db, registration(db, tenant_id, grant.organization_id, "FCRA"))
        make_task(db, tenant_id, grant.organization_id, f"Check foreign grant tranche for {grant.title} received outside an FCRA account",
                  date.today(), owner, "CRITICAL")
    audit(db, tenant_id, user, "GRANT_TRANCHE_RECEIVED", "Grant", grant.id,
          f"Tranche {tranche.label} received: {payload.received_paise / 100:.2f} {grant.currency}")
    db.commit()
    return detail(db, grant)


# ---------- budget lines ----------

class BudgetLineInput(Strict):
    head: str = Field(min_length=2, max_length=120)
    budget_paise: int = AMOUNT
    is_admin_cost: bool = False


class BudgetLinePatch(Strict):
    head: str | None = Field(default=None, min_length=2, max_length=120)
    budget_paise: int | None = AMOUNT
    is_admin_cost: bool | None = None


@router.post("/{grant_id}/budget-lines", status_code=201)
def add_line(grant_id: str, payload: BudgetLineInput, db: DB, tenant_id: Tenant, user: CurrentUser):
    grant = grant_for(db, tenant_id, grant_id, write=True)
    db.add(GrantBudgetLine(tenant_id=tenant_id, grant_id=grant.id, **payload.model_dump()))
    audit(db, tenant_id, user, "GRANT_BUDGET_LINE_ADDED", "Grant", grant.id, f"Budget line {payload.head} added")
    db.commit()
    return detail(db, grant)


@router.patch("/budget-lines/{line_id}")
def update_line(line_id: str, payload: BudgetLinePatch, db: DB, tenant_id: Tenant, user: CurrentUser):
    line, grant = child(db, GrantBudgetLine, tenant_id, line_id, "Budget line")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(line, key, value)
    audit(db, tenant_id, user, "GRANT_BUDGET_LINE_UPDATED", "Grant", grant.id, f"Budget line {line.head} updated")
    db.commit()
    return detail(db, grant)


@router.delete("/budget-lines/{line_id}")
def delete_line(line_id: str, db: DB, tenant_id: Tenant, user: CurrentUser):
    line, grant = child(db, GrantBudgetLine, tenant_id, line_id, "Budget line")
    if db.scalar(select(GrantUtilisation.id).where(GrantUtilisation.budget_line_id == line.id).limit(1)):
        raise HTTPException(409, "This budget line has utilisation entries and cannot be deleted")
    audit(db, tenant_id, user, "GRANT_BUDGET_LINE_DELETED", "Grant", grant.id, f"Budget line {line.head} deleted")
    db.delete(line); db.commit()
    return detail(db, grant)


# ---------- utilisation ----------

class UtilisationInput(Strict):
    budget_line_id: str = Field(max_length=36)
    period_start: date
    period_end: date
    spent_paise: int = Field(gt=0, le=10_000_000_000_00)
    description: str = Field(default="", max_length=300)
    document_id: str | None = Field(default=None, max_length=36)


@router.post("/{grant_id}/utilisation", status_code=201)
def add_utilisation(grant_id: str, payload: UtilisationInput, db: DB, tenant_id: Tenant, user: CurrentUser):
    grant = grant_for(db, tenant_id, grant_id, write=True)
    if grant.status != "ACTIVE":
        raise HTTPException(409, "Utilisation can only be recorded on an active grant")
    line = db.get(GrantBudgetLine, payload.budget_line_id)
    if not line or line.grant_id != grant.id:
        raise HTTPException(404, "Budget line not found on this grant")
    if payload.period_end < payload.period_start or payload.period_start > date.today():
        raise HTTPException(422, "The period must end after it starts and cannot start in the future")
    check_document(db, tenant_id, grant.organization_id, payload.document_id)
    db.add(GrantUtilisation(tenant_id=tenant_id, grant_id=grant.id, entered_by=user.id, entered_by_name=user.name, **payload.model_dump()))
    audit(db, tenant_id, user, "GRANT_UTILISATION_RECORDED", "Grant", grant.id,
          f"Draft utilisation {payload.spent_paise / 100:.2f} on {line.head}")
    db.commit()
    return detail(db, grant)


@router.post("/utilisation/{entry_id}/confirm")
def confirm_utilisation(entry_id: str, db: DB, tenant_id: Tenant, user: CurrentUser):
    entry, grant = child(db, GrantUtilisation, tenant_id, entry_id, "Utilisation entry")
    admin = is_admin(db, tenant_id, user)
    if not admin and organization_access_role(db, tenant_id, grant.organization_id, user.id) != "MANAGER":
        raise HTTPException(403, "Confirming utilisation needs the organization manager role")
    if not admin and entry.entered_by == user.id:
        raise HTTPException(403, "A second person must confirm utilisation you recorded")
    if entry.status != "DRAFT":
        raise HTTPException(409, "Only draft utilisation can be confirmed")
    if not entry.document_id:
        raise HTTPException(422, "Attach evidence before confirming utilisation")
    entry.status, entry.confirmed_by, entry.confirmed_at = "CONFIRMED", user.name, utcnow()
    audit(db, tenant_id, user, "GRANT_UTILISATION_CONFIRMED", "Grant", grant.id, f"Utilisation of {entry.spent_paise / 100:.2f} confirmed")
    db.commit()
    return detail(db, grant)


@router.delete("/utilisation/{entry_id}")
def delete_utilisation(entry_id: str, db: DB, tenant_id: Tenant, user: CurrentUser):
    entry, grant = child(db, GrantUtilisation, tenant_id, entry_id, "Utilisation entry")
    if entry.status != "DRAFT":
        raise HTTPException(409, "Confirmed utilisation cannot be deleted")
    audit(db, tenant_id, user, "GRANT_UTILISATION_DELETED", "Grant", grant.id, f"Draft utilisation of {entry.spent_paise / 100:.2f} deleted")
    db.delete(entry); db.commit()
    return detail(db, grant)


# ---------- funder reports ----------

class ReportInput(Strict):
    kind: REPORT_KINDS
    title: str = Field(min_length=2, max_length=200)
    due_on: date


class ReportSubmit(Strict):
    submitted_on: date
    document_id: str = Field(max_length=36)


@router.post("/{grant_id}/reports", status_code=201)
def add_report(grant_id: str, payload: ReportInput, db: DB, tenant_id: Tenant, user: CurrentUser):
    grant = grant_for(db, tenant_id, grant_id, write=True)
    owner = db.get(User, user.id)
    task = make_task(db, tenant_id, grant.organization_id, f"Submit {payload.title} to {grant.funder_name}", payload.due_on, owner)
    db.add(GrantReport(tenant_id=tenant_id, grant_id=grant.id, task_id=task.id, **payload.model_dump()))
    audit(db, tenant_id, user, "GRANT_REPORT_SCHEDULED", "Grant", grant.id, f"{payload.title} due {payload.due_on.isoformat()}")
    db.commit()
    return detail(db, grant)


@router.post("/reports/{report_id}/submit")
def submit_report(report_id: str, payload: ReportSubmit, db: DB, tenant_id: Tenant, user: CurrentUser):
    report, grant = child(db, GrantReport, tenant_id, report_id, "Report")
    if report.status == "SUBMITTED":
        raise HTTPException(409, "This report is already submitted")
    if payload.submitted_on > date.today():
        raise HTTPException(422, "A report cannot be submitted in the future")
    check_document(db, tenant_id, grant.organization_id, payload.document_id)
    report.status, report.submitted_on, report.document_id, report.submitted_by = "SUBMITTED", payload.submitted_on, payload.document_id, user.name
    complete_task(db, report.task_id)
    audit(db, tenant_id, user, "GRANT_REPORT_SUBMITTED", "Grant", grant.id, f"{report.title} submitted")
    db.commit()
    return detail(db, grant)
