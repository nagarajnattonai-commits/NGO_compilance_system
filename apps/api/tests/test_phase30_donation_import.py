"""Donation rows in the bulk import pipeline: dry run, drafts only, donor matching, duplicate protection."""
from uuid import uuid4

from sqlalchemy import select

from app.database import SessionLocal
from app.donation_import import parse_amount, parse_date
from app.donation_models import Donation, DonationBankAccount, Donor
from test_phase20_imports import import_client, upload, validate

ORG = "org-aarohan"
HEADER = "organization_id,donor_name,received_on,amount,mode,donor_pan,donor_address,donor_email,reference,bank_account_label,currency,donor_type\n"


def confirm(client, dry_run):
    body = dry_run.json()
    return client.post(f"/api/v1/imports/{body['id']}/confirm", json={"expected_revision": body["revision"], "confirmation": "CONFIRM IMPORT"})


def test_amount_and_date_parsing():
    assert parse_amount("25,000.50") == 2_500_050 and parse_amount("₹ 1,000") == 100_000 and parse_amount("Rs. 99") == 9_900
    assert str(parse_date("15/06/2025")) == "2025-06-15" and str(parse_date("2025-06-15")) == "2025-06-15"
    for bad in ("0", "-5", "12.345", "abc"):
        try:
            parse_amount(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_donation_import_dry_run_then_creates_drafts_matches_donors_and_blocks_repeats():
    with import_client() as (client, actor):
        with SessionLocal() as db:
            db.add(DonationBankAccount(tenant_id="tenant-demo", organization_id=ORG, label="Import FCRA", kind="FCRA_DESIGNATED"))
            db.commit()
        tag = uuid4().hex[:6]
        pan = "AAIPI" + str(1000 + int(uuid4().int % 8999)) + "K"
        rows = [
            f"{ORG},Import Donor {tag},15/06/2025,\"25,000\",NEFT,{pan},Pune,donor{tag}@example.org,UTR-{tag}-1,,INR,individual",
            f"{ORG},Import Donor {tag},2025-07-01,5000,cash,{pan},Pune,donor{tag}@example.org,,,INR,individual",
            f"{ORG},Overseas {tag},2025-07-02,100,bank transfer,,London,,UTR-{tag}-3,Import FCRA,USD,foreign source",
        ]
        created = upload(client, (HEADER + "\n".join(rows) + "\n").encode(), import_type="DONATIONS", filename="donations.csv")
        assert created.status_code == 201, created.text
        dry_run = validate(client, created)
        assert dry_run.status_code == 200 and dry_run.json()["status"] == "READY", dry_run.text
        messages = [w["message"] for row in dry_run.json()["rows"] for w in row["warnings"]]
        assert any("80G deduction limit" in m for m in messages) and any("No reference" in m for m in messages)
        with SessionLocal() as db:
            assert not db.scalar(select(Donation.id).where(Donation.reference == f"UTR-{tag}-1"))
        result = confirm(client, dry_run)
        assert result.status_code == 200 and result.json()["created"] == 3, result.text
        with SessionLocal() as db:
            imported = db.scalars(select(Donation).where(Donation.donor_id.in_(select(Donor.id).where(Donor.name.like(f"%{tag}"))))).all()
            assert len(imported) == 3 and {row.status for row in imported} == {"DRAFT"}
            assert {row.amount_paise for row in imported} == {2_500_000, 500_000, 10_000}
            donors = db.scalars(select(Donor).where(Donor.name.like(f"%{tag}"))).all()
            assert len(donors) == 2  # the two rows for the same PAN share one donor
            assert all(pan not in donor.id_cipher for donor in donors)
            overseas = next(row for row in imported if row.currency == "USD")
            assert overseas.fcra_flag is True and overseas.financial_year == "2025-26"

        repeat = upload(client, (HEADER + rows[0] + "\n" + rows[0].replace("UTR-", "UTRX-") + "\n" + rows[0].replace("UTR-", "UTRX-") + "\n").encode(),
                        import_type="DONATIONS", filename="donations-again.csv")
        assert repeat.status_code == 201, repeat.text
        checked = validate(client, repeat).json()
        assert checked["status"] == "VALIDATION_FAILED"
        errors = [e["message"] for row in checked["rows"] for e in row["errors"]]
        assert "This donation is already recorded" in errors and "The same donation appears twice in this file" in errors


def test_donation_import_rejects_bad_rows_and_unknown_accounts():
    with import_client() as (client, _):
        rows = [
            f"{ORG},Bad Date,31/31/2025,100,cash,,,,R1,,INR,individual",
            f"{ORG},Bad Mode,2025-06-01,100,barter,,,,R2,,INR,individual",
            f"{ORG},Bad PAN,2025-06-01,100,cash,12345,,,R3,,INR,individual",
            f"{ORG},No Account,2025-06-01,100,cash,,,,R4,Missing account,INR,individual",
            f"org-missing,Wrong Org,2025-06-01,100,cash,,,,R5,,INR,individual",
            f"{ORG},Future,2099-01-01,100,cash,,,,R6,,INR,individual",
        ]
        created = upload(client, (HEADER + "\n".join(rows) + "\n").encode(), import_type="DONATIONS", filename="bad-donations.csv")
        checked = validate(client, created).json()
        assert checked["invalid_rows"] == 6 and checked["status"] == "VALIDATION_FAILED"
        template = client.get("/api/v1/imports/templates/DONATIONS")
        assert template.status_code == 200 and template.text.startswith("organization_id,donor_name,received_on,amount,mode")
