from __future__ import annotations

import json
from dataclasses import dataclass

import streamlit as st

from config.settings import Settings
from database.db import Database
from modules.campaign_manager import CampaignManager
from modules.gmail_sender import GmailSender
from modules.security import CredentialCipher
from modules.sending_engine import SendingEngine


@dataclass
class Runtime:
    settings: Settings
    database: Database
    manager: CampaignManager
    cipher: CredentialCipher | None
    engine: SendingEngine
    cipher_error: str | None


@st.cache_resource
def get_runtime() -> Runtime:
    settings = Settings.from_env()
    database = Database(
        settings.database_url or settings.database_path,
        initialize=not bool(settings.database_url),
    )
    manager = CampaignManager(database)
    cipher: CredentialCipher | None = None
    cipher_error = None
    if settings.credential_encryption_key:
        try:
            cipher = CredentialCipher(settings.credential_encryption_key)
        except ValueError as error:
            cipher_error = str(error)
    else:
        cipher_error = "CREDENTIAL_ENCRYPTION_KEY is not configured."
    manager.recover_interrupted()

    def sender_factory(owner_email: str) -> GmailSender:
        if cipher is None:
            raise ValueError("Configure a valid credential encryption key before sending.")
        return GmailSender(database, cipher, owner_email)

    engine = SendingEngine(database, manager, sender_factory)
    return Runtime(settings, database, manager, cipher, engine, cipher_error)


def active_owner(runtime: Runtime) -> str | None:
    identity = st.session_state.get("authenticated_user_email")
    if not isinstance(identity, str) or not identity:
        return None
    if not runtime.database.account_is_connected(identity):
        st.session_state.pop("authenticated_user_email", None)
        return None
    return identity


def profile_owner() -> str | None:
    identity = st.session_state.get("authenticated_profile_owner")
    if not isinstance(identity, str) or not identity:
        identity = st.session_state.get("authenticated_user_email")
    if not isinstance(identity, str) or not identity:
        return None
    return identity


def page_header(title: str, description: str) -> None:
    st.title(title)
    st.caption(description)


def navigate_to(page: str) -> None:
    st.session_state["page_navigation"] = page


def clear_contact_session(owner_email: str) -> None:
    prefixes = (
        f"contacts_working_{owner_email}",
        f"contacts_uploader_version_{owner_email}",
        f"contacts_remove_imported_version_{owner_email}",
        f"contacts_remove_saved_version_{owner_email}",
        f"remove_imported_contacts_{owner_email}_",
        f"remove_saved_contacts_{owner_email}_",
    )
    for key in list(st.session_state.keys()):
        if any(key.startswith(prefix) for prefix in prefixes):
            del st.session_state[key]


def sender_for(runtime: Runtime, owner_email: str) -> GmailSender:
    if runtime.cipher is None:
        raise ValueError(runtime.cipher_error or "Credential encryption is not configured.")
    return GmailSender(runtime.database, runtime.cipher, owner_email)


def render_campaign_data(runtime: Runtime, owner_email: str, campaign_id: str) -> None:
    campaign = runtime.database.get_campaign(owner_email, campaign_id)
    if campaign is None:
        st.error("Campaign not found.")
        return
    st.subheader(campaign["name"])
    if campaign["error_message"]:
        st.error(campaign["error_message"])
    summary = runtime.database.campaign_summary(owner_email, campaign_id)
    total = sum(summary.values())
    sent = summary.get("sent", 0)
    valid = total - summary.get("skipped", 0)
    processed = sent + summary.get("failed", 0) + summary.get("unknown", 0)
    st.progress(
        processed / valid if valid else 0.0,
        text=f"{processed:,} of {valid:,} valid recipients processed",
    )
    cols = st.columns(5)
    for column, label, key in zip(
        cols,
        ("Pending", "Sent", "Failed", "Uncertain", "Skipped"),
        ("pending", "sent", "failed", "unknown", "skipped"),
    ):
        column.metric(label, summary.get(key, 0) + (summary.get("sending", 0) if key == "pending" else 0))
    st.caption(f"Status: **{campaign['status'].title()}** · Created {campaign['created_at']}")


def rows_as_csv(rows: list[dict[str, object]]) -> bytes:
    import csv
    import io

    output = io.StringIO(newline="")
    columns = ("recipient", "status", "attempts", "sent_at", "error")
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                "recipient": safe_csv_value(row["original_email"]),
                "status": row["status"],
                "attempts": row["attempt_count"],
                "sent_at": row["sent_at"] or "",
                "error": safe_csv_value(row["error_message"] or ""),
            }
        )
    return output.getvalue().encode("utf-8-sig")


def safe_csv_value(value: object) -> str:
    text = "" if value is None else str(value)
    if text.lstrip(" \t\r\n")[:1] in {"=", "+", "-", "@"}:
        return "'" + text
    return text


def encrypted_token(runtime: Runtime, owner_email: str) -> dict[str, object]:
    if runtime.cipher is None:
        raise ValueError(runtime.cipher_error or "Credential encryption is not configured.")
    account = runtime.database.get_account(owner_email)
    if account is None:
        raise LookupError("The Gmail account is not connected.")
    decoded = json.loads(runtime.cipher.decrypt(account["encrypted_credentials"]))
    if not isinstance(decoded, dict) or not isinstance(decoded.get("access_token"), str):
        raise ValueError("Saved Gmail credentials have an invalid format.")
    return decoded
