from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from components import gmail_connection
from components.shared import Runtime
from modules.campaign_manager import CampaignManager
from modules.gmail_auth import build_authorization_url
from modules.sending_engine import SendingEngine


def test_callback_uses_persisted_state_without_session_state(monkeypatch, database):
    state = "oauth-state-from-another-streamlit-run"
    redirect_uri = "https://mailpilot-fr96.onrender.com"
    database.save_oauth_state(state)
    manager = CampaignManager(database)
    runtime = Runtime(
        settings=SimpleNamespace(
            google_client_id="client-id",
            google_client_secret="client-secret",
            google_redirect_uri=redirect_uri,
        ),
        database=database,
        manager=manager,
        cipher=SimpleNamespace(encrypt=lambda credentials: f"encrypted:{credentials}"),
        engine=SendingEngine(database, manager, lambda _: None),
        cipher_error=None,
    )
    query_params = {"code": "authorization-code", "state": state}
    session_state = {}
    messages = []
    monkeypatch.setattr(
        gmail_connection,
        "st",
        SimpleNamespace(
            query_params=query_params,
            session_state=session_state,
            error=messages.append,
            success=messages.append,
            rerun=lambda: None,
        ),
    )
    exchange_calls = []
    encrypted_credentials = []
    monkeypatch.setattr(
        gmail_connection,
        "exchange_code",
        lambda *args: exchange_calls.append(args)
        or {"access_token": "access-token", "refresh_token": "refresh-token"},
    )

    def encrypt_credentials(credentials):
        encrypted_credentials.append(credentials)
        return "encrypted"

    runtime.cipher = SimpleNamespace(encrypt=encrypt_credentials)
    monkeypatch.setattr(gmail_connection, "fetch_account_email", lambda _: "owner@example.com")

    authorization_url = build_authorization_url("client-id", redirect_uri, state)
    assert parse_qs(urlparse(authorization_url).query)["redirect_uri"] == [redirect_uri]

    gmail_connection.handle_callback(runtime)

    assert exchange_calls[0] == ("authorization-code", "client-id", "client-secret", redirect_uri)
    assert '"refresh_token":"refresh-token"' in encrypted_credentials[0]
    assert session_state["authenticated_user_email"] == "owner@example.com"
    assert not query_params
    assert any("Signed in and connected as owner@example.com" in message for message in messages)
    assert not database.has_pending_oauth_state(state)


def test_callback_rejects_missing_or_reused_state(monkeypatch, database):
    manager = CampaignManager(database)
    runtime = Runtime(
        settings=SimpleNamespace(),
        database=database,
        manager=manager,
        cipher=None,
        engine=SendingEngine(database, manager, lambda _: None),
        cipher_error=None,
    )
    query_params = {"code": "authorization-code", "state": "not-pending"}
    messages = []
    monkeypatch.setattr(
        gmail_connection,
        "st",
        SimpleNamespace(
            query_params=query_params,
            session_state={},
            error=messages.append,
        ),
    )

    gmail_connection.handle_callback(runtime)

    assert messages == ["This Google sign-in request is invalid or expired. Start a new sign-in attempt."]
    assert not query_params
