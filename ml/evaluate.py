"""Simple offline evaluation: simulate users from job skill sets.

For each job we build a synthetic user who has all but one of the job's
skills, then check whether that job appears in the top-N recommendations
(hit-rate@N). Run:  python -m ml.evaluate
"""
import random

from config import TOP_N
from ml.preprocessing import load_jobs
from ml.recommender import JobRecommender


def hit_rate(top_n=TOP_N, seed=42):
    random.seed(seed)
    jobs = load_jobs()
    rec = JobRecommender(jobs)
    hits = 0
    for _, job in jobs.iterrows():
        skills = list(job["skills"])
        if len(skills) > 2:
            skills.remove(random.choice(skills))
        results = rec.recommend(skills, education=3, experience=5, top_n=top_n)
        if any(r["job_id"] == int(job["job_id"]) for r in results):
            hits += 1
    return hits / len(jobs)


if __name__ == "__main__":
    for n in (1, 3, 5):
        print(f"Hit-rate@{n}: {hit_rate(top_n=n):.2%}")
