"""Tests for Pages 11-15: Skill Gap Analysis, Learning Resources, Saved Jobs, Applied Jobs, Notifications."""
import sqlite3
from datetime import date, timedelta

import pytest

import config
from tests.test_app import SEEKER_SIGNUP, app, client, login, post, token  # noqa: F401
from tests.test_profile import db_rows, save


@pytest.fixture()
def seeker(client):
    """Logged-in seeker with python (Advanced), sql (Intermediate), and excel (Beginner)."""
    post(client, "/register", dict(SEEKER_SIGNUP, email="pages@example.com"), page="/register")
    save(client, "skills", name="python", category="Programming", proficiency="Advanced")
    save(client, "skills", name="sql", category="Database", proficiency="Intermediate")
    save(client, "skills", name="excel", category="Business", proficiency="Beginner")
    post(client, "/seeker/interests", {"fields": ["Web Development", "Software Engineering"], "action": "save"},
         page="/seeker/interests")
    return client


def uid(app, email="pages@example.com"):
    return db_rows(app, "SELECT id FROM users WHERE email = ?", (email,))[0]["id"]


# ================================================================ Page 11: Skill Gap Analysis
def test_skill_gap_page_categories_priorities_and_report(app, seeker):
    # Job 1 = Python Developer (python|sql|git|flask|testing)
    html = seeker.get("/seeker/skill-gap?job_id=1").get_data(as_text=True)
    for text in [
        "Skill Gap Analysis", "Matched Skills", "Missing Skills", "Additional Skills",
        "Skill Improvement Plan", "Generate New Analysis", "Download Report",
        "python", "sql", "excel", "git", "flask", "testing",
        "Priority", "View Learning Resources",
    ]:
        assert text in html, text

    # Update learning plan progress
    r = post(seeker, "/seeker/skill-gap/progress",
             {"job_id": "1", "skill": "flask", "status": "In Progress"},
             page="/seeker/skill-gap?job_id=1")
    assert r.status_code == 302
    row = db_rows(app, "SELECT status FROM skill_gap_progress WHERE user_id=? AND job_id=1 AND skill='flask'",
                  (uid(app),))[0]
    assert row["status"] == "In Progress"

    # Download report
    rep = seeker.get("/seeker/skill-gap/1/report")
    assert rep.status_code == 200
    assert "attachment" in rep.headers["Content-Disposition"]
    body = rep.get_data(as_text=True)
    assert "JobNexa AI - Skill Gap Analysis Report" in body
    assert "Python Developer" in body and "flask" in body and "In Progress" in body
    assert "excel" in body  # additional skill

    # Generate new analysis creates real resource & skill improvement notifications
    r = post(seeker, "/seeker/skill-gap/generate", {"job_id": "1"}, page="/seeker/skill-gap?job_id=1")
    assert r.status_code == 302
    kinds = {r["kind"] for r in db_rows(app, "SELECT kind FROM notifications WHERE user_id=?", (uid(app),))}
    assert "learning_resources" in kinds and "skill_improvement" in kinds


def test_skill_gap_search_and_access_guards(client):
    assert client.get("/seeker/skill-gap").status_code == 302
    login(client, "recruiter@careerai.local", "Recruit@123")
    assert client.get("/seeker/skill-gap").status_code == 403


def test_skill_gap_search_filters_database(seeker):
    html = seeker.get("/seeker/skill-gap?q=Flutter").get_data(as_text=True)
    assert "Flutter Developer" in html


# ================================================================ Page 12: Learning Resources
def test_learning_resources_categories_filters_and_react_suggestions(app, seeker):
    # All 8 required categories exist
    html = seeker.get("/seeker/resources").get_data(as_text=True)
    for cat in config.LEARNING_CATEGORIES:
        assert cat in html, cat

    # Missing react on Frontend Developer (job_id=2) yields all 4 React subtopic suggestions
    r_html = seeker.get("/seeker/resources?job_id=2").get_data(as_text=True)
    for title in ["React Beginner Tutorial", "React Components", "React Hooks", "React Project Practice"]:
        assert title in r_html, title

    # Search and Free filter only return verified Free resources
    f_html = seeker.get("/seeker/resources?q=react&price=Free").get_data(as_text=True)
    assert "React Beginner Tutorial" in f_html
    assert "Price/availability varies" not in f_html

    # Difficulty filter works
    d_html = seeker.get("/seeker/resources?skill=react&difficulty=Intermediate").get_data(as_text=True)
    assert "React Hooks" in d_html and "React Beginner Tutorial" not in d_html

    # Save & mark as completed
    rid = db_rows(app, "SELECT id FROM learning_resources WHERE title='React Beginner Tutorial'")[0]["id"]
    assert post(seeker, f"/seeker/resources/{rid}/save", page="/seeker/resources").status_code == 302
    assert post(seeker, f"/seeker/resources/{rid}/status", {"status": "Completed"},
                page="/seeker/resources").status_code == 302
    saved_html = seeker.get("/seeker/resources?view=saved").get_data(as_text=True)
    done_html = seeker.get("/seeker/resources?view=completed").get_data(as_text=True)
    assert "React Beginner Tutorial" in saved_html and "React Beginner Tutorial" in done_html


