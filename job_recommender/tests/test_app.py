import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.db"), "SECRET_KEY": "test"})


@pytest.fixture()
def client(app):
    return app.test_client()


def token(client, url="/login"):
    html = client.get(url).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client, email, password):
    return client.post("/login", data={"email": email, "password": password,
                                       "csrf_token": token(client)}, follow_redirects=False)


SEEKER_SIGNUP = {"name": "Test User", "email": "t@example.com", "password": "password1",
                 "confirm": "password1", "role": "student", "accept_terms": "1"}
RECRUITER_SIGNUP = {"name": "R Two", "email": "r2@example.com", "password": "password1", "confirm": "password1",
                    "role": "recruiter", "accept_terms": "1", "company_name": "Acme Ltd",
                    "company_email": "hr@acme.example", "industry": "Information Technology",
                    "designation": "HR Lead"}


def post(client, url, data=None, page="/"):
    data = dict(data or {})
    data["csrf_token"] = token(client, page)
    return client.post(url, data=data, follow_redirects=False)


# ---------------- Feature 2: public pages ----------------
@pytest.mark.parametrize("url", ["/", "/jobs", "/jobs/1", "/resources", "/about", "/contact",
                                 "/privacy", "/terms", "/help", "/login", "/register"])
def test_public_pages_open_without_login(client, url):
    assert client.get(url).status_code == 200


def test_home_has_required_sections(client):
    html = client.get("/").get_data(as_text=True)
    for text in ["Find the Right Job with AI-Powered Career Guidance", "Search Jobs",
                 "Get AI Recommendations", "How It Works", "Featured Job Categories",
                 "Business and Management", "Skill gap analysis", "Privacy Policy",
                 "Terms and Conditions", "Help Center", "Contact Us", "Login", "Sign Up"]:
        assert text in html


def test_category_counts_come_from_data(client):
    html = client.get("/").get_data(as_text=True)
    assert "7 open jobs" in html       # Business and Management in seed data
    assert "1 open job<" in html       # Cybersecurity


def test_job_search_filters(client):
    html = client.get("/jobs?q=python&location=Islamabad").get_data(as_text=True)
    assert "Full Stack Developer" in html and "Frontend Developer" not in html


def test_contact_form_saves_message(client):
    r = post(client, "/contact", {"name": "Ali", "email": "ali@example.com",
                                  "message": "Hello, this is a test message."}, page="/contact")
    assert r.status_code == 302
    login(client, "admin@careerai.local", "Admin@12345")
    assert "Hello, this is a test message." in client.get("/admin/messages").get_data(as_text=True)


# ---------------- Feature 1: roles and permissions ----------------
def test_post_without_csrf_rejected(client):
    r = client.post("/login", data={"email": "x@y.z", "password": "123"})
    assert r.status_code == 400


def test_anonymous_redirected_to_login(client):
    for url in ["/seeker/dashboard", "/recruiter/dashboard", "/admin/dashboard", "/seeker/recommendations"]:
        r = client.get(url)
        assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_each_role_only_reaches_its_own_dashboard(app):
    creds = {"seeker": ("seeker@careerai.local", "Seeker@123", "/seeker/dashboard"),
             "recruiter": ("recruiter@careerai.local", "Recruit@123", "/recruiter/dashboard"),
             "admin": ("admin@careerai.local", "Admin@12345", "/admin/dashboard")}
    for role, (email, pw, own) in creds.items():
        c = app.test_client()
        assert login(c, email, pw).status_code == 302
        assert c.get(own).status_code == 200
        for other_role, (_, _, url) in creds.items():
            if other_role != role:
                assert c.get(url).status_code == 403, f"{role} reached {url}"


def test_register_seeker_flow_and_profile_gate(client):
    r = post(client, "/register", SEEKER_SIGNUP, page="/register")
    assert r.status_code == 302 and "/seeker/profile" in r.headers["Location"]
    # profile incomplete -> recommendations redirect to profile
    r = client.get("/seeker/recommendations")
    assert r.status_code == 302 and "/seeker/profile" in r.headers["Location"]
    # complete the profile: skills now come from the Page 7 skill records
    for skill in ("python", "sql", "git"):
        r = post(client, "/seeker/profile/skills/save", {"name": skill, "category": "Programming",
                                                          "proficiency": "Intermediate"}, page="/seeker/profile")
        assert r.status_code == 302
    r = post(client, "/seeker/profile/interests", {"interests": "Data Science"}, page="/seeker/profile")
    assert r.status_code == 302
    html = client.get("/seeker/recommendations").get_data(as_text=True)
    assert "match" in html and "Skill gap" in html


