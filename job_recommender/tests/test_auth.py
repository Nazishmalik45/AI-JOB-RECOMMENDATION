"""Pages 3-5: sign up, login and forgot / reset password."""
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db import connect                                   # noqa: E402
from tests.test_app import (RECRUITER_SIGNUP, SEEKER_SIGNUP, app, client,   # noqa: E402,F401
                            login, post, token)


def rows(app, sql, *args):
    conn = connect(app.config["DATABASE"])
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def run(app, sql, *args):
    conn = connect(app.config["DATABASE"])
    conn.execute(sql, args)
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- Page 3: sign up
def test_signup_page_has_every_required_control(client):
    html = client.get("/register").get_data(as_text=True)
    for text in ["Student / Fresh Graduate", "Experienced Job Seeker", "Recruiter / Employer",
                 'name="name"', 'name="email"', 'name="phone"', 'name="password"', 'name="confirm"',
                 "data-toggle-password", "data-strength", "Terms and Conditions", "Privacy Policy",
                 "Company name", "Company email", "Industry", "designation", "data-loading"]:
        assert text in html, text


@pytest.mark.parametrize("choice,stype", [("student", "student"), ("experienced", "experienced")])
def test_seeker_signup_stores_type_and_goes_to_profile_setup(app, client, choice, stype):
    r = post(client, "/register", dict(SEEKER_SIGNUP, role=choice, phone="+92 300 1234567"), page="/register")
    assert r.status_code == 302 and "/seeker/profile" in r.headers["Location"]
    user = rows(app, "SELECT * FROM users WHERE email = 't@example.com'")[0]
    assert user["role"] == "seeker" and user["seeker_type"] == stype
    assert user["phone"] == "+92 300 1234567"
    assert user["password_hash"] != "password1" and user["password_hash"].startswith(("scrypt:", "pbkdf2:"))
    assert "Registration successful" in client.get("/seeker/profile").get_data(as_text=True)


def test_recruiter_signup_saves_company_and_goes_to_recruiter_setup(app, client):
    r = post(client, "/register", RECRUITER_SIGNUP, page="/register")
    assert r.status_code == 302 and "/recruiter/profile" in r.headers["Location"]
    prof = rows(app, "SELECT * FROM recruiter_profiles")[-1]
    assert (prof["company_name"], prof["company_email"], prof["designation"]) == ("Acme Ltd", "hr@acme.example", "HR Lead")
    page = client.get("/recruiter/profile?setup=1").get_data(as_text=True)
    assert "Set up your company profile" in page and "Acme Ltd" in page
    assert 'value="Acme Ltd"' in client.get("/recruiter/jobs/new").get_data(as_text=True)   # prefilled


@pytest.mark.parametrize("missing", ["company_name", "company_email", "industry", "designation"])
def test_recruiter_company_fields_required(client, missing):
    data = dict(RECRUITER_SIGNUP)
    data[missing] = ""
    assert post(client, "/register", data, page="/register").status_code == 400


@pytest.mark.parametrize("change", [
    {"email": "not-an-email"},
    {"name": "A"},
    {"phone": "abc"},
    {"password": "short1", "confirm": "short1"},
    {"password": "onlyletters", "confirm": "onlyletters"},
    {"password": "12345678", "confirm": "12345678"},
    {"confirm": "different1"},
    {"accept_terms": ""},
    {"role": "admin"},
])
def test_signup_validation_rejects_bad_input(app, client, change):
    r = post(client, "/register", dict(SEEKER_SIGNUP, **change), page="/register")
    assert r.status_code == 400
    assert not rows(app, "SELECT 1 FROM users WHERE email = 't@example.com'")


def test_signup_keeps_entered_values_on_error(client):
    html = post(client, "/register", dict(SEEKER_SIGNUP, confirm="nope"), page="/register").get_data(as_text=True)
    assert "Passwords do not match." in html and 'value="Test User"' in html and 'value="t@example.com"' in html


def test_duplicate_email_is_rejected_case_insensitively(client):
    r = post(client, "/register", dict(SEEKER_SIGNUP, email="SEEKER@careerai.LOCAL"), page="/register")
    assert r.status_code == 400 and "already exists" in r.get_data(as_text=True)


def test_email_availability_endpoint(client):
    assert client.get("/register/check-email?email=free@example.com").get_json() == {"valid": True, "available": True}
    assert client.get("/register/check-email?email=seeker@careerai.local").get_json()["available"] is False
    assert client.get("/register/check-email?email=bad").get_json()["valid"] is False


