"""Google credentials for Search Console: OAuth sign-in for Google accounts, or service account keys."""
import base64
import json
from urllib.parse import urlencode

import requests

from .. import crypto
from ..config import settings

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"


class AuthError(RuntimeError):
    pass


def authorization_url(state: str) -> str:
    params = {
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": settings.oauth_redirect_uri,
        "response_type": "code",
        "scope": f"openid email {SCOPE}",
        "access_type": "offline",  # we need a refresh token for scheduled runs
        "prompt": "select_account consent",  # always ask which account, and always return a refresh token
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _email_from_id_token(id_token: str) -> str:
    # The token came straight from Google's token endpoint over HTTPS, so its claims can be read as is.
    try:
        payload = id_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("email", "")
    except (IndexError, ValueError):
        return ""


def exchange_code(code: str) -> tuple[str, str]:
    """Trade the sign-in code for (email, refresh token)."""
    try:
        resp = requests.post(TOKEN_URL, timeout=30, data={
            "code": code,
            "client_id": settings.google_oauth_client_id,
            "client_secret": settings.google_oauth_client_secret,
            "redirect_uri": settings.oauth_redirect_uri,
            "grant_type": "authorization_code",
        })
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise AuthError(f"Couldn't finish Google sign-in: {exc}") from exc
    if resp.status_code != 200:
        raise AuthError(f"Google sign-in failed: {data.get('error_description') or data.get('error') or resp.status_code}")
    if SCOPE not in data.get("scope", "").split():
        raise AuthError("Search Console access wasn't granted. Connect again and leave the Search Console permission ticked.")
    if not data.get("refresh_token"):
        raise AuthError("Google didn't return a long-lived token. Remove this app's access in your Google account settings and connect again.")
    return _email_from_id_token(data.get("id_token", "")), data["refresh_token"]


def revoke(account) -> None:
    """Best effort: when a Google account is removed, tell Google to drop this app's access too."""
    if account.kind != "oauth":
        return
    try:
        token = crypto.decrypt(account.secret)["refresh_token"]
        requests.post(REVOKE_URL, data={"token": token}, timeout=15)
    except (ValueError, KeyError, requests.RequestException):
        pass


def parse_service_account_key(raw: bytes) -> dict:
    try:
        info = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise AuthError("That file isn't a JSON key file.") from exc
    if not isinstance(info, dict) or info.get("type") != "service_account" \
            or not info.get("client_email") or not info.get("private_key"):
        raise AuthError("That JSON file isn't a service account key. In Google Cloud, open the service "
                        "account, then Keys > Add key > Create new key > JSON.")
    return info


def credentials(account):
    """google-auth credentials for a stored account; they refresh their own access tokens."""
    from google.oauth2 import credentials as user_credentials
    from google.oauth2 import service_account

    data = crypto.decrypt(account.secret)
    if account.kind == "oauth":
        if not settings.oauth_configured:
            raise AuthError("GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET must be set in .env "
                            f"to use the Google account {account.email}.")
        return user_credentials.Credentials(
            token=None,
            refresh_token=data["refresh_token"],
            client_id=settings.google_oauth_client_id,
            client_secret=settings.google_oauth_client_secret,
            token_uri=TOKEN_URL,
        )
    return service_account.Credentials.from_service_account_info(data, scopes=[SCOPE])
