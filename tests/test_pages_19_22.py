"""Pages 19-22: Manage Jobs table, Applicants Management with AI matching, Candidate Profile View
(with the candidate's sharing settings) and Interview Management."""
import io
import re
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from tests.test_app import login, post  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "p.db"), "SECRET_KEY": "test"})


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


def setup_application(app, job_id=1):
    seeker = client_as(app, "seeker@careerai.local", "Seeker@123")
    post(seeker, f"/seeker/apply/{job_id}", page=f"/jobs/{job_id}")
    rec = client_as(app, "recruiter@careerai.local", "Recruit@123")
    app_id = rows(app, "SELECT id FROM applications WHERE job_id = ?", (job_id,))[0][0]
    return seeker, rec, app_id


INTERVIEW = {"date": "2031-03-10", "time": "11:00", "interview_type": "Online", "duration_min": "45",
             "location": "https://zoom.us/j/123456", "message": "Bring your portfolio.", "notify": "1"}


# ---------------------------------------------------------------- Page 19
def test_manage_jobs_table_columns_search_filter_sort(app):
    rec = client_as(app, "recruiter@careerai.local", "Recruit@123")
    html = rec.get("/recruiter/jobs").get_data(as_text=True)
    for col in ["Job Title", "Posted Date", "Deadline", "Status", "Applicants", "Actions", "Edit", "View", "Close"]:
        assert col in html
    assert "Python Developer" in rec.get("/recruiter/jobs?q=python").get_data(as_text=True)
    assert "Python Developer" not in rec.get("/recruiter/jobs?q=zzzz").get_data(as_text=True)
    post(rec, "/recruiter/jobs/new", {"title": "My Draft Role", "action": "draft"}, "/recruiter/jobs/new")
    drafts = rec.get("/recruiter/jobs?status=draft").get_data(as_text=True)
    assert "My Draft Role" in drafts and "Delete draft" in drafts and "Python Developer" not in drafts
    active = rec.get("/recruiter/jobs?status=active").get_data(as_text=True)
    assert "My Draft Role" not in active and "Active" in active
    newest = rec.get("/recruiter/jobs?sort=newest").get_data(as_text=True)
    oldest = rec.get("/recruiter/jobs?sort=oldest").get_data(as_text=True)
    assert newest.index("My Draft Role") < newest.index("Python Developer")
    assert oldest.index("Python Developer") < oldest.index("My Draft Role")


def test_close_reopen_and_delete_draft_from_table(app):
    rec = client_as(app, "recruiter@careerai.local", "Recruit@123")
    post(rec, "/recruiter/jobs/1/toggle", {"next": "/recruiter/jobs"}, "/recruiter/jobs")
    assert rows(app, "SELECT status, is_active FROM jobs WHERE id = 1")[0][:] == ("closed", 0)
    assert "Reopen" in rec.get("/recruiter/jobs?status=closed").get_data(as_text=True)
    post(rec, "/recruiter/jobs/1/toggle", page="/recruiter/jobs")
    assert rows(app, "SELECT status FROM jobs WHERE id = 1")[0][0] == "published"


# ---------------------------------------------------------------- Page 20
def test_applicant_card_has_all_information_and_actions(app):
    _, rec, app_id = setup_application(app)
    html = rec.get("/recruiter/applicants").get_data(as_text=True)
    for text in ["Demo Seeker", "Bachelor", "experience", "Applied", "AI candidate matching is decision support",
                 "View profile", "Shortlist", "Reject", "Schedule interview", "Update status", "Add recruiter note"]:
        assert text in html, text
    assert re.search(r'--pct: \d', html)


def test_ai_match_is_cached_and_recomputed_when_profile_changes(app):
    seeker, rec, app_id = setup_application(app)
    rec.get("/recruiter/applicants")
    first = rows(app, "SELECT score, signature FROM application_matches WHERE application_id = ?", (app_id,))[0]
    rec.get("/recruiter/applicants")
    assert rows(app, "SELECT signature FROM application_matches WHERE application_id = ?", (app_id,))[0][0] == first[1]
    # the seeker adds every skill job 1 needs -> score goes up on the next view
    need = rows(app, "SELECT required_skills FROM jobs WHERE id = 1")[0][0].split("|")
    for s in need:
        post(seeker, "/seeker/profile/skills/save", {"name": s, "category": "Programming", "proficiency": "Advanced"},
             "/seeker/profile")
    rec.get("/recruiter/applicants")
    second = rows(app, "SELECT score, signature FROM application_matches WHERE application_id = ?", (app_id,))[0]
    assert second[1] != first[1] and second[0] > first[0]


