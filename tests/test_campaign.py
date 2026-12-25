from __future__ import annotations

import sqlite3

import pytest

from modules.campaign_manager import CampaignManager
from database.db import Database


def test_campaign_records_valid_duplicate_and_invalid_recipients(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com",
        "Hiring outreach",
        "Hello",
        "Same body\nSecond paragraph.",
        ["a@example.com", "A@EXAMPLE.COM", "bad-address"],
        1,
        20,
    )
    campaign = database.get_campaign("sender@example.com", campaign_id)
    recipients = database.list_recipients("sender@example.com", campaign_id)
    assert campaign["status"] == "draft"
    assert campaign["body"] == "Same body\nSecond paragraph."
    assert [row["status"] for row in recipients] == ["pending", "skipped", "skipped"]
    assert database.campaign_summary("sender@example.com", campaign_id) == {"pending": 1, "skipped": 2}
    assert database.get_campaign("other@example.com", campaign_id) is None


def test_campaign_requires_content_and_recipients(database):
    manager = CampaignManager(database)
    with pytest.raises(ValueError, match="required"):
        manager.create_campaign("sender@example.com", "", "subject", "body", [], 0, 10)
    with pytest.raises(ValueError, match="valid, unique"):
        manager.create_campaign(
            "sender@example.com", "Campaign", "subject", "body", ["bad-address"], 0, 10
        )


def test_recovery_marks_interrupted_send_uncertain_and_pauses_campaign(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com"], 0, 10
    )
    recipient_id = database.list_recipients("sender@example.com", campaign_id)[0]["id"]
    with database.transaction() as connection:
        connection.execute("UPDATE campaigns SET status='processing' WHERE id=?", (campaign_id,))
        connection.execute("UPDATE campaign_recipients SET status='sending' WHERE id=?", (recipient_id,))
    manager.recover_interrupted()
    assert database.get_campaign("sender@example.com", campaign_id)["status"] == "paused"
    row = database.list_recipients("sender@example.com", campaign_id)[0]
    assert row["status"] == "unknown"
    with pytest.raises(ValueError, match="Reconcile"):
        manager.retry_reconciled_unknown("sender@example.com", campaign_id, recipient_id)


def test_disconnect_preserves_data_and_reconnect_restores_access(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com"], 0, 10
    )
    database.save_contacts("sender@example.com", ["contact@example.com"])
    database.save_template("sender@example.com", "Template", "Subject", "Body")

    database.disconnect_account("sender@example.com")
    database = Database(database.path)

    assert database.list_accounts() == []
    assert database.get_account("sender@example.com") is None
    assert database.get_campaign("sender@example.com", campaign_id)["status"] == "draft"
    assert database.list_contacts("sender@example.com") == ["contact@example.com"]
    assert len(database.list_templates("sender@example.com")) == 1

    database.save_account("sender@example.com", "new-encrypted-credentials")
    assert [row["email"] for row in database.list_accounts()] == ["sender@example.com"]
    assert database.get_campaign("sender@example.com", campaign_id)["status"] == "draft"


def test_templates_persist_campaign_resume_and_delay_settings(database):
    resume_id = database.add_resume(
        "sender@example.com",
        display_name="Candidate.pdf",
        original_filename="Candidate.pdf",
        stored_filename="candidate.pdf",
        mime_type="application/pdf",
        file_size=100,
    )

    database.save_template(
        "sender@example.com",
        "Engineer outreach",
        "Application",
        "Hello",
        resume_id=resume_id,
        resume_used="Candidate.pdf",
        delay_seconds=4.5,
    )

    template = database.list_templates("sender@example.com")[0]
    assert template["name"] == "Engineer outreach"
    assert template["subject"] == "Application"
    assert template["body"] == "Hello"
    assert template["resume_id"] == resume_id
    assert template["resume_used"] == "Candidate.pdf"
    assert template["delay_seconds"] == 4.5


def test_existing_template_rows_survive_settings_column_migration(tmp_path):
    path = tmp_path / "existing.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE templates (
                id TEXT PRIMARY KEY,
                owner_email TEXT NOT NULL,
                name TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "INSERT INTO templates VALUES (?, ?, ?, ?, ?, ?)",
            ("existing-id", "sender@example.com", "Old template", "Subject", "Body", "2025-01-01"),
        )

    database = Database(path)
    template = database.list_templates("sender@example.com")[0]

    assert template["id"] == "existing-id"
    assert template["name"] == "Old template"
    assert template["resume_id"] is None
    assert template["resume_used"] == ""
    assert template["delay_seconds"] is None


def test_existing_database_migrates_connected_accounts_in_place(tmp_path):
    path = tmp_path / "existing.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE connected_accounts (
                email TEXT PRIMARY KEY COLLATE NOCASE,
                encrypted_credentials TEXT NOT NULL,
                connected_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO connected_accounts
            VALUES ('sender@example.com', 'encrypted', '2025-01-01', '2025-01-01')
            """
        )

    database = Database(path)

    assert [row["email"] for row in database.list_accounts()] == ["sender@example.com"]
    assert database.get_account("sender@example.com")["encrypted_credentials"] == "encrypted"
