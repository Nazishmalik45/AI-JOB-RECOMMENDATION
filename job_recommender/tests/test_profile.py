"""Page 7: My Profile. Personal info, education, skills, experience, projects, uploads, completion."""
import io
import re
import sqlite3
import zipfile
from pathlib import Path

import pytest

from tests.test_app import RECRUITER_SIGNUP, SEEKER_SIGNUP, login, post, token  # noqa: F401  (fixtures too)
from tests.test_app import app, client  # noqa: F401

PAGE = "/seeker/profile"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


@pytest.fixture()
def seeker(client):
    """A fresh seeker with an empty profile, already logged in."""
    post(client, "/register", dict(SEEKER_SIGNUP, email="p@example.com"), page="/register")
    return client


def db_rows(app, sql, args=()):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def save(client, section, **data):
    return post(client, f"{PAGE}/{section}/save", data, page=PAGE)


def upload(client, url, field, name, content):
    return client.post(url, data={"csrf_token": token(client, PAGE), field: (io.BytesIO(content), name)},
                       content_type="multipart/form-data")


def completion_pct(client):
    return int(re.search(r'comp-pct">(\d+)%', client.get(PAGE).get_data(as_text=True)).group(1))


EDU = dict(degree="BS Computer Science", institute="Air University", department="Computer Science",
           level="2", start_year="2024", end_year="2028", is_current="1")
SKILL = dict(name="Python", category="Programming", proficiency="Advanced", years="2")
JOB = dict(title="Intern", company="Acme", employment_type="Internship", start_date="2025-06-01",
           end_date="2025-08-31", responsibilities="Built things")
PROJECT = dict(title="CareerAI", description="Job recommender", technologies="flask, sqlite",
               project_url="https://example.com", github_url="https://github.com/me/careerai", duration="3 months")


# ---------------------------------------------------------------- page + access
def test_page_has_every_section(seeker):
    html = seeker.get(PAGE).get_data(as_text=True)
    for text in ["Personal information", "Education", "Technical skills", "Work experience", "Projects",
                 "Resume", "Career interests", "Profile completion", "Edit Profile", "Upload Resume",
                 "Upload picture"]:
        assert text in html, text


def test_only_seekers_can_use_profile_routes(app, client):
    assert client.get(PAGE).status_code == 302                       # anonymous -> login
    login(client, "recruiter@careerai.local", "Recruit@123")
    for url in (PAGE, f"{PAGE}/resume/view", f"{PAGE}/picture"):
        assert client.get(url).status_code == 403
    assert post(client, f"{PAGE}/skills/save", SKILL, page="/recruiter/dashboard").status_code == 403


def test_forms_need_csrf(seeker):
    assert seeker.post(f"{PAGE}/skills/save", data=SKILL).status_code == 400


# ---------------------------------------------------------------- A. personal information
def test_save_personal_information(app, seeker):
    r = post(seeker, f"{PAGE}/personal", {
        "name": "New Name", "email": "p@example.com", "phone": "+92 300 1234567", "headline": "CS student",
        "city": "Kamra", "country": "Pakistan", "linkedin": "linkedin.com/in/me",
        "github": "https://github.com/me", "portfolio": "me.dev"}, page=PAGE)
    assert r.status_code == 302
    user = db_rows(app, "SELECT * FROM users WHERE email='p@example.com'")[0]
    prof = db_rows(app, "SELECT * FROM profiles WHERE user_id=?", (user["id"],))[0]
    assert (user["name"], user["phone"]) == ("New Name", "+92 300 1234567")
    assert prof["city"] == "Kamra" and prof["linkedin"] == "https://linkedin.com/in/me"
    assert prof["portfolio"] == "https://me.dev"
    html = seeker.get(PAGE).get_data(as_text=True)
    assert "New Name" in html and "Kamra" in html


@pytest.mark.parametrize("field,value", [("linkedin", "javascript:alert(1)"), ("github", "https://gitlab.com/x"),
                                         ("portfolio", "not a url"), ("phone", "abc"), ("name", "A"),
                                         ("email", "bad-email")])
