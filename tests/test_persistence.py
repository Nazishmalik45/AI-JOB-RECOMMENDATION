"""Everything a user enters is stored in the database, and the interactive (AJAX) layer works."""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from tests.test_app import login, post  # noqa: E402

JOB = {"title": "Flask Backend Engineer", "category": "Software Engineering", "company": "Acme",
       "location": "Lahore", "required_skills": "python, flask, sql", "min_education": "2",
       "min_experience": "1", "work_mode": "Remote", "job_type": "Full-Time", "salary_min": "90000",
       "salary_max": "120000", "vacancies": "3", "experience_level": "Junior", "description": "Build and maintain REST APIs for our products."}


@pytest.fixture()
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db"), "SECRET_KEY": "test"})


@pytest.fixture()
def client(app):
    return app.test_client()


def rows(app, sql, args=()):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    out = conn.execute(sql, args).fetchall()
    conn.close()
    return out


def as_recruiter(client):
    login(client, "recruiter@careerai.local", "Recruit@123")


def test_new_job_saves_every_field_skills_and_activity(app, client):
    app.config["JOB_APPROVAL_REQUIRED"] = False
    as_recruiter(client)
    assert post(client, "/recruiter/jobs/new", JOB, "/recruiter/jobs/new").status_code == 302
    job = rows(app, "SELECT * FROM jobs WHERE title = ?", (JOB["title"],))[0]
    assert (job["vacancies"], job["experience_level"], job["work_mode"], job["salary_max"]) == (3, "Junior", "Remote", 120000)
    skills = {r["name"] for r in rows(app, "SELECT name FROM job_skills WHERE job_id = ?", (job["id"],))}
    assert skills == {"python", "flask", "sql"}
    assert rows(app, "SELECT action FROM job_activity WHERE job_id = ? ORDER BY id", (job["id"],))[0]["action"] == "created"

    edited = dict(JOB, required_skills="python, docker", vacancies="5")
    post(client, f"/recruiter/jobs/{job['id']}/edit", edited, "/recruiter/jobs/new")
    skills = {r["name"] for r in rows(app, "SELECT name FROM job_skills WHERE job_id = ?", (job["id"],))}
    assert skills == {"python", "docker"}
    assert rows(app, "SELECT vacancies FROM jobs WHERE id = ?", (job["id"],))[0]["vacancies"] == 5
    post(client, f"/recruiter/jobs/{job['id']}/toggle", page="/recruiter/dashboard")
    actions = [r["action"] for r in rows(app, "SELECT action FROM job_activity ORDER BY id")]
    assert actions[-4:] == ["created", "published", "edited", "closed"]
    assert "Recent job activity" in client.get("/recruiter/dashboard").get_data(as_text=True)


def test_automatic_experience_level_and_bad_vacancies(app, client):
    as_recruiter(client)
    post(client, "/recruiter/jobs/new", dict(JOB, experience_level="", min_experience="4"), "/recruiter/jobs/new")
    assert rows(app, "SELECT experience_level FROM jobs WHERE title = ?", (JOB["title"],))[0][0] == "Mid Level"
    r = post(client, "/recruiter/jobs/new", dict(JOB, vacancies="0"), "/recruiter/jobs/new")
    assert r.status_code == 400 and b"Vacancies" in r.data


def test_company_profile_saves_size_phone_address(app, client):
    as_recruiter(client)
    post(client, "/recruiter/profile", {"company_name": "Demo Co", "company_email": "hr@demo.example",
                                        "industry": "Information Technology", "designation": "HR",
                                        "company_size": "11-50 employees", "company_phone": "+92 51 1234567",
                                        "address": "Blue Area, Islamabad"}, "/recruiter/profile")
    p = rows(app, "SELECT * FROM recruiter_profiles WHERE company_name = 'Demo Co'")[0]
    assert (p["company_size"], p["phone"], p["address"]) == ("11-50 employees", "+92 51 1234567", "Blue Area, Islamabad")
    html = client.get("/recruiter/profile").get_data(as_text=True)
    assert "Blue Area, Islamabad" in html and "+92 51 1234567" in html


