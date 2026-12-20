"""Pages 16-18: recruiter dashboard, company profile with logo, job posting workflow, applicants and interviews."""
import io
import re
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from tests.test_app import login, post  # noqa: E402

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
JOB = {"title": "Junior Data Engineer", "category": "Data Science", "company": "Demo Company", "location": "Islamabad",
       "description": "Build data pipelines and dashboards with a small analytics team.", "min_education": "2",
       "min_experience": "0", "work_mode": "Hybrid", "job_type": "Full-Time", "salary_min": "70000",
       "salary_max": "110000", "vacancies": "2",
       "skill_name": ["python", "sql", "airflow"], "skill_importance": ["Required", "Required", "Preferred"],
       "skill_proficiency": ["Intermediate", "Advanced", "Beginner"], "skill_years": ["1", "", ""]}


@pytest.fixture()
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "r.db"), "SECRET_KEY": "test"})


def rows(app, sql, args=()):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    out = conn.execute(sql, args).fetchall()
    conn.close()
    return out


def client_as(app, email, pw):
    c = app.test_client()
    login(c, email, pw)
    return c


def recruiter(app):
    return client_as(app, "recruiter@careerai.local", "Recruit@123")


def job(app, title=JOB["title"]):
    return rows(app, "SELECT * FROM jobs WHERE title = ?", (title,))[0]


@pytest.mark.parametrize("url", ["/recruiter/dashboard", "/recruiter/profile", "/recruiter/jobs/new", "/recruiter/jobs",
                                 "/recruiter/applicants", "/recruiter/shortlisted", "/recruiter/interviews",
                                 "/recruiter/notifications", "/recruiter/settings"])
def test_sidebar_pages_open(app, url):
    html = recruiter(app).get(url).get_data(as_text=True)
    for label in ["Dashboard", "Company Profile", "Post a Job", "Manage Jobs", "Applicants", "Shortlisted Candidates",
                  "Interview Management", "Notifications", "Settings", "Logout"]:
        assert label in html


def test_dashboard_shows_page16_sections(app):
    html = recruiter(app).get("/recruiter/dashboard").get_data(as_text=True)
    for text in ["Welcome back", "Company profile", "Total Jobs Posted", "Active Jobs", "Closed Jobs", "Total Applicants",
                 "Shortlisted Applicants", "Recent applications", "Recent job activity", "Post New Job", "View All Jobs",
                 "View Applicants", "Edit Company Profile"]:
        assert text in html


def test_draft_preview_submit_approve_publish(app):
    rec = recruiter(app)
    # a draft needs only a title and is not visible to seekers
    r = post(rec, "/recruiter/jobs/new", {"title": "Junior Data Engineer", "action": "draft"}, "/recruiter/jobs/new")
    assert r.status_code == 302
    j = job(app)
    assert (j["status"], j["is_active"]) == ("draft", 0)
    assert rec.get(f"/jobs/{j['id']}").status_code == 404
    # submitting an incomplete draft is blocked by validation
    post(rec, f"/recruiter/jobs/{j['id']}/submit", page="/recruiter/jobs")
    assert job(app)["status"] == "draft"
    # fill everything in, preview, then submit for review
    r = post(rec, f"/recruiter/jobs/{j['id']}/edit", dict(JOB, action="preview"), "/recruiter/jobs/new")
    assert r.headers["Location"].endswith(f"/recruiter/jobs/{j['id']}/preview")
    preview = rec.get(f"/recruiter/jobs/{j['id']}/preview").get_data(as_text=True)
    assert "Everything required is filled in" in preview and "airflow" in preview and "Preferred" in preview
    skills = rows(app, "SELECT name, importance, proficiency, min_years FROM job_skills WHERE job_id = ? ORDER BY id", (j["id"],))
    assert [tuple(s) for s in skills] == [("python", "Required", "Intermediate", 1.0), ("sql", "Required", "Advanced", None),
                                         ("airflow", "Preferred", "Beginner", None)]
    post(rec, f"/recruiter/jobs/{j['id']}/submit", page="/recruiter/jobs")
    assert job(app)["status"] == "pending_review" and job(app)["is_active"] == 0
    # admin returns it, recruiter is notified, fixes and resubmits, admin approves
    admin = client_as(app, "admin@careerai.local", "Admin@12345")
    assert "Junior Data Engineer" in admin.get("/admin/reviews").get_data(as_text=True)
    post(admin, f"/admin/jobs/{j['id']}/return", {"note": "Please add the salary range in the description."}, "/admin/reviews")
    assert job(app)["status"] == "changes_requested"
    assert "Please add the salary range" in rec.get(f"/recruiter/jobs/{j['id']}/edit").get_data(as_text=True)
    assert "Changes requested" in rec.get("/recruiter/notifications").get_data(as_text=True)
    post(rec, f"/recruiter/jobs/{j['id']}/edit", dict(JOB, action="submit"), "/recruiter/jobs/new")
    assert job(app)["status"] == "pending_review"
    post(admin, f"/admin/jobs/{j['id']}/approve", page="/admin/reviews")
    assert (job(app)["status"], job(app)["is_active"]) == ("published", 1)
    assert rec.get(f"/jobs/{j['id']}").status_code == 200
    actions = [r["action"] for r in rows(app, "SELECT action FROM job_activity WHERE job_id = ? ORDER BY id", (j["id"],))]
    assert actions == ["drafted", "edited", "submitted", "returned", "submitted", "approved"]
    # close / reopen / delete
    post(rec, f"/recruiter/jobs/{j['id']}/toggle", page="/recruiter/jobs")
    assert (job(app)["status"], job(app)["is_active"]) == ("closed", 0)
    post(rec, f"/recruiter/jobs/{j['id']}/toggle", page="/recruiter/jobs")
    assert job(app)["status"] == "published"


