from __future__ import annotations

import base64
import json
import mimetypes
import time
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
from typing import Protocol

import requests

from database.db import Database
from modules.security import CredentialCipher

GMAIL_API = "https://gmail.googleapis.com/gmail/v1"


@dataclass(frozen=True)
class EmailAttachment:
    filename: str
    content: bytes


class MessageSender(Protocol):
    def send(
        self,
        recipient: str,
        subject: str,
        body: str,
        message_id: str,
        attachment: EmailAttachment | None = None,
    ) -> str: ...

    def message_exists(self, message_id: str) -> bool: ...

    def find_message_id(self, message_id: str) -> str | None: ...


class GmailApiError(RuntimeError):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        *,
        retryable: bool = False,
        uncertain: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.uncertain = uncertain


class GmailSender:
    def __init__(
        self,
        database: Database,
        cipher: CredentialCipher,
        owner_email: str,
        session: requests.Session | None = None,
    ):
        self.database = database
        self.cipher = cipher
        self.owner_email = owner_email
        self.session = session or requests.Session()

    def _credentials(self) -> dict[str, object]:
        account = self.database.get_account(self.owner_email)
        if account is None:
            raise GmailApiError("The Gmail account is no longer connected.")
        try:
            credentials = json.loads(self.cipher.decrypt(account["encrypted_credentials"]))
        except (ValueError, json.JSONDecodeError) as error:
            raise GmailApiError("Saved Gmail credentials could not be decrypted.") from error
        if not isinstance(credentials, dict):
            raise GmailApiError("Saved Gmail credentials have an invalid format.")
        return credentials

    def _save_credentials(self, credentials: dict[str, object]) -> None:
        self.database.update_credentials(
            self.owner_email,
            self.cipher.encrypt(json.dumps(credentials, separators=(",", ":"))),
        )

    def _refresh(self, credentials: dict[str, object]) -> dict[str, object]:
        refresh_token = credentials.get("refresh_token")
        if not isinstance(refresh_token, str) or not refresh_token:
            raise GmailApiError("Gmail authorization expired. Disconnect and reconnect the account.")
        try:
            response = self.session.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
                timeout=20,
            )
        except requests.RequestException as error:
            raise GmailApiError("Could not refresh Gmail authorization.", uncertain=True) from error
        if response.status_code != 200:
            raise GmailApiError(f"Gmail token refresh failed (HTTP {response.status_code}).")
        try:
            updated = response.json()
        except requests.JSONDecodeError as error:
            raise GmailApiError("Google returned an invalid token refresh response.") from error
        if not isinstance(updated, dict) or not isinstance(updated.get("access_token"), str):
            raise GmailApiError("Google did not return a refreshed access token.")
        credentials.update(updated)
        credentials["refresh_token"] = refresh_token
        credentials["expires_at"] = int(time.time()) + int(updated.get("expires_in", 3600))
        self._save_credentials(credentials)
        return credentials

    @property
    def _client_id(self) -> str:
        from config.settings import Settings

        return Settings.from_env().google_client_id

    @property
    def _client_secret(self) -> str:
        from config.settings import Settings

        return Settings.from_env().google_client_secret

    def _access_token(self, force_refresh: bool = False) -> str:
        credentials = self._credentials()
        token = credentials.get("access_token")
        expiry = int(credentials.get("expires_at", 0))
        if force_refresh or not isinstance(token, str) or expiry <= int(time.time()) + 60:
            credentials = self._refresh(credentials)
        refreshed_token = credentials.get("access_token")
        if not isinstance(refreshed_token, str):
            raise GmailApiError("Gmail authorization has no access token.")
        return refreshed_token

    def _request(self, method: str, url: str, **kwargs: object) -> requests.Response:
        headers = dict(kwargs.pop("headers", {}))
        headers["Authorization"] = f"Bearer {self._access_token()}"
        try:
            response = self.session.request(method, url, headers=headers, timeout=30, **kwargs)
        except requests.RequestException as error:
            raise GmailApiError(
                "The Gmail request outcome is unknown because the connection was interrupted.",
                retryable=True,
                uncertain=True,
            ) from error
        if response.status_code == 401:
            headers["Authorization"] = f"Bearer {self._access_token(force_refresh=True)}"
            try:
                response = self.session.request(method, url, headers=headers, timeout=30, **kwargs)
            except requests.RequestException as error:
                raise GmailApiError(
                    "The Gmail request outcome is unknown because the connection was interrupted.",
                    retryable=True,
                    uncertain=True,
                ) from error
        if response.status_code >= 400:
            if response.status_code == 429:
                raise GmailApiError("Gmail rate limit reached.", response.status_code, retryable=True)
            if response.status_code >= 500:
                raise GmailApiError(
                    f"Gmail service error (HTTP {response.status_code}).",
                    response.status_code,
                    retryable=True,
                    uncertain=True,
                )
            raise GmailApiError(_request_error_message(response), response.status_code)
        return response

    def send(
        self,
        recipient: str,
        subject: str,
        body: str,
        message_id: str,
        attachment: EmailAttachment | None = None,
    ) -> str:
        message = EmailMessage(policy=SMTP)
        message["From"] = self.owner_email
        message["To"] = recipient
        message["Subject"] = subject
        message["Message-ID"] = message_id
        message.set_content(body, charset="utf-8")
        if attachment is not None:
            if (
                not attachment.filename
                or "/" in attachment.filename
                or "\\" in attachment.filename
                or any(ord(character) < 32 for character in attachment.filename)
            ):
                raise ValueError("The resume attachment has an invalid filename.")
            content_type = mimetypes.guess_type(attachment.filename)[0] or "application/octet-stream"
            maintype, subtype = content_type.split("/", 1)
            message.add_attachment(
                attachment.content,
                maintype=maintype,
                subtype=subtype,
                filename=attachment.filename,
            )
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("=")
        response = self._request(
            "POST",
            f"{GMAIL_API}/users/me/messages/send",
            json={"raw": raw},
        )
        try:
            payload = response.json()
        except requests.JSONDecodeError as error:
            raise GmailApiError("Gmail returned an invalid send response.", uncertain=True) from error
        gmail_id = payload.get("id") if isinstance(payload, dict) else None
        if not isinstance(gmail_id, str) or not gmail_id:
            raise GmailApiError("Gmail accepted no identifiable message response.", uncertain=True)
        return gmail_id

    def message_exists(self, message_id: str) -> bool:
        return self.find_message_id(message_id) is not None

    def find_message_id(self, message_id: str) -> str | None:
        with self.database.session() as connection:
            row = connection.execute(
                """
                SELECT r.last_attempt_at
                FROM campaign_recipients r
                JOIN campaigns c ON c.id = r.campaign_id
                WHERE r.gmail_message_id = ? AND c.owner_email = ?
                LIMIT 1
                """,
                (message_id, self.owner_email),
            ).fetchone()
        if row is None or not row["last_attempt_at"]:
            raise GmailApiError("Could not find the send attempt for reconciliation.")
        try:
            cutoff_ms = int(datetime.fromisoformat(row["last_attempt_at"]).timestamp() * 1000)
        except ValueError as error:
            raise GmailApiError("The send attempt timestamp is invalid.") from error

        page_token: str | None = None
        while True:
            params: dict[str, object] = {"labelIds": "SENT", "maxResults": 100}
            if page_token:
                params["pageToken"] = page_token
            response = self._request("GET", f"{GMAIL_API}/users/me/messages", params=params)
            payload = _response_json(response, "reconciliation")
            messages = payload.get("messages", [])
            if not isinstance(messages, list):
                raise GmailApiError("Gmail returned an invalid reconciliation result.", uncertain=True)
            for item in messages:
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    raise GmailApiError("Gmail returned a message without an identifier.", uncertain=True)
                gmail_id = item["id"]
                metadata_response = self._request(
                    "GET",
                    f"{GMAIL_API}/users/me/messages/{gmail_id}",
                    params={"format": "metadata", "metadataHeaders": "Message-ID"},
                )
                metadata = _response_json(metadata_response, "message metadata")
                internal_date = metadata.get("internalDate")
                if not isinstance(internal_date, str) or not internal_date.isdigit():
                    raise GmailApiError("Gmail returned a message without a valid date.", uncertain=True)
                if int(internal_date) < cutoff_ms:
                    return None
                payload_data = metadata.get("payload", {})
                headers = payload_data.get("headers", []) if isinstance(payload_data, dict) else []
                if not isinstance(headers, list):
                    raise GmailApiError("Gmail returned invalid message headers.", uncertain=True)
                for header in headers:
                    if (
                        isinstance(header, dict)
                        and str(header.get("name", "")).lower() == "message-id"
                        and str(header.get("value", "")).strip() == message_id
                    ):
                        return gmail_id
            page_token = payload.get("nextPageToken")
            if not isinstance(page_token, str) or not page_token:
                return None


