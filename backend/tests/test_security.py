"""Tests for the Week 2 hardening: rate limiting, CORS and cookie flags."""


async def test_sixth_login_attempt_in_a_minute_returns_429(client):
    wrong_login = {"username": "alice", "password": "guess"}

    # The first five attempts are allowed (and fail normally, wrong password).
    for attempt_number in range(1, 6):
        response = await client.post("/api/v1/login", json=wrong_login)
        assert response.status_code == 401, f"attempt {attempt_number} was blocked too early"

    sixth_response = await client.post("/api/v1/login", json=wrong_login)
    assert sixth_response.status_code == 429


async def test_listed_origin_gets_cors_headers(client):
    response = await client.get("/api/v1/", headers={"Origin": "http://localhost:5173"})

    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert response.headers.get("access-control-allow-credentials") == "true"


async def test_unlisted_origin_gets_no_cors_headers(client):
    response = await client.get("/api/v1/", headers={"Origin": "https://evil.example"})

    # The server still answers (CORS is enforced by the browser, not the
    # server), but without this header the browser will not let the
    # malicious page read the response.
    assert "access-control-allow-origin" not in response.headers


async def test_session_cookie_is_httponly_and_samesite_lax(client, registered_user):
    login_body = {
        "username": registered_user["username"],
        "password": registered_user["password"],
    }

    response = await client.post("/api/v1/login", json=login_body)

    set_cookie_header = response.headers["set-cookie"].lower()
    # HttpOnly: JavaScript on the page (including injected scripts) cannot read it.
    assert "httponly" in set_cookie_header
    # SameSite=Lax: other sites cannot make the browser send it with a POST.
    assert "samesite=lax" in set_cookie_header
