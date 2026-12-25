from __future__ import annotations

import secrets

import streamlit as st

from components.shared import Runtime, active_owner, clear_contact_session, encrypted_token, page_header
from modules.gmail_auth import OAuthError, build_authorization_url, exchange_code, fetch_account_email
from modules.gmail_sender import GmailApiError, revoke_token


def handle_callback(runtime: Runtime) -> None:
    code = st.query_params.get("code")
    if not code:
        return
    received_state = st.query_params.get("state")
    st.session_state.pop("oauth_state", None)
    if not isinstance(received_state, str) or not runtime.database.consume_oauth_state(received_state):
        st.error("This Google sign-in request is invalid or expired. Start a new sign-in attempt.")
        st.query_params.clear()
        return
    if not runtime.settings.google_client_secret or not runtime.settings.google_client_id:
        st.error("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET before connecting Gmail.")
        st.query_params.clear()
        return
    if runtime.cipher is None:
        st.error(runtime.cipher_error or "Credential encryption is not configured.")
        st.query_params.clear()
        return
    try:
        credentials = exchange_code(
            code,
            runtime.settings.google_client_id,
            runtime.settings.google_client_secret,
            runtime.settings.google_redirect_uri,
        )
        owner = fetch_account_email(str(credentials["access_token"]))
        encrypted = runtime.cipher.encrypt(__import__("json").dumps(credentials, separators=(",", ":")))
        runtime.database.save_account(owner, encrypted)
    except OAuthError as error:
        st.error(str(error))
        st.query_params.clear()
        return
    st.session_state["authenticated_user_email"] = owner
    st.session_state["authenticated_profile_owner"] = owner
    st.query_params.clear()
    st.success(f"Signed in and connected as {owner}.")
    st.rerun()


def render(runtime: Runtime) -> None:
    page_header("Google account", "Sign in securely with Google to access your private MailPilot workspace.")
    st.info(
        "MailPilot uses your verified Google account as your workspace identity and Gmail sender. It can send "
        "messages and inspect message metadata for reconciliation; message bodies are never read."
    )
    if runtime.cipher_error:
        st.warning(runtime.cipher_error)
        st.code(
            'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"',
            language="powershell",
        )
        st.caption("Put the generated key in CREDENTIAL_ENCRYPTION_KEY in your .env file, then restart Streamlit.")
    if not runtime.settings.google_client_id or not runtime.settings.google_client_secret:
        st.warning("Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to .env, then restart or reload the app.")
    elif runtime.cipher is not None and runtime.cipher_error is None:
        state = st.session_state.get("oauth_state")
        if not isinstance(state, str) or not runtime.database.has_pending_oauth_state(state):
            state = secrets.token_urlsafe(32)
            st.session_state["oauth_state"] = state
            runtime.database.save_oauth_state(state)
        try:
            url = build_authorization_url(
                runtime.settings.google_client_id, runtime.settings.google_redirect_uri, state
            )
        except OAuthError as error:
            st.error(str(error))
        else:
            st.link_button("Sign in with Google and connect Gmail", url, type="primary")
            st.caption(
                "Google's authorization is bound to this browser session. Only the account that completes "
                "sign-in can access its campaigns, contacts, and application records."
            )

    owner = active_owner(runtime)
    if owner:
        st.subheader("Your connected account")
        st.success(f"Signed in as **{owner}**")
        st.caption(
            "Disconnecting removes your saved OAuth credentials but preserves your campaign, contact, and "
            "application records. Reconnect the same Google account to access them again."
        )
        busy = bool(runtime.database.busy_campaigns(owner))
        if busy:
            st.warning("Stop active campaigns and wait for any in-flight send to finish before disconnecting.")
        if st.button("Disconnect and revoke Google account", type="secondary", disabled=busy):
            try:
                credentials = encrypted_token(runtime, owner)
                token = str(credentials.get("refresh_token") or credentials["access_token"])
                revoke_token(token)
            except (GmailApiError, ValueError, LookupError) as error:
                runtime.database.disconnect_account(owner)
                clear_contact_session(owner)
                st.warning(
                    f"Removed the local credentials and preserved your campaign data, but Google revocation "
                    f"could not be confirmed: {error}"
                )
                st.caption("You can also revoke access in your Google Account security settings.")
            else:
                runtime.database.disconnect_account(owner)
                clear_contact_session(owner)
                st.success("Account disconnected. Your campaign, contact, and application data are preserved.")
                st.rerun()
        if st.button("Sign out of MailPilot"):
            clear_contact_session(owner)
            st.session_state.pop("authenticated_user_email", None)
            st.session_state.pop("authenticated_profile_owner", None)
            st.rerun()
