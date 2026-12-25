from __future__ import annotations

import streamlit as st

from components import applications, campaign_history, contact_upload, dashboard, email_composer, gmail_connection, profile, sending_center
from components import settings as settings_page
from components.shared import active_owner, get_runtime

st.set_page_config(
    page_title="MailPilot",
    page_icon="✉️",
    layout="wide",
    initial_sidebar_state="auto",
)

st.markdown(
    """
    <style>
    :root { --mailpilot-ink: #172338; --mailpilot-muted: #64748b; --mailpilot-line: #e2e8f0; }
    [data-testid="stAppViewContainer"] { background: #f6f8fc; }
    [data-testid="stMainBlockContainer"] { max-width: 1320px; padding-top: 2rem; padding-bottom: 3rem; }
    [data-testid="stSidebar"] { background: #fff; border-right: 1px solid var(--mailpilot-line); }
    [data-testid="stSidebar"] .block-container { padding: 1.5rem 1rem; }
    [data-testid="stSidebar"] h1 { letter-spacing: -.04em; color: var(--mailpilot-ink); }
    h1, h2, h3 { color: var(--mailpilot-ink); letter-spacing: -.025em; }
    [data-testid="stCaptionContainer"] { color: var(--mailpilot-muted); }
    [data-testid="stMetric"] {
      background: #fff; border: 1px solid var(--mailpilot-line);
      padding: 1rem 1.15rem; border-radius: 14px; box-shadow: 0 1px 2px rgba(15, 23, 42, .03);
    }
    div[data-testid="stButton"] > button, div[data-testid="stDownloadButton"] > button {
      min-height: 2.65rem; border-radius: 10px; font-weight: 600; transition: border-color .15s, background .15s;
    }
    div[data-testid="stTextInput"] input, div[data-testid="stTextArea"] textarea,
    div[data-testid="stSelectbox"] [data-baseweb="select"] > div { border-radius: 9px; }
    [data-testid="stDataFrame"] { border: 1px solid var(--mailpilot-line); border-radius: 12px; overflow: hidden; }
    [data-testid="stVerticalBlockBorderWrapper"] { border-radius: 14px; border-color: var(--mailpilot-line); }
    hr { border-color: var(--mailpilot-line); }
    @media (max-width: 768px) {
      [data-testid="stMainBlockContainer"] { padding: 1.2rem 1rem 2rem; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

runtime = get_runtime()

if st.query_params.get("error"):
    oauth_error = str(st.query_params.get("error", ""))[:100]
    description = str(st.query_params.get("error_description", ""))[:300]
    st.error(f"Google authorization was not completed ({oauth_error or 'unknown error'}).")
    if description:
        st.caption(description)
    if oauth_error == "access_denied":
        st.info("Access was cancelled on Google's page. Select “Connect Gmail with Google” to try again.")
    else:
        st.info(
            "Check that the Authorized redirect URI in Google Cloud exactly matches "
            "GOOGLE_REDIRECT_URI in the deployment environment, then retry."
        )
    st.query_params.clear()
elif st.query_params.get("code"):
    gmail_connection.handle_callback(runtime)

with st.sidebar:
    st.markdown("# ✉️ MailPilot")
    st.caption("Email campaign workspace")
    st.markdown("**Workspace**")
    page = st.radio(
        "Navigate",
        (
            "Dashboard",
            "My Profile",
            "Contacts",
            "Compose campaign",
            "Sending center",
            "Campaign history",
            "My Applications",
            "Gmail account",
            "Settings & security",
        ),
        format_func=lambda value: {
            "Dashboard": "⌂   Dashboard",
            "My Profile": "◉   My Profile",
            "Contacts": "◎   Contacts",
            "Compose campaign": "✎   Compose campaign",
            "Sending center": "▶   Sending center",
            "Campaign history": "▤   Campaign history",
            "My Applications": "◆   My Applications",
            "Gmail account": "✉   Gmail account",
            "Settings & security": "⚙   Settings & security",
        }[value],
        key="page_navigation",
        label_visibility="collapsed",
    )
    owner = active_owner(runtime)
    st.divider()
    st.caption("SIGNED-IN GOOGLE ACCOUNT")
    if owner:
        st.success(f"Connected\n\n**{owner}**")
    else:
        st.info("Gmail not connected")
    st.caption("Private workspace · Google sign-in")

pages = {
    "Dashboard": dashboard.render,
    "My Profile": profile.render,
    "Gmail account": gmail_connection.render,
    "Contacts": contact_upload.render,
    "Compose campaign": email_composer.render,
    "Sending center": sending_center.render,
    "Campaign history": campaign_history.render,
    "My Applications": applications.render,
    "Settings & security": settings_page.render,
}

schema_dependent_pages = {"My Profile", "My Applications", "Compose campaign"}
if page in schema_dependent_pages:
    missing_schema = runtime.database.missing_profile_schema()
    if missing_schema:
        st.error("The configured database is missing profile/application-preparation schema objects.")
        st.write("Missing: " + ", ".join(missing_schema))
        st.markdown(
            "Provision the database once with a schema-owner URL. Keep "
            "`MAILPILOT_DATABASE_URL` configured for the application's least-privilege runtime role."
        )
        st.markdown(
            "Add `MAILPILOT_SCHEMA_DATABASE_URL` to your private `.env`, then run this from the repository root:"
        )
        st.code(r".\.venv\Scripts\python.exe -m database.migrate --provision", language="powershell")
        st.caption(
            "After provisioning succeeds, remove MAILPILOT_SCHEMA_DATABASE_URL and restart/refresh Streamlit. "
            "This migration creates missing tables and adds columns; it does not delete existing records."
        )
        st.stop()

pages[page](runtime)
