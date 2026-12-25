from __future__ import annotations

import csv
import io

import streamlit as st

from components.shared import Runtime, active_owner, page_header, safe_csv_value
from modules.contact_manager import (
    ContactImportError,
    contacts_from_column,
    parse_manual_contacts,
    review_contacts,
)


def _working_rows(runtime: Runtime, owner: str) -> list[str]:
    key = f"contacts_working_{owner}"
    if key not in st.session_state:
        st.session_state[key] = runtime.database.list_contacts(owner)
    return st.session_state[key]


def _csv_bytes(rows: list[str]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["email"])
    writer.writerows([[safe_csv_value(value)] for value in rows])
    return buffer.getvalue().encode("utf-8-sig")


def render(runtime: Runtime) -> None:
    page_header("Contacts", "Import, validate, and save recipient lists before preparing a campaign.")
    owner = active_owner(runtime)
    if owner is None:
        st.info("Connect Gmail before saving and managing contacts.")
        return

    st.subheader("1 · Import a list")
    st.caption("Upload a spreadsheet or paste addresses. You can review everything before saving.")
    uploader_version_key = f"contacts_uploader_version_{owner}"
    uploader_version = st.session_state.get(uploader_version_key, 0)
    uploaded = st.file_uploader(
        "Upload CSV or Excel (.xlsx)",
        type=["csv", "xlsx"],
        key=f"contacts_upload_{owner}_{uploader_version}",
    )
    if uploaded is not None:
        contents = uploaded.getvalue()
        try:
            from modules.contact_manager import read_contacts_file

            imported = read_contacts_file(
                uploaded.name,
                contents,
                runtime.settings.max_upload_mb * 1024 * 1024,
                runtime.settings.max_recipients,
            )
        except ContactImportError as error:
            st.error(str(error))
            imported = None
        if imported is not None:
            selected = st.selectbox(
                "Choose the column containing email addresses",
                imported.headers,
                index=imported.headers.index(imported.suggested_column)
                if imported.suggested_column in imported.headers
                else 0,
            )
            if st.button("Review uploaded contacts"):
                try:
                    values = contacts_from_column(
                        uploaded.name,
                        contents,
                        selected,
                        runtime.settings.max_upload_mb * 1024 * 1024,
                        runtime.settings.max_recipients,
                    )
                except ContactImportError as error:
                    st.error(str(error))
                else:
                    st.session_state[f"contacts_working_{owner}"] = list(values)

    with st.form("manual_contact_form"):
        manual = st.text_area("Or paste email addresses", placeholder="name@example.com\nanother@example.com")
        add_manual = st.form_submit_button("Add pasted addresses")
    if add_manual:
        additions = list(parse_manual_contacts(manual))
        if len(additions) + len(_working_rows(runtime, owner)) > runtime.settings.max_recipients:
            st.error(f"A list cannot exceed {runtime.settings.max_recipients:,} entries.")
        else:
            st.session_state[f"contacts_working_{owner}"].extend(additions)

    rows = _working_rows(runtime, owner)
    report = review_contacts(rows)
    first, second, third, fourth = st.columns(4)
    first.metric("Imported", len(rows))
    second.metric("Valid unique", len(report.valid))
    third.metric("Invalid", len(report.invalid))
    fourth.metric("Duplicates", len(report.duplicates))
    if report.invalid:
        st.warning("Invalid addresses will be skipped. Review the list before saving or creating a campaign.")
        st.dataframe([{"Invalid address": value} for value in report.invalid], hide_index=True, use_container_width=True)
    if report.duplicates:
        st.info("Duplicate addresses are counted once and will not be sent more than once.")

    st.divider()
    st.subheader("2 · Review and save")
    if rows:
        st.caption("This list includes unsaved addresses from the uploaded spreadsheet or manual entry.")
        imported_remove_version_key = f"contacts_remove_imported_version_{owner}"
        imported_remove_version = st.session_state.get(imported_remove_version_key, 0)
        to_remove = st.multiselect(
            "Select imported addresses to remove",
            options=list(dict.fromkeys(rows)),
            key=f"remove_imported_contacts_{owner}_{imported_remove_version}",
        )
        remove_column, clear_column = st.columns(2)
        if remove_column.button("Remove selected imported addresses", disabled=not to_remove):
            st.session_state[f"contacts_working_{owner}"] = remove_contacts(rows, to_remove)
            st.session_state[imported_remove_version_key] = imported_remove_version + 1
            st.rerun()
        if clear_column.button("Clear imported list"):
            st.session_state[f"contacts_working_{owner}"] = []
            st.session_state[uploader_version_key] = uploader_version + 1
            st.session_state[imported_remove_version_key] = imported_remove_version + 1
            st.rerun()
    else:
        st.caption("No imported or manually entered addresses are waiting to be saved.")

    if report.valid:
        st.dataframe([{"Email": email} for email in report.valid], hide_index=True, use_container_width=True)
        controls = st.columns(2)
        if controls[0].button("Save valid unique contacts"):
            runtime.database.save_contacts(owner, list(report.valid))
            st.session_state[f"contacts_working_{owner}"] = list(report.valid)
            st.success(f"Saved {len(report.valid)} valid contacts.")
        controls[1].download_button(
            "Download cleaned CSV",
            _csv_bytes(list(report.valid)),
            file_name="mailpilot-contacts.csv",
            mime="text/csv",
        )

    st.divider()
    st.subheader("3 · Saved contacts")
    st.caption("Saved contacts are available after refresh and can be used in future campaigns.")
    saved = runtime.database.list_contacts(owner)
    if saved:
        saved_remove_version_key = f"contacts_remove_saved_version_{owner}"
        saved_remove_version = st.session_state.get(saved_remove_version_key, 0)
        saved_to_remove = st.multiselect(
            "Select saved addresses to delete",
            options=saved,
            key=f"remove_saved_contacts_{owner}_{saved_remove_version}",
        )
        remove_saved_column, clear_saved_column = st.columns(2)
        if remove_saved_column.button("Delete selected saved contacts", disabled=not saved_to_remove):
            for email in saved_to_remove:
                runtime.database.delete_contact(owner, email)
            st.session_state[f"contacts_working_{owner}"] = remove_contacts(rows, saved_to_remove)
            st.session_state[saved_remove_version_key] = saved_remove_version + 1
            st.rerun()
        confirm_clear_saved = st.checkbox(
            "I understand this permanently deletes all saved contact addresses.",
            key=f"confirm_clear_saved_contacts_{owner}",
        )
        if clear_saved_column.button("Delete all saved contacts", disabled=not confirm_clear_saved):
            runtime.database.delete_contacts(owner)
            st.session_state[f"contacts_working_{owner}"] = []
            st.session_state[uploader_version_key] = uploader_version + 1
            st.session_state[saved_remove_version_key] = saved_remove_version + 1
            st.session_state[f"contacts_remove_imported_version_{owner}"] = (
                st.session_state.get(f"contacts_remove_imported_version_{owner}", 0) + 1
            )
            st.rerun()
    else:
        st.caption("No contacts have been saved yet.")
