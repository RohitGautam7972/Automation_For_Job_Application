from modules.profile_manager import extract_resume_text, parse_resume_text


def test_profile_persists_and_is_owner_scoped(database):
    database.save_profile(
        "sender@example.com",
        {
            "full_name": "Test Candidate",
            "professional_email": "candidate@example.com",
            "professional_headline": "Software Engineer",
        },
    )
    profile = database.get_profile("sender@example.com")
    assert profile["full_name"] == "Test Candidate"
    assert profile["professional_email"] == "candidate@example.com"
    assert database.get_profile("other@example.com") is None


def test_profile_schema_check_reports_missing_tables(database):
    assert database.missing_profile_schema() == []
    with database.transaction() as connection:
        connection.execute("DROP TABLE profile_preferences")
    assert database.missing_profile_schema() == ["table profile_preferences"]


def test_profile_section_crud_is_owner_scoped(database):
    database.save_account("other@example.com", "other-encrypted")
    row_id = database.save_profile_row(
        "sender@example.com",
        "profile_education",
        {"institution_name": "Example University", "degree": "BSc"},
    )
    database.save_profile_row(
        "sender@example.com",
        "profile_skills",
        {"category": "Programming languages", "skill_name": "Python"},
    )

    assert len(database.list_profile_rows("sender@example.com", "profile_education")) == 1
    assert database.list_profile_rows("other@example.com", "profile_education") == []

    database.delete_profile_row("sender@example.com", "profile_education", row_id)
    assert database.list_profile_rows("sender@example.com", "profile_education") == []


def test_resume_parsing_handles_txt_and_rejects_unsupported_format(database):
    text = extract_resume_text(
        "resume.txt",
        b"Jane Doe\nSoftware Engineer\njane@example.com\n+1 555 123 4567\nhttps://github.com/jane",
    )
    parsed = parse_resume_text(text)
    assert parsed["full_name"] == "Jane Doe"
    assert parsed["professional_email"] == "jane@example.com"
    assert parsed["github_url"] == "https://github.com/jane"
    assert "Python" not in [skill["skill_name"] for skill in parsed["skills"]]

    try:
        extract_resume_text("resume.exe", b"bad")
    except ValueError as error:
        assert "Unsupported" in str(error)
    else:
        raise AssertionError("Unsupported file type was accepted")


def test_resume_metadata_is_primary_and_owner_scoped(database):
    first = database.add_resume(
        "sender@example.com",
        display_name="General.pdf",
        original_filename="General.pdf",
        stored_filename="one.pdf",
        mime_type="application/pdf",
        file_size=100,
        is_primary=True,
    )
    second = database.add_resume(
        "sender@example.com",
        display_name="Backend.docx",
        original_filename="Backend.docx",
        stored_filename="two.docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        file_size=200,
    )
    assert database.get_resume("sender@example.com", first)["is_primary"] == 1
    assert database.get_resume("sender@example.com", second)["is_primary"] == 0
    assert database.get_resume("other@example.com", first) is None

    database.set_primary_resume("sender@example.com", second)
    assert database.get_resume("sender@example.com", first)["is_primary"] == 0
    assert database.get_resume("sender@example.com", second)["is_primary"] == 1
