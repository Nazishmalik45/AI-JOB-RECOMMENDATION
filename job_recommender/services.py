"""Glue between the database and the ML package."""
from functools import lru_cache

import pandas as pd

from ml.preprocessing import load_courses, normalize_skills
from ml.recommender import JobRecommender
from ml.skill_gap import courses_for_skills

JOB_COLUMNS = ["id", "job_id", "title", "category", "company", "location", "required_skills",
               "skills", "min_education", "min_experience", "description", "industry", "work_mode",
               "job_type", "salary_min", "salary_max", "created_at"]


@lru_cache(maxsize=1)
def courses():
    """Active learning resources managed on Admin > Learning Resources (falls back to the CSV outside a request)."""
    try:
        from db import get_db
        rows = get_db().execute(
            "SELECT title AS course_title, platform AS provider, skill, url, resource_type, difficulty, price_status, duration "
            "FROM learning_resources WHERE is_active = 1 ORDER BY skill, CASE difficulty WHEN 'Beginner' THEN 0 "
            "WHEN 'Intermediate' THEN 1 ELSE 2 END, id").fetchall()
        return pd.DataFrame([dict(r) for r in rows], columns=["course_title", "provider", "skill", "url", "resource_type",
                                                              "difficulty", "price_status", "duration"])
    except RuntimeError:
        return load_courses()


def active_jobs_df(db):
    rows = db.execute("SELECT * FROM jobs WHERE is_active = 1").fetchall()
    if not rows:
        return pd.DataFrame(columns=JOB_COLUMNS)
    df = pd.DataFrame([dict(r) for r in rows])
    df["job_id"] = df["id"]
    df["skills"] = df["required_skills"].apply(normalize_skills)
    return df


def skill_vocabulary(db):
    vocab = set()
    for r in db.execute("SELECT required_skills FROM jobs WHERE is_active = 1"):
        vocab.update(normalize_skills(r["required_skills"]))
    return sorted(vocab)


def recommend_for_profile(db, profile, top_n=10):
    """Run KNN recommendations for a stored seeker profile (sqlite Row)."""
    recommender = JobRecommender(active_jobs_df(db))
    interests = [i for i in profile["interests"].split(",") if i]
    results = recommender.recommend(
        skills=profile["skills"],
        education=profile["education"],
        experience=profile["experience"],
        interests=interests,
        top_n=top_n,
    )
    for r in results:
        r["courses"] = courses_for_skills(r["missing_skills"], courses())
    return results


def profile_complete(profile):
    return profile is not None and bool(normalize_skills(profile["skills"]))