def test_coursera_search_not_falsely_marked_free(app):
    row = db_rows(app, "SELECT price_status FROM learning_resources WHERE platform='Coursera' LIMIT 1")[0]
    assert row["price_status"] == "Unknown"


# ================================================================ Page 13: Saved Jobs
def test_saved_jobs_empty_state_search_filter_sort_deadline(app, seeker):
    empty = seeker.get("/seeker/saved").get_data(as_text=True)
    assert "haven" in empty and "saved any jobs yet. Explore your AI recommendations to discover opportunities." in empty

    # Set a deadline on job 1 and refresh recommendations so match % exists
    soon = (date.today() + timedelta(days=3)).isoformat()
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("UPDATE jobs SET application_deadline = ? WHERE id = 1", (soon,))
    conn.commit()
    conn.close()
    post(seeker, "/seeker/recommendations/refresh", page="/seeker/recommendations")

    post(seeker, "/seeker/jobs/1/save", page="/seeker/recommendations")
    post(seeker, "/seeker/jobs/2/save", page="/seeker/recommendations")

    # Search, category filter, sort by match & date
    s_html = seeker.get("/seeker/saved?q=Python").get_data(as_text=True)
    assert "Python Developer" in s_html and "Frontend Developer" not in s_html and soon in s_html
    c_html = seeker.get("/seeker/saved?category=Web+Development").get_data(as_text=True)
    assert "Frontend Developer" in c_html and "Python Developer" not in c_html
    m_html = seeker.get("/seeker/saved?sort=match").get_data(as_text=True)
    assert m_html.index("Python Developer") < m_html.index("Frontend Developer")
    d_html = seeker.get("/seeker/saved?sort=date").get_data(as_text=True)
    assert d_html.index("Frontend Developer") < d_html.index("Python Developer")


# ================================================================ Page 14: Applied Jobs
def test_applied_jobs_internal_and_external_tracking(app, seeker):
    # Apply to platform job 1 (owned by demo recruiter)
    post(seeker, "/seeker/apply/1", page="/jobs/1")
    app_id = db_rows(app, "SELECT id FROM applications WHERE user_id=?", (uid(app),))[0]["id"]

    # Check detail & history
    detail = seeker.get(f"/seeker/applications/internal/{app_id}").get_data(as_text=True)
    assert "Python Developer" in detail and "Submitted application through JobNexa AI." in detail

    # Seeker cannot spoof recruiter status (e.g. Offered) on an internal application
    post(seeker, f"/seeker/applications/internal/{app_id}/update",
         {"status": "Offered", "interview_date": "2027-01-15", "interview_info": "Zoom", "notes": "Prep SQL"},
         page=f"/seeker/applications/internal/{app_id}")
    row = db_rows(app, "SELECT status, interview_date, notes FROM applications WHERE id=?", (app_id,))[0]
    assert row["status"] == "Applied" and row["interview_date"] == "2027-01-15" and row["notes"] == "Prep SQL"

    # Recruiter updates status to Interview -> updates seeker + creates notification + history
    rec = app.test_client()
    login(rec, "recruiter@careerai.local", "Recruit@123")
    post(rec, f"/recruiter/applications/{app_id}/status", {"status": "Interview"},
         page="/recruiter/jobs/1/applicants")
    assert db_rows(app, "SELECT status FROM applications WHERE id=?", (app_id,))[0]["status"] == "Interview"
    n_kinds = [r["kind"] for r in db_rows(app, "SELECT kind FROM notifications WHERE user_id=?", (uid(app),))]
    assert "application_status" in n_kinds

    # Add external application
    r = post(seeker, "/seeker/applications/external/new", {
        "job_title": "External Backend Engineer", "company": "Beta Corp", "location": "Remote",
        "applied_date": "2026-12-01", "status": "Under Review", "match_percent": "88",
        "resume_name": "CV_2026.pdf", "notes": "Referred by alumni",
    }, page="/seeker/applications/external/new")
    assert r.status_code == 302
    ext_id = db_rows(app, "SELECT id FROM external_applications WHERE user_id=?", (uid(app),))[0]["id"]
    list_html = seeker.get("/seeker/applications").get_data(as_text=True)
    assert "External Backend Engineer" in list_html and "Beta Corp" in list_html and "Under Review" in list_html

    # Seeker can update external status freely to Offered
    post(seeker, f"/seeker/applications/external/{ext_id}/update",
         {"status": "Offered", "notes": "Offer received!"},
         page=f"/seeker/applications/external/{ext_id}")
    assert db_rows(app, "SELECT status FROM external_applications WHERE id=?", (ext_id,))[0]["status"] == "Offered"

    # Remove internal hides from seeker tracking without deleting recruiter record
    post(seeker, f"/seeker/applications/internal/{app_id}/remove", page="/seeker/applications")
    assert "Python Developer" not in seeker.get("/seeker/applications").get_data(as_text=True)
    assert db_rows(app, "SELECT hidden_by_seeker FROM applications WHERE id=?", (app_id,))[0]["hidden_by_seeker"] == 1


