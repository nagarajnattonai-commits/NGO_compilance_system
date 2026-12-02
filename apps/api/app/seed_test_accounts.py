"""Development only: a test organization plus one sign-in for every kind of user.

    python -m app.seed_test_accounts --output ../../dev-test-accounts.txt

Creates (or refreshes) in the demo workspace:
  * "Setu Test Foundation" with profile, registrations, bank accounts, donors and
    donations in each state, an active grant with budget, tranches, spending and a
    pending funder report, and a CSR relationship with a project;
  * the demo workspace on the Enterprise plan, so every module can be tested;
  * accounts: workspace admin, platform operator, organization manager, contributor,
    viewer, consultant (several clients) and a CSR NGO-partner collaborator.

Passwords are generated on the first run and written to the output file only; rerun
with --reset-passwords to issue new ones. Refuses to run when APP_ENV=production.
"""
from __future__ import annotations

import argparse
import os
import secrets
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select

from .auth import hash_password
from .auth_models import AuthAccount
from .csr_models import CsrPartnerCollaborator, CsrPartnerRelationship, CsrProject
from .database import Base, SessionLocal, engine
from .donation_api import financial_year, set_identity
from .donation_models import Donation, DonationBankAccount, DonationReceipt, Donor
from .models import Membership, Organization, User, Workspace
from .organization_models import OrganizationRegistration
from .phase8_models import OrganizationAccess
from .seed import TENANT_ID, seed_demo_data

ORG_ID = "org-setu-test"
DOMAIN = "setu.test"
ACCOUNTS = [
    # key, name, workspace role, membership role, organization access role(s), notes
    ("admin", "Test Workspace Admin", "ADMIN", "TENANT_ADMIN", None, "Full workspace administrator: settings, team, imports, reveal PAN, reverse donations."),
    ("operator", "Test Platform Operator", "ADMIN", "TENANT_ADMIN", None, "Platform operator console at /admin/login (needs PLATFORM_ADMIN_EMAILS, set by start-setu.cmd)."),
    ("manager", "Test Organization Manager", "MEMBER", "ORGANIZATION_ADMIN", {ORG_ID: "MANAGER"}, "Manages Setu Test Foundation; can confirm donations recorded by others."),
    ("contributor", "Test Contributor", "MEMBER", "COMPLIANCE_OFFICER", {ORG_ID: "CONTRIBUTOR"}, "Records drafts, uploads evidence, works tasks; cannot confirm donations."),
    ("viewer", "Test Viewer", "VIEWER", "VIEWER", {ORG_ID: "VIEWER"}, "Read-only; donor contact details hidden."),
    ("consultant", "Test Consultant", "MEMBER", "CONSULTANT",
     {ORG_ID: "MANAGER", "org-aarohan": "MANAGER", "org-udaan": "CONTRIBUTOR"}, "Consultant portfolio across three client NGOs."),
    ("csr", "Test CSR Partner", "MEMBER", "VIEWER", {ORG_ID: "VIEWER"}, "NGO-partner collaborator on the CSR relationship for Setu Test Foundation."),
]


def refuse_production() -> None:
    if os.getenv("APP_ENV", "development") == "production":
        raise SystemExit("seed_test_accounts is for local development only and refuses to run in production")


def upsert_user(db, key: str, name: str, role: str, reset: bool) -> tuple[User, str | None]:
    email = f"{key}@{DOMAIN}"
    user = db.scalar(select(User).where(User.email == email))
    password = None
    if user is None:
        user = User(tenant_id=TENANT_ID, name=name, email=email, role=role, status="ACTIVE")
        db.add(user); db.flush()
        reset = True
    user.name, user.role, user.status, user.tenant_id = name, role, "ACTIVE", TENANT_ID
    if reset or not user.password_hash:
        password = "Setu-" + secrets.token_urlsafe(9) + "-2026"
        user.password_hash = hash_password(password)
    account = db.get(AuthAccount, user.id) or AuthAccount(user_id=user.id)
    account.verified, account.verification_required = True, False
    account.platform_access = key == "operator"
    account.organization_type = "TRUST"
    db.add(account)
    return user, password


def ensure_enterprise_plan(db) -> None:
    """Local testing covers every module, so the demo workspace runs on the Enterprise plan."""
    from .features import new_subscription
    from .models import Subscription
    current = db.scalar(select(Subscription).where(Subscription.tenant_id == TENANT_ID))
    target = new_subscription(TENANT_ID, "ENTERPRISE", date.today() + timedelta(days=365))
    if current is None:
        db.add(target)
    else:
        for field in ("plan_name", "status", "user_limit", "organization_limit", "integration_limit", "storage_limit_gb",
                      "period_start", "period_end", "cancel_at_period_end"):
            setattr(current, field, getattr(target, field))
    db.flush()


