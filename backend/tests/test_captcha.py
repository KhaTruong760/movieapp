"""Unit tests for verify_turnstile_token.

These test one function on its own, with no app, HTTP client or database.
requests.post is replaced so Cloudflare is never contacted.
"""

import requests

from app.services import captcha


class FakeResponse:
    """Stands in for a requests.Response. Only json() is needed here."""

    def __init__(self, json_body):
        self.json_body = json_body

    def json(self):
        return self.json_body


def test_empty_token_is_rejected_without_calling_cloudflare(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("Cloudflare should not be called for an empty token")

    monkeypatch.setattr(captcha.requests, "post", fail_if_called)

    assert captcha.verify_turnstile_token("", "127.0.0.1") is False


def test_token_confirmed_by_cloudflare_is_accepted(monkeypatch):
    def fake_post(url, data, timeout):
        return FakeResponse({"success": True})

    monkeypatch.setattr(captcha.requests, "post", fake_post)

    assert captcha.verify_turnstile_token("valid-token", "127.0.0.1") is True


def test_token_rejected_by_cloudflare_is_rejected(monkeypatch):
    def fake_post(url, data, timeout):
        return FakeResponse({"success": False, "error-codes": ["timeout-or-duplicate"]})

    monkeypatch.setattr(captcha.requests, "post", fake_post)

    assert captcha.verify_turnstile_token("old-token", "127.0.0.1") is False


def test_network_error_rejects_the_token(monkeypatch):
    # "Fail closed": if we cannot ask Cloudflare, we must not let the
    # request through just because the check could not run.
    def fake_post(url, data, timeout):
        raise requests.ConnectionError("network is down")

    monkeypatch.setattr(captcha.requests, "post", fake_post)

    assert captcha.verify_turnstile_token("some-token", "127.0.0.1") is False
