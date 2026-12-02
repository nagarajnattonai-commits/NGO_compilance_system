"""The development test-account seed: every account can sign in with the right reach, and production is refused."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.seed_test_accounts import ACCOUNTS, ORG_ID, run

HEADERS = {"X-Setu-Request": "1"}


def credentials(path: Path) -> dict[str, str]:
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = [part.strip() for part in line.split("|")]
        if len(parts) == 4 and parts[1].endswith("@setu.test"):
            rows[parts[0]] = (parts[1], parts[2])
    return rows


def test_seed_creates_every_account_type_and_test_organization(tmp_path, monkeypatch):
    monkeypatch.setenv("PLATFORM_ADMIN_EMAILS", "operator@setu.test")
    output = tmp_path / "accounts.txt"
    run(output, reset=False)
    accounts = credentials(output)
    assert set(accounts) == {key for key, *_ in ACCOUNTS}
    run(output, reset=False)  # idempotent; keeps existing passwords in the file
    assert credentials(output) == accounts
    with TestClient(app) as client:
        for key, (email, password) in accounts.items():
            client.cookies.clear()
            response = client.post("/api/v1/auth/login", headers=HEADERS, json={"email": email, "password": password})
            assert response.status_code == 200, (key, response.text)
            profile = client.get("/api/v1/me/access")
            assert profile.status_code == 200, profile.text
            expected = {"admin": "ADMIN", "operator": "ADMIN", "manager": "MANAGER", "contributor": "CONTRIBUTOR",
                        "viewer": "VIEWER", "consultant": "CONSULTANT", "csr": "CSR_PARTNER"}[key]
            assert profile.json()["persona"] == expected, (key, profile.json())
            donations = client.get("/api/v1/donations", params={"organization_id": ORG_ID})
            assert donations.status_code == 200, (key, donations.text)
            assert {row["status"] for row in donations.json()} >= {"DRAFT", "CONFIRMED"}
            compliances = client.get("/api/v1/compliances")
            assert compliances.status_code == 200 and any(row["organization_id"] == ORG_ID for row in compliances.json()), key
            grants = client.get("/api/v1/grants", params={"organization_id": ORG_ID})
            assert grants.status_code == 200 and grants.json()[0]["totals"]["spent_paise"] == 1_40_000_00, (key, grants.text)
            if key == "viewer":
                assert client.post("/api/v1/donations/donors", headers=HEADERS, json={"organization_id": ORG_ID, "name": "Nope"}).status_code == 403
            if key == "csr":
                partners = client.get("/api/v1/csr/partners")
                assert partners.status_code == 200, partners.text
                body = partners.json()
                items = body if isinstance(body, list) else body.get("items", body.get("partners", []))
                assert [item["organization_id"] for item in items] == [ORG_ID]
            if key == "operator":
                client.cookies.clear()
                assert client.post("/api/v1/admin/auth/login", headers=HEADERS, json={"email": email, "password": password}).status_code == 200
            if key == "consultant":
                assert client.get("/api/v1/donations", params={"organization_id": "org-aarohan"}).status_code == 200
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(SystemExit):
        run(output, reset=False)


def test_seed_runs_on_a_brand_new_database_in_a_fresh_process(tmp_path):
    """First run on a new computer: the seed runs before the API ever started, so it must create every table itself."""
    import os
    import subprocess
    import sys

    database = tmp_path / "fresh.db"
    output = tmp_path / "accounts.txt"
    environment = {**os.environ, "APP_ENV": "development", "DATABASE_URL": f"sqlite:///{database}",
                   "PLATFORM_ADMIN_EMAILS": "operator@setu.test"}
    result = subprocess.run([sys.executable, "-m", "app.seed_test_accounts", "--output", str(output)],
                            cwd=Path(__file__).resolve().parents[1], env=environment, capture_output=True, text=True, timeout=240)
    assert result.returncode == 0, result.stderr[-2000:]
    assert set(credentials(output)) == {key for key, *_ in ACCOUNTS}
