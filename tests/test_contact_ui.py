from __future__ import annotations

from streamlit.testing.v1 import AppTest

from components import shared
from components.shared import Runtime
from config.settings import Settings
from database.db import Database
from modules.campaign_manager import CampaignManager
from modules.sending_engine import SendingEngine


def _app_test_with_account(monkeypatch, tmp_path):
    database = Database(tmp_path / "contacts.sqlite3")
    owner = "sender@example.com"
    database.save_account(owner, "encrypted-placeholder")
    manager = CampaignManager(database)
    runtime = Runtime(
        settings=Settings.from_env(),
        database=database,
        manager=manager,
        cipher=None,
        engine=SendingEngine(database, manager, lambda _: None),
        cipher_error="Test credentials are not configured.",
    )
    monkeypatch.setattr(shared, "get_runtime", lambda: runtime)
    app = AppTest.from_file("app.py")
    app.session_state[f"contacts_working_{owner}"] = [
        "first@example.com",
        "second@example.com",
    ]
    app.session_state["authenticated_user_email"] = owner
    app.run(timeout=30)
    app.sidebar.radio[0].set_value("Contacts")
    app.run(timeout=30)
    assert not app.exception
    return app, runtime, owner


def test_clear_imported_list_removes_unsaved_spreadsheet_contacts(monkeypatch, tmp_path):
    app, _, owner = _app_test_with_account(monkeypatch, tmp_path)

    clear_button = next(button for button in app.button if button.label == "Clear imported list")
    clear_button.click()
    app.run(timeout=30)

    assert app.session_state[f"contacts_working_{owner}"] == []
    assert app.session_state[f"contacts_uploader_version_{owner}"] == 1
    assert any("No imported or manually entered addresses" in item.value for item in app.caption)


def test_delete_all_saved_contacts_also_clears_imported_list(monkeypatch, tmp_path):
    app, runtime, owner = _app_test_with_account(monkeypatch, tmp_path)
    runtime.database.save_contacts(owner, ["saved@example.com"])
    app.session_state[f"contacts_working_{owner}"] = ["saved@example.com", "unsaved@example.com"]
    app.run(timeout=30)
    app.sidebar.radio[0].set_value("Contacts")
    app.run(timeout=30)

    confirm_clear = next(
        checkbox
        for checkbox in app.checkbox
        if "permanently deletes all saved contact addresses" in checkbox.label
    )
    confirm_clear.set_value(True)
    app.run(timeout=30)

    clear_button = next(button for button in app.button if button.label == "Delete all saved contacts")
    clear_button.click()
    app.run(timeout=30)

    assert runtime.database.list_contacts(owner) == []
    assert app.session_state[f"contacts_working_{owner}"] == []


def test_dashboard_quick_action_opens_compose_page(monkeypatch, tmp_path):
    app, _, _ = _app_test_with_account(monkeypatch, tmp_path)
    app.sidebar.radio[0].set_value("Dashboard")
    app.run(timeout=30)

    next(button for button in app.button if button.label == "Create campaign").click()
    app.run(timeout=30)

    assert app.sidebar.radio[0].value == "Compose campaign"
    assert not app.exception


def test_compose_preview_updates_as_subject_is_edited(monkeypatch, tmp_path):
    app, _, _ = _app_test_with_account(monkeypatch, tmp_path)
    app.sidebar.radio[0].set_value("Compose campaign")
    app.run(timeout=30)

    subject = next(field for field in app.text_input if field.label == "Email subject")
    subject.set_value("Preview updates immediately")
    app.run(timeout=30)

    assert any("Preview updates immediately" in item.value for item in app.markdown)
    assert not app.exception


def test_legacy_account_selector_cannot_switch_the_authenticated_workspace(monkeypatch, tmp_path):
    app, runtime, owner = _app_test_with_account(monkeypatch, tmp_path)
    other_owner = "other@example.com"
    runtime.database.save_account(other_owner, "other-encrypted")
    runtime.database.save_contacts(other_owner, ["private@example.com"])
    app.session_state["active_account"] = other_owner
    app.sidebar.radio[0].set_value("Contacts")
    app.run(timeout=30)

    assert app.session_state["authenticated_user_email"] == owner
    assert any("No contacts have been saved yet." in item.value for item in app.caption)
    assert not any(field.label == "Active sender" for field in app.selectbox)
    assert not app.exception