# ---------------------------------------------------------------- Page 4: login
def test_login_page_has_required_controls(client):
    html = client.get("/login").get_data(as_text=True)
    for text in ["Remember me", "Forgot password?", "Create an account", "data-toggle-password", "data-loading"]:
        assert text in html


def test_login_redirects_each_role_to_its_dashboard(app):
    for email, pw, dest in [("seeker@careerai.local", "Seeker@123", "/seeker/dashboard"),
                            ("recruiter@careerai.local", "Recruit@123", "/recruiter/dashboard"),
                            ("admin@careerai.local", "Admin@12345", "/admin/dashboard")]:
        r = login(app.test_client(), email, pw)
        assert r.status_code == 302 and r.headers["Location"].endswith(dest)


def test_error_message_is_the_same_for_wrong_password_and_unknown_email(client):
    a = login(client, "seeker@careerai.local", "wrong").get_data(as_text=True)
    b = login(client, "ghost@example.com", "wrong").get_data(as_text=True)
    assert "Incorrect email or password" in a and "Incorrect email or password" in b


def test_remember_me_controls_cookie_lifetime(app):
    c = app.test_client()
    t = token(c)
    r = c.post("/login", data={"email": "seeker@careerai.local", "password": "Seeker@123", "csrf_token": t})
    assert "Expires" not in r.headers["Set-Cookie"]            # browser-session cookie
    c2 = app.test_client()
    t = token(c2)
    r = c2.post("/login", data={"email": "seeker@careerai.local", "password": "Seeker@123",
                                "remember": "1", "csrf_token": t})
    assert "Expires" in r.headers["Set-Cookie"]                # persistent cookie
    assert "HttpOnly" in r.headers["Set-Cookie"]


def test_lockout_after_repeated_failures_then_correct_password_still_blocked(client):
    for _ in range(5):
        assert login(client, "seeker@careerai.local", "wrong").status_code == 401
    assert login(client, "seeker@careerai.local", "Seeker@123").status_code == 429


def test_lockout_applies_to_unknown_emails_too(client):
    for _ in range(5):
        login(client, "ghost@example.com", "wrong")
    assert login(client, "ghost@example.com", "wrong").status_code == 429


def test_successful_login_clears_failed_attempts(app, client):
    for _ in range(3):
        login(client, "seeker@careerai.local", "wrong")
    assert login(client, "seeker@careerai.local", "Seeker@123").status_code == 302
    assert not rows(app, "SELECT 1 FROM login_attempts WHERE email = 'seeker@careerai.local'")


def test_logout_ends_session_and_protected_pages_are_not_cached(app):
    c = app.test_client()
    login(c, "seeker@careerai.local", "Seeker@123")
    r = c.get("/seeker/dashboard")
    assert r.status_code == 200 and "no-store" in r.headers["Cache-Control"]
    assert post(c, "/logout", page="/seeker/dashboard").status_code == 302
    assert c.get("/seeker/dashboard").status_code == 302


def test_logout_requires_post(app):
    c = app.test_client()
    login(c, "seeker@careerai.local", "Seeker@123")
    assert c.get("/logout").status_code == 405


def test_login_with_next_goes_back_to_the_page(app):
    c = app.test_client()
    t = token(c)
    r = c.post("/login?next=/seeker/applications", data={"email": "seeker@careerai.local",
                                                         "password": "Seeker@123", "csrf_token": t})
    assert r.headers["Location"].endswith("/seeker/applications")


# ---------------------------------------------------------------- Page 5: forgot / reset
def request_reset(client, email):
    return post(client, "/forgot-password", {"email": email}, page="/forgot-password")


def reset_link(app):
    body = app.config["OUTBOX"][-1]["body"]
    return re.search(r"http://localhost(/reset-password/\S+)", body).group(1)


def test_forgot_password_response_is_identical_for_known_and_unknown_email(app, client):
    known = request_reset(client, "seeker@careerai.local")
    unknown = request_reset(client, "nobody@example.com")
    assert known.status_code == unknown.status_code == 200
    assert known.get_data(as_text=True) == unknown.get_data(as_text=True)
    assert "If an account exists" in known.get_data(as_text=True)
    assert len(app.config["OUTBOX"]) == 1 and app.config["OUTBOX"][0]["to"] == "seeker@careerai.local"


def test_forgot_password_rejects_malformed_email(client):
    assert request_reset(client, "nope").status_code == 400


def test_token_is_stored_hashed_not_in_plain_text(app, client):
    request_reset(client, "seeker@careerai.local")
    tok = reset_link(app).rsplit("/", 1)[1]
    stored = rows(app, "SELECT token_hash FROM password_resets")[0]["token_hash"]
    assert tok not in stored and len(stored) == 64


