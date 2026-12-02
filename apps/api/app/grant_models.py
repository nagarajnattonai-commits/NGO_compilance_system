"""Phase B grant register: grants, tranches, budget lines, utilisation and funder reports.

Amounts are integers in paise. Confirmed utilisation is locked; funder report
deadlines become tasks so reminders and owners work as for other deadlines.
"""
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .models import uid, utcnow


class Grant(Base):
    __tablename__ = "grants"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    funder_name: Mapped[str] = mapped_column(String(200))
    funder_type: Mapped[str] = mapped_column(String(20), default="FOUNDATION")
    reference: Mapped[str] = mapped_column(String(120), default="")
    csr_project_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    agreement_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    sanctioned_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_foreign_contribution: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="PROPOSED")  # PROPOSED | SANCTIONED | ACTIVE | CLOSED | CANCELLED
    closing_note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GrantTranche(Base):
    __tablename__ = "grant_tranches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey("grants.id"), index=True)
    label: Mapped[str] = mapped_column(String(120))
    expected_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    condition: Mapped[str] = mapped_column(String(300), default="")
    received_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    received_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    bank_account_id: Mapped[str | None] = mapped_column(ForeignKey("donation_bank_accounts.id"), nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(120), default="")


class GrantBudgetLine(Base):
    __tablename__ = "grant_budget_lines"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey("grants.id"), index=True)
    head: Mapped[str] = mapped_column(String(120))
    budget_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    is_admin_cost: Mapped[bool] = mapped_column(Boolean, default=False)


class GrantUtilisation(Base):
    __tablename__ = "grant_utilisation"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey("grants.id"), index=True)
    budget_line_id: Mapped[str] = mapped_column(ForeignKey("grant_budget_lines.id"), index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    spent_paise: Mapped[int] = mapped_column(BigInteger)
    description: Mapped[str] = mapped_column(String(300), default="")
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")  # DRAFT | CONFIRMED
    entered_by: Mapped[str] = mapped_column(String(36))
    entered_by_name: Mapped[str] = mapped_column(String(120), default="")
    confirmed_by: Mapped[str] = mapped_column(String(120), default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GrantReport(Base):
    __tablename__ = "grant_reports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    grant_id: Mapped[str] = mapped_column(ForeignKey("grants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(28))  # NARRATIVE | FINANCIAL | UTILISATION_CERTIFICATE
    title: Mapped[str] = mapped_column(String(200))
    due_on: Mapped[date] = mapped_column(Date)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")  # PENDING | SUBMITTED
    submitted_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"), nullable=True)
    submitted_by: Mapped[str] = mapped_column(String(120), default="")
