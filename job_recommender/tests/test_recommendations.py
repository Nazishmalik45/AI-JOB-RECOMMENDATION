"""Page 8 (Career Interests) and Page 9 (AI Job Recommendations)."""
import re
import sqlite3

import pytest

from tests.test_app import RECRUITER_SIGNUP, SEEKER_SIGNUP, login, post, token  # noqa: F401
from tests.test_app import app, client  # noqa: F401
from tests.test_profile import db_rows, save

PAGE = "/seeker/interests"
RECS = "/seeker/recommendations"
PREFS = {"fields": ["Web Development", "Software Engineering"], "job_title": "Python Developer",
         "industry": "Software and Internet", "location": "Karachi", "work_modes": ["On-site", "Hybrid"],
         "job_types": ["Full-Time"], "salary_min": "80000", "salary_max": "200000",
         "experience_level": "Junior", "goals": ["Improve Skills", "Get First Job"]}


@pytest.fixture()
def seeker(client):
    """New seeker with five skills (python, sql, git, flask, testing), logged in."""
    post(client, "/register", dict(SEEKER_SIGNUP, email="p@example.com"), page="/register")
    for name in ("python", "sql", "git", "flask", "testing"):
        save(client, "skills", name=name, category="Programming", proficiency="Advanced")
    return client


def uid(app):
    return db_rows(app, "SELECT id FROM users WHERE email='p@example.com'")[0]["id"]


def titles(client, query=""):
    html = client.get(f"{RECS}?{query}").get_data(as_text=True)
    return re.findall(r'<h2><a href="/jobs/\d+">([^<]+)</a></h2>', html)


def every(client, query=""):
    return sum((titles(client, f"{query}&page={n}") for n in range(1, 8)), [])


def pcts(client, query=""):
    html = client.get(f"{RECS}?{query}").get_data(as_text=True)
    return [float(x) for x in re.findall(r'aria-label="Match ([\d.]+) percent"', html)]


# ================================================================ Page 8
def test_interests_page_shows_form_for_new_user(seeker):
    html = seeker.get(PAGE).get_data(as_text=True)
    for text in ["Career fields", "Mobile App Development", "AI and Machine Learning", "Cybersecurity",
                 "Desired job title", "Preferred industry", "Preferred location", "Remote / On-site / Hybrid",
                 "Full-Time / Part-Time / Internship", "Expected salary from", "Preferred experience level",
                 "Get First Job", "Find Internship", "Change Career", "Improve Skills", "Find Higher-Level Job",
                 "Save and generate recommendations", "Save changes"]:
        assert text in html, text


def test_save_preferences_then_view_edit_cycle(app, seeker):
    r = post(seeker, PAGE, dict(PREFS, action="save"), page=PAGE)
    assert r.status_code == 302
    pref = db_rows(app, "SELECT * FROM preferences WHERE user_id=?", (uid(app),))[0]
    assert pref["job_title"] == "Python Developer" and pref["work_modes"] == "On-site,Hybrid"
    assert (pref["salary_min"], pref["salary_max"]) == (80000, 200000)
    assert db_rows(app, "SELECT interests FROM profiles WHERE user_id=?", (uid(app),))[0][0] == "Web Development,Software Engineering"
    view = seeker.get(PAGE).get_data(as_text=True)
    assert "Edit preferences" in view and "Generate recommendations" in view and "Python Developer" in view
    assert "Save changes" not in view
    edit = seeker.get(PAGE + "?edit=1").get_data(as_text=True)
    assert 'value="Python Developer"' in edit and "Cancel" in edit
    post(seeker, PAGE, dict(PREFS, fields=["Data Science"], job_title="Data Analyst", action="save"), page=PAGE)
    assert db_rows(app, "SELECT interests FROM profiles WHERE user_id=?", (uid(app),))[0][0] == "Data Science"


def test_preference_validation(app, seeker):
    assert post(seeker, PAGE, dict(PREFS, fields=[]), page=PAGE).status_code == 400
    assert post(seeker, PAGE, dict(PREFS, salary_min="200000", salary_max="100000"), page=PAGE).status_code == 400
    assert post(seeker, PAGE, dict(PREFS, salary_min="abc"), page=PAGE).status_code == 400
    assert post(seeker, PAGE, dict(PREFS, experience_level="God"), page=PAGE).status_code == 400
    assert db_rows(app, "SELECT * FROM preferences") == []
    # unknown option values are dropped, not stored
    post(seeker, PAGE, dict(PREFS, fields=["Web Development", "Hacking"], work_modes=["Remote", "Moon"]), page=PAGE)
    row = db_rows(app, "SELECT work_modes FROM preferences")[0]
    assert row[0] == "Remote"