def test_cannot_self_register_as_admin(client):
    r = post(client, "/register", dict(SEEKER_SIGNUP, name="Evil", email="evil@example.com", role="admin"),
             page="/register")
    assert r.status_code == 400


def test_duplicate_email_and_weak_password_rejected(client):
    r = post(client, "/register", dict(SEEKER_SIGNUP, email="seeker@careerai.local"), page="/register")
    assert r.status_code == 400
    r = post(client, "/register", dict(SEEKER_SIGNUP, email="w@example.com", password="123", confirm="123"),
             page="/register")
    assert r.status_code == 400


def test_wrong_password_fails(client):
    assert login(client, "seeker@careerai.local", "nope").status_code == 401


def test_open_redirect_blocked(client):
    t = token(client)
    r = client.post("/login?next=//evil.com", data={"email": "seeker@careerai.local",
                                                    "password": "Seeker@123", "csrf_token": t})
    assert "evil.com" not in r.headers["Location"]


def test_recruiter_posts_job_seeker_applies_recruiter_reviews(app):
    app.config["JOB_APPROVAL_REQUIRED"] = False      # direct publishing mode; the review flow has its own tests
    rec = app.test_client()
    login(rec, "recruiter@careerai.local", "Recruit@123")
    r = post(rec, "/recruiter/jobs/new", {
        "title": "Quantum Plumber", "category": "Software Engineering", "company": "Acme",
        "location": "Lahore", "required_skills": "python, sql", "min_education": "2",
        "min_experience": "0", "description": "Fix pipes with code, review pull requests and ship features."}, page="/recruiter/jobs/new")
    assert r.status_code == 302
    assert "Quantum Plumber" in rec.get("/jobs").get_data(as_text=True)   # visible publicly

    seeker = app.test_client()
    login(seeker, "seeker@careerai.local", "Seeker@123")
    from db import connect
    job_id = connect(app.config["DATABASE"]).execute(
        "SELECT id FROM jobs WHERE title='Quantum Plumber'").fetchone()["id"]
    r = post(seeker, f"/seeker/apply/{job_id}", page=f"/jobs/{job_id}")
    assert r.status_code == 302
    assert "Applied" in seeker.get("/seeker/applications").get_data(as_text=True)

    html = rec.get(f"/recruiter/jobs/{job_id}/applicants").get_data(as_text=True)
    assert "Demo Seeker" in html
    app_id = int(re.search(r"/recruiter/applications/(\d+)/status", html).group(1))
    assert post(rec, f"/recruiter/applications/{app_id}/status", {"status": "Shortlisted"},
                page=f"/recruiter/jobs/{job_id}/applicants").status_code == 302
    assert "Shortlisted" in seeker.get("/seeker/applications").get_data(as_text=True)


def test_recruiter_cannot_touch_other_recruiters_job(app):
    a = app.test_client()
    post(a, "/register", RECRUITER_SIGNUP, page="/register")
    # job 1 belongs to the demo recruiter, not r2
    assert a.get("/recruiter/jobs/1/edit").status_code == 404
    assert a.get("/recruiter/jobs/1/applicants").status_code == 404


def test_admin_can_disable_user_who_then_cannot_login(app):
    admin = app.test_client()
    login(admin, "admin@careerai.local", "Admin@12345")
    from db import connect
    uid = connect(app.config["DATABASE"]).execute(
        "SELECT id FROM users WHERE email='seeker@careerai.local'").fetchone()["id"]
    assert post(admin, f"/admin/users/{uid}/toggle", page="/admin/users").status_code == 302
    r = login(app.test_client(), "seeker@careerai.local", "Seeker@123")          # right password, suspended
    assert r.status_code == 403 and b"suspended" in r.data
    assert login(app.test_client(), "seeker@careerai.local", "wrong-pass1").status_code == 401   # wrong password: generic


def test_admin_cannot_delete_self(app):
    admin = app.test_client()
    login(admin, "admin@careerai.local", "Admin@12345")
    from db import connect
    uid = connect(app.config["DATABASE"]).execute(
        "SELECT id FROM users WHERE role='admin'").fetchone()["id"]
    post(admin, f"/admin/users/{uid}/delete", page="/admin/users")
    assert connect(app.config["DATABASE"]).execute(
        "SELECT COUNT(*) FROM users WHERE id=?", (uid,)).fetchone()[0] == 1


def test_about_page_has_all_required_sections(client):
    html = client.get("/about").get_data(as_text=True)
    for text in ["The Team Behind Our Product", "About JobNexa AI", "Our Problem", "Our Solution",
                 "Our Mission", "Our Vision", "Our Team", "How we identify missing skills",
                 "Expected Benefits", "K-Nearest Neighbors", "Nazish Nosheen", "Malik Uzair Bin Tariq",
                 "/contact"]:
        assert text in html