def revoke_token(token: str) -> None:
    try:
        response = requests.post(
            "https://oauth2.googleapis.com/revoke",
            params={"token": token},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=20,
        )
    except requests.RequestException as error:
        raise GmailApiError("Could not contact Google to revoke the token.") from error
    if response.status_code not in (200, 400):
        raise GmailApiError(f"Google token revocation failed (HTTP {response.status_code}).")


def _response_json(response: requests.Response, operation: str) -> dict[str, object]:
    try:
        payload = response.json()
    except requests.JSONDecodeError as error:
        raise GmailApiError(f"Gmail returned an invalid {operation} response.", uncertain=True) from error
    if not isinstance(payload, dict):
        raise GmailApiError(f"Gmail returned invalid {operation} data.", uncertain=True)
    return payload


def _request_error_message(response: requests.Response) -> str:
    """Translate Google's structured API errors into an actionable message."""
    try:
        payload = response.json()
    except requests.JSONDecodeError:
        payload = {}

    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return f"Gmail rejected the request (HTTP {response.status_code})."

    reason = ""
    errors = error.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        reason = str(errors[0].get("reason") or "")
    detail = str(error.get("message") or "").strip()

    if reason == "accessNotConfigured":
        return "Gmail API is not enabled for this Google Cloud project. Enable it in Google Cloud Console and reconnect Gmail."
    if reason in {"insufficientPermissions", "forbidden"}:
        return (
            "Gmail authorization does not include the permission required to send mail. "
            "Disconnect this account, revoke MailPilot in Google Account security, and reconnect it."
        )
    if reason in {"dailyLimitExceeded", "userRateLimitExceeded"}:
        return "Gmail sending quota has been exceeded. Wait and try again, or check Google Cloud quotas."
    if detail:
        return f"Gmail rejected the request (HTTP {response.status_code}): {detail}"
    return f"Gmail rejected the request (HTTP {response.status_code})."
