"""DONATIONS rows for the bulk import pipeline (phase20).

Imported donations are always drafts: the second-person confirmation in the donation
register still applies. Donors are matched by identity number (keyed hash), then by
name and email, otherwise created. Rows that repeat a donation already recorded
(same organization, date, amount and reference) are rejected so a file cannot be
imported twice by accident.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy import func, select

from .donation_api import (CASH_DEDUCTION_LIMIT_PAISE, apply_derived, ensure_enabled, flag_foreign_to_domestic,
                           normalized_identity, set_identity)
from .donation_models import Donation, DonationBankAccount, Donor
from .field_crypto import lookup_hash

REQUIRED = ("organization_id", "donor_name", "received_on", "amount", "mode")
OPTIONAL = ("donor_type", "donor_pan", "donor_aadhaar", "donor_address", "donor_email", "donor_phone",
            "donation_type", "currency", "purpose", "reference", "bank_account_label")
EXAMPLE = ("organization-id", "Asha Kulkarni", "2026-06-15", "25000", "BANK_TRANSFER")

MODES = {"cash": "CASH", "cheque": "CHEQUE", "check": "CHEQUE", "dd": "CHEQUE", "demand draft": "CHEQUE",
         "bank transfer": "BANK_TRANSFER", "bank_transfer": "BANK_TRANSFER", "neft": "BANK_TRANSFER", "rtgs": "BANK_TRANSFER",
         "imps": "BANK_TRANSFER", "online": "BANK_TRANSFER", "upi": "UPI", "card": "CARD", "credit card": "CARD",
         "debit card": "CARD", "in kind": "IN_KIND", "in_kind": "IN_KIND", "kind": "IN_KIND"}
DONOR_TYPES = {"INDIVIDUAL", "COMPANY", "TRUST", "FOREIGN_SOURCE", "ANONYMOUS", "OTHER"}
DONATION_TYPES = {"GENERAL", "CORPUS", "SPECIFIC_GRANT"}
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y")


def parse_date(value: str) -> date:
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    raise ValueError("Date must look like 2026-06-15 or 15/06/2026")


def parse_amount(value: str) -> int:
    cleaned = re.sub(r"(?i)^(rs\.?|inr|₹)\s*", "", value.strip()).replace(",", "").replace(" ", "")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError("Amount must be a number such as 25000 or 25,000.50") from None
    if amount <= 0 or amount.as_tuple().exponent < -2 or amount > Decimal("10000000000"):
        raise ValueError("Amount must be above zero with at most two decimal places")
    return int(amount * 100)


def identity_of(values: dict) -> tuple[str, str]:
    if values.get("donor_pan"):
        return "PAN", normalized_identity("PAN", values["donor_pan"])
    if values.get("donor_aadhaar"):
        return "AADHAAR", normalized_identity("AADHAAR", values["donor_aadhaar"])
    return "NONE", ""


def find_donor(db, tenant_id: str, organization_id: str, values: dict) -> Donor | None:
    id_type, number = identity_of(values)
    if number:
        found = db.scalar(select(Donor).where(Donor.tenant_id == tenant_id, Donor.organization_id == organization_id,
                                              Donor.id_lookup == lookup_hash(id_type + ":" + number)))
        if found:
            return found
    email = values.get("donor_email", "").lower()
    if email:
        return db.scalar(select(Donor).where(Donor.tenant_id == tenant_id, Donor.organization_id == organization_id,
                                             func.lower(Donor.name) == values["donor_name"].lower(), Donor.email == email))
    return None


def bank_account(db, tenant_id: str, organization_id: str, label: str) -> DonationBankAccount | None:
    if not label:
        return None
    account = db.scalar(select(DonationBankAccount).where(
        DonationBankAccount.tenant_id == tenant_id, DonationBankAccount.organization_id == organization_id,
        func.lower(DonationBankAccount.label) == label.lower(), DonationBankAccount.active.is_(True)))
    if not account:
        raise ValueError(f"No active bank account named '{label}' in this organization")
    return account


def normalized(values: dict) -> dict:
    """Parse and normalise a row; raises ValueError or HTTPException(422) with a readable message."""
    out = dict(values)
    out["received_on"] = parse_date(values["received_on"]).isoformat()
    if date.fromisoformat(out["received_on"]) > date.today():
        raise ValueError("A donation cannot be dated in the future")
    out["amount_paise"] = parse_amount(values["amount"])
    mode = MODES.get(values["mode"].strip().lower().replace("-", " "))
    if not mode:
        raise ValueError("Mode must be cash, cheque, bank transfer (NEFT/RTGS/IMPS), UPI, card or in kind")
    out["mode"] = mode
    out["donor_type"] = (values.get("donor_type") or "INDIVIDUAL").strip().upper().replace(" ", "_")
    if out["donor_type"] not in DONOR_TYPES:
        raise ValueError("Donor type must be individual, company, trust, foreign source, anonymous or other")
    out["donation_type"] = (values.get("donation_type") or "GENERAL").strip().upper().replace(" ", "_")
    if out["donation_type"] not in DONATION_TYPES:
        raise ValueError("Donation type must be general, corpus or specific grant")
    out["currency"] = (values.get("currency") or "INR").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", out["currency"]):
        raise ValueError("Currency must be a three-letter code such as INR or USD")
    if len(values["donor_name"].strip()) < 2:
        raise ValueError("Donor name is too short")
    for field, limit in (("donor_name", 200), ("donor_address", 500), ("donor_email", 200), ("donor_phone", 30),
                         ("purpose", 300), ("reference", 120), ("bank_account_label", 120)):
        if len(values.get(field, "")) > limit:
            raise ValueError(f"{field} is longer than {limit} characters")
    identity_of(values)  # validates PAN / Aadhaar format
    return out


def validate_row(db, tenant_id: str, values: dict, errors: list, warnings: list, organizations_by_id: dict, seen: set) -> None:
    """Appends findings for one row in place and normalises its values."""
    organization_id = values.get("organization_id", "")
    if organization_id not in organizations_by_id:
        errors.append({"field": "organization_id", "message": "Organization is not available in the authorized workspace scope"})
        return
    try:
        clean = normalized(values)
        account = bank_account(db, tenant_id, organization_id, values.get("bank_account_label", ""))
    except HTTPException as error:
        errors.append({"field": "row", "message": str(error.detail)})
        return
    except ValueError as error:
        errors.append({"field": "row", "message": str(error)})
        return
    values.update({key: str(value) for key, value in clean.items()})
    donor = find_donor(db, tenant_id, organization_id, clean)
    warnings.append({"field": "donor", "message": f"Matches existing donor {donor.name}" if donor else "A new donor will be created"})
    reference = clean.get("reference", "")
    if reference:
        key = (organization_id, clean["received_on"], clean["amount_paise"], reference.lower())
        if key in seen:
            errors.append({"field": "reference", "message": "The same donation appears twice in this file"})
        seen.add(key)
        if db.scalar(select(Donation.id).where(
                Donation.tenant_id == tenant_id, Donation.organization_id == organization_id,
                Donation.received_on == date.fromisoformat(clean["received_on"]), Donation.amount_paise == clean["amount_paise"],
                func.lower(Donation.reference) == reference.lower(), Donation.status != "REVERSED").limit(1)):
            errors.append({"field": "reference", "message": "This donation is already recorded"})
    else:
        warnings.append({"field": "reference", "message": "No reference: repeated imports of this row cannot be detected"})
    if clean["mode"] == "CASH" and clean["amount_paise"] > CASH_DEDUCTION_LIMIT_PAISE:
        warnings.append({"field": "amount", "message": "Cash above the 80G deduction limit (pending CA review)"})
    if (clean["donor_type"] == "FOREIGN_SOURCE" or clean["currency"] != "INR") and (account is None or account.kind == "DOMESTIC"):
        warnings.append({"field": "bank_account_label", "message": "Foreign source received in a domestic or unrecorded account"})


def apply_row(db, tenant_id: str, actor, values: dict, authorized_organization_ids: set[str]) -> tuple[str, str]:
    organization_id = values["organization_id"]
    if organization_id not in authorized_organization_ids:
        raise ValueError("Organization is no longer available in the authorized workspace scope")
    clean = normalized(values)
    account = bank_account(db, tenant_id, organization_id, values.get("bank_account_label", ""))
    donor = find_donor(db, tenant_id, organization_id, clean)
    if donor is None:
        donor = Donor(tenant_id=tenant_id, organization_id=organization_id, name=clean["donor_name"].strip(),
                      donor_type=clean["donor_type"], address=clean.get("donor_address", ""),
                      email=clean.get("donor_email", "").lower(), phone=clean.get("donor_phone", ""),
                      is_foreign_source=clean["donor_type"] == "FOREIGN_SOURCE", created_by=actor.id)
        id_type, number = identity_of(clean)
        set_identity(db, donor, id_type, number)
        db.add(donor); db.flush()
    donation = Donation(tenant_id=tenant_id, organization_id=organization_id, donor_id=donor.id,
                        received_on=date.fromisoformat(clean["received_on"]), amount_paise=int(clean["amount_paise"]),
                        currency=clean["currency"], mode=clean["mode"], donation_type=clean["donation_type"],
                        purpose=clean.get("purpose", ""), reference=clean.get("reference", ""),
                        bank_account_id=account.id if account else None, created_by=actor.id, created_by_name=actor.name)
    apply_derived(donation, donor, account)
    db.add(donation); db.flush()
    flag_foreign_to_domestic(db, donation, donor, account, actor)
    return "CREATED", donation.id
