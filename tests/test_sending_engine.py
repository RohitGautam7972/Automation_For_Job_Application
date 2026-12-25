from __future__ import annotations

import threading
import time
from datetime import datetime
from unittest.mock import patch

import pytest

from modules.campaign_manager import CampaignManager
from modules.gmail_sender import EmailAttachment, GmailApiError
from modules.resume_storage import resume_directory
from modules.sending_engine import SendingEngine


class RecordingSender:
    def __init__(self):
        self.sent = []

    def send(self, recipient, subject, body, message_id):
        self.sent.append((recipient, subject, body, message_id))
        return f"gmail-{len(self.sent)}"

    def message_exists(self, message_id):
        return False

    def find_message_id(self, message_id):
        return None


def test_sends_separate_identical_messages_and_tracks_result(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com",
        "Campaign",
        "Identical subject",
        "First paragraph.\n\nSecond paragraph.",
        ["a@example.com", "b@example.com"],
        0,
        10,
    )
    sender = RecordingSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    manager.start_or_resume("sender@example.com", campaign_id)
    engine._run("sender@example.com", campaign_id)
    assert [item[:3] for item in sender.sent] == [
        ("a@example.com", "Identical subject", "First paragraph.\n\nSecond paragraph."),
        ("b@example.com", "Identical subject", "First paragraph.\n\nSecond paragraph."),
    ]
    assert sender.sent[0][3] != sender.sent[1][3]
    assert [row["status"] for row in database.list_recipients("sender@example.com", campaign_id)] == [
        "sent",
        "sent",
    ]
    assert database.get_campaign("sender@example.com", campaign_id)["status"] == "completed"
    applications = database.list_applications("sender@example.com")
    assert len(applications) == 2
    assert {row["email_status"] for row in applications} == {"SUBMITTED"}
    assert {row["status"] for row in applications} == {"Submitted"}


def test_campaign_attaches_the_selected_resume_to_each_message(database, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    owner = "sender@example.com"
    resume_id = database.add_resume(
        owner,
        display_name="Candidate.pdf",
        original_filename="Candidate.pdf",
        stored_filename="candidate.pdf",
        mime_type="application/pdf",
        file_size=12,
        is_primary=True,
    )
    directory = resume_directory(owner)
    directory.mkdir(parents=True)
    resume_content = b"%PDF-1.7 resume"
    (directory / "candidate.pdf").write_bytes(resume_content)

    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        owner,
        "Campaign",
        "Subject",
        "Body",
        ["a@example.com", "b@example.com"],
        0,
        10,
        resume_id=resume_id,
    )

    class AttachmentRecordingSender(RecordingSender):
        def __init__(self):
            super().__init__()
            self.attachments: list[EmailAttachment | None] = []

        def send(self, recipient, subject, body, message_id, attachment=None):
            self.attachments.append(attachment)
            return super().send(recipient, subject, body, message_id)

    sender = AttachmentRecordingSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    manager.start_or_resume(owner, campaign_id)
    engine._run(owner, campaign_id)

    assert sender.attachments == [
        EmailAttachment("Candidate.pdf", resume_content),
        EmailAttachment("Candidate.pdf", resume_content),
    ]
    assert database.get_campaign(owner, campaign_id)["status"] == "completed"
    assert {row["resume_id"] for row in database.list_applications(owner)} == {resume_id}


def test_uncertain_send_is_not_resent_automatically(database):
    class UncertainSender(RecordingSender):
        def send(self, recipient, subject, body, message_id):
            super().send(recipient, subject, body, message_id)
            raise GmailApiError("connection lost", uncertain=True)

    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com"], 0, 10
    )
    sender = UncertainSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    manager.start_or_resume("sender@example.com", campaign_id)
    engine._run("sender@example.com", campaign_id)
    assert len(sender.sent) == 1
    assert database.list_recipients("sender@example.com", campaign_id)[0]["status"] == "unknown"
    assert database.list_applications("sender@example.com")[0]["email_status"] == "UNCERTAIN"


def test_rate_limit_with_failed_reconciliation_is_not_retried(database):
    class ReconciliationFailureSender(RecordingSender):
        def send(self, recipient, subject, body, message_id):
            self.sent.append((recipient, subject, body, message_id))
            raise GmailApiError("rate limited", 429, retryable=True)

        def find_message_id(self, message_id):
            raise GmailApiError("Gmail lookup failed", 503, retryable=True)

    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com"], 0, 10
    )
    sender = ReconciliationFailureSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    manager.start_or_resume("sender@example.com", campaign_id)
    engine._run("sender@example.com", campaign_id)

    recipient = database.list_recipients("sender@example.com", campaign_id)[0]
    assert len(sender.sent) == 1
    assert recipient["status"] == "unknown"


