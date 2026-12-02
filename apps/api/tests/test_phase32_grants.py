"""Phase 32: grant register (phase B of the NGO operations design)."""
from contextlib import ExitStack
from datetime import date, timedelta
from uuid import uuid4

from sqlalchemy import create_engine, inspect, select

from app.database import SessionLocal
from app.migrate_phase32 import apply as migrate
from app.models import AuditEvent, Document, Task
from test_phase19_portfolio import grant as grant_access, portfolio_client

ORG = "org-aarohan"
TODAY = date.today()


def ok(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


def evidence(organization=ORG) -> str:
    document_id = "doc-grant-" + uuid4().hex[:8]
    with SessionLocal() as db:
        db.add(Document(id=document_id, tenant_id="tenant-demo", organization_id=organization, name="Grant evidence",
                        category="Finance", uploaded_by="Tester"))
        db.commit()
    return document_id


def new_grant(client, **values):
    body = {"organization_id": ORG, "title": "School kits " + uuid4().hex[:6], "funder_name": "Sample Foundation",
            "sanctioned_paise": 10_00_000_00, "start_date": (TODAY - timedelta(days=90)).isoformat(),
            "end_date": (TODAY + timedelta(days=270)).isoformat(), **values}
    return ok(client.post("/api/v1/grants", json=body), 201)


def test_grant_lifecycle_budget_utilisation_reports_and_close():
    with ExitStack() as stack:
        admin, _ = stack.enter_context(portfolio_client("ADMIN"))
        recorder, recorder_user = stack.enter_context(portfolio_client("MEMBER"))
        manager, manager_user = stack.enter_context(portfolio_client("MEMBER"))
        viewer, viewer_user = stack.enter_context(portfolio_client("VIEWER"))
        with SessionLocal() as db:
            grant_access(db, recorder_user, ORG, "CONTRIBUTOR")
            grant_access(db, manager_user, ORG, "MANAGER")
            grant_access(db, viewer_user, ORG, "VIEWER")
            db.commit()
        g = new_grant(recorder)
        gid = g["id"]
        assert g["status"] == "PROPOSED" and g["totals"]["received_paise"] == 0
        assert viewer.post("/api/v1/grants", json={"organization_id": ORG, "title": "No", "funder_name": "No", "sanctioned_paise": 1}).status_code == 403
        assert admin.post("/api/v1/grants", json={"organization_id": ORG, "title": "Bad dates", "funder_name": "Funder", "sanctioned_paise": 1,
                                                  "start_date": "2026-05-01", "end_date": "2026-04-01"}).status_code == 422
        assert recorder.post(f"/api/v1/grants/{gid}/status", json={"status": "ACTIVE"}).status_code == 409  # must be sanctioned first
        ok(recorder.post(f"/api/v1/grants/{gid}/status", json={"status": "SANCTIONED"}))
        assert recorder.post(f"/api/v1/grants/{gid}/status", json={"status": "ACTIVE"}).status_code == 422  # no budget lines
        detail = ok(recorder.post(f"/api/v1/grants/{gid}/budget-lines", json={"head": "Materials", "budget_paise": 6_00_000_00}), 201)
        ok(recorder.post(f"/api/v1/grants/{gid}/budget-lines", json={"head": "Administration", "budget_paise": 1_00_000_00, "is_admin_cost": True}), 201)
        detail = ok(recorder.post(f"/api/v1/grants/{gid}/status", json={"status": "ACTIVE"}))
        materials = next(l for l in detail["budget_lines"] if l["head"] == "Materials")["id"]

        detail = ok(recorder.post(f"/api/v1/grants/{gid}/tranches", json={"label": "First tranche", "expected_paise": 5_00_000_00,
                                                                          "expected_on": TODAY.isoformat()}), 201)
        tranche = detail["tranches"][0]["id"]
        detail = ok(recorder.post(f"/api/v1/grants/tranches/{tranche}/receive", json={"received_on": TODAY.isoformat(), "received_paise": 5_00_000_00}))
        assert detail["totals"]["received_paise"] == 5_00_000_00
        assert recorder.post(f"/api/v1/grants/tranches/{tranche}/receive", json={"received_on": TODAY.isoformat(), "received_paise": 1}).status_code == 409

        spend = {"budget_line_id": materials, "period_start": (TODAY - timedelta(days=30)).isoformat(), "period_end": TODAY.isoformat(),
                 "spent_paise": 2_00_000_00, "description": "Notebooks"}
        detail = ok(recorder.post(f"/api/v1/grants/{gid}/utilisation", json=spend), 201)
        entry = detail["utilisation"][0]["id"]
        assert manager.post(f"/api/v1/grants/utilisation/{entry}/confirm").status_code == 422  # no evidence yet
        ok(recorder.delete(f"/api/v1/grants/utilisation/{entry}"))
        detail = ok(recorder.post(f"/api/v1/grants/{gid}/utilisation", json={**spend, "document_id": evidence()}), 201)
        entry = detail["utilisation"][0]["id"]
        assert recorder.post(f"/api/v1/grants/utilisation/{entry}/confirm").status_code == 403  # contributor, own entry
        detail = ok(manager.post(f"/api/v1/grants/utilisation/{entry}/confirm"))
        assert detail["totals"]["spent_paise"] == 2_00_000_00 and detail["totals"]["unspent_paise"] == 3_00_000_00
        assert recorder.delete(f"/api/v1/grants/utilisation/{entry}").status_code == 409
        assert recorder.delete(f"/api/v1/grants/budget-lines/{materials}").status_code == 409

        detail = ok(recorder.post(f"/api/v1/grants/{gid}/reports", json={"kind": "UTILISATION_CERTIFICATE", "title": "Q1 utilisation certificate",
                                                                         "due_on": (TODAY - timedelta(days=1)).isoformat()}), 201)
        assert "REPORT_OVERDUE" in detail["warnings"] and detail["totals"]["reports_overdue"] == 1
        report = detail["reports"][0]["id"]
        with SessionLocal() as db:
            task = db.scalar(select(Task).where(Task.title == "Submit Q1 utilisation certificate to Sample Foundation"))
            assert task and task.status != "DONE"
        assert manager.post(f"/api/v1/grants/{gid}/status", json={"status": "CLOSED", "note": "Unspent balance returned"}).status_code == 422
        ok(recorder.post(f"/api/v1/grants/reports/{report}/submit", json={"submitted_on": TODAY.isoformat(), "document_id": evidence()}))
        with SessionLocal() as db:
            assert db.get(Task, task.id).status == "DONE"
        assert recorder.post(f"/api/v1/grants/{gid}/status", json={"status": "CLOSED", "note": "Unspent balance returned"}).status_code == 403
        assert manager.post(f"/api/v1/grants/{gid}/status", json={"status": "CLOSED"}).status_code == 422  # unspent needs a note
        closed = ok(manager.post(f"/api/v1/grants/{gid}/status", json={"status": "CLOSED", "note": "Unspent balance returned to funder"}))
        assert closed["status"] == "CLOSED"
        assert recorder.post(f"/api/v1/grants/{gid}/budget-lines", json={"head": "Late", "budget_paise": 1}).status_code == 409
        assert viewer.get(f"/api/v1/grants/{gid}").status_code == 200
        listed = ok(viewer.get("/api/v1/grants", params={"organization_id": ORG, "status": "CLOSED"}))
        assert gid in [row["id"] for row in listed]
        with SessionLocal() as db:
            actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.entity_id == gid)).all())
        assert {"GRANT_CREATED", "GRANT_STATUS_CHANGED", "GRANT_TRANCHE_RECEIVED", "GRANT_UTILISATION_CONFIRMED",
                "GRANT_REPORT_SUBMITTED"} <= actions