def test_contact_message_subject_and_admin_read_delete(app, client):
    post(client, "/contact", {"name": "Ali", "email": "ali@example.com", "subject": "Feedback",
                              "message": "Great project, thank you!"}, "/contact")
    m = rows(app, "SELECT * FROM messages")[0]
    assert (m["subject"], m["is_read"]) == ("Feedback", 0)
    login(client, "admin@careerai.local", "Admin@12345")
    post(client, f"/admin/messages/{m['id']}/read", page="/admin/messages")
    assert rows(app, "SELECT is_read FROM messages")[0][0] == 1
    post(client, f"/admin/messages/{m['id']}/delete", page="/admin/messages")
    assert rows(app, "SELECT COUNT(*) FROM messages")[0][0] == 0


def test_searches_and_job_views_are_stored(app, client):
    client.get("/jobs?q=python&work_mode=Remote")
    client.get("/jobs/1")
    client.get("/jobs/1")
    log = rows(app, "SELECT * FROM search_logs")[0]
    assert log["query"] == "python" and log["results"] >= 0
    assert rows(app, "SELECT views FROM job_views WHERE job_id = 1")[0][0] == 2
    login(client, "admin@careerai.local", "Admin@12345")
    html = client.get("/admin/dashboard").get_data(as_text=True)
    assert "python" in html and "Most viewed jobs" in html


def test_job_filters_sort_pagination_and_partial(client):
    html = client.get("/jobs?job_type=Internship").get_data(as_text=True)
    assert "Internship" in html and "Full-Time</span>" not in html.split('id="job-results"')[1]
    part = client.get("/jobs?partial=1&page=2").get_data(as_text=True)
    assert "<html" not in part and "page 2 of" in part
    assert client.get("/jobs?sort=salary&page=999").status_code == 200


def test_suggest_endpoint(client):
    items = client.get("/jobs/suggest?q=pyth").get_json()
    assert any(i["label"].lower().startswith("python") for i in items)
    assert client.get("/jobs/suggest?q=p").get_json() == []


def test_ajax_post_returns_json_with_messages(app, client):
    login(client, "seeker@careerai.local", "Seeker@123")
    from tests.test_app import token
    r = client.post("/seeker/jobs/1/save", data={"csrf_token": token(client, "/jobs/1")}, headers={"X-Ajax": "1"})
    d = r.get_json()
    assert r.status_code == 200 and d["ok"] and d["messages"][0]["text"] == "Job saved."
    assert rows(app, "SELECT COUNT(*) FROM saved_jobs WHERE job_id = 1")[0][0] == 1
    # the message was delivered as JSON, so it is not shown again on the next page
    assert "Job saved." not in client.get("/seeker/saved").get_data(as_text=True)


def test_new_rows_in_jobs_csv_are_added_on_start(tmp_path, monkeypatch):
    import pandas as pd
    import db as dbmod
    from ml import preprocessing
    first = create_app({"TESTING": True, "DATABASE": str(tmp_path / "c.db"), "SECRET_KEY": "x"})
    before = rows(first, "SELECT COUNT(*) FROM jobs")[0][0]
    df = preprocessing.load_jobs().drop(columns=["skills"])
    extra = df.iloc[[0]].copy()
    extra["title"], extra["company"] = "Brand New CSV Role", "CSV Corp"
    path = tmp_path / "jobs.csv"
    pd.concat([df, extra]).to_csv(path, index=False)
    monkeypatch.setattr(dbmod, "load_jobs", lambda: preprocessing.load_jobs(path))
    again = create_app({"TESTING": True, "DATABASE": str(tmp_path / "c.db"), "SECRET_KEY": "x"})
    assert rows(again, "SELECT COUNT(*) FROM jobs")[0][0] == before + 1
    create_app({"TESTING": True, "DATABASE": str(tmp_path / "c.db"), "SECRET_KEY": "x"})   # no duplicates
    assert rows(again, "SELECT COUNT(*) FROM jobs")[0][0] == before + 1
    assert rows(again, "SELECT COUNT(*) FROM job_skills")[0][0] > 0
