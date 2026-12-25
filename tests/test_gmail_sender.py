from __future__ import annotations

import base64
import json
import time
from email import message_from_bytes
from email.policy import default

from cryptography.fernet import Fernet

from modules.gmail_sender import EmailAttachment, GmailSender, _request_error_message
from modules.security import CredentialCipher


class FakeResponse:
    status_code = 200

    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload=None, responses=None):
        self.payload = payload or {"id": "gmail-message-id"}
        self.responses = responses or []
        self.calls = []

    def request(self, method, url, headers, timeout, **kwargs):
        self.calls.append((method, url, headers, kwargs))
        return FakeResponse(self.responses.pop(0) if self.responses else self.payload)

    def post(self, url, data, timeout):
        self.calls.append(("POST", url, {}, {"data": data}))
        return FakeResponse({"access_token": "refreshed", "expires_in": 3600})


def test_gmail_api_send_uses_individual_address_and_exact_body(database):
    cipher = CredentialCipher(Fernet.generate_key().decode())
    database.update_credentials(
        "sender@example.com",
        cipher.encrypt(json.dumps({"access_token": "access", "expires_at": int(time.time()) + 3600})),
    )
    session = FakeSession()
    sender = GmailSender(database, cipher, "sender@example.com", session)
    assert sender.send("recipient@example.com", "Exact subject", "Paragraph one.\n\nParagraph two.", "<unique@id>") == "gmail-message-id"

    method, url, headers, request_data = session.calls[0]
    assert method == "POST"
    assert url.endswith("/users/me/messages/send")
    assert headers["Authorization"] == "Bearer access"
    raw = request_data["json"]["raw"]
    decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    message = message_from_bytes(decoded, policy=default)
    assert message["From"] == "sender@example.com"
    assert message["To"] == "recipient@example.com"
    assert message["Subject"] == "Exact subject"
    assert message["Message-ID"] == "<unique@id>"
    assert message.get_content().replace("\r\n", "\n") == "Paragraph one.\n\nParagraph two.\n"


def test_gmail_api_send_attaches_resume(database):
    cipher = CredentialCipher(Fernet.generate_key().decode())
    database.update_credentials(
        "sender@example.com",
        cipher.encrypt(json.dumps({"access_token": "access", "expires_at": int(time.time()) + 3600})),
    )
    session = FakeSession()
    sender = GmailSender(database, cipher, "sender@example.com", session)
    resume_content = b"%PDF-1.7 sample resume"

    sender.send(
        "recipient@example.com",
        "Subject",
        "Please find my resume attached.",
        "<attachment@example>",
        attachment=EmailAttachment("Resume.pdf", resume_content),
    )

    raw = session.calls[0][3]["json"]["raw"]
    decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    message = message_from_bytes(decoded, policy=default)
    attachments = list(message.iter_attachments())
    assert message.is_multipart()
    assert message.get_body(preferencelist=("plain",)).get_content().startswith(
        "Please find my resume attached."
    )
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "Resume.pdf"
    assert attachments[0].get_content_type() == "application/pdf"
    assert attachments[0].get_payload(decode=True) == resume_content


def test_gmail_token_refresh_is_saved_encrypted(database):
    cipher = CredentialCipher(Fernet.generate_key().decode())
    database.update_credentials(
        "sender@example.com",
        cipher.encrypt(json.dumps({"access_token": "old", "refresh_token": "refresh", "expires_at": 0})),
    )
    session = FakeSession()
    sender = GmailSender(database, cipher, "sender@example.com", session)
    sender.send("recipient@example.com", "Subject", "Body", "<id@example>")
    credentials = json.loads(cipher.decrypt(database.get_account("sender@example.com")["encrypted_credentials"]))
    assert credentials["access_token"] == "refreshed"
    assert credentials["refresh_token"] == "refresh"
    assert session.calls[0][0] == "POST"


def test_gmail_reconciliation_returns_gmail_message_id(database):
    cipher = CredentialCipher(Fernet.generate_key().decode())
    database.update_credentials(
        "sender@example.com",
        cipher.encrypt(json.dumps({"access_token": "access", "expires_at": int(time.time()) + 3600})),
    )
    from modules.campaign_manager import CampaignManager

    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com", "Campaign", "Subject", "Body", ["recipient@example.com"], 0, 10
    )
    recipient = database.list_recipients("sender@example.com", campaign_id)[0]
    recipient_id = recipient["id"]
    rfc_message_id = recipient["gmail_message_id"]
    manager.begin_attempt("sender@example.com", campaign_id, recipient_id)
    session = FakeSession(
        responses=[
            {"messages": [{"id": "gmail-id"}]},
            {
                "internalDate": str(int(time.time() * 1000)),
                "payload": {"headers": [{"name": "Message-ID", "value": rfc_message_id}]},
            },
        ]
    )
    sender = GmailSender(database, cipher, "sender@example.com", session)
    assert sender.find_message_id(rfc_message_id) == "gmail-id"
    assert session.calls[0][3]["params"]["labelIds"] == "SENT"
    assert session.calls[1][3]["params"]["format"] == "metadata"
    assert session.calls[1][3]["params"]["metadataHeaders"] == "Message-ID"


def test_gmail_api_error_explains_disabled_api():
    response = FakeResponse(
        {
            "error": {
                "message": "Gmail API has not been used in project 123 before or it is disabled.",
                "errors": [{"reason": "accessNotConfigured"}],
            }
        },
        status_code=403,
    )

    assert "Gmail API is not enabled" in _request_error_message(response)


def test_gmail_api_error_explains_missing_permission():
    response = FakeResponse(
        {"error": {"errors": [{"reason": "insufficientPermissions"}]}},
        status_code=403,
    )

    assert "does not include the permission" in _request_error_message(response)