def test_full_reset_flow(app, client):
    request_reset(client, "seeker@careerai.local")
    link = reset_link(app)
    page = client.get(link)
    assert page.status_code == 200 and page.headers["Referrer-Policy"] == "no-referrer"
    r = post(client, link, {"password": "BrandNew123", "confirm": "BrandNew123"}, page=link)
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert login(app.test_client(), "seeker@careerai.local", "Seeker@123").status_code == 401   # old password dead
    assert login(app.test_client(), "seeker@careerai.local", "BrandNew123").status_code == 302


def test_reset_link_is_single_use(app, client):
    request_reset(client, "seeker@careerai.local")
    link = reset_link(app)
    post(client, link, {"password": "BrandNew123", "confirm": "BrandNew123"}, page=link)
    assert client.get(link).status_code == 400
    assert "no longer valid" in client.get(link).get_data(as_text=True)


def test_expired_token_rejected(app, client):
    request_reset(client, "seeker@careerai.local")
    link = reset_link(app)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
    run(app, "UPDATE password_resets SET expires_at = ?", past)
    assert client.get(link).status_code == 400
    assert post(client, link, {"password": "BrandNew123", "confirm": "BrandNew123"}, page="/forgot-password").status_code == 400
    assert login(app.test_client(), "seeker@careerai.local", "Seeker@123").status_code == 302   # unchanged


def test_garbage_token_rejected(client):
    assert client.get("/reset-password/not-a-real-token").status_code == 400


def test_new_request_invalidates_older_link(app, client):
    request_reset(client, "seeker@careerai.local")
    old = reset_link(app)
    request_reset(client, "seeker@careerai.local")
    assert client.get(old).status_code == 400
    assert client.get(reset_link(app)).status_code == 200


@pytest.mark.parametrize("pw,confirm", [("short1", "short1"), ("onlyletters", "onlyletters"),
                                        ("12345678", "12345678"), ("GoodPass123", "Mismatch123")])
def test_reset_enforces_password_rules(app, client, pw, confirm):
    request_reset(client, "seeker@careerai.local")
    link = reset_link(app)
    assert post(client, link, {"password": pw, "confirm": confirm}, page="/forgot-password").status_code == 400
    assert client.get(link).status_code == 200            # token survives a failed attempt


def test_reset_signs_out_other_sessions(app, client):
    other = app.test_client()
    login(other, "seeker@careerai.local", "Seeker@123")
    assert other.get("/seeker/dashboard").status_code == 200
    request_reset(client, "seeker@careerai.local")
    link = reset_link(app)
    post(client, link, {"password": "BrandNew123", "confirm": "BrandNew123"}, page=link)
    assert other.get("/seeker/dashboard").status_code == 302


def test_disabled_account_gets_no_reset_email(app, client):
    run(app, "UPDATE users SET is_active = 0 WHERE email = 'seeker@careerai.local'")
    request_reset(client, "seeker@careerai.local")
    assert not app.config.get("OUTBOX")


def test_reset_requests_are_rate_limited_per_account(app, client):
    for _ in range(8):
        request_reset(client, "seeker@careerai.local")
    assert len(app.config["OUTBOX"]) == 5


def test_reset_pages_open_and_link_back_to_login(client):
    html = client.get("/forgot-password").get_data(as_text=True)
    assert "Send Reset Link" in html and "Return to Login" in html


# ---------------------------------------------------------------- recruiter profile + old databases
def test_recruiter_can_edit_company_profile(app):
    c = app.test_client()
    login(c, "recruiter@careerai.local", "Recruit@123")
    r = post(c, "/recruiter/profile", {"company_name": "New Name", "company_email": "x@new.example",
                                       "industry": "Education", "designation": "Head of HR",
                                       "website": "https://new.example"}, page="/recruiter/profile")
    assert r.status_code == 302
    assert rows(app, "SELECT company_name FROM recruiter_profiles WHERE industry = 'Education'")[0][0] == "New Name"
    bad = post(c, "/recruiter/profile", {"company_name": "N", "company_email": "bad", "industry": "x",
                                         "designation": ""}, page="/recruiter/profile")
    assert bad.status_code == 400


def test_seekers_cannot_open_recruiter_profile(app):
    c = app.test_client()
    login(c, "seeker@careerai.local", "Seeker@123")
    assert c.get("/recruiter/profile").status_code == 403


def test_old_database_is_migrated(tmp_path):
    import sqlite3
    from app import create_app
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, role TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO users (name, email, password_hash, role) VALUES ('Old', 'old@example.com', 'x', 'seeker');""")
    conn.commit()
    conn.close()
    create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})
    cols = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(users)")}
    assert {"phone", "seeker_type", "session_version"} <= cols
