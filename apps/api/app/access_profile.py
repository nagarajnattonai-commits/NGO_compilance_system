"""Who the signed-in user is in this workspace, so the interface can show only what they can use.

This is presentation data. Every route still enforces its own permissions; hiding a
menu never grants or removes access.
"""
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import CurrentUser, get_db, tenant_context
from .csr_models import CsrPartnerCollaborator
from .models import Membership, Organization
from .organization_access import accessible_organization_ids, organization_access_role, workspace_role

DB = Annotated[Session, Depends(get_db)]
Tenant = Annotated[str, Depends(tenant_context)]
router = APIRouter(prefix="/api/v1/me", tags=["Access profile"])

PERSONAS = ("ADMIN", "CONSULTANT", "MANAGER", "CONTRIBUTOR", "VIEWER", "CSR_PARTNER", "STAFF")


def access_profile(db, tenant_id: str, user) -> dict:
    role = workspace_role(db, tenant_id, user.id) or "VIEWER"
    allowed = accessible_organization_ids(db, tenant_id, user.id)
    org_ids = allowed if allowed is not None else set(db.scalars(select(Organization.id).where(
        Organization.tenant_id == tenant_id, Organization.status != "ARCHIVED")).all())
    organization_roles = {org_id: organization_access_role(db, tenant_id, org_id, user.id) for org_id in sorted(org_ids)}
    organization_roles = {key: value for key, value in organization_roles.items() if value}
    csr_partner_orgs = sorted(set(db.scalars(select(CsrPartnerCollaborator.organization_id).where(
        CsrPartnerCollaborator.tenant_id == tenant_id, CsrPartnerCollaborator.user_id == user.id,
        CsrPartnerCollaborator.active.is_(True))).all()))
    membership_role = db.scalar(select(Membership.role).where(
        Membership.tenant_id == tenant_id, Membership.email == user.email, Membership.status != "INACTIVE").limit(1)) or ""
    roles = set(organization_roles.values())
    if role == "ADMIN":
        persona = "ADMIN"
    elif csr_partner_orgs and not (roles & {"MANAGER", "CONTRIBUTOR"}):
        persona = "CSR_PARTNER"
    elif role == "VIEWER":
        persona = "VIEWER"
    elif allowed is None:
        persona = "STAFF"  # workspace without organization grants: historical workspace-wide member access
    elif membership_role == "CONSULTANT" or len(organization_roles) > 1:
        persona = "CONSULTANT"
    elif "MANAGER" in roles:
        persona = "MANAGER"
    elif "CONTRIBUTOR" in roles:
        persona = "CONTRIBUTOR"
    else:
        persona = "VIEWER"
    return {"persona": persona, "workspace_role": role, "membership_role": membership_role,
            "organization_roles": organization_roles, "csr_partner_organizations": csr_partner_orgs,
            "can_write": persona in {"ADMIN", "CONSULTANT", "MANAGER", "CONTRIBUTOR", "STAFF"}}


@router.get("/access")
def my_access(db: DB, tenant_id: Tenant, user: CurrentUser):
    return access_profile(db, tenant_id, user)