def ensure_organization(db) -> Organization:
    org = db.get(Organization, ORG_ID)
    if org is None:
        org = Organization(id=ORG_ID, tenant_id=TENANT_ID, name="Setu Test Foundation", legal_type="TRUST",
                           registration_number="TEST-TRUST-2020-001", city="Pune", pan="AAATS0000T", fcra_active=True)
        db.add(org); db.flush()
    today = date.today()
    for kind, status, number, expiry in (("80G", "ACTIVE", "AAATS0000TF20214", today + timedelta(days=700)),
                                         ("12A", "ACTIVE", "AAATS0000TE20214", today + timedelta(days=700)),
                                         ("FCRA", "ACTIVE", "083781234", today + timedelta(days=60)),
                                         ("CSR-1", "ACTIVE", "CSR00012345", None)):
        if not db.scalar(select(OrganizationRegistration.id).where(OrganizationRegistration.organization_id == ORG_ID,
                                                                 OrganizationRegistration.kind == kind)):
            db.add(OrganizationRegistration(tenant_id=TENANT_ID, organization_id=ORG_ID, kind=kind, status=status,
                                            number=number, expiry_date=expiry, issuing_authority="Test authority"))
    return org


def ensure_compliance_plan(db) -> None:
    """Generate the test organization's compliance calendar so every role has work to look at."""
    from .main import generate_compliance_plan
    from .models import Compliance
    if not db.scalar(select(Compliance.id).where(Compliance.organization_id == ORG_ID).limit(1)):
        generate_compliance_plan(db, TENANT_ID, db.get(Organization, ORG_ID))


def ensure_donations(db, admin: User, contributor: User) -> None:
    if db.scalar(select(Donor.id).where(Donor.organization_id == ORG_ID).limit(1)):
        return
    domestic = DonationBankAccount(tenant_id=TENANT_ID, organization_id=ORG_ID, label="Test HDFC savings", bank_name="HDFC Bank", last_four="1111")
    fcra = DonationBankAccount(tenant_id=TENANT_ID, organization_id=ORG_ID, label="Test FCRA designated", bank_name="SBI New Delhi Main",
                               last_four="2222", kind="FCRA_DESIGNATED")
    db.add_all([domestic, fcra]); db.flush()
    donors = []
    for name, kind, id_type, number, address, foreign in (
            ("Asha Test Donor", "INDIVIDUAL", "PAN", "ABCPT1234Q", "12 Test Road, Pune", False),
            ("Ravi Test Donor", "INDIVIDUAL", "NONE", "", "", False),
            ("Test Corp Pvt Ltd", "COMPANY", "PAN", "AABCT5678R", "Test Park, Bengaluru", False),
            ("Global Test Trust", "FOREIGN_SOURCE", "NONE", "", "London, UK", True)):
        donor = Donor(tenant_id=TENANT_ID, organization_id=ORG_ID, name=name, donor_type=kind, address=address,
                      email=name.split()[0].lower() + "@donor.test", is_foreign_source=foreign, created_by=admin.id)
        set_identity(db, donor, id_type, number)
        db.add(donor); db.flush(); donors.append(donor)
    today = date.today()
    entries = [  # donor, days ago, rupees, mode, account, status
        (donors[0], 40, 25000, "BANK_TRANSFER", domestic, "CONFIRMED"),
        (donors[2], 30, 150000, "BANK_TRANSFER", domestic, "CONFIRMED"),
        (donors[1], 20, 5000, "CASH", None, "CONFIRMED"),
        (donors[3], 10, 300000, "BANK_TRANSFER", fcra, "DRAFT"),
        (donors[0], 3, 2000, "UPI", domestic, "DRAFT"),
    ]
    sequence = 0
    for donor, days, rupees, mode, account, status in entries:
        received = today - timedelta(days=days)
        creator = contributor if status == "DRAFT" else admin
        row = Donation(tenant_id=TENANT_ID, organization_id=ORG_ID, donor_id=donor.id, received_on=received,
                       financial_year=financial_year(received), amount_paise=rupees * 100, mode=mode,
                       reference=f"TEST-{days:03d}", bank_account_id=account.id if account else None,
                       fcra_flag=donor.is_foreign_source or bool(account and account.kind != "DOMESTIC"), status=status,
                       created_by=creator.id, created_by_name=creator.name,
                       confirmed_by=admin.name if status == "CONFIRMED" else "")
        db.add(row); db.flush()
        if status == "CONFIRMED" and mode != "CASH":
            sequence += 1
            db.add(DonationReceipt(tenant_id=TENANT_ID, organization_id=ORG_ID, donation_id=row.id, financial_year=row.financial_year,
                                   sequence=sequence, receipt_number=f"RCPT/{row.financial_year}/{sequence:04d}",
                                   issued_on=received, issued_by=admin.name))


