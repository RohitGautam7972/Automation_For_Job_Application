from __future__ import annotations

import streamlit as st

from components import shared
from components.shared import Runtime, page_header
from modules.application_manager import APPLICATION_STATUSES
from modules.application_preparation import build_preparation_context, generate_application_drafts


def render(runtime: Runtime) -> None:
    page_header("My Applications", "Track every application, recruiter response, follow-up, and outcome.")
    owner = shared.profile_owner()
    if owner is None:
        st.info("Sign in with Google to manage applications.")
        return

    st.subheader("Application preparation")
    profile = runtime.database.get_profile(owner)
    if profile is None:
        st.info("Complete My Profile before preparing an application.")
        if st.button("Open My Profile"):
            from components.shared import navigate_to
            navigate_to("My Profile")
    else:
        resumes = runtime.database.list_resumes(owner)
        if resumes:
            resume_options = {str(row["display_name"]): row for row in resumes}
        else:
            resume_options = {}

        with st.container(border=True):
            with st.form("application_preparation_form"):
                prep_company = st.text_input("Company", key="prep_company")
                prep_position = st.text_input("Job position", key="prep_position")
                prep_location = st.text_input("Job location", key="prep_location")
                prep_recruiter = st.text_input("Recruiter name", key="prep_recruiter")
                prep_recruiter_email = st.text_input("Recruiter email", key="prep_recruiter_email")
                prep_link = st.text_input("Job/application URL", key="prep_link")
                prep_description = st.text_area(
                    "Job description",
                    height=180,
                    key="prep_description",
                    placeholder="Paste the role requirements and responsibilities.",
                )
                if resume_options:
                    resume_name = st.selectbox(
                        "Resume",
                        list(resume_options),
                        index=next(
                            (
                                index
                                for index, name in enumerate(resume_options)
                                if bool(resume_options[name]["is_primary"])
                            ),
                            0,
                        ),
                    )
                else:
                    resume_name = ""
                    st.caption("No resume uploaded. The draft can still be prepared.")
                generate = st.form_submit_button("Generate cover letter and email draft", type="primary")

        if generate:
            if not prep_company.strip() or not prep_position.strip():
                st.error("Company and job position are required.")
            else:
                profile_dict = dict(profile)
                context = build_preparation_context(
                    profile_dict,
                    runtime.database.list_profile_rows(owner, "profile_skills"),
                    runtime.database.list_profile_rows(owner, "profile_education"),
                    runtime.database.list_profile_rows(owner, "profile_experience"),
                    runtime.database.list_profile_rows(owner, "profile_projects"),
                )
                drafts = generate_application_drafts(
                    context,
                    company_name=prep_company,
                    job_title=prep_position,
                    recruiter_name=prep_recruiter,
                    job_description=prep_description,
                )
                selected_resume = resume_options.get(resume_name)
                st.session_state["application_drafts"] = {
                    **drafts,
                    "company": prep_company.strip(),
                    "position": prep_position.strip(),
                    "location": prep_location.strip(),
                    "recruiter": prep_recruiter.strip(),
                    "recruiter_email": prep_recruiter_email.strip(),
                    "job_link": prep_link.strip(),
                    "job_description": prep_description.strip(),
                    "resume_id": str(selected_resume["id"]) if selected_resume else None,
                    "resume_used": str(selected_resume["display_name"]) if selected_resume else "",
                }
                st.rerun()

        drafts = st.session_state.get("application_drafts")
        if isinstance(drafts, dict):
            st.markdown("#### Draft review")
            if drafts.get("suggested_skills"):
                st.caption(
                    "Suggested evidence: "
                    + str(drafts["suggested_skills"])
                    + ("; " + str(drafts["suggested_projects"]) if drafts["suggested_projects"] else "")
                )
            review_subject = st.text_input("Email subject", value=str(drafts["subject"]), key="prep_review_subject")
            review_cover = st.text_area(
                "Cover letter",
                value=str(drafts["cover_letter"]),
                height=260,
                key="prep_review_cover",
            )
            review_email = st.text_area(
                "Application email",
                value=str(drafts["email_content"]),
                height=220,
                key="prep_review_email",
            )
            personal_notes = st.text_area("Personal preparation notes", key="prep_personal_notes")
            reviewed = st.checkbox("I reviewed and approve these preparation drafts.", key="prep_reviewed")
            c1, c2 = st.columns(2)
            save_preparation = c1.button("Save preparation", type="primary", disabled=not reviewed)
            download_cover = c2.download_button(
                "Download cover letter",
                review_cover.encode("utf-8"),
                file_name="cover-letter.txt",
                mime="text/plain",
            )

            if save_preparation:
                existing = runtime.database.find_application_by_opportunity(
                    owner,
                    company_name=drafts["company"],
                    job_position=drafts["position"],
                    job_link=drafts["job_link"],
                )
                if existing is None:
                    application_id = runtime.database.create_application(
                        owner,
                        None,
                        None,
                        company_name=drafts["company"],
                        job_position=drafts["position"],
                        job_location=drafts["location"],
                        recruiter_name=drafts["recruiter"],
                        recruiter_email=drafts["recruiter_email"],
                        application_method="Email",
                        email_subject=review_subject,
                        resume_used=drafts["resume_used"],
                        job_link=drafts["job_link"],
                        job_description=drafts["job_description"],
                        resume_id=drafts["resume_id"],
                        cover_letter=review_cover,
                        email_content=review_email,
                        personal_notes=personal_notes,
                        preparation_status="Prepared",
                        status="Preparing",
                    )
                else:
                    application_id = str(existing["id"])
                    runtime.database.update_application_preparation(
                        owner,
                        application_id,
                        job_description=drafts["job_description"],
                        resume_id=drafts["resume_id"],
                        resume_used=drafts["resume_used"],
                        cover_letter=review_cover,
                        email_subject=review_subject,
                        email_content=review_email,
                        personal_notes=personal_notes,
                        recruiter_name=drafts["recruiter"],
                        recruiter_email=drafts["recruiter_email"],
                        job_link=drafts["job_link"],
                    )
                st.success("Application preparation saved.")
                st.session_state.pop("application_drafts", None)
                st.rerun()

    st.subheader("Add an application")
    with st.form("manual_application_form"):
        company = st.text_input("Company", key="manual_application_company")
        position = st.text_input("Job position", key="manual_application_position")
        location = st.text_input("Location", key="manual_application_location")
        recruiter = st.text_input("Recruiter name", key="manual_application_recruiter")
        recruiter_email = st.text_input("Recruiter email", key="manual_application_email")
        application_date = st.date_input("Application date", key="manual_application_date")
        method = st.text_input("Application method", value="Email", key="manual_application_method")
        subject = st.text_input("Email subject", key="manual_application_subject")
        resume = st.text_input("Resume used", key="manual_application_resume")
        link = st.text_input("Job/application link", key="manual_application_link")
        status = st.selectbox("Status", APPLICATION_STATUSES, key="manual_application_status")
        add = st.form_submit_button("Save application", type="primary")
    if add:
        if not company.strip() or not position.strip():
            st.error("Company and job position are required.")
        else:
            runtime.database.create_application(
                owner,
                None,
                None,
                company_name=company.strip(),
                job_position=position.strip(),
                job_location=location.strip(),
                recruiter_name=recruiter.strip(),
                recruiter_email=recruiter_email.strip(),
                application_date=application_date.isoformat(),
                application_method=method.strip() or "Other",
                email_subject=subject.strip(),
                resume_used=resume.strip(),
                job_link=link.strip(),
                status=status,
                email_status="EXTERNAL",
            )
            st.success("Application saved.")
            st.rerun()

    applications = runtime.database.list_applications(owner)
    follow_ups = runtime.database.list_follow_ups(owner)
    st.subheader("Upcoming follow-ups")
    if follow_ups:
        for follow_up in follow_ups:
            st.write(
                f"**{follow_up['due_at']}** · {follow_up['company_name']} · "
                f"{follow_up['job_position']} · {follow_up['note'] or 'No note'}"
            )
            response = st.text_input("Recruiter response", key=f"follow_up_response_{follow_up['id']}")
            if st.button("Mark follow-up complete", key=f"complete_follow_up_{follow_up['id']}"):
                runtime.database.complete_follow_up(owner, follow_up["id"], response.strip())
                runtime.database.add_application_event(
                    owner,
                    follow_up["application_id"],
                    "follow_up_completed",
                    "Response received" if response.strip() else "Follow-up required",
                    response.strip(),
                )
                if response.strip():
                    runtime.database.update_application_status(
                        owner,
                        follow_up["application_id"],
                        "Response received",
                        "Recruiter response recorded.",
                    )
                st.rerun()
    else:
        st.caption("No pending follow-ups.")

    st.subheader("Application history")
    if not applications:
        st.info("No applications recorded yet.")
        return
    for application in applications:
        application = dict(application)
        label = (
            f"{application['company_name'] or 'Unknown company'} · "
            f"{application['job_position'] or 'Unknown position'} · {application['status']}"
        )
        with st.expander(label):
            st.write(
                f"**Applied:** {application['application_date']} · "
                f"**Email:** {application['email_status']} · "
                f"**Recruiter:** {application['recruiter_name'] or application['recruiter_email'] or '—'}"
            )
            st.caption(
                f"Method: {application['application_method']} · Resume: "
                f"{application['resume_used'] or '—'} · Campaign: {application['campaign_id'] or 'External'}"
            )
            if application.get("preparation_status") not in (None, "", "Not started"):
                st.markdown("**Application preparation**")
                st.caption(f"Status: {application['preparation_status']}")
                if application["cover_letter"]:
                    st.text_area(
                        "Saved cover letter",
                        value=application["cover_letter"],
                        height=180,
                        key=f"saved_cover_{application['id']}",
                        disabled=True,
                    )
                if application["email_content"]:
                    st.text_area(
                        "Saved application email",
                        value=application["email_content"],
                        height=140,
                        key=f"saved_email_{application['id']}",
                        disabled=True,
                    )
            events = runtime.database.application_events(owner, application["id"])
            if events:
                st.dataframe(
                    [
                        {
                            "When": event["occurred_at"],
                            "Event": event["event_type"],
                            "Status": event["status"],
                            "Note": event["note"],
                        }
                        for event in events
                    ],
                    hide_index=True,
                    use_container_width=True,
                )
            status_column, note_column = st.columns([1, 2])
            next_status = status_column.selectbox(
                "Update status",
                APPLICATION_STATUSES,
                index=APPLICATION_STATUSES.index(application["status"])
                if application["status"] in APPLICATION_STATUSES
                else 0,
                key=f"application_status_{application['id']}",
            )
            note = note_column.text_input("Timeline note", key=f"application_note_{application['id']}")
            if st.button("Save status", key=f"save_application_{application['id']}"):
                runtime.database.update_application_status(owner, application["id"], next_status, note)
                st.rerun()
            with st.form(f"follow_up_{application['id']}"):
                due = st.date_input("Follow-up date", key=f"follow_up_date_{application['id']}")
                follow_note = st.text_input("Follow-up note", key=f"follow_up_note_{application['id']}")
                if st.form_submit_button("Schedule follow-up"):
                    runtime.database.add_follow_up(
                        owner, application["id"], due.isoformat(), follow_note.strip()
                    )
                    st.success("Follow-up scheduled.")
                    st.rerun()