def test_applicant_filters(app):
    _, rec, app_id = setup_application(app)
    base = "/recruiter/applicants"
    assert "Demo Seeker" in rec.get(base + "?sort=match").get_data(as_text=True)
    assert "Demo Seeker" in rec.get(base + "?education=2").get_data(as_text=True)
    assert "Demo Seeker" not in rec.get(base + "?education=3").get_data(as_text=True)
    assert "Demo Seeker" in rec.get(base + "?skill=sql").get_data(as_text=True)
    assert "Demo Seeker" not in rec.get(base + "?skill=kotlin").get_data(as_text=True)
    assert "Demo Seeker" not in rec.get(base + "?min_exp=5").get_data(as_text=True)
    assert "Demo Seeker" not in rec.get(base + "?min_match=99").get_data(as_text=True)
    assert "Demo Seeker" not in rec.get(base + "?date_to=2000-01-01").get_data(as_text=True)
    assert "Demo Seeker" in rec.get(base + "?status=Applied").get_data(as_text=True)
    assert "Demo Seeker" not in rec.get(base + "?status=Rejected").get_data(as_text=True)


def test_shortlist_reject_and_notes(app):
    seeker, rec, app_id = setup_application(app)
    post(rec, f"/recruiter/applications/{app_id}/status", {"status": "Shortlisted"}, "/recruiter/applicants")
    post(rec, f"/recruiter/applications/{app_id}/status", {"status": "Rejected"}, "/recruiter/applicants")
    assert rows(app, "SELECT status FROM applications WHERE id = ?", (app_id,))[0][0] == "Rejected"
    assert "Rejected" in seeker.get("/seeker/notifications").get_data(as_text=True)
    post(rec, f"/recruiter/applications/{app_id}/notes", {"note": "Good SQL, weak Python."}, "/recruiter/applicants")
    assert rows(app, "SELECT note FROM application_notes")[0][0] == "Good SQL, weak Python."
    assert "Good SQL, weak Python." not in seeker.get(f"/seeker/applications/internal/{app_id}").get_data(as_text=True)
    nid = rows(app, "SELECT id FROM application_notes")[0][0]
    post(rec, f"/recruiter/notes/{nid}/delete", page=f"/recruiter/applications/{app_id}")
    assert not rows(app, "SELECT 1 FROM application_notes")


# ---------------------------------------------------------------- Page 21
def test_candidate_profile_shows_all_sections(app):
    seeker, rec, app_id = setup_application(app)
    post(seeker, "/seeker/profile/projects/save", {"title": "Sales Dashboard", "description": "Power BI report",
                                                   "technologies": "sql, power bi"}, "/seeker/profile")
    html = rec.get(f"/recruiter/applications/{app_id}").get_data(as_text=True)
    for text in ["Demo Seeker", "Education", "Technical skills", "Work experience", "Projects", "Sales Dashboard",
                 "Application", "Job match analysis", "Recruiter notes", "Shortlist", "Schedule interview",
                 "Update status", "AI match"]:
        assert text in html, text


def test_candidate_sharing_settings_are_respected(app):
    seeker, rec, app_id = setup_application(app)
    post(seeker, "/seeker/profile/projects/save", {"title": "Hidden Project", "description": "x"}, "/seeker/profile")
    assert "seeker@careerai.local" in rec.get(f"/recruiter/applications/{app_id}").get_data(as_text=True)
    # turn everything optional off: only share_experience stays on
    post(seeker, "/seeker/profile/privacy", {"share_experience": "1"}, "/seeker/profile")
    html = rec.get(f"/recruiter/applications/{app_id}").get_data(as_text=True)
    assert "Hidden Project" not in html and "seeker@careerai.local" not in html
    assert "chose not to share" in html
    assert rec.get(f"/recruiter/applications/{app_id}/resume").status_code == 404
    assert rec.get(f"/recruiter/applications/{app_id}/picture").status_code == 404