def test_personal_validation(seeker, field, value):
    data = {"name": "Test User", "email": "p@example.com", "phone": "", "city": "", "country": "",
            "linkedin": "", "github": "", "portfolio": "", field: value}
    assert post(seeker, f"{PAGE}/personal", data, page=PAGE).status_code == 400


def test_email_change_needs_password_and_unique(app, seeker):
    base = {"name": "Test User", "phone": "", "city": "", "country": ""}
    r = post(seeker, f"{PAGE}/personal", dict(base, email="new@example.com"), page=PAGE)
    assert r.status_code == 400                                          # no password
    r = post(seeker, f"{PAGE}/personal", dict(base, email="new@example.com", current_password="wrong"), page=PAGE)
    assert r.status_code == 400
    r = post(seeker, f"{PAGE}/personal", dict(base, email="seeker@careerai.local", current_password="password1"), page=PAGE)
    assert r.status_code == 400                                          # taken by the demo seeker
    r = post(seeker, f"{PAGE}/personal", dict(base, email="new@example.com", current_password="password1"), page=PAGE)
    assert r.status_code == 302
    assert db_rows(app, "SELECT 1 FROM users WHERE email='new@example.com'")


def test_profile_picture_upload_replace_remove(app, seeker):
    assert seeker.get(f"{PAGE}/picture").status_code == 404
    assert upload(seeker, f"{PAGE}/picture", "picture", "me.png", PNG).status_code == 302
    r = seeker.get(f"{PAGE}/picture")
    assert r.status_code == 200 and r.mimetype == "image/png" and r.data == PNG
    folder = Path(app.config["DATABASE"]).parent / "uploads" / "avatars"
    first = [p.name for p in folder.iterdir()]
    upload(seeker, f"{PAGE}/picture", "picture", "again.png", PNG + b"1")
    assert len(list(folder.iterdir())) == 1 and [p.name for p in folder.iterdir()] != first   # old file deleted
    post(seeker, f"{PAGE}/picture/remove", page=PAGE)
    assert not list(folder.iterdir()) and seeker.get(f"{PAGE}/picture").status_code == 404


@pytest.mark.parametrize("name,content", [("a.png", b"<script>alert(1)</script>"), ("a.svg", PNG),
                                          ("a.exe", PNG), ("a.png", PNG + b"x" * (2 * 1024 * 1024))])
def test_picture_rejects_bad_files(app, seeker, name, content):
    upload(seeker, f"{PAGE}/picture", "picture", name, content)
    assert db_rows(app, "SELECT picture FROM profiles WHERE picture != ''") == []


# ---------------------------------------------------------------- B. education
def test_education_crud_and_level_sync(app, seeker):
    assert save(seeker, "education", **EDU).status_code == 302
    row = db_rows(app, "SELECT * FROM educations")[0]
    assert row["is_current"] == 1 and row["end_year"] == 2028
    assert "BS Computer Science" in seeker.get(PAGE).get_data(as_text=True)
    save(seeker, "education", **dict(EDU, degree="MS AI", level="3", item_id=str(row["id"])))
    assert db_rows(app, "SELECT degree FROM educations")[0]["degree"] == "MS AI"
    assert db_rows(app, "SELECT education FROM profiles WHERE user_id=?", (row["user_id"],))[0][0] == 3
    html = seeker.get(f"{PAGE}?edit=education&id={row['id']}").get_data(as_text=True)
    assert "Edit education" in html and 'value="MS AI"' in html
    post(seeker, f"{PAGE}/education/{row['id']}/delete", page=PAGE)
    assert db_rows(app, "SELECT * FROM educations") == []


@pytest.mark.parametrize("change", [dict(degree=""), dict(institute=""), dict(department=""),
                                    dict(start_year="1800"), dict(end_year="2020", start_year="2024", is_current=""),
                                    dict(end_year="", is_current=""), dict(grade="99.9/4"), dict(grade="abc"),
                                    dict(level="9")])
