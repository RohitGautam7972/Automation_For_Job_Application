from __future__ import annotations

import uuid
from pathlib import Path

import streamlit as st

from components import shared
from components.shared import Runtime, page_header
from modules.profile_manager import SKILL_CATEGORIES, extract_resume_text, parse_resume_text
from modules.resume_storage import (
    MAX_RESUME_BYTES,
    RESUME_EXTENSIONS,
    resume_directory,
    resume_file_path,
)


def _profile_completion(profile: dict[str, object] | None, resumes: list[object], skills: list[object]) -> int:
    if profile is None:
        return 0
    fields = (
        "full_name", "professional_email", "phone_number", "current_city", "country",
        "professional_headline", "professional_summary", "linkedin_url",
    )
    filled = sum(bool(profile.get(field)) for field in fields)
    filled += bool(resumes)
    filled += bool(skills)
    return min(100, round(filled / (len(fields) + 2) * 100))


def render(runtime: Runtime) -> None:
    page_header("My Profile", "Build a permanent professional profile and reuse it throughout your career workflow.")
    owner = shared.profile_owner()
    if owner is None:
        st.info("Sign in with Google to create and manage your permanent professional profile.")
        st.caption("This profile is independent of Gmail sending and remains private to your workspace.")
        return

    existing = runtime.database.get_profile(owner)
    profile = dict(existing) if existing is not None else {}
    resumes = runtime.database.list_resumes(owner)
    skills = runtime.database.list_profile_rows(owner, "profile_skills")

    completion = _profile_completion(profile, resumes, skills)
    avatar = (profile.get("full_name") or owner).strip()
    initials = "".join(part[:1].upper() for part in avatar.split()[:2]) or "?"
    left, right = st.columns([1, 3])
    with left:
        with st.container(border=True):
            st.markdown(
                f"<div style='width:92px;height:92px;border-radius:50%;display:grid;place-items:center;"
                f"background:#172338;color:white;font-size:30px;font-weight:700;margin:auto'>{initials}</div>",
                unsafe_allow_html=True,
            )
            st.markdown(f"### {profile.get('full_name') or 'Your name'}")
            st.caption(profile.get("professional_headline") or "Add a professional headline")
            st.progress(completion / 100, text=f"{completion}% profile complete")
    with right:
        st.caption("Resume setup")
        uploaded = st.file_uploader("Upload a resume", type=["pdf", "docx", "txt"], key="profile_resume_upload")
        if uploaded is not None:
            content = uploaded.getvalue()
            if len(content) > MAX_RESUME_BYTES:
                st.error("Resume files must be 10 MB or smaller.")
            elif Path(uploaded.name).suffix.lower() not in RESUME_EXTENSIONS:
                st.error("Use a PDF, DOCX, or TXT resume.")
            else:
                try:
                    text = extract_resume_text(uploaded.name, content)
                    extracted = parse_resume_text(text)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.info("Review the extracted fields before saving. Resume text is never treated as instructions.")
                    overwrite = st.checkbox(
                        "Replace existing personal fields with reviewed extracted values",
                        key="profile_resume_overwrite",
                    )
                    with st.form("resume_extraction_review"):
                        full_name = st.text_input("Full name", value=str(extracted["full_name"]))
                        professional_email = st.text_input("Professional email", value=str(extracted["professional_email"]))
                        phone_number = st.text_input("Phone number", value=str(extracted["phone_number"]))
                        headline = st.text_input("Professional headline", value=str(extracted["professional_headline"]))
                        linkedin = st.text_input("LinkedIn URL", value=str(extracted["linkedin_url"]))
                        github = st.text_input("GitHub URL", value=str(extracted["github_url"]))
                        portfolio = st.text_input("Portfolio URL", value=str(extracted["portfolio_url"]))
                        confirm = st.form_submit_button("Confirm and save profile", type="primary")
                    if confirm:
                        reviewed = {
                            "full_name": full_name,
                            "professional_email": professional_email,
                            "phone_number": phone_number,
                            "professional_headline": headline,
                            "linkedin_url": linkedin,
                            "github_url": github,
                            "portfolio_url": portfolio,
                        }
                        if not overwrite:
                            for key, value in reviewed.items():
                                if profile.get(key):
                                    reviewed[key] = str(profile[key])
                        runtime.database.save_profile(owner, reviewed)
                        for item in extracted["skills"]:
                            try:
                                runtime.database.save_profile_row(
                                    owner,
                                    "profile_skills",
                                    {"category": item["category"], "skill_name": item["skill_name"]},
                                )
                            except Exception:
                                pass

                        suffix = Path(uploaded.name).suffix.lower()
                        directory = resume_directory(owner)
                        directory.mkdir(parents=True, exist_ok=True)
                        stored_name = f"{uuid.uuid4().hex}{suffix}"
                        (directory / stored_name).write_bytes(content)
                        runtime.database.add_resume(
                            owner,
                            display_name=uploaded.name,
                            original_filename=uploaded.name,
                            stored_filename=stored_name,
                            mime_type=str(uploaded.type or "application/octet-stream"),
                            file_size=len(content),
                            is_primary=not resumes,
                        )
                        st.success("Resume reviewed and profile saved.")
                        st.rerun()

    tabs = st.tabs([
        "Personal", "Education", "Experience", "Skills",
        "Projects", "Certifications", "Career preferences", "Resume library",
    ])

    with tabs[0]:
        with st.form("profile_personal"):
            personal = {key: str(profile.get(key, "")) for key in (
                "full_name", "professional_email", "phone_number", "current_city", "state", "country",
                "professional_headline", "professional_summary", "linkedin_url", "github_url", "portfolio_url",
            )}
            c1, c2 = st.columns(2)
            personal["full_name"] = c1.text_input("Full name", value=personal["full_name"])
            personal["professional_email"] = c2.text_input("Professional email", value=personal["professional_email"])
            personal["phone_number"] = c1.text_input("Phone number", value=personal["phone_number"])
            personal["current_city"] = c2.text_input("Current city", value=personal["current_city"])
            personal["state"] = c1.text_input("State", value=personal["state"])
            personal["country"] = c2.text_input("Country", value=personal["country"])
            personal["professional_headline"] = st.text_input("Professional headline", value=personal["professional_headline"])
            personal["professional_summary"] = st.text_area("Professional summary", value=personal["professional_summary"], height=120)
            personal["linkedin_url"] = c1.text_input("LinkedIn URL", value=personal["linkedin_url"])
            personal["github_url"] = c2.text_input("GitHub URL", value=personal["github_url"])
            personal["portfolio_url"] = st.text_input("Portfolio URL", value=personal["portfolio_url"])
            save_personal = st.form_submit_button("Save personal information", type="primary")
        if save_personal:
            runtime.database.save_profile(owner, personal)
            st.success("Personal information saved.")
            st.rerun()

    with tabs[1]:
        _render_collection(runtime, owner, "profile_education", "Education")
    with tabs[2]:
        _render_collection(runtime, owner, "profile_experience", "Experience")
    with tabs[3]:
        _render_skills(runtime, owner)
    with tabs[4]:
        _render_collection(runtime, owner, "profile_projects", "Projects")
    with tabs[5]:
        _render_collection(runtime, owner, "profile_certifications", "Certifications")
    with tabs[6]:
        _render_preferences(runtime, owner)
    with tabs[7]:
        _render_resumes(runtime, owner)