def test_other_recruiter_cannot_view_candidate(app):
    _, _, app_id = setup_application(app)
    other = app.test_client()
    from tests.test_app import RECRUITER_SIGNUP
    post(other, "/register", RECRUITER_SIGNUP, page="/register")
    for url in (f"/recruiter/applications/{app_id}", f"/recruiter/interviews/new?application={app_id}"):
        r = other.get(url)
        assert r.status_code in (302, 404)
        assert "Demo Seeker" not in r.get_data(as_text=True)
    assert post(other, f"/recruiter/applications/{app_id}/notes", {"note": "sneaky"}, "/recruiter/dashboard").status_code == 404


# ---------------------------------------------------------------- Page 22
def test_schedule_edit_notify_complete_interview(app):
    seeker, rec, app_id = setup_application(app)
    page = rec.get(f"/recruiter/interviews/new?application={app_id}").get_data(as_text=True)
    for text in ["Interview date", "Interview time", "Online", "On-site", "Phone Interview", "Meeting link"]:
        assert text in page
    post(rec, "/recruiter/interviews/new", dict(INTERVIEW, application=app_id), "/recruiter/interviews")
    iv = rows(app, "SELECT * FROM interviews WHERE application_id = ?", (app_id,))[0]
    assert (iv["scheduled_at"], iv["interview_type"], iv["duration_min"], iv["status"]) == \
        ("2031-03-10 11:00", "Online", 45, "Scheduled")
    assert iv["notified_at"]
    assert rows(app, "SELECT status FROM applications WHERE id = ?", (app_id,))[0][0] == "Interview"
    assert "Interview scheduled" in seeker.get("/seeker/notifications").get_data(as_text=True)
    assert any("Interview scheduled" in m["subject"] for m in app.config.get("OUTBOX", []))
    # list shows the required columns
    html = rec.get("/recruiter/interviews").get_data(as_text=True)
    for text in ["Demo Seeker", "2031-03-10", "11:00", "Online", "Scheduled", "Join meeting"]:
        assert text in html
    # edit: move to on-site, candidate notified
    post(rec, f"/recruiter/interviews/{iv['id']}/edit", dict(INTERVIEW, interview_type="On-site",
                                                             location="Blue Area, Islamabad, 2nd floor", time="14:30"),
         "/recruiter/interviews")
    iv2 = rows(app, "SELECT * FROM interviews WHERE id = ?", (iv["id"],))[0]
    assert (iv2["scheduled_at"], iv2["interview_type"]) == ("2031-03-10 14:30", "On-site")
    assert "Interview updated" in seeker.get("/seeker/notifications").get_data(as_text=True)
    # send notification again
    post(rec, f"/recruiter/interviews/{iv['id']}/notify", page="/recruiter/interviews")
    assert "Interview reminder" in seeker.get("/seeker/notifications").get_data(as_text=True)
    # complete with notes and an outcome
    post(rec, f"/recruiter/interviews/{iv['id']}/complete", {"notes": "Great communication.", "outcome": "Offered"},
         "/recruiter/interviews")
    iv3 = rows(app, "SELECT * FROM interviews WHERE id = ?", (iv["id"],))[0]
    assert (iv3["status"], iv3["notes"]) == ("Completed", "Great communication.")
    assert rows(app, "SELECT status FROM applications WHERE id = ?", (app_id,))[0][0] == "Offered"
    assert "Great communication." in rec.get("/recruiter/interviews?view=Completed").get_data(as_text=True)
    post(rec, f"/recruiter/interviews/{iv['id']}/notes", {"notes": "Hired next week."}, "/recruiter/interviews")
    assert rows(app, "SELECT notes FROM interviews WHERE id = ?", (iv["id"],))[0][0] == "Hired next week."


def test_cancel_interview(app):
    seeker, rec, app_id = setup_application(app)
    post(rec, "/recruiter/interviews/new", dict(INTERVIEW, application=app_id), "/recruiter/interviews")
    iid = rows(app, "SELECT id FROM interviews")[0][0]
    post(rec, f"/recruiter/interviews/{iid}/cancel", {"reason": "Position filled"}, "/recruiter/interviews")
    assert rows(app, "SELECT status FROM interviews WHERE id = ?", (iid,))[0][0] == "Cancelled"
    assert rows(app, "SELECT interview_at FROM applications WHERE id = ?", (app_id,))[0][0] == ""
    assert "Interview cancelled" in seeker.get("/seeker/notifications").get_data(as_text=True)
    assert "Position filled" in rec.get("/recruiter/interviews?view=Cancelled").get_data(as_text=True) or \
        rows(app, "SELECT message FROM interviews WHERE id = ?", (iid,))[0][0] == "Position filled"