def test_education_validation(app, seeker, change):
    assert save(seeker, "education", **dict(EDU, **change)).status_code == 400
    assert db_rows(app, "SELECT * FROM educations") == []


def test_education_optional_fields(app, seeker):
    save(seeker, "education", **dict(EDU, grade="3.4/4.0", subjects="Databases, AI , databases"))
    row = db_rows(app, "SELECT * FROM educations")[0]
    assert row["grade"] == "3.4/4.0" and row["subjects"] == "databases, ai"
    assert save(seeker, "education", **dict(EDU, grade="82%")).status_code == 302


# ---------------------------------------------------------------- C. skills
def test_skills_feed_the_recommender(app, seeker):
    assert seeker.get("/seeker/recommendations").status_code == 302       # no skills yet
    save(seeker, "skills", **SKILL)
    save(seeker, "skills", **dict(SKILL, name="SQL", category="Database", proficiency="Beginner", years=""))
    assert db_rows(app, "SELECT skills FROM profiles WHERE user_id=(SELECT id FROM users WHERE email='p@example.com')")[0][0] == "python, sql"
    html = seeker.get("/seeker/recommendations").get_data(as_text=True)
    assert "Python Developer" in html and "match" in html


def test_skill_edit_delete_duplicate_and_search(app, seeker):
    save(seeker, "skills", **SKILL)
    sid = db_rows(app, "SELECT id FROM user_skills WHERE user_id=(SELECT id FROM users WHERE email='p@example.com')")[0]["id"]
    assert save(seeker, "skills", **SKILL).status_code == 400               # duplicate
    save(seeker, "skills", **dict(SKILL, name="C++", category="Programming"))   # custom skill
    assert save(seeker, "skills", **dict(SKILL, name="python", proficiency="Beginner", item_id=str(sid))).status_code == 302
    assert db_rows(app, "SELECT proficiency FROM user_skills WHERE id=?", (sid,))[0][0] == "Beginner"
    assert save(seeker, "skills", **dict(SKILL, name="c++", item_id=str(sid))).status_code == 400   # rename onto another
    html = seeker.get(f"{PAGE}?q=c%2B%2B").get_data(as_text=True)
    assert "<strong>c++</strong>" in html and "<strong>python</strong>" not in html
    post(seeker, f"{PAGE}/skills/{sid}/delete", page=PAGE)
    assert db_rows(app, "SELECT skills FROM profiles WHERE user_id=(SELECT id FROM users WHERE email='p@example.com')")[0][0] == "c++"


@pytest.mark.parametrize("change", [dict(name=""), dict(name="<b>x</b>"), dict(category="Cooking"),
                                    dict(proficiency="Wizard"), dict(years="-1"), dict(years="abc")])
def test_skill_validation(seeker, change):
    assert save(seeker, "skills", **dict(SKILL, **change)).status_code == 400


def test_suggested_skill_prefills_the_form(seeker):
    html = seeker.get(f"{PAGE}?add=skills&name=sql&category=Database").get_data(as_text=True)
    assert 'value="sql"' in html and "<option selected>Database</option>" in html


# ---------------------------------------------------------------- D. work experience
def test_experience_years_are_calculated(app, seeker):
    save(seeker, "experience", **dict(JOB, start_date="2023-01-01", end_date="2023-07-01"))   # ~0.5 year
    save(seeker, "experience", **dict(JOB, title="Dev", start_date="2024-01-01", end_date="2025-01-01"))  # ~1 year
    assert db_rows(app, "SELECT experience FROM profiles WHERE user_id=(SELECT id FROM users WHERE email='p@example.com')")[0][0] == 1.5
    for row in db_rows(app, "SELECT id FROM experiences"):
        post(seeker, f"{PAGE}/experience/{row['id']}/delete", page=PAGE)
    assert db_rows(app, "SELECT experience FROM profiles WHERE user_id=(SELECT id FROM users WHERE email='p@example.com')")[0][0] == 0


