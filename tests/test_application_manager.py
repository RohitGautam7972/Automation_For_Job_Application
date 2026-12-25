from modules.application_manager import analyze_duplicates
from modules.campaign_manager import CampaignManager


def test_duplicate_report_finds_prior_submitted_opportunity(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com",
        "Acme outreach",
        "Application for engineer",
        "Hello",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Software Engineer",
        job_link="https://jobs.example/acme-engineer",
    )
    application = database.list_applications("sender@example.com")[0]
    database.update_application_email_status("sender@example.com", application["id"], "SUBMITTED")

    report = analyze_duplicates(
        database,
        "sender@example.com",
        ["RECRUITER@example.com", "new@example.com"],
        company_name="Acme",
        job_position="Software Engineer",
        job_link="https://jobs.example/acme-engineer",
    )

    assert report.total_uploaded == 2
    assert report.unique_emails == 2
    assert report.blocked_duplicates == ("recruiter@example.com",)
    assert report.new_eligible == ("new@example.com",)
    assert report.previously_used[0].campaign_name == "Acme outreach"
    assert database.get_application("sender@example.com", application["id"])["campaign_id"] == campaign_id


def test_duplicate_setting_allows_different_position_by_default_and_can_block_it(database):
    manager = CampaignManager(database)
    manager.create_campaign(
        "sender@example.com",
        "First",
        "Subject",
        "Body",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Designer",
    )
    application = database.list_applications("sender@example.com")[0]
    database.update_application_email_status("sender@example.com", application["id"], "SUBMITTED")

    report = analyze_duplicates(
        database,
        "sender@example.com",
        ["recruiter@example.com"],
        company_name="Acme",
        job_position="Engineer",
    )
    assert report.new_eligible == ("recruiter@example.com",)

    database.set_block_previously_contacted("sender@example.com", True)
    blocked_report = analyze_duplicates(
        database,
        "sender@example.com",
        ["recruiter@example.com"],
        company_name="Acme",
        job_position="Engineer",
    )
    assert blocked_report.blocked_duplicates == ("recruiter@example.com",)


def test_unsent_draft_does_not_block_creating_another_campaign(database):
    manager = CampaignManager(database)
    owner = "sender@example.com"
    campaign_id = manager.create_campaign(
        owner,
        "First draft",
        "Subject",
        "Body",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Engineer",
    )

    report = analyze_duplicates(
        database,
        owner,
        ["recruiter@example.com"],
        company_name="Acme",
        job_position="Engineer",
    )
    second_campaign_id = manager.create_campaign(
        owner,
        "Second draft",
        "Subject",
        "Body",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Engineer",
    )

    assert database.get_campaign(owner, campaign_id)["status"] == "draft"
    assert report.blocked_duplicates == ()
    assert report.new_eligible == ("recruiter@example.com",)
    assert database.list_recipients(owner, second_campaign_id)[0]["status"] == "pending"


def test_active_pending_campaign_still_blocks_a_duplicate(database):
    manager = CampaignManager(database)
    owner = "sender@example.com"
    campaign_id = manager.create_campaign(
        owner,
        "Queued campaign",
        "Subject",
        "Body",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Engineer",
    )
    manager.start_or_resume(owner, campaign_id)

    report = analyze_duplicates(
        database,
        owner,
        ["recruiter@example.com"],
        company_name="Acme",
        job_position="Engineer",
    )

    assert report.blocked_duplicates == ("recruiter@example.com",)
    assert report.review_required == ("recruiter@example.com",)


def test_duplicate_report_includes_campaigns_created_before_application_tracking(database):
    manager = CampaignManager(database)
    campaign_id = manager.create_campaign(
        "sender@example.com",
        "Legacy campaign",
        "Legacy subject",
        "Body",
        ["old@example.com"],
        0,
        10,
    )
    with database.transaction() as connection:
        connection.execute("DELETE FROM applications WHERE campaign_id = ?", (campaign_id,))
        connection.execute("UPDATE campaign_recipients SET application_id = NULL WHERE campaign_id = ?", (campaign_id,))

    report = analyze_duplicates(database, "sender@example.com", ["old@example.com"])

    assert len(report.previously_used) == 1
    assert report.previously_used[0].campaign_name == "Legacy campaign"
    assert report.previously_used[0].email_subject == "Legacy subject"


def test_duplicate_report_counts_extra_uploaded_rows_and_lists_file_only_duplicates(database):
    report = analyze_duplicates(
        database,
        "sender@example.com",
        ["Same@example.com", "same@example.com", "new@example.com", "invalid"],
    )

    assert report.total_uploaded == 4
    assert report.unique_emails == 2
    assert report.repeated_within_file == 1
    assert report.new_eligible == ("same@example.com", "new@example.com")
    assert report.current_duplicates[0].email == "same@example.com"
    assert report.current_duplicates[0].uploaded_count == 2
    assert report.duplicate_details[0].previously_used is False


def test_uncertain_prior_send_is_blocked_for_review_and_owner_history_is_private(database):
    manager = CampaignManager(database)
    manager.create_campaign(
        "sender@example.com",
        "First application",
        "Subject",
        "Body",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Engineer",
    )
    application = database.list_applications("sender@example.com")[0]
    database.update_application_email_status(
        "sender@example.com", application["id"], "UNCERTAIN"
    )

    same_owner = analyze_duplicates(
        database,
        "sender@example.com",
        ["recruiter@example.com"],
        company_name="Acme",
        job_position="Engineer",
    )
    assert same_owner.blocked_duplicates == ("recruiter@example.com",)
    assert same_owner.review_required == ("recruiter@example.com",)
    assert same_owner.new_eligible == ()
    assert same_owner.duplicate_details[0].email_status == "UNCERTAIN"

    database.save_account("other@example.com", "other-encrypted")
    other_owner = analyze_duplicates(database, "other@example.com", ["recruiter@example.com"])
    assert other_owner.previously_used == ()
    assert other_owner.new_eligible == ("recruiter@example.com",)


def test_successfully_submitted_address_is_blocked_when_opportunity_is_unspecified(database):
    manager = CampaignManager(database)
    manager.create_campaign(
        "sender@example.com",
        "First application",
        "Subject",
        "Body",
        ["recruiter@example.com"],
        0,
        10,
        company_name="Acme",
        job_position="Engineer",
    )
    application = database.list_applications("sender@example.com")[0]
    database.update_application_email_status("sender@example.com", application["id"], "SUBMITTED")

    report = analyze_duplicates(database, "sender@example.com", ["recruiter@example.com"])

    assert report.blocked_duplicates == ("recruiter@example.com",)
    assert report.review_required == ("recruiter@example.com",)
    assert report.new_eligible == ()