def _render_collection(runtime: Runtime, owner: str, table: str, title: str) -> None:
    rows = runtime.database.list_profile_rows(owner, table)
    if not rows:
        st.caption(f"No {title.lower()} added yet.")
    for row in rows:
        labels = {
            "profile_education": f"{row['institution_name']} · {row['degree']}",
            "profile_experience": f"{row['company_name']} · {row['designation']}",
            "profile_projects": row["project_name"],
            "profile_certifications": row["certification_name"],
        }
        with st.expander(labels[table] or title, expanded=False):
            if st.button("Delete", key=f"delete_{table}_{row['id']}"):
                runtime.database.delete_profile_row(owner, table, row["id"])
                st.rerun()

    with st.form(f"add_{table}"):
        fields = _collection_fields(table)
        values = {}
        for key, label, kind in fields:
            if kind == "text":
                values[key] = st.text_input(label)
            elif kind == "area":
                values[key] = st.text_area(label, height=100)
            elif kind == "date":
                values[key] = st.text_input(label, placeholder="YYYY-MM-DD")
            elif kind == "checkbox":
                values[key] = st.checkbox(label)
        if st.form_submit_button(f"Add {title.rstrip('s')}", type="primary"):
            try:
                runtime.database.save_profile_row(owner, table, values)
                st.success(f"{title.rstrip('s')} added.")
                st.rerun()
            except (LookupError, ValueError) as error:
                st.error(str(error))


