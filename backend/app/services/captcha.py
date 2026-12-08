import requests

from app.config import settings

# Cloudflare's endpoint for checking a Turnstile token on the server.
TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

# Do not let a slow Cloudflare response hold the request open forever.
VERIFY_TIMEOUT_SECONDS = 10


def verify_turnstile_token(token: str, client_ip: str) -> bool:
    """Ask Cloudflare whether a Turnstile token from the browser is valid.

    The widget on the register page gives the browser a token once the
    visitor passes the check. That token proves nothing by itself, because
    anyone can send any string, so the server must confirm it with
    Cloudflare using the secret key.

    Each token can be verified only once and expires after 5 minutes.

    Returns True only when Cloudflare confirms the token. Any problem
    (empty token, network error, unexpected reply) returns False, so a
    request is never let through just because the check could not run.
    """
    if not token:
        return False

    form_data = {
        "secret": settings.TURNSTILE_SECRET_KEY,
        "response": token,
        # Optional, but helps Cloudflare spot tokens reused from elsewhere.
        "remoteip": client_ip,
    }

    try:
        response = requests.post(
            TURNSTILE_VERIFY_URL,
            data=form_data,
            timeout=VERIFY_TIMEOUT_SECONDS,
        )
        result = response.json()
    except (requests.RequestException, ValueError) as error:
        print(f"Turnstile verification could not be completed: {error}")
        return False

    if result.get("success") is True:
        return True

    # "error-codes" explains why, e.g. "timeout-or-duplicate" for a token
    # that was already used or is too old.
    print(f"Turnstile rejected a token: {result.get('error-codes')}")
    return False
