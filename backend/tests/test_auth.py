"""Tests for register, login, logout and the current-user endpoint."""

from app.models import User
from app.routers import auth as auth_router


def make_register_body(username="bob", email="bob@example.com", password="bob-password-123"):
    return {
        "username": username,
        "email": email,
        "password": password,
        "captcha_token": "any-token-the-fake-accepts",
    }


# --- Register ---------------------------------------------------------------


async def test_register_creates_user(client, db_session):
    response = await client.post("/api/v1/register", json=make_register_body())

    assert response.status_code == 201
    assert response.json() == {"message": "Registration successful"}

    saved_user = db_session.query(User).filter_by(username="bob").one()
    assert saved_user.email == "bob@example.com"


async def test_register_stores_a_hash_not_the_plain_password(client, db_session):
    await client.post("/api/v1/register", json=make_register_body(password="bob-password-123"))

    saved_user = db_session.query(User).filter_by(username="bob").one()
    assert saved_user.password != "bob-password-123"
    # bcrypt hashes always start with "$2".
    assert saved_user.password.startswith("$2")


async def test_register_duplicate_username_returns_409(client, registered_user, db_session):
    body = make_register_body(username=registered_user["username"], email="different@example.com")

    response = await client.post("/api/v1/register", json=body)

    assert response.status_code == 409
    assert response.json() == {"error": "Username already exists"}
    # The response says "no", but also check the database really has one row.
    matching_users = db_session.query(User).filter_by(username=registered_user["username"]).count()
    assert matching_users == 1


async def test_register_duplicate_email_returns_409(client, registered_user):
    body = make_register_body(username="someone-else", email=registered_user["email"])

    response = await client.post("/api/v1/register", json=body)

    assert response.status_code == 409
    assert response.json() == {"error": "Email already exists"}


async def test_register_rejected_when_captcha_fails(client, db_session, monkeypatch):
    # The autouse fake accepts every token. For this one test, replace it
    # with a fake that rejects every token.
    def always_reject(token, client_ip):
        return False

    monkeypatch.setattr(auth_router, "verify_turnstile_token", always_reject)

    response = await client.post("/api/v1/register", json=make_register_body())

    assert response.status_code == 400
    assert "CAPTCHA" in response.json()["error"]
    assert db_session.query(User).count() == 0


async def test_register_with_missing_field_returns_400(client):
    body = make_register_body()
    del body["password"]

    response = await client.post("/api/v1/register", json=body)

    assert response.status_code == 400
    assert response.json() == {"error": "Invalid request payload"}


# --- Login ------------------------------------------------------------------


async def test_login_with_correct_password(client, registered_user):
    login_body = {
        "username": registered_user["username"],
        "password": registered_user["password"],
    }

    response = await client.post("/api/v1/login", json=login_body)

    assert response.status_code == 200
    returned_user = response.json()["user"]
    assert returned_user["username"] == registered_user["username"]
    assert returned_user["email"] == registered_user["email"]
    # The response must never include the password, hashed or not.
    assert "password" not in returned_user


async def test_login_with_wrong_password_returns_401(client, registered_user):
    login_body = {"username": registered_user["username"], "password": "wrong-password"}

    response = await client.post("/api/v1/login", json=login_body)

    assert response.status_code == 401
    assert response.json() == {"error": "Invalid credentials"}


async def test_login_with_unknown_username_returns_same_401(client):
    # Same status and message as a wrong password, so an attacker cannot
    # use the login form to find out which usernames exist.
    login_body = {"username": "nobody", "password": "whatever"}

    response = await client.post("/api/v1/login", json=login_body)

    assert response.status_code == 401
    assert response.json() == {"error": "Invalid credentials"}


# --- Session: current user and logout ----------------------------------------


async def test_current_user_requires_login(client):
    response = await client.get("/api/v1/user")

    assert response.status_code == 401


async def test_current_user_after_login(logged_in_client, registered_user):
    response = await logged_in_client.get("/api/v1/user")

    assert response.status_code == 200
    assert response.json()["user"]["username"] == registered_user["username"]


async def test_logout_ends_the_session(logged_in_client):
    logout_response = await logged_in_client.post("/api/v1/logout")
    assert logout_response.status_code == 200

    # The same client, with whatever cookie it now holds, is logged out.
    user_response = await logged_in_client.get("/api/v1/user")
    assert user_response.status_code == 401


async def test_logout_without_login_returns_401(client):
    response = await client.post("/api/v1/logout")

    assert response.status_code == 401