def test_current_job_needs_no_end_date_and_end_before_start_fails(app, seeker):
    assert save(seeker, "experience", **dict(JOB, end_date="", is_current="1")).status_code == 302
    assert db_rows(app, "SELECT end_date, is_current FROM experiences")[0]["end_date"] is None
    assert save(seeker, "experience", **dict(JOB, end_date="2020-01-01")).status_code == 400
    assert save(seeker, "experience", **dict(JOB, end_date="")).status_code == 400
    assert save(seeker, "experience", **dict(JOB, employment_type="Pirate")).status_code == 400
    assert save(seeker, "experience", **dict(JOB, title="")).status_code == 400


def test_fresher_switch_counts_for_completion(app, seeker):
    before = completion_pct(seeker)
    post(seeker, f"{PAGE}/experience/fresher", {"fresher": "1"}, page=PAGE)
    assert completion_pct(seeker) == before + 15
    post(seeker, f"{PAGE}/experience/fresher", {"fresher": "0"}, page=PAGE)
    assert completion_pct(seeker) == before


# ---------------------------------------------------------------- E. projects
def test_projects_crud_and_url_rules(app, seeker):
    assert save(seeker, "projects", **PROJECT).status_code == 302
    pid = db_rows(app, "SELECT id FROM projects")[0]["id"]
    assert "CareerAI" in seeker.get(PAGE).get_data(as_text=True)
    save(seeker, "projects", **dict(PROJECT, title="Renamed", github_url="github.com/me/x", item_id=str(pid)))
    row = db_rows(app, "SELECT * FROM projects")[0]
    assert row["title"] == "Renamed" and row["github_url"] == "https://github.com/me/x"
    assert save(seeker, "projects", **dict(PROJECT, project_url="javascript:alert(1)")).status_code == 400
    assert save(seeker, "projects", **dict(PROJECT, github_url="https://evil.com/x")).status_code == 400
    assert save(seeker, "projects", **dict(PROJECT, title="")).status_code == 400
    assert save(seeker, "projects", **dict(PROJECT, description="")).status_code == 400
    post(seeker, f"{PAGE}/projects/{pid}/delete", page=PAGE)
    assert db_rows(app, "SELECT * FROM projects") == []


def test_project_text_is_escaped(seeker):
    save(seeker, "projects", **dict(PROJECT, title="<script>alert(1)</script>"))
    html = seeker.get(PAGE).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


# ---------------------------------------------------------------- users cannot touch each other's data
def test_cannot_edit_or_delete_another_users_records(app, client):
    login(client, "seeker@careerai.local", "Seeker@123")
    save(client, "projects", **PROJECT)
    pid = db_rows(app, "SELECT id FROM projects")[0]["id"]
    client.post("/logout", data={"csrf_token": token(client, PAGE)})
    post(client, "/register", dict(SEEKER_SIGNUP, email="other@example.com"), page="/register")
    assert save(client, "projects", **dict(PROJECT, title="Hacked", item_id=str(pid))).status_code == 404
    assert post(client, f"{PAGE}/projects/{pid}/delete", page=PAGE).status_code == 404
    assert client.get(f"{PAGE}?edit=projects&id={pid}").status_code == 404
    assert db_rows(app, "SELECT title FROM projects")[0]["title"] == "CareerAI"


# ---------------------------------------------------------------- F. resume
def test_resume_upload_view_download_replace_remove(app, seeker):
    folder = Path(app.config["DATABASE"]).parent / "uploads" / "resumes"
    assert "Not uploaded" in seeker.get(PAGE).get_data(as_text=True)
    assert seeker.get(f"{PAGE}/resume/view").status_code == 404
    assert upload(seeker, f"{PAGE}/resume", "resume", "My CV.pdf", PDF).status_code == 302
    html = seeker.get(PAGE).get_data(as_text=True)
    assert "Uploaded" in html and "My_CV.pdf" in html and "Replace Resume" in html
    view = seeker.get(f"{PAGE}/resume/view")
    assert view.status_code == 200 and view.mimetype == "application/pdf" and view.data == PDF
    assert "attachment" not in view.headers.get("Content-Disposition", "")
    assert "attachment" in seeker.get(f"{PAGE}/resume/download").headers["Content-Disposition"]
    upload(seeker, f"{PAGE}/resume", "resume", "new.pdf", PDF + b"more")
    assert len(list(folder.iterdir())) == 1                                  # replaced, old file gone
    post(seeker, f"{PAGE}/resume/remove", page=PAGE)
    assert not list(folder.iterdir()) and "Not uploaded" in seeker.get(PAGE).get_data(as_text=True)


