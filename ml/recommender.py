"""KNN-based job recommender with weighted re-ranking (permitted algorithm: K-Nearest Neighbors).

Pipeline
1. Jobs and the user profile are encoded as multi-hot skill vectors.
2. KNN (cosine distance) finds how similar each job is to the user's skills.
3. ml.matching scores every job with ten weighted factors (skills and proficiency, education, experience,
   projects, interests, location, job type, title / industry, salary) to give the match %.
"""
import numpy as np
from sklearn.neighbors import NearestNeighbors

import config
from config import KNN_CANDIDATES, TOP_N
from ml.matching import build_user, cosine, score_job, _val
from ml.preprocessing import build_vocabulary, normalize_skills, vectorize


class JobRecommender:
    def __init__(self, jobs_df):
        self.jobs = jobs_df.reset_index(drop=True)
        if self.jobs.empty:
            self.knn, self.vocabulary, self.matrix = None, [], np.zeros((0, 0))
            return
        self.vocabulary = build_vocabulary(self.jobs)
        self.matrix = np.array([vectorize(s, self.vocabulary) for s in self.jobs["skills"]])
        k = min(KNN_CANDIDATES, len(self.jobs))
        self.knn = NearestNeighbors(n_neighbors=k, metric="cosine", algorithm="brute")
        self.knn.fit(self.matrix)

    # ------------------------------------------------------------------
    @staticmethod
    def legacy_user(skills, education, experience, interests):
        """User built from plain arguments (no proficiency or preferences): every skill counts as Advanced."""
        return build_user({s: "Advanced" for s in normalize_skills(skills)}, education, "", experience,
                          (), interests or ())

    def _result(self, job, user, similarity):
        score, factors = score_job(job, user, similarity)
        required = set(job["skills"])
        have = required & set(user["skills"])
        return {
            "job_id": int(job["job_id"]), "title": job["title"], "category": job["category"],
            "company": _val(job, "company"), "location": _val(job, "location"),
            "description": _val(job, "description"), "match_percent": round(score * 100, 1),
            "matched_skills": sorted(have), "missing_skills": sorted(required - set(user["skills"])),
            "weak_skills": sorted(s for s in have if user["skills"][s] == "Beginner"),
            "min_education": int(job["min_education"]), "min_experience": float(job["min_experience"]),
            "experience_level": config.experience_level(job["min_experience"]),
            "work_mode": _val(job, "work_mode", "On-site"), "job_type": _val(job, "job_type", "Full-Time"),
            "industry": _val(job, "industry"), "salary_min": int(_val(job, "salary_min", 0)),
            "salary_max": int(_val(job, "salary_max", 0)), "created_at": str(_val(job, "created_at")),
            "factors": factors,
        }

    def recommend(self, skills=None, education=2, experience=0, interests=None, top_n=TOP_N, user=None):
        """Rank jobs for a user. Pass ``user`` (ml.matching.build_user) for the full profile, or the simple
        arguments for a skills-only query. ``top_n=None`` returns every job."""
        user = user or self.legacy_user(skills, education, experience, interests)
        if self.knn is None or not user["skills"]:
            return []
        user_vec = np.array([vectorize(list(user["skills"]), self.vocabulary)])
        if user_vec.sum() == 0:           # none of the skills are known to the system
            return []
        distances, indices = self.knn.kneighbors(user_vec)
        results = [self._result(self.jobs.iloc[idx], user, 1.0 - float(dist))
                   for dist, idx in zip(distances[0], indices[0])]
        results.sort(key=lambda r: (-r["match_percent"], r["job_id"]))
        return results if top_n is None else results[:top_n]

    def analyze(self, job_id, user):
        """Full factor breakdown of one job for one user (works for any job, ranked or not)."""
        rows = self.jobs[self.jobs["job_id"] == job_id]
        if rows.empty:
            return None
        job = rows.iloc[0]
        index = rows.index[0]
        sim = cosine(vectorize(list(user["skills"]), self.vocabulary), self.matrix[index])
        return self._result(job, user, sim)

    def categories(self):
        return sorted(self.jobs["category"].unique())
