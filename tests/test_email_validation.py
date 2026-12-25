from modules.contact_manager import review_contacts
from modules.email_validator import normalize_email


def test_normalize_valid_email_and_reject_invalid_values():
    assert normalize_email("  Person@Example.com ") == "person@example.com"
    assert normalize_email("not-an-email") is None
    assert normalize_email(" ") is None


def test_review_deduplicates_case_insensitively_and_tracks_invalids():
    report = review_contacts(["One@example.com", "one@EXAMPLE.com", "bad", "", "two@example.com"])
    assert report.valid == ("one@example.com", "two@example.com")
    assert report.duplicates == ("one@EXAMPLE.com",)
    assert report.invalid == ("bad",)