def test_docx_accepted_but_not_rendered_inline(app, seeker):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w/>")
    upload(seeker, f"{PAGE}/resume", "resume", "cv.docx", buf.getvalue())
    assert db_rows(app, "SELECT resume_name FROM profiles WHERE resume_name != ''")
    assert "attachment" in seeker.get(f"{PAGE}/resume/view").headers["Content-Disposition"]


@pytest.mark.parametrize("name,content", [("cv.exe", PDF), ("cv.pdf", b"MZ not a pdf"), ("cv.docx", b"PK plain"),
                                          ("cv.pdf", b""), ("cv.txt", b"\x00\x01binary"),
                                          ("cv.pdf", PDF + b"x" * (5 * 1024 * 1024))])
def test_resume_rejects_bad_files(app, seeker, name, content):
    upload(seeker, f"{PAGE}/resume", "resume", name, content)
    assert db_rows(app, "SELECT resume_file FROM profiles WHERE resume_file != ''") == []


def test_oversize_request_gets_413_page(seeker):
    r = upload(seeker, f"{PAGE}/resume", "resume", "cv.pdf", PDF + b"x" * (7 * 1024 * 1024))
    assert r.status_code == 413 and "upload limit" in r.get_data(as_text=True)


def test_ajax_upload_returns_json(seeker):
    r = seeker.post(f"{PAGE}/resume", data={"csrf_token": token(seeker, PAGE), "resume": (io.BytesIO(b"x"), "cv.exe")},
                    content_type="multipart/form-data", headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 400 and r.get_json()["ok"] is False
    r = seeker.post(f"{PAGE}/resume", data={"csrf_token": token(seeker, PAGE), "resume": (io.BytesIO(PDF), "cv.pdf")},
                    content_type="multipart/form-data", headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 200 and r.get_json()["ok"] is True


def test_recruiter_can_download_resume_of_own_applicants_only(app, client):
    login(client, "seeker@careerai.local", "Seeker@123")
    upload(client, f"{PAGE}/resume", "resume", "cv.pdf", PDF)
    post(client, "/seeker/apply/1", page="/jobs/1")                          # seed job 1 belongs to the demo recruiter
    app_id = db_rows(app, "SELECT id FROM applications")[0]["id"]
    client.post("/logout", data={"csrf_token": token(client, PAGE)})
    login(client, "recruiter@careerai.local", "Recruit@123")
    r = client.get(f"/recruiter/applications/{app_id}/resume")
    assert r.status_code == 200 and r.data == PDF
    assert "View resume" in client.get("/recruiter/jobs/1/applicants").get_data(as_text=True)
    client.post("/logout", data={"csrf_token": token(client, "/recruiter/dashboard")})
    post(client, "/register", dict(RECRUITER_SIGNUP), page="/register")       # a different recruiter
    assert client.get(f"/recruiter/applications/{app_id}/resume").status_code == 404


def test_admin_deleting_user_removes_files(app, client):
    login(client, "seeker@careerai.local", "Seeker@123")
    upload(client, f"{PAGE}/resume", "resume", "cv.pdf", PDF)
    upload(client, f"{PAGE}/picture", "picture", "me.png", PNG)
    uid = db_rows(app, "SELECT id FROM users WHERE email='seeker@careerai.local'")[0]["id"]
    client.post("/logout", data={"csrf_token": token(client, PAGE)})
    login(client, "admin@careerai.local", "Admin@12345")
    post(client, f"/admin/users/{uid}/delete", page="/admin/users")
    base = Path(app.config["DATABASE"]).parent / "uploads"
    assert not list((base / "resumes").iterdir()) and not list((base / "avatars").iterdir())


# ---------------------------------------------------------------- G. career interests + completion
def test_interests_saved_and_invalid_ignored(app, seeker):
    post(seeker, f"{PAGE}/interests", {"interests": ["Data Science", "Nonsense"]}, page=PAGE)
    assert db_rows(app, "SELECT interests FROM profiles WHERE user_id=(SELECT id FROM users WHERE email='p@example.com')")[0][0] == "Data Science"


def test_completion_is_calculated_from_real_data(app, seeker):
    assert completion_pct(seeker) == 6               # sign-up gave name and e-mail: 2 of 7 personal items = 5.7
    post(seeker, f"{PAGE}/personal", {"name": "Test User", "email": "p@example.com", "phone": "+92 300 1234567",
                                      "city": "Kamra", "country": "Pakistan", "linkedin": "linkedin.com/in/x"}, page=PAGE)
    assert completion_pct(seeker) == 17              # 6 of 7 personal items = 17.1 (no picture yet)
    upload(seeker, f"{PAGE}/picture", "picture", "me.png", PNG)
    assert completion_pct(seeker) == 20              # personal 20
    save(seeker, "education", **EDU)
    assert completion_pct(seeker) == 40              # + education 20
    for i, n in enumerate(["python", "sql", "git", "html", "css"]):
        save(seeker, "skills", **dict(SKILL, name=n))
        if i == 0:
            assert completion_pct(seeker) == 45      # 1 of 5 skills = 5
    assert completion_pct(seeker) == 65              # skills 25
    save(seeker, "experience", **JOB)
    assert completion_pct(seeker) == 80
    save(seeker, "projects", **PROJECT)
    assert completion_pct(seeker) == 85              # 1 of 2 projects = 5
    save(seeker, "projects", **dict(PROJECT, title="Second"))
    assert completion_pct(seeker) == 90
    post(seeker, f"{PAGE}/interests", {"interests": "Web Development"}, page=PAGE)
    assert completion_pct(seeker) == 100
    assert "Your profile is complete" in seeker.get(PAGE).get_data(as_text=True)
    assert "100%" in seeker.get("/seeker/dashboard").get_data(as_text=True)
    # removing data lowers the score again
    post(seeker, f"{PAGE}/skills/{db_rows(app, "SELECT id FROM user_skills WHERE user_id=(SELECT id FROM users WHERE email='p@example.com')")[0]['id']}/delete", page=PAGE)
    assert completion_pct(seeker) == 95


def test_weights_sum_to_100():
    import config
    assert sum(config.COMPLETION_WEIGHTS.values()) == 100


# ---------------------------------------------------------------- migration of an older database
def test_old_database_is_migrated(tmp_path):
    from app import create_app
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL, role TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE profiles (user_id INTEGER PRIMARY KEY, headline TEXT NOT NULL DEFAULT '',
            location TEXT NOT NULL DEFAULT '', education INTEGER NOT NULL DEFAULT 2, experience REAL NOT NULL DEFAULT 0,
            skills TEXT NOT NULL DEFAULT '', interests TEXT NOT NULL DEFAULT '');
        INSERT INTO users (name, email, password_hash, role) VALUES ('Old', 'old@example.com', 'x', 'seeker');
        INSERT INTO profiles (user_id, location, skills) VALUES (1, 'Lahore', 'python, docker, mystery skill');
    """)
    conn.commit()
    conn.close()
    create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    assert conn.execute("SELECT city FROM profiles").fetchone()["city"] == "Lahore"
    skills = {r["name"]: r["category"] for r in conn.execute("SELECT name, category FROM user_skills")}
    assert skills == {"python": "Programming", "docker": "Software Engineering", "mystery skill": "Programming"}