@pytest.mark.parametrize("bad, msg", [
    ({"interview_type": "Online", "location": "not a link"}, "meeting link"),
    ({"interview_type": "On-site", "location": "x"}, "office address"),
    ({"interview_type": "Phone Interview", "location": "call me"}, "phone number"),
    ({"date": "2020-01-01"}, "in the future"),
    ({"time": "25:99"}, "valid interview date"),
    ({"interview_type": "Carrier pigeon"}, "Online, On-site or Phone"),
])
def test_interview_validation(app, bad, msg):
    _, rec, app_id = setup_application(app)
    r = post(rec, "/recruiter/interviews/new", dict(INTERVIEW, application=app_id, **bad), "/recruiter/interviews")
    assert r.status_code == 400 and msg in r.get_data(as_text=True)
    assert not rows(app, "SELECT 1 FROM interviews")


def test_overlapping_interviews_need_confirmation(app):
    _, rec, app_id = setup_application(app, 1)
    seeker2 = app.test_client()
    post(seeker2, "/register", {"name": "Second Seeker", "email": "s2@example.com", "password": "password1",
                                "confirm": "password1", "role": "student", "accept_terms": "1"}, page="/register")
    post(seeker2, "/seeker/apply/1", page="/jobs/1")
    app2 = rows(app, "SELECT id FROM applications WHERE id != ?", (app_id,))[0][0]
    post(rec, "/recruiter/interviews/new", dict(INTERVIEW, application=app_id), "/recruiter/interviews")
    r = post(rec, "/recruiter/interviews/new", dict(INTERVIEW, application=app2, time="11:15"), "/recruiter/interviews")
    assert r.status_code == 400 and "overlaps" in r.get_data(as_text=True)
    post(rec, "/recruiter/interviews/new", dict(INTERVIEW, application=app2, time="11:15", allow_overlap="1"),
         "/recruiter/interviews")
    assert rows(app, "SELECT COUNT(*) FROM interviews")[0][0] == 2


def test_old_interview_fields_are_migrated(tmp_path):
    path = tmp_path / "old.db"
    first = create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO applications (user_id, job_id, status, interview_at, interview_info, recruiter_notes) "
                 "VALUES (3, 1, 'Interview', '2031-01-01 09:00', 'https://meet.google.com/x (at 09:00)', 'Old note')")
    conn.commit(); conn.close()
    again = create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})
    c = sqlite3.connect(path)
    assert c.execute("SELECT scheduled_at, interview_type, location FROM interviews").fetchone() == \
        ("2031-01-01 09:00", "Online", "https://meet.google.com/x")
    assert c.execute("SELECT note FROM application_notes").fetchone()[0] == "Old note"
    create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})     # runs again without duplicates
    assert c.execute("SELECT COUNT(*) FROM interviews").fetchone()[0] == 1


def test_applicants_page_stays_fast_with_many_applicants(app):
    """100 applicants: the page must use a fixed number of queries and load quickly (match scores are cached)."""
    from werkzeug.security import generate_password_hash
    conn = sqlite3.connect(app.config["DATABASE"])
    pw = generate_password_hash("x", method="pbkdf2:sha256:1")
    for i in range(100):
        cur = conn.execute("INSERT INTO users (name, email, password_hash, role) VALUES (?,?,?, 'seeker')",
                           (f"Bulk {i}", f"bulk{i}@example.com", pw))
        uid = cur.lastrowid
        conn.execute("INSERT INTO profiles (user_id, education, experience) VALUES (?, 2, ?)", (uid, i % 6))
        for s in ("python", "sql", "excel")[: 1 + i % 3]:
            conn.execute("INSERT INTO user_skills (user_id, name, category, proficiency) VALUES (?,?,?,?)",
                         (uid, s, "Programming", "Intermediate"))
        conn.execute("INSERT INTO applications (user_id, job_id) VALUES (?, ?)", (uid, 1 + i % 5))
    conn.commit(); conn.close()
    rec = client_as(app, "recruiter@careerai.local", "Recruit@123")
    rec.get("/recruiter/applicants")                       # first view computes and caches the scores
    start = time.perf_counter()
    html = rec.get("/recruiter/applicants?sort=match").get_data(as_text=True)
    elapsed = time.perf_counter() - start
    assert "100 candidates" in html and "page 1 of 5" in html
    assert elapsed < 2.0, f"applicants page took {elapsed:.2f}s"
