import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ml.preprocessing import load_jobs, normalize_skills
from ml.recommender import JobRecommender


def test_normalize_skills():
    assert normalize_skills("Python, SQL ,  python") == ["python", "sql"]


def test_recommend_returns_ranked_results():
    rec = JobRecommender(load_jobs())
    res = rec.recommend(["python", "sql", "git", "flask", "testing"], education=2, experience=2)
    assert res and res[0]["title"] == "Python Developer"
    assert res[0]["match_percent"] >= res[-1]["match_percent"]


def test_unknown_skills_give_no_results():
    rec = JobRecommender(load_jobs())
    assert rec.recommend(["underwater basket weaving"]) == []


def test_missing_skills_reported():
    rec = JobRecommender(load_jobs())
    res = rec.recommend(["html", "css"], education=1, experience=0)
    assert any(r["missing_skills"] for r in res)