def test_save_and_generate_creates_a_run(app, seeker):
    r = post(seeker, PAGE, dict(PREFS, action="generate"), page=PAGE)
    assert r.status_code == 302 and r.headers["Location"].endswith(RECS)
    run = db_rows(app, "SELECT * FROM rec_runs WHERE user_id=?", (uid(app),))[0]
    assert "career preferences" in run["reason"]
    assert len(db_rows(app, "SELECT * FROM rec_results WHERE user_id=?", (uid(app),))) == run["job_count"] == 41


def test_interests_page_is_seeker_only(client):
    assert client.get(PAGE).status_code == 302
    login(client, "recruiter@careerai.local", "Recruit@123")
    assert client.get(PAGE).status_code == 403


# ================================================================ Page 9: generation
def test_recommendations_need_skills_then_generate_on_first_visit(app, client):
    post(client, "/register", dict(SEEKER_SIGNUP, email="p@example.com"), page="/register")
    assert client.get(RECS).status_code == 302                     # no skills yet
    save(client, "skills", name="python", category="Programming", proficiency="Advanced")
    html = client.get(RECS).get_data(as_text=True)
    assert "Last updated" in html and "first visit" in html
    assert db_rows(app, "SELECT COUNT(*) FROM rec_runs")[0][0] == 1


def test_cards_show_match_percent_and_all_actions(seeker):
    html = seeker.get(RECS).get_data(as_text=True)
    for text in ["View Details", "Save Job", "Apply Now", "Analyze My Match", "Find Missing Skills",
                 "Skill gap", "Refresh Recommendations", "Last updated"]:
        assert text in html, text
    p = pcts(seeker)
    assert p and p == sorted(p, reverse=True) and all(0 <= x <= 100 for x in p)
    assert titles(seeker)[0] == "Python Developer"


def test_match_uses_proficiency_and_preferences(app, seeker):
    base = pcts(seeker)[0]
    sid = db_rows(app, "SELECT id FROM user_skills WHERE user_id=? AND name='python'", (uid(app),))[0]["id"]
    save(seeker, "skills", name="python", category="Programming", proficiency="Beginner", item_id=str(sid))
    seeker.post(f"{RECS}/refresh", data={"csrf_token": token(seeker, RECS)})
    assert pcts(seeker, "sort=title&category=Software+Engineering")  # page still works
    after = dict(zip(titles(seeker, "min_match=0"), pcts(seeker, "min_match=0")))["Python Developer"]
    assert after < base


# ================================================================ filters and sorting
def test_filters(seeker):
    all_titles = every(seeker, "min_match=0")
    assert set(titles(seeker, "category=Mobile+App+Development")) <= {"Flutter Developer", "Android Developer",
        "iOS Developer", "React Native Developer", "Mobile App Intern"}
    assert titles(seeker, "category=Mobile+App+Development")
    interns = titles(seeker, "job_type=Internship")
    assert interns and all("Intern" in t for t in interns)
    assert "Python Developer" not in interns
    assert titles(seeker, "work_mode=Remote")
    assert set(titles(seeker, "location=Karachi")) < set(all_titles)
    assert all(p >= 60 for p in pcts(seeker, "min_match=60"))
    entry = titles(seeker, "level=Entry+Level")
    assert "Junior Web Developer" in entry and "Python Developer" not in entry
    cheap = titles(seeker, "salary_max=50000")
    assert cheap and all("Intern" in t or t in ("Part-Time Web Developer", "Content Writer", "Graphic Designer") for t in cheap)
    assert not titles(seeker, "salary_min=9000000")
    html = seeker.get(f"{RECS}?category=Cybersecurity&min_match=99").get_data(as_text=True)
    assert "No jobs match these filters" in html and "Clear filters" in html


def test_combined_filters_and_count_text(seeker):
    html = seeker.get(f"{RECS}?work_mode=Remote&job_type=Full-Time").get_data(as_text=True)
    assert re.search(r"Showing \d+ of \d+ matching job", html) and "filtered from 41" in html


