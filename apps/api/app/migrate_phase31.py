"""Additive Phase 31 migration: track when a donation receipt was emailed to the donor.

Adds three columns to donation_receipts. Safe to run more than once.
Run explicitly in production after a backup: python -m app.migrate_phase31 --apply
"""
import argparse

from sqlalchemy import inspect, text

from .database import engine
from .integration_models import IntegrationSchemaVersion

VERSION = "20261128_donation_receipt_email_v1"


def apply(target=engine):
    inspector = inspect(target)
    if not inspector.has_table("donation_receipts"):
        raise RuntimeError("Apply migrate_phase29 first: donation_receipts is missing")
    existing = {column["name"] for column in inspector.get_columns("donation_receipts")}
    timestamp = "TIMESTAMP WITH TIME ZONE" if target.dialect.name == "postgresql" else "DATETIME"
    columns = {"emailed_to": "VARCHAR(200) NOT NULL DEFAULT ''", "emailed_at": f"{timestamp} NULL",
               "email_count": "INTEGER NOT NULL DEFAULT 0"}
    with target.begin() as connection:
        for name, definition in columns.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE donation_receipts ADD COLUMN {name} {definition}"))
        IntegrationSchemaVersion.__table__.create(connection, checkfirst=True)
        ledger = IntegrationSchemaVersion.__table__
        if not connection.execute(ledger.select().where(ledger.c.version == VERSION)).first():
            connection.execute(ledger.insert().values(version=VERSION))
    return VERSION


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    print(apply() if parser.parse_args().apply else VERSION + " - additive; run --apply after backup review")