def test_foreign_grant_warnings_fcra_summary_and_scope():
    with ExitStack() as stack:
        admin, _ = stack.enter_context(portfolio_client("ADMIN"))
        outsider, outsider_user = stack.enter_context(portfolio_client("MEMBER"))
        with SessionLocal() as db:
            grant_access(db, outsider_user, "org-udaan", "MANAGER")  # access to another organization only
            db.commit()
        domestic = ok(admin.post("/api/v1/donations/bank-accounts", json={"organization_id": ORG, "label": "Grant domestic " + uuid4().hex[:4]}), 201)
        g = new_grant(admin, funder_type="FOREIGN", sanctioned_paise=1_00_000_00)
        assert g["is_foreign_contribution"] is True
        gid = g["id"]
        ok(admin.post(f"/api/v1/grants/{gid}/status", json={"status": "SANCTIONED"}))
        ok(admin.post(f"/api/v1/grants/{gid}/budget-lines", json={"head": "Programme", "budget_paise": 50_000_00}), 201)
        lines = ok(admin.post(f"/api/v1/grants/{gid}/budget-lines", json={"head": "Office", "budget_paise": 10_000_00, "is_admin_cost": True}), 201)
        ok(admin.post(f"/api/v1/grants/{gid}/status", json={"status": "ACTIVE"}))
        office = next(l for l in lines["budget_lines"] if l["head"] == "Office")["id"]
        tranche = ok(admin.post(f"/api/v1/grants/{gid}/tranches", json={"label": "Advance", "expected_paise": 1_20_000_00}), 201)["tranches"][0]["id"]
        detail = ok(admin.post(f"/api/v1/grants/tranches/{tranche}/receive",
                               json={"received_on": TODAY.isoformat(), "received_paise": 1_20_000_00, "bank_account_id": domestic["id"]}))
        assert {"FOREIGN_TO_DOMESTIC_ACCOUNT", "RECEIVED_ABOVE_SANCTIONED"} <= set(detail["warnings"])
        with SessionLocal() as db:
            assert db.scalar(select(Task).where(Task.title.contains(g["title"]), Task.priority == "CRITICAL"))
        entry = ok(admin.post(f"/api/v1/grants/{gid}/utilisation", json={"budget_line_id": office, "period_start": TODAY.isoformat(),
                                                                         "period_end": TODAY.isoformat(), "spent_paise": 20_000_00,
                                                                         "document_id": evidence()}), 201)["utilisation"][0]["id"]
        detail = ok(admin.post(f"/api/v1/grants/utilisation/{entry}/confirm"))  # admins may confirm their own
        assert {"ADMIN_COST_ABOVE_LIMIT", "LINE_OVERSPENT"} <= set(detail["warnings"])
        year = f"{TODAY.year if TODAY.month >= 4 else TODAY.year - 1}-{(TODAY.year + (1 if TODAY.month >= 4 else 0)) % 100:02d}"
        summary = ok(admin.get("/api/v1/grants/fcra-summary", params={"organization_id": ORG, "financial_year": year}))
        assert summary["received_paise"] >= 1_20_000_00 and summary["utilised_paise"] >= 20_000_00
        assert summary["rules_status"] == "PENDING_CA_REVIEW"
        assert outsider.get(f"/api/v1/grants/{gid}").status_code == 403
        assert outsider.get("/api/v1/grants", params={"organization_id": ORG}).status_code == 403


def test_migration_is_additive_and_idempotent(tmp_path):
    old = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with old.begin() as connection:
        for table in ("organizations", "documents", "donation_bank_accounts"):
            connection.exec_driver_sql(f"CREATE TABLE {table} (id VARCHAR(36) PRIMARY KEY)")
    assert migrate(old) == migrate(old)
    assert {"grants", "grant_tranches", "grant_budget_lines", "grant_utilisation", "grant_reports"} <= set(inspect(old).get_table_names())
