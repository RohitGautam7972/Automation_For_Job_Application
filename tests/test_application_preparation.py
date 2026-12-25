from modules.application_preparation import build_preparation_context, generate_application_drafts


def test_generated_preparation_drafts_use_only_saved_profile_data():
    context = build_preparation_context(
        {
            "full_name": "Jane Candidate",
            "professional_email": "jane@example.com",
            "professional_headline": "Backend Engineer",
            "professional_summary": "Engineer with a focus on reliable systems.",
        },
        [{"skill_name": "Python"}, {"skill_name": "PostgreSQL"}],
        [{"degree": "BSc", "specialization": "Computer Science", "institution_name": "Example University"}],
        [{"designation": "Software Engineer", "company_name": "Example Labs"}],
        [{"project_name": "Job API"}],
    )

    drafts = generate_application_drafts(
        context,
        company_name="Acme",
        job_title="Backend Engineer",
        recruiter_name="Alex",
        job_description="Build APIs with Python and PostgreSQL.",
    )

    assert "Jane Candidate" in drafts["cover_letter"]
    assert "Python" in drafts["suggested_skills"]
    assert "PostgreSQL" in drafts["suggested_skills"]
    assert "jane@example.com" in drafts["email_content"]
    assert drafts["subject"] == "Application: Backend Engineer — Acme"


def test_application_preparation_persists_and_updates_without_duplicates(database):
    database.save_profile(
        "sender@example.com",
        {
            "full_name": "Jane Candidate",
            "professional_email": "jane@example.com",
            "professional_headline": "Backend Engineer",
        },
    )
    application_id = database.create_application(
        "sender@example.com",
        None,
        None,
        company_name="Acme",
        job_position="Backend Engineer",
        job_link="https://jobs.example/acme/backend",
        status="Preparing",
        job_description="Build APIs",
    )
    database.update_application_preparation(
        "sender@example.com",
        application_id,
        job_description="Build APIs with Python",
        resume_id=None,
        resume_used="General.pdf",
        cover_letter="Dear Hiring Team",
        email_subject="Application: Backend Engineer",
        email_content="Hello",
        personal_notes="Tailored for the API role",
    )

    application = database.get_application("sender@example.com", application_id)
    assert application["job_description"] == "Build APIs with Python"
    assert application["cover_letter"] == "Dear Hiring Team"
    assert application["personal_notes"] == "Tailored for the API role"
    assert application["preparation_status"] == "Prepared"
    assert database.find_application_by_opportunity(
        "sender@example.com",
        company_name="Acme",
        job_position="Backend Engineer",
        job_link="https://jobs.example/acme/backend",
    )["id"] == application_id


def test_application_preparation_is_owner_scoped(database):
    database.save_account("other@example.com", "other-encrypted")
    application_id = database.create_application(
        "sender@example.com",
        None,
        None,
        company_name="Private Co",
        job_position="Engineer",
        status="Preparing",
    )

    assert database.find_application_by_opportunity(
        "sender@example.com",
        company_name="Private Co",
        job_position="Engineer",
    )["id"] == application_id
    assert database.find_application_by_opportunity(
        "other@example.com",
        company_name="Private Co",
        job_position="Engineer",
    ) is None