def ensure_grant(db, admin: User, contributor: User) -> None:
    from .grant_models import Grant, GrantBudgetLine, GrantReport, GrantTranche, GrantUtilisation
    from .models import Document, Task
    if db.scalar(select(Grant.id).where(Grant.organization_id == ORG_ID).limit(1)):
        return
    today = date.today()
    grant = Grant(tenant_id=TENANT_ID, organization_id=ORG_ID, title="Test School Kits Grant", funder_name="Test Foundation Trust",
                  funder_type="FOUNDATION", reference="TFT/2026/014", sanctioned_paise=5_00_000_00,
                  start_date=today - timedelta(days=120), end_date=today + timedelta(days=245), status="ACTIVE", created_by=admin.id)
    db.add(grant); db.flush()
    materials = GrantBudgetLine(tenant_id=TENANT_ID, grant_id=grant.id, head="School kits", budget_paise=3_50_000_00)
    staff = GrantBudgetLine(tenant_id=TENANT_ID, grant_id=grant.id, head="Programme staff", budget_paise=1_20_000_00)
    office = GrantBudgetLine(tenant_id=TENANT_ID, grant_id=grant.id, head="Office and travel", budget_paise=30_000_00, is_admin_cost=True)
    db.add_all([materials, staff, office]); db.flush()
    domestic = db.scalar(select(DonationBankAccount).where(DonationBankAccount.organization_id == ORG_ID, DonationBankAccount.kind == "DOMESTIC"))
    db.add_all([GrantTranche(tenant_id=TENANT_ID, grant_id=grant.id, label="First tranche", expected_on=today - timedelta(days=100),
                             expected_paise=2_50_000_00, received_on=today - timedelta(days=95), received_paise=2_50_000_00,
                             bank_account_id=domestic.id if domestic else None, recorded_by=admin.name),
                GrantTranche(tenant_id=TENANT_ID, grant_id=grant.id, label="Second tranche", expected_on=today + timedelta(days=60),
                             expected_paise=2_50_000_00, condition="After the mid-term utilisation certificate")])
    bill = Document(tenant_id=TENANT_ID, organization_id=ORG_ID, name="Test kits supplier invoice", category="Finance", uploaded_by=admin.name)
    db.add(bill); db.flush()
    db.add_all([GrantUtilisation(tenant_id=TENANT_ID, grant_id=grant.id, budget_line_id=materials.id, period_start=today - timedelta(days=90),
                                 period_end=today - timedelta(days=60), spent_paise=1_40_000_00, description="400 school kits",
                                 document_id=bill.id, status="CONFIRMED", entered_by=contributor.id, entered_by_name=contributor.name,
                                 confirmed_by=admin.name),
                GrantUtilisation(tenant_id=TENANT_ID, grant_id=grant.id, budget_line_id=staff.id, period_start=today - timedelta(days=60),
                                 period_end=today - timedelta(days=30), spent_paise=40_000_00, description="Field coordinator, two months",
                                 entered_by=contributor.id, entered_by_name=contributor.name)])
    due = today + timedelta(days=20)
    task = Task(tenant_id=TENANT_ID, organization_id=ORG_ID, title="Submit Mid-term utilisation certificate to Test Foundation Trust",
                due_at=due, priority="HIGH", assignee_name=admin.name, assignee_initials="TA", assignee_user_id=admin.id)
    db.add(task); db.flush()
    db.add(GrantReport(tenant_id=TENANT_ID, grant_id=grant.id, kind="UTILISATION_CERTIFICATE", title="Mid-term utilisation certificate",
                       due_on=due, task_id=task.id))


