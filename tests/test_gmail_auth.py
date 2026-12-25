from urllib.parse import parse_qs, urlparse

from modules.gmail_auth import EMAIL_SCOPE, GMAIL_METADATA_SCOPE, GMAIL_SEND_SCOPE, build_authorization_url


def test_oauth_requests_only_required_mail_and_account_scopes():
    url = build_authorization_url("client-id", "http://localhost:8501", "state-token")
    parameters = parse_qs(urlparse(url).query)
    assert set(parameters["scope"][0].split()) == {GMAIL_SEND_SCOPE, GMAIL_METADATA_SCOPE, EMAIL_SCOPE}
    assert parameters["state"] == ["state-token"]
    assert parameters["redirect_uri"] == ["http://localhost:8501"]