# ================================================================ Page 15: Notifications
def test_notifications_events_actions_and_preferences(app, seeker):
    # Save job with approaching deadline
    soon = (date.today() + timedelta(days=2)).isoformat()
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("UPDATE jobs SET application_deadline = ? WHERE id = 1", (soon,))
    conn.commit()
    conn.close()
    post(seeker, "/seeker/jobs/1/save", page="/jobs/1")

    # Recruiter posts a new Web Development job matching seeker's interest (direct publishing mode)
    app.config["JOB_APPROVAL_REQUIRED"] = False
    rec = app.test_client()
    login(rec, "recruiter@careerai.local", "Recruit@123")
    post(rec, "/recruiter/jobs/new", {
        "title": "NextJS Frontend Dev", "category": "Web Development", "company": "Gamma",
        "location": "Remote", "required_skills": "javascript, react", "min_education": "2",
        "min_experience": "0", "work_mode": "Remote", "job_type": "Full-Time", "description": "Write and maintain production code with a friendly team.",
    }, page="/recruiter/jobs/new")

    # Opening notifications triggers real profile_completion & saved_deadline reminders
    html = seeker.get("/seeker/notifications").get_data(as_text=True)
    assert "New Web Development job: NextJS Frontend Dev" in html
    assert "Deadline soon: Python Developer" in html
    assert "complete" in html.lower()

    # Mark one read, filter unread, mark all read, delete
    nid = db_rows(app, "SELECT id FROM notifications WHERE user_id=? ORDER BY id LIMIT 1", (uid(app),))[0]["id"]
    post(seeker, f"/seeker/notifications/{nid}/read", page="/seeker/notifications")
    assert db_rows(app, "SELECT is_read FROM notifications WHERE id=?", (nid,))[0]["is_read"] == 1
    post(seeker, "/seeker/notifications/read-all", page="/seeker/notifications")
    assert db_rows(app, "SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (uid(app),))[0][0] == 0
    post(seeker, f"/seeker/notifications/{nid}/delete", page="/seeker/notifications")
    assert not db_rows(app, "SELECT 1 FROM notifications WHERE id=?", (nid,))

    # Preferences: disable new_matching_job and confirm no notification is created
    post(seeker, "/seeker/notifications/prefs", {"pref_profile_completion": "1"}, page="/seeker/notifications")
    post(rec, "/recruiter/jobs/new", {
        "title": "Ignored Web Role", "category": "Web Development", "company": "Gamma",
        "location": "Remote", "required_skills": "html, css", "min_education": "2",
        "min_experience": "0", "work_mode": "Remote", "job_type": "Full-Time", "description": "Write and maintain production code with a friendly team.",
    }, page="/recruiter/jobs/new")
    assert not db_rows(app, "SELECT 1 FROM notifications WHERE user_id=? AND title LIKE '%Ignored Web Role%'",
                       (uid(app),))