def ensure_csr(db, admin: User, csr_user: User) -> None:
    relationship = db.scalar(select(CsrPartnerRelationship).where(CsrPartnerRelationship.organization_id == ORG_ID))
    if relationship is None:
        relationship = CsrPartnerRelationship(tenant_id=TENANT_ID, organization_id=ORG_ID, status="ACTIVE", review_status="IN_PROGRESS",
                                              owner_user_id=admin.id, onboarding_date=date.today() - timedelta(days=90),
                                              shared_notes="Test CSR partnership for local testing.", collaboration_enabled=True,
                                              created_by=admin.id)
        db.add(relationship); db.flush()
        db.add(CsrProject(tenant_id=TENANT_ID, relationship_id=relationship.id, organization_id=ORG_ID, name="Test School Kits Project",
                          code="TEST-CSR-01", description="Sample CSR project for testing.", status="ACTIVE",
                          start_date=date.today() - timedelta(days=60), end_date=date.today() + timedelta(days=300), owner_user_id=admin.id,
                          shared_with_ngo=True, created_by=admin.id))
    if not db.scalar(select(CsrPartnerCollaborator.id).where(CsrPartnerCollaborator.relationship_id == relationship.id,
                                                            CsrPartnerCollaborator.user_id == csr_user.id)):
        db.add(CsrPartnerCollaborator(tenant_id=TENANT_ID, organization_id=ORG_ID, relationship_id=relationship.id,
                                      user_id=csr_user.id, invited_by=admin.id))


def run(output: Path, reset: bool) -> list[tuple[str, str, str | None, str]]:
    refuse_production()
    # Load every model the API registers so a brand-new database gets all its tables.
    from . import main  # noqa: F401
    Base.metadata.create_all(engine)
    from .migrate_phase28 import apply as phase28
    from .migrate_phase29 import apply as phase29
    from .migrate_phase31 import apply as phase31
    from .migrate_phase32 import apply as phase32
    phase28(engine); phase29(engine); phase31(engine); phase32(engine)
    with SessionLocal() as db:
        seed_demo_data(db)
        if not db.get(Workspace, TENANT_ID):
            db.add(Workspace(id=TENANT_ID, name="Setu demo workspace")); db.flush()
        ensure_enterprise_plan(db)
        ensure_organization(db)
        users, rows = {}, []
        for key, name, role, member_role, access, notes in ACCOUNTS:
            user, password = upsert_user(db, key, name, role, reset)
            users[key] = user
            membership = db.scalar(select(Membership).where(Membership.tenant_id == TENANT_ID, Membership.email == user.email))
            if membership is None:
                db.add(Membership(tenant_id=TENANT_ID, organization_id=ORG_ID if access else None, name=name, email=user.email,
                                  role=member_role, status="ACTIVE"))
            rows.append((key, user.email, password, notes))
        db.flush()
        for key, _, _, _, access, _ in ACCOUNTS:
            for organization_id, access_role in (access or {}).items():
                grant = db.scalar(select(OrganizationAccess).where(OrganizationAccess.organization_id == organization_id,
                                                                  OrganizationAccess.user_id == users[key].id))
                if grant is None:
                    db.add(OrganizationAccess(tenant_id=TENANT_ID, organization_id=organization_id, user_id=users[key].id,
                                              access_role=access_role, granted_by=users["admin"].id))
                else:
                    grant.access_role, grant.status = access_role, "ACTIVE"
        ensure_compliance_plan(db)
        ensure_donations(db, users["admin"], users["contributor"])
        ensure_csr(db, users["admin"], users["csr"])
        ensure_grant(db, users["admin"], users["contributor"])
        db.commit()
    write_output(output, rows)
    return rows


def write_output(output: Path, rows) -> None:
    previous = {}
    if output.exists():
        for line in output.read_text(encoding="utf-8").splitlines():
            parts = [part.strip() for part in line.split("|")]
            if len(parts) >= 3 and parts[1].endswith("@" + DOMAIN):
                previous[parts[1]] = parts[2]
    lines = ["Setu local test accounts (development only - never use these anywhere else)",
             "Workspace: demo workspace. Test organization: Setu Test Foundation.",
             "Sign in at http://localhost:3000/login (operator: http://localhost:3000/admin/login)", "",
             "account | email | password | what to test"]
    for key, email, password, notes in rows:
        lines.append(f"{key} | {email} | {password or previous.get(email, '(unchanged - rerun with --reset-passwords)')} | {notes}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", default="dev-test-accounts.txt")
    parser.add_argument("--reset-passwords", action="store_true")
    args = parser.parse_args()
    accounts = run(Path(args.output), args.reset_passwords)
    print(f"Seeded {len(accounts)} test accounts and Setu Test Foundation. Passwords: {Path(args.output).resolve()}")
