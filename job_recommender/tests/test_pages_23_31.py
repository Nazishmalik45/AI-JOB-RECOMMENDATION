"""Pages 23-31: admin dashboard, users, jobs (reports and moderation), learning resources, AI management,
reports & analytics, settings for every role, contact / feedback, error and empty states, and Gemini
(mocked: no real API key or network is used in tests)."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from tests.test_app import RECRUITER_SIGNUP, login, post  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "a.db"), "SECRET_KEY": "test", "GEMINI_API_KEY": ""})


def rows(app, sql, args=()):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    out = conn.execute(sql, args).fetchall()
    conn.close()
    return out


def as_(app, who):
    creds = {"admin": ("admin@careerai.local", "Admin@12345"), "seeker": ("seeker@careerai.local", "Seeker@123"),
             "recruiter": ("recruiter@careerai.local", "Recruit@123")}[who]
    c = app.test_client()
    login(c, *creds)
    return c


def uid(app, email):
    return rows(app, "SELECT id FROM users WHERE email = ?", (email,))[0][0]


# ---------------------------------------------------------------- Page 23
def test_admin_dashboard_stats_charts_and_quick_actions(app):
    html = as_(app, "admin").get("/admin/dashboard").get_data(as_text=True)
    for text in ["Total Users", "Job Seekers", "Recruiters", "Total Jobs", "Active Jobs", "Pending Job Approvals",
                 "Total Applications", "Reported Jobs", "User registration trends", "Job posting trends", "Job categories",
                 "Application trends", "Manage Users", "Manage Jobs", "Approve Recruiters", "Review Job Reports",
                 "Manage Learning Resources"]:
        assert text in html, text
    charts = [json.loads(m) for m in __import__("re").findall(r"data-chart='([^']+)'", html)]
    assert len(charts) == 4
    reg = charts[0]
    assert sum(reg["series"][0]["values"]) == rows(app, "SELECT COUNT(*) FROM users WHERE role='seeker'")[0][0]
    cats = charts[3]
    assert sum(cats["series"][0]["values"]) == rows(app, "SELECT COUNT(*) FROM jobs WHERE is_active=1")[0][0]
    assert as_(app, "admin").get("/admin/dashboard?period=12m").status_code == 200


def test_admin_pages_need_admin(app):
    seeker = as_(app, "seeker")
    for url in ["/admin/dashboard", "/admin/users", "/admin/resources", "/admin/ai", "/admin/analytics", "/admin/settings"]:
        r = seeker.get(url)
        assert r.status_code == 403 and b"Unauthorized access" in r.data


# ---------------------------------------------------------------- Page 24
def test_manage_users_search_filter_view_edit_suspend_reactivate(app):
    admin = as_(app, "admin")
    html = admin.get("/admin/users").get_data(as_text=True)
    for col in ["User ID", "Name", "Email", "Role", "Registration Date", "Account Status"]:
        assert col in html
    assert "Demo Seeker" in admin.get("/admin/users?q=seeker").get_data(as_text=True)
    assert "Demo Seeker" not in admin.get("/admin/users?role=recruiter").get_data(as_text=True)
    sid = uid(app, "seeker@careerai.local")
    view = admin.get(f"/admin/users/{sid}").get_data(as_text=True)
    assert "Stored as a secure hash" in view and "pbkdf2" not in view and "scrypt" not in view
    post(admin, f"/admin/users/{sid}/edit", {"name": "Seeker Renamed", "email": "seeker@careerai.local", "phone": "+92 300 1112223",
                                             "seeker_type": "student"}, f"/admin/users/{sid}")
    assert rows(app, "SELECT name, phone FROM users WHERE id = ?", (sid,))[0][:] == ("Seeker Renamed", "+92 300 1112223")
    post(admin, f"/admin/users/{sid}/toggle", {"reason": "Spam applications"}, f"/admin/users/{sid}")
    assert rows(app, "SELECT is_active, suspended_reason FROM users WHERE id = ?", (sid,))[0][:] == (0, "Spam applications")
    r = login(app.test_client(), "seeker@careerai.local", "Seeker@123")
    assert r.status_code == 403 and b"Spam applications" in r.data
    post(admin, f"/admin/users/{sid}/toggle", page=f"/admin/users/{sid}")
    assert rows(app, "SELECT is_active FROM users WHERE id = ?", (sid,))[0][0] == 1


def test_delete_policy(app):
    admin = as_(app, "admin")
    aid, rid = uid(app, "admin@careerai.local"), uid(app, "recruiter@careerai.local")
    post(admin, f"/admin/users/{aid}/delete", page="/admin/users")
    post(admin, f"/admin/users/{rid}/delete", page="/admin/users")          # recruiter with live jobs
    assert rows(app, "SELECT COUNT(*) FROM users WHERE id IN (?, ?)", (aid, rid))[0][0] == 2
    sid = uid(app, "seeker@careerai.local")
    post(admin, f"/admin/users/{sid}/delete", page="/admin/users")
    assert not rows(app, "SELECT 1 FROM users WHERE id = ?", (sid,))


def test_recruiter_verification(app):
    other = app.test_client()
    post(other, "/register", RECRUITER_SIGNUP, page="/register")
    new_id = uid(app, RECRUITER_SIGNUP["email"])
    assert rows(app, "SELECT verification_status FROM recruiter_profiles WHERE user_id = ?", (new_id,))[0][0] == "pending"
    admin = as_(app, "admin")
    assert RECRUITER_SIGNUP["company_name"] in admin.get("/admin/recruiters").get_data(as_text=True)
    post(admin, f"/admin/recruiters/{new_id}/verify", {"decision": "approved"}, "/admin/recruiters")
    assert rows(app, "SELECT verification_status FROM recruiter_profiles WHERE user_id = ?", (new_id,))[0][0] == "approved"
    assert "Your company is verified" in other.get("/recruiter/notifications").get_data(as_text=True)


# ---------------------------------------------------------------- Page 25
def test_report_job_and_admin_review(app):
    seeker = as_(app, "seeker")
    post(seeker, "/jobs/1/report", {"reason": "Asks for payment or fees", "details": "Wanted a registration fee"}, "/jobs/1")
    post(seeker, "/jobs/1/report", {"reason": "Spam or duplicate"}, "/jobs/1")                  # duplicate ignored
    assert rows(app, "SELECT COUNT(*) FROM job_reports")[0][0] == 1
    admin = as_(app, "admin")
    assert "Wanted a registration fee" in admin.get("/admin/reports").get_data(as_text=True)
    assert "1" in admin.get("/admin/jobs?flag=reported").get_data(as_text=True)
    post(admin, "/admin/jobs/1/remove", {"note": "Fee requested from applicants"}, "/admin/jobs/1")
    job = rows(app, "SELECT status, is_active, moderation_note FROM jobs WHERE id = 1")[0]
    assert (job[0], job[1], job[2]) == ("removed", 0, "Fee requested from applicants")
    assert rows(app, "SELECT status FROM job_reports")[0][0] == "Resolved"
    assert seeker.get("/jobs/1").status_code == 404
    assert "Thanks for your report" in seeker.get("/seeker/notifications").get_data(as_text=True)


def test_reject_moderation_and_close_expired(app):
    rec = as_(app, "recruiter")
    post(rec, "/recruiter/jobs/new", {"title": "Mystery Role", "category": "Data Science", "company": "Demo Company",
                                      "location": "Lahore", "description": "A role with a long enough description text.",
                                      "skill_name": ["python"], "skill_importance": ["Required"], "skill_proficiency": ["Beginner"],
                                      "skill_years": [""], "action": "submit"}, "/recruiter/jobs/new")
    jid = rows(app, "SELECT id FROM jobs WHERE title = 'Mystery Role'")[0][0]
    admin = as_(app, "admin")
    assert admin.get(f"/admin/jobs/{jid}").status_code == 200
    post(admin, f"/admin/jobs/{jid}/reject", {"note": "Not a real vacancy"}, f"/admin/jobs/{jid}")
    assert rows(app, "SELECT status FROM jobs WHERE id = ?", (jid,))[0][0] == "rejected"
    post(admin, "/admin/jobs/2/moderation", {"moderation_note": "Checked by phone", "category": "Data Science"}, "/admin/jobs/2")
    assert rows(app, "SELECT moderation_note, category FROM jobs WHERE id = 2")[0][:] == ("Checked by phone", "Data Science")
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("UPDATE jobs SET application_deadline = '2020-01-01' WHERE id IN (3, 4)")
    conn.commit(); conn.close()
    post(admin, "/admin/jobs/close-expired", page="/admin/jobs")
    assert [r[0] for r in rows(app, "SELECT status FROM jobs WHERE id IN (3, 4)")] == ["closed", "closed"]


# ---------------------------------------------------------------- Page 26
def test_learning_resources_crud_toggle_delete_and_csv_sync(app, monkeypatch):
    admin = as_(app, "admin")
    form = {"title": "Kotlin Test Crash Course", "skill": "kotlin", "category": "Programming", "resource_type": "Course",
            "platform": "YouTube", "url": "https://example.com/kotlin", "description": "Free course", "difficulty": "Beginner",
            "duration": "5 hours", "price_status": "Free", "topic": "", "is_active": "1"}
    post(admin, "/admin/resources/new", form, "/admin/resources/new")
    r = rows(app, "SELECT * FROM learning_resources WHERE title = 'Kotlin Test Crash Course'")[0]
    assert (r["skill"], r["duration"], r["is_active"], r["admin_edited"]) == ("kotlin", "5 hours", 1, 1)
    post(admin, f"/admin/resources/{r['id']}/edit", dict(form, duration="6 hours"), f"/admin/resources/{r['id']}/edit")
    assert rows(app, "SELECT duration FROM learning_resources WHERE id = ?", (r["id"],))[0][0] == "6 hours"
    post(admin, f"/admin/resources/{r['id']}/toggle", page="/admin/resources")
    assert rows(app, "SELECT is_active FROM learning_resources WHERE id = ?", (r["id"],))[0][0] == 0
    seeker = as_(app, "seeker")
    assert "Kotlin Test Crash Course" not in seeker.get("/seeker/resources?q=kotlin").get_data(as_text=True)
    # verify link (network replaced)
    import blueprints.admin_tools as at
    monkeypatch.setattr(at, "check_link", lambda url: ("Broken", "HTTP 404"))
    post(admin, f"/admin/resources/{r['id']}/verify", page="/admin/resources")
    assert rows(app, "SELECT link_status FROM learning_resources WHERE id = ?", (r["id"],))[0][0] == "Broken"
    # deleting a CSV resource keeps it deleted after restart
    csv_res = rows(app, "SELECT id, title FROM learning_resources WHERE admin_edited = 0 LIMIT 1")[0]
    post(admin, f"/admin/resources/{csv_res['id']}/delete", page="/admin/resources")
    create_app({"TESTING": True, "DATABASE": app.config["DATABASE"], "SECRET_KEY": "x"})
    assert not rows(app, "SELECT 1 FROM learning_resources WHERE title = ?", (csv_res["title"],))


def test_resource_validation(app):
    r = post(as_(app, "admin"), "/admin/resources/new", {"title": "x", "skill": "", "url": "notaurl"}, "/admin/resources/new")
    assert r.status_code == 400 and b"full link" in r.data


# ---------------------------------------------------------------- Page 27
def test_weights_change_is_validated_logged_and_used(app):
    admin = as_(app, "admin")
    for tab in ["overview", "weights", "skills", "categories", "mapping", "logs", "errors", "feedback", "changes"]:
        assert admin.get(f"/admin/ai?tab={tab}").status_code == 200
    bad = {f"w_{k}": "10" for k in ["skills", "similarity", "education", "experience", "projects", "interests", "location",
                                    "job_type", "title_industry", "salary"]}
    post(admin, "/admin/ai/weights", dict(bad, w_skills="20", reason="test"), "/admin/ai?tab=weights")  # 110%
    assert not rows(app, "SELECT 1 FROM platform_settings WHERE key = 'match_weights'")
    good = dict(bad, w_skills="20", w_similarity="0", reason="Balance all factors")
    post(admin, "/admin/ai/weights", good, "/admin/ai?tab=weights")
    stored = json.loads(rows(app, "SELECT value FROM platform_settings WHERE key = 'match_weights'")[0][0])
    assert stored["skills"] == 0.2 and abs(sum(stored.values()) - 1) < 1e-9
    change = rows(app, "SELECT * FROM config_changes WHERE area = 'ai_weights'")[0]
    assert change["version"] == 1 and "Balance all factors" in change["reason"]
    # seekers' stored recommendations are flagged as out of date and refreshed with the new weights
    seeker = as_(app, "seeker")
    seeker.get("/seeker/recommendations")
    log = rows(app, "SELECT config_version, ok FROM rec_logs ORDER BY id DESC LIMIT 1")[0]
    assert tuple(log) == (1, 1)
    assert "Balance all factors" in admin.get("/admin/ai?tab=changes").get_data(as_text=True)
    post(admin, "/admin/ai/weights", {"reset": "1", "reason": "Back to defaults"}, "/admin/ai?tab=weights")
    assert not rows(app, "SELECT 1 FROM platform_settings WHERE key = 'match_weights'")


def test_skill_category_and_feedback(app):
    admin = as_(app, "admin")
    post(admin, "/admin/ai/skills", {"skill": "sql", "new_category": "Data Tools"}, "/admin/ai?tab=skills")
    assert rows(app, "SELECT category FROM skill_categories WHERE skill = 'sql'")[0][0] == "Data Tools"
    assert rows(app, "SELECT 1 FROM config_changes WHERE area = 'skill_category' AND item = 'sql'")
    seeker = as_(app, "seeker")
    seeker.get("/seeker/recommendations")
    job = rows(app, "SELECT job_id FROM rec_results ORDER BY match_percent DESC LIMIT 1")[0][0]
    post(seeker, f"/seeker/recommendations/{job}/feedback", {"helpful": "0", "reason": "Salary too low"}, "/seeker/recommendations")
    assert tuple(rows(app, "SELECT helpful, reason FROM rec_feedback")[0]) == (0, "Salary too low")
    assert "Salary too low" in admin.get("/admin/ai?tab=feedback").get_data(as_text=True)


def test_recommendation_errors_are_logged(app, monkeypatch):
    app.config["PROPAGATE_EXCEPTIONS"] = False          # behave like production: show the error page
    import recommendation_service as rs
    monkeypatch.setattr(rs, "active_jobs_df", lambda db: (_ for _ in ()).throw(RuntimeError("boom")))
    seeker = as_(app, "seeker")
    r = post(seeker, "/seeker/recommendations/refresh", page="/seeker/recommendations")
    assert r.status_code == 500 and b"Server error" in r.data
    err = rows(app, "SELECT ok, error FROM rec_logs ORDER BY id DESC LIMIT 1")[0]
    assert err[0] == 0 and "boom" in err[1]
    assert "boom" in as_(app, "admin").get("/admin/ai?tab=errors").get_data(as_text=True)


# ---------------------------------------------------------------- Page 28
def test_reports_date_range_csv_and_summary(app):
    admin = as_(app, "admin")
    import reports_service as rpt
    for key in rpt.REPORTS:
        html = admin.get(f"/admin/analytics?report={key}").get_data(as_text=True)
        assert rpt.REPORTS[key] in html and "Download CSV" in html
        csv_text = admin.get(f"/admin/analytics/{key}.csv").get_data(as_text=True)
        assert "aggregated data" in csv_text
        assert "@" not in csv_text                    # privacy: no e-mail addresses in any report
    old = admin.get("/admin/analytics?report=registrations&from=2000-01-01&to=2000-01-31").get_data(as_text=True)
    assert "2000-01-01" in old
    assert "new accounts" in admin.get("/admin/analytics").get_data(as_text=True)


# ---------------------------------------------------------------- Page 29
def test_seeker_settings_email_privacy_resume_delete(app):
    seeker = as_(app, "seeker")
    html = seeker.get("/seeker/settings").get_data(as_text=True)
    for text in ["Update email", "Change password", "Notification preferences", "Profile visibility", "Resume visibility",
                 "Delete account"]:
        assert text in html
    post(seeker, "/seeker/settings", {"section": "email", "email": "new.seeker@example.com", "current_password": "wrong"}, "/seeker/settings")
    assert uid(app, "seeker@careerai.local")
    post(seeker, "/seeker/settings", {"section": "email", "email": "new.seeker@example.com", "current_password": "Seeker@123"}, "/seeker/settings")
    sid = uid(app, "new.seeker@example.com")
    post(seeker, "/seeker/settings", {"section": "privacy", "profile_visibility": "minimal"}, "/seeker/settings")
    post(seeker, "/seeker/settings", {"section": "resume"}, "/seeker/settings")
    p = rows(app, "SELECT profile_visibility, share_resume, share_projects FROM profiles WHERE user_id = ?", (sid,))[0]
    assert tuple(p) == ("minimal", 0, 0)
    post(seeker, "/seeker/settings", {"section": "delete", "current_password": "Seeker@123", "confirm_text": "nope"}, "/seeker/settings")
    assert rows(app, "SELECT 1 FROM users WHERE id = ?", (sid,))
    post(seeker, "/seeker/settings", {"section": "delete", "current_password": "Seeker@123", "confirm_text": "DELETE"}, "/seeker/settings")
    assert not rows(app, "SELECT 1 FROM users WHERE id = ?", (sid,))


def test_recruiter_company_visibility(app):
    rec = as_(app, "recruiter")
    rid = uid(app, "recruiter@careerai.local")
    post(rec, "/recruiter/settings/account", {"section": "visibility"}, "/recruiter/settings")
    assert rows(app, "SELECT company_public FROM recruiter_profiles WHERE user_id = ?", (rid,))[0][0] == 0
    assert app.test_client().get(f"/companies/{rid}").status_code == 404
    assert rec.get(f"/companies/{rid}").status_code == 200              # the owner can still preview it


def test_admin_settings_apply(app):
    admin = as_(app, "admin")
    post(admin, "/admin/settings", {"section": "platform", "announcement": "Maintenance on Friday",
                                    "support_email": "help@jobnexa.local", "job_approval_required": "1"}, "/admin/settings")
    assert "Maintenance on Friday" in app.test_client().get("/").get_data(as_text=True)
    assert app.test_client().get("/register").status_code == 503                      # registrations_open unticked
    post(admin, "/admin/settings", {"section": "platform", "registrations_open": "1", "job_approval_required": "1",
                                    "announcement": "", "support_email": "help@jobnexa.local"}, "/admin/settings")
    assert app.test_client().get("/register").status_code == 200
    post(admin, "/admin/settings", {"section": "security", "max_login_attempts": "3", "lockout_minutes": "10", "session_hours": "24"},
         "/admin/settings")
    c = app.test_client()
    for _ in range(3):
        login(c, "seeker@careerai.local", "wrong-pass1")
    assert login(c, "seeker@careerai.local", "Seeker@123").status_code == 429
    r = post(admin, "/admin/settings", {"section": "security", "max_login_attempts": "1", "lockout_minutes": "10", "session_hours": "24"},
             "/admin/settings")
    assert rows(app, "SELECT value FROM platform_settings WHERE key = 'max_login_attempts'")[0][0] == "3"
    post(admin, "/admin/settings", {"section": "notifications", "email_enabled": "1"}, "/admin/settings")
    assert rows(app, "SELECT value FROM platform_settings WHERE key = 'notify_interviews'")[0][0] == "0"
    post(admin, "/admin/settings", {"section": "new_admin", "name": "Second Admin", "email": "admin2@example.com", "password": "Strong123"},
         "/admin/settings")
    assert rows(app, "SELECT role FROM users WHERE email = 'admin2@example.com'")[0][0] == "admin"


# ---------------------------------------------------------------- Page 30
def test_contact_feedback_with_category_reference_and_admin_status(app):
    seeker = as_(app, "seeker")
    page = seeker.get("/contact?type=issue").get_data(as_text=True)
    for text in ["Submit feedback", "Report a technical issue", "Suggest an improvement", "Contact support", "Feedback category"]:
        assert text in page
    r = post(seeker, "/contact", {"name": "Demo Seeker", "email": "seeker@careerai.local", "category": "Technical Issue",
                                  "subject": "Upload fails", "message": "My resume upload shows an error."}, "/contact")
    assert r.status_code == 302 and "/contact/sent/" in r.headers["Location"]
    sent = seeker.get(r.headers["Location"]).get_data(as_text=True)
    assert "JN-0000" in sent and "Thank you" in sent
    m = rows(app, "SELECT * FROM messages")[0]
    assert (m["category"], m["status"], m["user_id"]) == ("Technical Issue", "New", uid(app, "seeker@careerai.local"))
    admin = as_(app, "admin")
    post(admin, f"/admin/messages/{m['id']}/update", {"status": "Resolved", "reply_note": "Fixed in today's update"}, "/admin/messages")
    assert "Fixed in today" in seeker.get("/seeker/notifications").get_data(as_text=True)
    bot = post(app.test_client(), "/contact", {"name": "Bot", "email": "b@x.com", "category": "General Feedback",
                                               "message": "buy cheap stuff now", "website": "spam"}, "/contact")
    assert bot.status_code == 400


# ---------------------------------------------------------------- Page 31
def test_error_and_empty_states(app):
    c = app.test_client()
    r = c.get("/no-such-page")
    assert r.status_code == 404 and b"Page not found" in r.data and b"Return home" in r.data
    assert b"No internet connection" in c.get("/offline").data
    assert c.get("/sw.js").mimetype == "application/javascript"
    seeker = as_(app, "seeker")
    assert b"No saved jobs yet" in seeker.get("/seeker/saved").data
    assert b"No applications yet" in seeker.get("/seeker/applications").data
    assert b"No jobs match these filters" in seeker.get("/seeker/recommendations?min_match=100").data
    assert b"No jobs match your search" in c.get("/jobs?q=zzzzqqq").data


# ---------------------------------------------------------------- Gemini
def test_gemini_fallback_without_key(app):
    seeker = as_(app, "seeker")
    r = seeker.post("/seeker/ai/job/1", data={"csrf_token": _token(seeker)}, headers={"X-Ajax": "1"})
    d = r.get_json()
    assert d["ok"] and d["source"] == "builtin" and "GEMINI_API_KEY" in d["notice"] and "%" in d["text"]


def test_gemini_success_is_cached_logged_and_private(app, monkeypatch):
    app.config["GEMINI_API_KEY"] = "test-key"
    import gemini_service as gem
    calls = []

    def fake_post(model, prompt, max_tokens):
        calls.append(prompt)
        return "Learn Docker this week and build a small API project."
    monkeypatch.setattr(gem, "_post", fake_post)
    seeker = as_(app, "seeker")
    for _ in range(2):
        d = seeker.post("/seeker/ai/job/1", data={"csrf_token": _token(seeker)}, headers={"X-Ajax": "1"}).get_json()
        assert d["source"] == "gemini" and "Docker" in d["text"]
    assert len(calls) == 1                                        # second answer came from the cache
    assert "Demo Seeker" not in calls[0] and "@" not in calls[0]   # no name or e-mail in the prompt
    logs = rows(app, "SELECT ok, cached FROM ai_logs ORDER BY id")
    assert [tuple(r) for r in logs] == [(1, 0), (1, 1)]
    # recruiter summary and plan work too
    d = seeker.post("/seeker/ai/plan/1", data={"csrf_token": _token(seeker)}, headers={"X-Ajax": "1"}).get_json()
    assert d["source"] == "gemini"


def test_gemini_failure_is_logged_and_falls_back(app, monkeypatch):
    app.config["GEMINI_API_KEY"] = "bad-key"
    import gemini_service as gem
    monkeypatch.setattr(gem, "_post", lambda *a: (_ for _ in ()).throw(gem.GeminiError("HTTP 400: API key not valid")))
    seeker = as_(app, "seeker")
    post(seeker, "/seeker/apply/1", page="/jobs/1")
    rec = as_(app, "recruiter")
    app_id = rows(app, "SELECT id FROM applications")[0][0]
    d = rec.post(f"/recruiter/ai/candidate/{app_id}", data={"csrf_token": _token(rec)}, headers={"X-Ajax": "1"}).get_json()
    assert d["source"] == "builtin" and "Strengths" in d["text"] and "API key" in d["notice"]
    assert rows(app, "SELECT ok, error FROM ai_logs")[0][0] == 0
    assert "API key not valid" in as_(app, "admin").get("/admin/ai?tab=errors").get_data(as_text=True)


def test_dashboard_journey(app):
    html = as_(app, "seeker").get("/seeker/dashboard").get_data(as_text=True)
    for step in ["User registers", "Select career interests", "AI analyzes profile", "Skill gap analysis", "Learn &amp; improve skills"]:
        assert step in html


def _token(client):
    client.get("/")
    with client.session_transaction() as s:
        return s["_csrf"]