def test_sorting(seeker):
    q = "min_match=0&sort="
    assert pcts(seeker, q + "match") == sorted(pcts(seeker, q + "match"), reverse=True)
    t = titles(seeker, q + "title")
    assert t == sorted(t, key=str.lower)
    exp = {j["title"]: j["min_experience"] for j in db_rows(seeker.application, "SELECT title, min_experience FROM jobs")}
    e = [exp[x] for x in titles(seeker, q + "experience")]
    assert e == sorted(e)
    sal = {j["title"]: j["salary_max"] for j in db_rows(seeker.application, "SELECT title, salary_max FROM jobs")}
    s = [sal[x] for x in titles(seeker, q + "salary")]
    assert s == sorted(s, reverse=True)
    latest = titles(seeker, q + "latest")
    assert latest[0] == "Senior Data Scientist"            # newest job id first
    assert 'selected' in seeker.get(f"{RECS}?sort=title").get_data(as_text=True)
    assert titles(seeker, "sort=nonsense")                 # unknown sort falls back to match


def test_pagination(seeker):
    p1, p2 = titles(seeker, "min_match=0"), titles(seeker, "min_match=0&page=2")
    assert len(p1) == 10 and p2 and not set(p1) & set(p2)
    assert "Page 1 of 5" in seeker.get(f"{RECS}?min_match=0").get_data(as_text=True)
    assert titles(seeker, "page=abc")                      # bad page number falls back to page 1
    assert titles(seeker, "page=999")                      # clamped to the last page


# ================================================================ refresh and staleness
def test_profile_change_marks_recommendations_out_of_date_until_refresh(app, seeker):
    seeker.get(RECS)
    assert "may be out of date" not in seeker.get(RECS).get_data(as_text=True)
    save(seeker, "skills", name="docker", category="Software Engineering", proficiency="Beginner")
    html = seeker.get(RECS).get_data(as_text=True)
    assert "may be out of date" in html and "changed your profile" in html
    r = post(seeker, f"{RECS}/refresh", page=RECS)
    assert r.status_code == 302
    html = seeker.get(RECS).get_data(as_text=True)
    assert "may be out of date" not in html and "you pressed Refresh" in html


def test_preference_change_marks_stale(seeker):
    seeker.get(RECS)
    post(seeker, PAGE, dict(PREFS, action="save"), page=PAGE)
    assert "may be out of date" in seeker.get(RECS).get_data(as_text=True)


def test_new_job_marks_stale_and_refresh_scores_it(app, seeker, client):
    seeker.get(RECS)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("INSERT INTO jobs (title, category, company, location, required_skills, posted_by) "
                 "VALUES ('Brand New Python Role', 'Software Engineering', 'X', 'Remote', 'python|sql', 1)")
    conn.commit(); conn.close()
    assert "1 new job was posted" in seeker.get(RECS).get_data(as_text=True)
    assert "Brand New Python Role" not in titles(seeker, "min_match=0&sort=title&page=1") + titles(seeker, "min_match=0&sort=title&page=2")
    post(seeker, f"{RECS}/refresh", page=RECS)
    allp = sum((titles(seeker, f"min_match=0&sort=title&page={n}") for n in range(1, 6)), [])
    assert "Brand New Python Role" in allp


def test_closed_jobs_disappear_from_stored_results(app, seeker):
    seeker.get(RECS)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("UPDATE jobs SET is_active = 0 WHERE title = 'Python Developer'")
    conn.commit(); conn.close()
    assert "Python Developer" not in titles(seeker, "min_match=0&sort=title")
    assert "updated or closed" in seeker.get(RECS).get_data(as_text=True)


def test_refresh_requires_post_and_seeker(client):
    assert client.get(f"{RECS}/refresh").status_code == 405
    login(client, "recruiter@careerai.local", "Recruit@123")
    assert post(client, f"{RECS}/refresh", page="/recruiter/dashboard").status_code == 403


# ================================================================ actions
def test_save_job_toggle_and_saved_page(app, seeker):
    assert "You haven&#39;t saved any jobs yet. Explore your AI recommendations to discover opportunities." in seeker.get("/seeker/saved").get_data(as_text=True) or "haven't saved any jobs yet" in seeker.get("/seeker/saved").get_data(as_text=True)
    r = post(seeker, "/seeker/jobs/1/save", {"next": f"{RECS}#job-1"}, page=RECS)
    assert r.status_code == 302 and r.headers["Location"].endswith(f"{RECS}#job-1")
    assert "★ Saved" in seeker.get(RECS).get_data(as_text=True)
    assert "Python Developer" in seeker.get("/seeker/saved").get_data(as_text=True)
    post(seeker, "/seeker/jobs/1/save", page=RECS)
    assert db_rows(app, "SELECT * FROM saved_jobs") == []
    assert post(seeker, "/seeker/jobs/9999/save", page=RECS).status_code == 404
    # next may not point off-site
    r = post(seeker, "/seeker/jobs/1/save", {"next": "https://evil.example"}, page=RECS)
    assert r.headers["Location"].endswith("/seeker/saved")