def _collection_fields(table: str) -> list[tuple[str, str, str]]:
    if table == "profile_education":
        return [
            ("institution_name", "Institution name", "text"), ("degree", "Degree", "text"),
            ("specialization", "Specialization", "text"), ("start_year", "Start year", "text"),
            ("graduation_year", "Graduation year", "text"), ("cgpa_or_percentage", "CGPA or percentage", "text"),
            ("relevant_coursework", "Relevant coursework", "area"), ("additional_information", "Additional information", "area"),
        ]
    if table == "profile_experience":
        return [
            ("company_name", "Company name", "text"), ("designation", "Designation", "text"),
            ("employment_type", "Employment type", "text"), ("start_date", "Start date", "date"),
            ("end_date", "End date", "date"), ("currently_working", "Currently working", "checkbox"),
            ("location", "Location", "text"), ("responsibilities", "Responsibilities", "area"),
            ("achievements", "Achievements", "area"), ("technologies_used", "Technologies used", "text"),
        ]
    if table == "profile_projects":
        return [
            ("project_name", "Project name", "text"), ("description", "Description", "area"),
            ("technologies_used", "Technologies used", "text"), ("project_url", "Project URL", "text"),
            ("github_url", "GitHub URL", "text"), ("role_and_contributions", "Role and contributions", "area"),
            ("key_achievements", "Key achievements", "area"),
        ]
    return [
        ("certification_name", "Certification name", "text"), ("issuing_organization", "Issuing organization", "text"),
        ("issue_date", "Issue date", "date"), ("expiration_date", "Expiration date", "date"),
        ("credential_url", "Credential URL", "text"), ("achievement_description", "Achievement description", "area"),
    ]


def _render_skills(runtime: Runtime, owner: str) -> None:
    rows = runtime.database.list_profile_rows(owner, "profile_skills")
    if rows:
        st.dataframe(
            [{"Category": row["category"], "Skill": row["skill_name"]} for row in rows],
            hide_index=True,
            use_container_width=True,
        )
    with st.form("add_profile_skill"):
        category = st.selectbox("Skill category", SKILL_CATEGORIES)
        skill = st.text_input("Skill")
        add = st.form_submit_button("Add skill", type="primary")
    if add:
        if not skill.strip():
            st.error("Enter a skill name.")
        else:
            try:
                runtime.database.save_profile_row(owner, "profile_skills", {"category": category, "skill_name": skill})
                st.success("Skill added.")
                st.rerun()
            except Exception as error:
                st.error(str(error))
    for row in rows:
        if st.button(f"Delete {row['skill_name']}", key=f"delete_skill_{row['id']}"):
            runtime.database.delete_profile_row(owner, "profile_skills", row["id"])
            st.rerun()


def _render_preferences(runtime: Runtime, owner: str) -> None:
    existing = runtime.database.get_profile_preferences(owner)
    values = dict(existing) if existing else {}
    with st.form("profile_preferences"):
        values["preferred_job_titles"] = st.text_input("Preferred job titles", value=str(values.get("preferred_job_titles", "")))
        values["target_industries"] = st.text_input("Target industries", value=str(values.get("target_industries", "")))
        values["preferred_locations"] = st.text_input("Preferred locations", value=str(values.get("preferred_locations", "")))
        values["work_preference"] = st.selectbox("Work preference", ("", "Remote", "Hybrid", "Onsite"), index=("","Remote","Hybrid","Onsite").index(str(values.get("work_preference", ""))) if str(values.get("work_preference", "")) in ("","Remote","Hybrid","Onsite") else 0)
        values["minimum_salary"] = st.text_input("Minimum expected salary", value=str(values.get("minimum_salary", "")))
        values["preferred_employment_type"] = st.text_input("Preferred employment type", value=str(values.get("preferred_employment_type", "")))
        values["notice_period"] = st.text_input("Notice period", value=str(values.get("notice_period", "")))
        values["experience_level"] = st.text_input("Experience level", value=str(values.get("experience_level", "")))
        values["availability"] = st.text_input("Availability", value=str(values.get("availability", "")))
        save = st.form_submit_button("Save career preferences", type="primary")
    if save:
        runtime.database.save_profile_preferences(owner, values)
        st.success("Career preferences saved.")
        st.rerun()


def _render_resumes(runtime: Runtime, owner: str) -> None:
    resumes = runtime.database.list_resumes(owner)
    if not resumes:
        st.info("Upload a resume in the setup panel or on this tab.")
        return
    for resume in resumes:
        with st.container(border=True):
            c1, c2, c3 = st.columns([3, 1, 1])
            c1.markdown(f"**{resume['display_name']}**" + (" · Primary" if resume["is_primary"] else ""))
            c1.caption(f"{round(resume['file_size'] / 1024, 1)} KB · {resume['uploaded_at']}")
            path = resume_file_path(owner, str(resume["stored_filename"]))
            if path.is_file():
                c1.download_button(
                    "Download",
                    path.read_bytes(),
                    file_name=str(resume["original_filename"]),
                    mime=str(resume["mime_type"]),
                    key=f"download_resume_{resume['id']}",
                )
            if c2.button("Set primary", key=f"primary_resume_{resume['id']}", disabled=bool(resume["is_primary"])):
                runtime.database.set_primary_resume(owner, resume["id"])
                st.rerun()
            if c3.button("Delete", key=f"delete_resume_{resume['id']}"):
                stored_name = runtime.database.delete_resume(owner, resume["id"])
                if stored_name:
                    path = resume_file_path(owner, stored_name)
                    if path.is_file():
                        path.unlink()
                st.rerun()
