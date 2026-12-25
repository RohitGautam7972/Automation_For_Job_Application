from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import streamlit as st

from components.shared import Runtime, active_owner, clear_contact_session, page_header


def render(runtime: Runtime) -> None:
    page_header("Settings & security", "Review storage and credential protection, or manage saved MailPilot data.")
    storage = "Managed PostgreSQL" if runtime.settings.database_url else "Local SQLite"
    st.markdown(
        f"""
        **Storage:** {storage}
        **Maximum upload:** {runtime.settings.max_upload_mb} MB  
        **Recipient cap:** {runtime.settings.max_recipients:,}
        """
    )
    if not runtime.settings.database_url:
        st.warning(
            "Local SQLite is for single-host use with a durable private disk. Set MAILPILOT_DATABASE_URL "
            "to use PostgreSQL for a shared deployment."
        )
    st.info(
        "Google sign-in binds this browser session to one verified account. Campaigns, contacts, and "
        "applications are private to that account; MailPilot has no platform-wide recruiter database."
    )
    if runtime.cipher_error:
        st.error(runtime.cipher_error)
    else:
        st.success("OAuth credentials are encrypted at rest with the configured Fernet key.")

    owner = active_owner(runtime)
    if owner is None:
        st.info("Connect Gmail to manage account data.")
        return
    st.subheader("Duplicate prevention")
    block_duplicates = st.checkbox(
        "Block every email address contacted in a previous campaign",
        value=runtime.database.block_previously_contacted(owner),
        help="When disabled, only the same job opportunity is blocked; contacting the same recruiter for a different position is allowed.",
    )
    if block_duplicates != runtime.database.block_previously_contacted(owner):
        runtime.database.set_block_previously_contacted(owner, block_duplicates)
        st.success("Duplicate prevention setting saved.")
    st.subheader("Delete local data")
    busy = bool(runtime.database.busy_campaigns(owner))
    if busy:
        st.warning("Stop active campaigns and wait for any in-flight send before deleting account data.")
    confirmation = st.checkbox(
        f"I want to permanently delete all profile, resume, campaign, recipient, contact, application, and template data for {owner}.",
        key=f"delete_data_{owner}",
    )
    if st.button("Delete all my MailPilot data", disabled=not confirmation or busy, type="secondary"):
        runtime.database.delete_all_user_data(owner)
        owner_key = hashlib.sha256(owner.strip().lower().encode("utf-8")).hexdigest()[:24]
        resume_directory = Path("data") / "resumes" / owner_key
        if resume_directory.is_dir():
            shutil.rmtree(resume_directory)
        clear_contact_session(owner)
        st.success("Profile, resumes, campaigns, recipients, applications, contacts, and templates were deleted.")