def test_publish_validation_rules(app):
    rec = recruiter(app)
    r = post(rec, "/recruiter/jobs/new", dict(JOB, description="too short", action="submit"), "/recruiter/jobs/new")
    assert r.status_code == 400 and b"at least 30 characters" in r.data
    r = post(rec, "/recruiter/jobs/new", dict(JOB, skill_name=[], skill_importance=[], skill_proficiency=[],
                                              skill_years=[], action="submit"), "/recruiter/jobs/new")
    assert r.status_code == 400 and b"at least one required skill" in r.data
    r = post(rec, "/recruiter/jobs/new", dict(JOB, application_deadline="2020-01-01", action="submit"), "/recruiter/jobs/new")
    assert r.status_code == 400 and b"deadline is in the past" in r.data
    assert not rows(app, "SELECT 1 FROM jobs WHERE title = ?", (JOB["title"],))


def test_delete_draft(app):
    rec = recruiter(app)
    post(rec, "/recruiter/jobs/new", {"title": "Throwaway Draft", "action": "draft"}, "/recruiter/jobs/new")
    jid = job(app, "Throwaway Draft")["id"]
    post(rec, f"/recruiter/jobs/{jid}/delete", page="/recruiter/jobs")
    assert not rows(app, "SELECT 1 FROM jobs WHERE id = ?", (jid,))


def test_direct_publish_when_approval_off(app):
    app.config["JOB_APPROVAL_REQUIRED"] = False
    rec = recruiter(app)
    post(rec, "/recruiter/jobs/new", dict(JOB, action="submit"), "/recruiter/jobs/new")
    assert (job(app)["status"], job(app)["is_active"]) == ("published", 1)


def test_company_logo_upload_preview_and_remove(app):
    rec = recruiter(app)
    html = rec.get("/recruiter/profile").get_data(as_text=True)
    for field in ["Company name", "Company logo", "Company description", "Industry", "Company size", "Website",
                  "Contact email", "Phone", "Location", "Company address", "Save Changes", "Preview Company Profile"]:
        assert field in html
    r = rec.post("/recruiter/profile/logo", data={"csrf_token": re.search(r'name="csrf_token" value="([^"]+)"', html).group(1),
                                                  "logo": (io.BytesIO(PNG), "logo.png")}, content_type="multipart/form-data")
    assert r.status_code == 302
    uid = rows(app, "SELECT id FROM users WHERE email = 'recruiter@careerai.local'")[0][0]
    logo = rows(app, "SELECT logo_file FROM recruiter_profiles WHERE user_id = ?", (uid,))[0][0]
    assert logo.endswith(".png")
    assert app.test_client().get(f"/companies/{uid}/logo").data == PNG
    page = app.test_client().get(f"/companies/{uid}").get_data(as_text=True)
    assert "Demo Company" in page and "Open positions" in page
    bad = rec.post("/recruiter/profile/logo", data={"csrf_token": re.search(r'name="csrf_token" value="([^"]+)"', html).group(1),
                                                    "logo": (io.BytesIO(b"not an image"), "x.png")}, content_type="multipart/form-data")
    assert bad.status_code == 302 and rows(app, "SELECT logo_file FROM recruiter_profiles WHERE user_id = ?", (uid,))[0][0] == logo
    post(rec, "/recruiter/profile/logo/remove", page="/recruiter/profile")
    assert rows(app, "SELECT logo_file FROM recruiter_profiles WHERE user_id = ?", (uid,))[0][0] == ""