def test_apply_returns_to_recommendations(app, seeker):
    r = post(seeker, "/seeker/apply/1", {"next": f"{RECS}#job-1"}, page=RECS)
    assert r.headers["Location"].endswith(f"{RECS}#job-1")
    assert "✓ Applied" in seeker.get(RECS).get_data(as_text=True)
    assert len(db_rows(app, "SELECT * FROM applications")) == 1


def test_analyze_my_match_page(seeker):
    html = seeker.get(f"{RECS}/1/analysis").get_data(as_text=True)
    for text in ["How the", "Technical skills", "Education and degree", "Work experience", "Projects",
                 "Career interests", "Location and work mode", "Job type", "Salary range", "Profile similarity",
                 "Where you are strongest", "Where to improve"]:
        assert text in html, text
    shown = float(re.search(r'<div class="match big">([\d.]+)%', html).group(1))
    in_list = dict(zip(titles(seeker, "min_match=0"), pcts(seeker, "min_match=0")))["Python Developer"]
    assert shown == pytest.approx(in_list, abs=0.1)        # same algorithm, same number
    assert seeker.get(f"{RECS}/9999/analysis").status_code == 404


def test_find_missing_skills_page(seeker):
    html = seeker.get(f"{RECS}/3/missing-skills").get_data(as_text=True)    # Full Stack Developer
    assert "Missing" in html and "javascript" in html and "Add to profile" in html
    assert "/seeker/profile?add=skills&amp;name=javascript" in html
    assert "You have it" in html and "Refresh Recommendations" in html
    page = seeker.get("/seeker/profile?add=skills&name=javascript&category=Web+Development").get_data(as_text=True)
    assert 'value="javascript"' in page


def test_job_detail_has_save_and_analysis_links(seeker):
    html = seeker.get("/jobs/1").get_data(as_text=True)
    assert "Save Job" in html and "Analyze my match" in html and "Work mode" in html and "PKR" in html


def test_dashboard_shows_top_matches_from_the_run(seeker):
    html = seeker.get("/seeker/dashboard").get_data(as_text=True)
    assert "Your top matches" in html and "Analyze My Match" in html


# ================================================================ recruiter job fields and migration
def test_recruiter_can_post_job_with_new_fields(app, client):
    app.config["JOB_APPROVAL_REQUIRED"] = False
    login(client, "recruiter@careerai.local", "Recruit@123")
    job = {"title": "Quantum Plumber", "category": "Mobile App Development", "company": "Acme", "location": "Lahore",
           "required_skills": "flutter, dart", "min_education": "2", "min_experience": "1", "description": "Build cross-platform Flutter apps for schools.",
           "work_mode": "Hybrid", "job_type": "Part-Time", "salary_min": "50000", "salary_max": "90000",
           "industry": "Education"}
    assert post(client, "/recruiter/jobs/new", job, page="/recruiter/jobs/new").status_code == 302
    row = db_rows(app, "SELECT * FROM jobs WHERE title='Quantum Plumber'")[0]
    assert (row["work_mode"], row["job_type"], row["salary_min"], row["salary_max"]) == ("Hybrid", "Part-Time", 50000, 90000)
    for bad in (dict(job, work_mode="Underwater"), dict(job, job_type="Forever"), dict(job, salary_min="9", salary_max="1")):
        assert post(client, "/recruiter/jobs/new", bad, page="/recruiter/jobs/new").status_code == 400


def test_old_category_names_are_migrated(tmp_path):
    from app import create_app
    path = tmp_path / "old.db"
    first = create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})
    conn = sqlite3.connect(path)
    conn.execute("UPDATE jobs SET category='Software Development' WHERE id=1")
    conn.execute("UPDATE profiles SET interests='Software Development,Data Science'")
    conn.commit(); conn.close()
    create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT category FROM jobs WHERE id=1").fetchone()[0] == "Software Engineering"
    assert conn.execute("SELECT interests FROM profiles").fetchone()[0] == "Software Engineering,Data Science"
