"""Data loading and feature preparation."""
import pandas as pd

from config import COURSES_CSV, JOBS_CSV


def normalize_skills(raw):
    """Turn 'Python, SQL ,  git' (or a list) into ['python', 'sql', 'git']."""
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = raw.replace("|", ",").split(",")
    seen, out = set(), []
    for item in raw:
        s = " ".join(str(item).lower().split())
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def load_jobs(path=JOBS_CSV):
    df = pd.read_csv(path)
    df["skills"] = df["required_skills"].apply(normalize_skills)
    return df


def load_courses(path=COURSES_CSV):
    df = pd.read_csv(path)
    df["skill"] = df["skill"].str.lower().str.strip()
    return df


def build_vocabulary(jobs_df):
    """Sorted list of every skill that appears in the job dataset."""
    return sorted({s for skills in jobs_df["skills"] for s in skills})


def vectorize(skills, vocabulary):
    """Multi-hot vector aligned with the vocabulary."""
    index = {s: i for i, s in enumerate(vocabulary)}
    vec = [0.0] * len(vocabulary)
    for s in skills:
        if s in index:
            vec[index[s]] = 1.0
    return vec
