from datetime import date, timedelta

from modules.analytics import dashboard_metrics
from modules.campaign_manager import CampaignManager


def test_dashboard_counts_valid_invalid_and_duplicate_recipients(database):
    manager = CampaignManager(database)
    manager.create_campaign(
        "sender@example.com",
        "Campaign",
        "Subject",
        "Body",
        ["valid@example.com", "invalid", "VALID@example.com"],
        0,
        10,
    )
    application = database.list_applications("sender@example.com")[0]
    database.add_follow_up(
        "sender@example.com",
        application["id"],
        (date.today() - timedelta(days=1)).isoformat(),
        "Check status",
    )
    metrics = dashboard_metrics(database, "sender@example.com")
    assert metrics["campaigns"] == 1
    assert metrics["recipients"] == 3
    assert metrics["valid"] == 1
    assert metrics["invalid"] == 1
    assert metrics["duplicates"] == 1
    assert metrics["follow_ups_due"] == 1