def test_session_without_google_identity_cannot_access_connected_account_data(monkeypatch, tmp_path):
    app, _, _ = _app_test_with_account(monkeypatch, tmp_path)
    app.session_state["authenticated_user_email"] = None
    app.session_state["active_account"] = "sender@example.com"
    app.sidebar.radio[0].set_value("Dashboard")
    app.run(timeout=30)

    assert any("Sign in with Google to open your private workspace." in item.value for item in app.info)
    assert not app.exception


def test_compose_displays_duplicate_counts_and_prior_campaign_details(monkeypatch, tmp_path):
    app, runtime, owner = _app_test_with_account(monkeypatch, tmp_path)
    runtime.manager.create_campaign(
        owner,
        "Previous application",
        "Engineer application",
        "Hello",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Engineer",
    )
    application = runtime.database.list_applications(owner)[0]
    runtime.database.update_application_email_status(owner, application["id"], "SUBMITTED")
    app.session_state[f"contacts_working_{owner}"] = [
        "recruiter@example.com",
        "RECRUITER@example.com",
        "new@example.com",
    ]
    app.sidebar.radio[0].set_value("Compose campaign")
    app.run(timeout=30)

    metrics = {metric.label: metric.value for metric in app.metric}
    assert str(metrics["Total uploaded"]) == "3"
    assert str(metrics["Unique recipients"]) == "2"
    assert str(metrics["Repeated within file"]) == "1"
    assert str(metrics["Previously used"]) == "1"
    assert str(metrics["Eligible for sending"]) == "1"
    assert str(metrics["Blocked"]) == "1"
    history = app.dataframe[0].value
    assert history.loc[0, "Previous campaign"] == "Previous application"
    assert history.loc[0, "Email"] == "recruiter@example.com"
    assert not app.exception


def test_compose_allows_recipients_in_an_unsent_draft(monkeypatch, tmp_path):
    app, runtime, owner = _app_test_with_account(monkeypatch, tmp_path)
    runtime.manager.create_campaign(
        owner,
        "Unsent draft",
        "Engineer application",
        "Hello",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Engineer",
    )
    app.session_state[f"contacts_working_{owner}"] = ["recruiter@example.com"]
    app.sidebar.radio[0].set_value("Compose campaign")
    app.run(timeout=30)

    metrics = {metric.label: metric.value for metric in app.metric}
    assert str(metrics["Eligible for sending"]) == "1"
    assert str(metrics["Blocked"]) == "0"
    assert str(metrics["Previously used"]) == "0"
    assert not app.exception


def test_load_template_restores_campaign_name_resume_and_delay(monkeypatch, tmp_path):
    app, runtime, owner = _app_test_with_account(monkeypatch, tmp_path)
    resume_id = runtime.database.add_resume(
        owner,
        display_name="Candidate.pdf",
        original_filename="Candidate.pdf",
        stored_filename="candidate.pdf",
        mime_type="application/pdf",
        file_size=100,
    )
    runtime.database.save_template(
        owner,
        "Engineer campaign",
        "Application subject",
        "Application body",
        resume_id=resume_id,
        resume_used="Candidate.pdf",
        delay_seconds=5.5,
    )
    app.session_state[f"contacts_working_{owner}"] = ["recruiter@example.com"]
    app.sidebar.radio[0].set_value("Compose campaign")
    app.run(timeout=30)
    app.selectbox[0].set_value("Engineer campaign")
    app.run(timeout=30)

    next(button for button in app.button if button.label == "Load template").click()
    app.run(timeout=30)

    assert next(field for field in app.text_input if field.label == "Campaign name").value == "Engineer campaign"
    assert next(field for field in app.text_input if field.label == "Email subject").value == "Application subject"
    assert next(field for field in app.text_area if field.label == "Email message").value == "Application body"
    assert next(field for field in app.selectbox if field.label == "Resume attachment (optional)").value == resume_id
    assert next(field for field in app.number_input if field.label == "Delay between messages (seconds)").value == 5.5
    assert not app.exception


def test_applications_page_handles_sqlite_application_rows(monkeypatch, tmp_path):
    app, runtime, owner = _app_test_with_account(monkeypatch, tmp_path)
    runtime.database.create_application(
        owner,
        None,
        None,
        company_name="Acme",
        job_position="Engineer",
        preparation_status="Prepared",
        cover_letter="Dear Hiring Team",
        email_content="Hello",
    )

    app.sidebar.radio[0].set_value("My Applications")
    app.run(timeout=30)

    assert not app.exception
