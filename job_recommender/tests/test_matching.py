"""The match percentage must come from the weighted algorithm in ml/matching.py (no randomness)."""
import pytest

import config
from ml.matching import build_user, effective_prefs, score_job
from ml.preprocessing import load_jobs
from ml.recommender import JobRecommender

JOB = {"title": "Python Developer", "category": "Software Engineering", "location": "Karachi",
       "skills": ["python", "sql", "git", "flask", "testing"], "min_education": 2, "min_experience": 1,
       "industry": "Software and Internet", "work_mode": "On-site", "job_type": "Full-Time",
       "salary_min": 100000, "salary_max": 150000}


def user(**kw):
    base = dict(skills={s: "Advanced" for s in JOB["skills"]}, education_level=2, degrees="BS Computer Science",
                experience=2, interests=["Software Engineering"], city="Karachi")
    base.update(kw)
    return build_user(**base)


def pct(u, job=JOB, sim=1.0):
    return round(score_job(job, u, sim)[0] * 100, 1)


def test_weights_sum_to_one():
    assert sum(config.WEIGHTS.values()) == pytest.approx(1.0)


def test_score_is_deterministic_and_in_range():
    u = user()
    assert pct(u) == pct(u) and 0 <= pct(u) <= 100


def test_factor_points_add_up_to_the_match_percent():
    score, factors = score_job(JOB, user(), 0.9)
    assert sum(f["points"] for f in factors) == pytest.approx(score * 100, abs=0.6)
    assert {f["key"] for f in factors} == set(config.WEIGHTS)


def test_higher_proficiency_scores_higher():
    adv = pct(user())
    beg = pct(user(skills={s: "Beginner" for s in JOB["skills"]}))
    assert adv > beg


def test_missing_skills_lower_the_score():
    assert pct(user(skills={"python": "Advanced"})) < pct(user())


def test_interest_match_raises_score():
    assert pct(user()) > pct(user(interests=["Data Science"]))


def test_projects_count_as_evidence():
    weak = user(skills={"python": "Advanced"})
    strong = user(skills={"python": "Advanced"}, evidence={"sql", "git", "flask"})
    assert pct(strong) > pct(weak)


def test_degree_relevance_and_change_career_goal():
    unrelated = user(degrees="BA History")
    assert pct(unrelated) < pct(user())
    assert pct(user(degrees="BA History", prefs={"goals": ["Change Career"]})) > pct(unrelated)


def test_location_and_work_mode():
    here = pct(user(city="Karachi"))
    away = pct(user(city="Lahore"))
    assert here > away
    remote = dict(JOB, work_mode="Remote", location="Remote")
    assert pct(user(city="Lahore"), remote) > away
    assert pct(user(prefs={"work_modes": ["Remote"]})) < pct(user(prefs={"work_modes": ["On-site"]}))


def test_job_type_preference():
    intern = dict(JOB, job_type="Internship")
    u = user(prefs={"job_types": ["Internship"]})
    assert pct(u, intern) > pct(u, JOB)


def test_goal_find_internship_implies_internship_and_entry_level():
    eff = effective_prefs({"goals": ["Find Internship"]})
    assert eff["job_types"] == {"Internship"} and eff["experience_level"] == "Entry Level" and eff["implied"]
    explicit = effective_prefs({"goals": ["Find Internship"], "job_types": ["Full-Time"]})
    assert explicit["job_types"] == {"Full-Time"}


def test_salary_fit():
    inside = pct(user(prefs={"salary_min": 120000, "salary_max": 200000}))
    below = pct(user(prefs={"salary_min": 400000, "salary_max": 600000}))
    assert inside > below


def test_title_and_industry():
    good = pct(user(prefs={"job_title": "Python Developer", "industry": "Software and Internet"}))
    bad = pct(user(prefs={"job_title": "Accountant", "industry": "Banking and Finance"}))
    assert good > bad


def test_experience_level_preference():
    junior = pct(user(prefs={"experience_level": "Junior"}))
    senior = pct(user(prefs={"experience_level": "Senior"}))
    assert junior > senior


def test_neutral_when_nothing_is_set():
    bare = build_user({"python": "Advanced"})
    _, factors = score_job(JOB, bare, 0.5)
    by = {f["key"]: f["score"] for f in factors}
    assert by["job_type"] == by["salary"] == by["title_industry"] == config.NEUTRAL


def test_recommender_ranks_all_jobs_with_full_profile():
    rec = JobRecommender(load_jobs())
    u = user(prefs={"job_types": ["Full-Time"]})
    res = rec.recommend(user=u, top_n=None)
    assert len(res) == len(load_jobs()) and res[0]["match_percent"] >= res[-1]["match_percent"]
    assert res[0]["factors"] and "experience_level" in res[0]
    one = rec.analyze(res[3]["job_id"], u)
    assert one["match_percent"] == pytest.approx(res[3]["match_percent"], abs=0.1)


def test_experience_level_bands():
    assert [config.experience_level(x) for x in (0, 0.5, 1, 2.5, 3, 5.5, 6)] == [
        "Entry Level", "Entry Level", "Junior", "Junior", "Mid Level", "Mid Level", "Senior"]
