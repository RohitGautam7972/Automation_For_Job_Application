from __future__ import annotations

import streamlit as st

from components.shared import Runtime, active_owner, navigate_to, page_header, sender_for
from modules.application_manager import analyze_duplicates
from modules.gmail_sender import GmailApiError
from modules.resume_storage import load_resume_attachment


def render(runtime: Runtime) -> None:
    page_header("Compose campaign", "Write one master email, preview recipients, then create a draft for approval.")
    owner = active_owner(runtime)
    if owner is None:
        st.info("Connect Gmail before composing or saving campaigns.")
        return

    templates = runtime.database.list_templates(owner)
    resumes = runtime.database.list_resumes(owner)
    resumes_by_id = {str(resume["id"]): resume for resume in resumes}
    if templates:
        st.subheader("Start with a saved template")
        names = ["Choose a saved template"] + [row["name"] for row in templates]
        selected = st.selectbox("Load a reusable template", names)
        if selected != names[0] and st.button("Load template", use_container_width=False):
            template = next(row for row in templates if row["name"] == selected)
            template_resume_id = str(template["resume_id"]) if template["resume_id"] else None
            resume_is_available = template_resume_id is None or template_resume_id in resumes_by_id
            st.session_state["campaign_name"] = template["name"]
            st.session_state["campaign_subject"] = template["subject"]
            st.session_state["campaign_body"] = template["body"]
            st.session_state["campaign_resume_attachment"] = (
                template_resume_id if resume_is_available else None
            )
            st.session_state["campaign_resume"] = template["resume_used"] or ""
            st.session_state["campaign_delay"] = (
                float(template["delay_seconds"])
                if template["delay_seconds"] is not None
                else float(runtime.settings.default_delay_seconds)
            )
            st.session_state["campaign_template_resume_missing"] = not resume_is_available
            st.session_state["campaign_template_settings_missing"] = template["delay_seconds"] is None
            st.rerun()

    st.subheader("1 · Write your message")
    with st.container(border=True):
        name = st.text_input(
            "Campaign name",
            key="campaign_name",
            placeholder="For example, November product update",
            help="This name is for your records and will not appear in the email.",
        )
        subject = st.text_input("Email subject", key="campaign_subject", placeholder="A clear subject for your recipients")
        body = st.text_area(
            "Email message",
            height=220,
            key="campaign_body",
            placeholder="Write the message that each recipient will receive.",
        )
        company_name = st.text_input("Company", key="campaign_company", placeholder="Company name")
        job_position = st.text_input("Job position", key="campaign_position", placeholder="Role or position")
        job_location = st.text_input("Job location", key="campaign_location", placeholder="Optional")
        recruiter_name = st.text_input("Recruiter name", key="campaign_recruiter", placeholder="Optional")
        job_link = st.text_input("Job/application link", key="campaign_job_link", placeholder="Optional")
        resume_options: list[str | None] = [None, *resumes_by_id]
        selected_resume_id = st.selectbox(
            "Resume attachment (optional)",
            options=resume_options,
            format_func=lambda resume_id: (
                "Do not attach a resume"
                if resume_id is None
                else f"{resumes_by_id[resume_id]['display_name']} · {resume_id[:8]}"
            ),
            key="campaign_resume_attachment",
            help="The selected resume is attached to every campaign email and the test email.",
        )
        if st.session_state.pop("campaign_template_resume_missing", False):
            st.warning("The saved template's resume is no longer in your library. Choose another resume or continue without one.")
        if st.session_state.pop("campaign_template_settings_missing", False):
            st.info("This template predates saved resume and delay settings. Choose the options you want and save it as a new template to preserve them.")
        selected_resume = resumes_by_id.get(selected_resume_id) if selected_resume_id else None
        if not resumes:
            st.caption("No saved resumes yet. Upload one under My Profile to attach it.")
        resume_used = st.text_input(
            "Resume used",
            key="campaign_resume",
            placeholder="Optional filename or label",
            help="This label is for application history; choose a file above to attach it to emails.",
        )
        delay = st.number_input(
            "Delay between messages (seconds)",
            min_value=0.0,
            max_value=60.0,
            value=float(runtime.settings.default_delay_seconds),
            step=0.5,
            key="campaign_delay",
            help="A delay of zero sends as quickly as Gmail allows. Gmail quotas still apply.",
        )
        save_template = st.button("Save as template")

    if save_template:
        if not name.strip() or not subject.strip() or not body.strip():
            st.error("Enter a template name, subject, and body.")
        else:
            runtime.database.save_template(
                owner,
                name.strip(),
                subject,
                body,
                resume_id=selected_resume_id,
                resume_used=resume_used,
                delay_seconds=float(delay),
            )
            st.success("Template saved.")

    st.subheader("2 · Preview the email")
    with st.container(border=True):
        st.caption(f"From {owner} · One separate message per recipient")
        st.markdown(f"**Subject:** {subject or 'Add a subject to preview'}")
        st.text(body or "Your message preview will appear here.")
        st.caption(
            f"Attachment: {selected_resume['display_name']}"
            if selected_resume is not None
            else "Attachment: none"
        )

    st.subheader("3 · Review recipients and create a draft")
    rows = st.session_state.get(f"contacts_working_{owner}", runtime.database.list_contacts(owner))
    if not rows:
        st.info("No recipients are ready yet. Import or save contacts first.")
        st.button(
            "Go to contacts",
            on_click=navigate_to,
            args=("Contacts",),
        )
    else:
        from modules.contact_manager import review_contacts

        report = review_contacts(rows)
        duplicate_report = analyze_duplicates(
            runtime.database,
            owner,
            rows,
            company_name=company_name,
            job_position=job_position,
            job_link=job_link,
            block_previously_contacted=runtime.database.block_previously_contacted(owner),
        )
        metric_columns = st.columns(4)
        metric_columns[0].metric(
            "Total uploaded", duplicate_report.total_uploaded,
            help="Non-empty rows in the selected recipient list, including invalid addresses.",
        )
        metric_columns[1].metric(
            "Unique recipients", duplicate_report.unique_emails,
            help="Distinct, valid email addresses after case-insensitive normalization.",
        )
        metric_columns[2].metric(
            "Repeated within file", duplicate_report.repeated_within_file,
            help="Extra valid rows beyond the first occurrence of each address.",
        )
        metric_columns[3].metric(
            "Previously used", len(duplicate_report.previously_used_emails),
            help="Distinct addresses with history in this Google account's previous campaigns or applications.",
        )
        duplicate_columns = st.columns(3)
        duplicate_columns[0].metric(
            "Eligible for sending", len(duplicate_report.new_eligible),
            help="Distinct valid addresses not blocked by prior successful or unresolved sends.",
        )
        duplicate_columns[1].metric(
            "Blocked", len(duplicate_report.blocked_duplicates),
            help="Distinct addresses excluded from this draft due to same-opportunity history or the workspace policy.",
        )
        duplicate_columns[2].metric(
            "Requires review", len(duplicate_report.review_required),
            help="Distinct blocked addresses with a prior pending/uncertain send or incomplete opportunity details.",
        )
        st.caption(
            f"{len(report.invalid)} invalid row(s) will be skipped. Repeated rows count only after the first "
            "occurrence; previous-use counts are distinct addresses, while the details below show each prior record."
        )
        if duplicate_report.blocked_duplicates:
            st.warning(
                f"{len(duplicate_report.blocked_duplicates)} distinct address(es) are blocked. Previously submitted "
                "same-opportunity messages cannot be resent; pending or uncertain sends require reconciliation, "
                "and incomplete opportunity details require review."
            )
        previously_used_emails = set(duplicate_report.previously_used_emails)
        if previously_used_emails.difference(duplicate_report.blocked_duplicates):
            st.info(
                "Previously used addresses for a clearly different opportunity may remain eligible when global "
                "duplicate blocking is off. Review their history before creating the draft."
            )
        if duplicate_report.duplicate_details:
            history_rows = [
                {
                    "Email": item.email,
                    "Times in uploaded list": item.uploaded_count,
                    "Previously used": "Yes" if item.previously_used else "No",
                    "Previous campaign": item.campaign_name or "—",
                    "Company": item.company_name,
                    "Job position": item.job_position,
                    "Previous application/email date": item.application_date,
                    "Previous sending status": item.email_status or "Not sent",
                    "Blocked": "Yes" if item.blocked else "No",
                    "Requires review": "Yes" if item.requires_review else "No",
                    "Reason": item.block_reason,
                }
                for item in duplicate_report.duplicate_details
            ]
            st.dataframe(history_rows, hide_index=True, use_container_width=True)
            import csv
            import io

            buffer = io.StringIO(newline="")
            writer = csv.DictWriter(buffer, fieldnames=list(history_rows[0]))
            writer.writeheader()
            writer.writerows(history_rows)
            st.download_button(
                "Download duplicate report",
                buffer.getvalue().encode("utf-8-sig"),
                file_name="mailpilot-duplicate-report.csv",
                mime="text/csv",
            )
        if st.button(
            "Send a test email to my connected account",
            disabled=not subject.strip() or not body.strip(),
        ):
            from email.utils import make_msgid

            try:
                attachment = (
                    load_resume_attachment(runtime.database, owner, selected_resume_id)
                    if selected_resume_id
                    else None
                )
                gmail_id = sender_for(runtime, owner).send(
                    owner,
                    subject,
                    body,
                    make_msgid(),
                    attachment=attachment,
                )
            except GmailApiError as error:
                if error.uncertain:
                    st.warning(f"Test send result is uncertain. Check your Gmail Sent folder before retrying: {error}")
                else:
                    st.error(f"Test email failed: {error}")
            except (LookupError, ValueError) as error:
                st.error(str(error))
            else:
                st.success(f"Test message accepted by Gmail (message ID {gmail_id}).")

        approved = st.checkbox("I reviewed the subject, body, and recipient counts.")
        if st.button(
            "Create campaign draft",
            type="primary",
            disabled=(
                not approved
                or not duplicate_report.new_eligible
                or not name.strip()
                or not subject.strip()
                or not body.strip()
            ),
        ):
            try:
                if selected_resume_id:
                    load_resume_attachment(runtime.database, owner, selected_resume_id)
                campaign_id = runtime.manager.create_campaign(
                    owner,
                    name,
                    subject,
                    body,
                    rows,
                    delay,
                    runtime.settings.max_recipients,
                    company_name=company_name,
                    job_position=job_position,
                    job_location=job_location,
                    recruiter_name=recruiter_name,
                    application_method="Email",
                    resume_used=resume_used,
                    resume_id=selected_resume_id,
                    job_link=job_link,
                    blocked_recipients=duplicate_report.blocked_duplicates,
                )
            except (ValueError, LookupError) as error:
                st.error(str(error))
            else:
                st.session_state["selected_campaign_id"] = campaign_id
                st.success("Campaign draft created. Review and explicitly start it from Sending center.")