def test_applicant_notifications_shortlist_and_interview(app):
    seeker = client_as(app, "seeker@careerai.local", "Seeker@123")
    post(seeker, "/seeker/apply/1", page="/jobs/1")
    rec = recruiter(app)
    assert "New applicant" in rec.get("/recruiter/notifications").get_data(as_text=True)
    app_id = rows(app, "SELECT id FROM applications WHERE job_id = 1")[0][0]
    assert "Demo Seeker" in rec.get("/recruiter/applicants").get_data(as_text=True)
    post(rec, f"/recruiter/applications/{app_id}/status", {"status": "Shortlisted"}, "/recruiter/applicants")
    assert "Demo Seeker" in rec.get("/recruiter/shortlisted").get_data(as_text=True)
    post(rec, "/recruiter/interviews/new", {"application": app_id, "date": "2030-05-02", "time": "10:30",
                                           "interview_type": "Online", "location": "https://meet.google.com/abc-defg-hij",
                                           "duration_min": "30", "notes": "Strong SQL", "notify": "1"}, "/recruiter/interviews")
    a = rows(app, "SELECT * FROM applications WHERE id = ?", (app_id,))[0]
    assert (a["status"], a["interview_at"], a["interview_date"]) == ("Interview", "2030-05-02 10:30", "2030-05-02")
    assert rows(app, "SELECT notes FROM interviews WHERE application_id = ?", (app_id,))[0][0] == "Strong SQL"
    html = rec.get("/recruiter/interviews").get_data(as_text=True)
    assert "10:30" in html and "Strong SQL" in html
    seeker_view = seeker.get(f"/seeker/applications/internal/{app_id}").get_data(as_text=True)
    assert "Online interview" in seeker_view and "Join meeting" in seeker_view and "Strong SQL" not in seeker_view


def test_settings_account_password_and_prefs(app):
    rec = recruiter(app)
    post(rec, "/recruiter/settings", {"section": "account", "name": "Hiring Lead", "phone": "+92 300 1234567"}, "/recruiter/settings")
    assert rows(app, "SELECT name FROM users WHERE email = 'recruiter@careerai.local'")[0][0] == "Hiring Lead"
    post(rec, "/recruiter/settings", {"section": "password", "current_password": "wrong", "new_password": "NewPass123",
                                      "confirm": "NewPass123"}, "/recruiter/settings")
    assert client_as(app, "recruiter@careerai.local", "Recruit@123").get("/recruiter/dashboard").status_code == 200
    post(rec, "/recruiter/settings", {"section": "password", "current_password": "Recruit@123", "new_password": "NewPass123",
                                      "confirm": "NewPass123"}, "/recruiter/settings")
    assert rec.get("/recruiter/dashboard").status_code == 200          # still signed in here
    assert client_as(app, "recruiter@careerai.local", "NewPass123").get("/recruiter/dashboard").status_code == 200
    post(rec, "/recruiter/settings", {"section": "notifications", "pref_job_review": "1"}, "/recruiter/settings")
    seeker = client_as(app, "seeker@careerai.local", "Seeker@123")
    post(seeker, "/seeker/apply/2", page="/jobs/2")
    assert "New applicant" not in rec.get("/recruiter/notifications").get_data(as_text=True)


def test_other_recruiters_cannot_see_drafts_or_applicants(app):
    rec = recruiter(app)
    post(rec, "/recruiter/jobs/new", {"title": "Secret Draft", "action": "draft"}, "/recruiter/jobs/new")
    jid = job(app, "Secret Draft")["id"]
    other = app.test_client()
    from tests.test_app import RECRUITER_SIGNUP
    post(other, "/register", RECRUITER_SIGNUP, page="/register")
    for url in (f"/recruiter/jobs/{jid}/preview", f"/recruiter/jobs/{jid}/edit", f"/recruiter/jobs/{jid}/applicants"):
        assert other.get(url).status_code == 404
    assert "Secret Draft" not in other.get("/recruiter/jobs").get_data(as_text=True)


def test_branding_is_jobnexa(app):
    html = app.test_client().get("/").get_data(as_text=True)
    assert "JobNexa" in html and "CareerAI" not in html and "jobnexa-mark" in html
    assert app.test_client().get("/favicon.ico").status_code == 200
