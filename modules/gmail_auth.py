from __future__ import annotations

import time
from urllib.parse import urlencode

import requests


AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v2/userinfo"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GMAIL_METADATA_SCOPE = "https://www.googleapis.com/auth/gmail.metadata"
EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"


class OAuthError(RuntimeError):
    pass


def build_authorization_url(client_id: str, redirect_uri: str, state: str) -> str:
    if not client_id:
        raise OAuthError("Set GOOGLE_CLIENT_ID in your .env file before connecting Gmail.")
    parameters = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": f"{GMAIL_SEND_SCOPE} {GMAIL_METADATA_SCOPE} {EMAIL_SCOPE}",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "state": state,
    }
    return f"{AUTHORIZATION_ENDPOINT}?{urlencode(parameters)}"


def exchange_code(code: str, client_id: str, client_secret: str, redirect_uri: str) -> dict[str, object]:
    try:
        response = requests.post(
            TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=20,
        )
    except requests.RequestException as error:
        raise OAuthError("Could not reach Google's token service. Check your connection and try again.") from error
    if response.status_code != 200:
        raise OAuthError(f"Google authorization failed (HTTP {response.status_code}). Check OAuth configuration.")
    token = _response_json(response)
    if not isinstance(token.get("access_token"), str):
        raise OAuthError("Google did not return an access token.")
    if not isinstance(token.get("refresh_token"), str):
        raise OAuthError("Google did not return a refresh token. Revoke prior access and try connecting again.")
    token["expires_at"] = int(time.time()) + int(token.get("expires_in", 3600))
    return token


def fetch_account_email(access_token: str) -> str:
    try:
        response = requests.get(
            USERINFO_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
    except requests.RequestException as error:
        raise OAuthError("Could not retrieve the authorized Gmail address from Google.") from error
    if response.status_code != 200:
        raise OAuthError(f"Google account lookup failed (HTTP {response.status_code}).")
    profile = _response_json(response)
    email = profile.get("email")
    if not isinstance(email, str) or "@" not in email or profile.get("verified_email") is not True:
        raise OAuthError("Google did not return a valid account email address.")
    return email.lower()


def _response_json(response: requests.Response) -> dict[str, object]:
    try:
        result = response.json()
    except requests.JSONDecodeError as error:
        raise OAuthError("Google returned an unreadable response.") from error
    if not isinstance(result, dict):
        raise OAuthError("Google returned an invalid response.")
    if response.status_code >= 400:
        raise OAuthError("Google rejected the request. Review the OAuth configuration.")
    return result