def test_recipient_attempt_can_only_be_claimed_once(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com"], 0, 10
    )
    recipient_id = database.list_recipients("sender@example.com", campaign_id)[0]["id"]

    assert manager.begin_attempt("sender@example.com", campaign_id, recipient_id) == 1
    with pytest.raises(ValueError, match="no longer pending"):
        manager.begin_attempt("sender@example.com", campaign_id, recipient_id)


def test_rate_limit_retries_only_after_gmail_search_confirms_no_match(database):
    class RateLimitedSender(RecordingSender):
        def send(self, recipient, subject, body, message_id):
            self.sent.append((recipient, subject, body, message_id))
            if len(self.sent) == 1:
                raise GmailApiError("rate limited", 429, retryable=True)
            return "gmail-ok"

    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com"], 0, 10
    )
    sender = RateLimitedSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    manager.start_or_resume("sender@example.com", campaign_id)
    with patch("modules.sending_engine.time.sleep"):
        engine._run("sender@example.com", campaign_id)
    assert len(sender.sent) == 2
    assert database.list_recipients("sender@example.com", campaign_id)[0]["status"] == "sent"


def test_campaign_can_pause_resume_and_serializes_owner_campaigns(database):
    manager = CampaignManager(database)
    first_id = manager.create_campaign(
        "sender@example.com", "First", "Subject", "Body", ["a@example.com", "b@example.com"], 0, 10
    )
    second_id = manager.create_campaign(
        "sender@example.com", "Second", "Subject", "Body", ["c@example.com"], 0, 10
    )
    started = threading.Event()
    release = threading.Event()

    class BlockingSender(RecordingSender):
        def send(self, recipient, subject, body, message_id):
            if not started.is_set():
                started.set()
                assert release.wait(5)
            return super().send(recipient, subject, body, message_id)

    sender = BlockingSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    engine.start("sender@example.com", first_id)
    assert started.wait(5)
    engine.pause("sender@example.com", first_id)
    release.set()
    deadline = time.monotonic() + 5
    while (
        database.get_campaign("sender@example.com", first_id)["status"] != "paused"
        or any(
            row["status"] == "sending"
            for row in database.list_recipients("sender@example.com", first_id)
        )
    ):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert database.campaign_summary("sender@example.com", first_id) == {"pending": 1, "sent": 1}
    with pytest.raises(ValueError, match="active campaign"):
        engine.start("sender@example.com", second_id)

    engine.start("sender@example.com", first_id)
    deadline = time.monotonic() + 5
    while database.get_campaign("sender@example.com", first_id)["status"] != "completed":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert database.campaign_summary("sender@example.com", first_id)["sent"] == 2


def test_stop_finishes_current_attempt_without_starting_next(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com", "b@example.com"], 0, 10
    )
    started = threading.Event()
    release = threading.Event()

    class BlockingSender(RecordingSender):
        def send(self, recipient, subject, body, message_id):
            started.set()
            assert release.wait(5)
            return super().send(recipient, subject, body, message_id)

    sender = BlockingSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    engine.start("sender@example.com", campaign_id)
    assert started.wait(5)
    engine.stop("sender@example.com", campaign_id)
    release.set()
    deadline = time.monotonic() + 5
    while any(row["status"] == "sending" for row in database.list_recipients("sender@example.com", campaign_id)):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert database.get_campaign("sender@example.com", campaign_id)["status"] == "stopped"
    assert [row["status"] for row in database.list_recipients("sender@example.com", campaign_id)] == [
        "sent",
        "pending",
    ]


def test_configured_delay_is_applied_between_messages(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["a@example.com", "b@example.com"], 0.1, 10
    )
    sender = RecordingSender()
    engine = SendingEngine(database, manager, lambda _: sender)
    manager.start_or_resume("sender@example.com", campaign_id)
    engine._run("sender@example.com", campaign_id)
    recipients = database.list_recipients("sender@example.com", campaign_id)
    assert len(sender.sent) == 2, dict(database.get_campaign("sender@example.com", campaign_id))
    assert all(row["last_attempt_at"] for row in recipients), [dict(row) for row in recipients]
    attempt_times = [
        datetime.fromisoformat(row["last_attempt_at"])
        for row in recipients
    ]
    assert len(attempt_times) == 2
    assert (attempt_times[1] - attempt_times[0]).total_seconds() >= 0.08
    assert sender.sent[0][0] == "a@example.com"
    assert sender.sent[1][0] == "b@example.com"
