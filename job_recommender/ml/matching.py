"""Weighted job-match scoring (the "actual matching algorithm" behind every match percentage).

A job's match % is the weighted sum of ten factors, each scored from 0 to 1:

    skills 33%  similarity 8%  education 7%  experience 10%  projects 7%
    interests 12%  location 7%  job type 5%  title / industry 6%  salary 5%     (config.WEIGHTS)

When a user has not set a preference (for example no preferred location) the matching factor gets a
neutral score (config.NEUTRAL) instead of full or zero credit, so missing information neither helps nor
hurts a job. Everything here is plain Python on dictionaries: no database and no randomness.

``user`` dictionary
    skills            {skill name: "Beginner" | "Intermediate" | "Advanced"}
    education_level   1 / 2 / 3
    degrees           lower-case text of degree names, departments and subjects ("" when none)
    experience        total years of work experience
    evidence          skills named in projects and past jobs (set)
    interests         career fields (set of category names)
    city              profile city
    prefs             job_title, industry, location, work_modes, job_types, salary_min, salary_max,
                      experience_level, goals
"""
import math
import re

import config

DEGREE_KEYWORDS = {
    "Business and Management": ("business", "management", "commerce", "finance", "accounting", "mba",
                                "marketing", "economics"),
    "UI/UX Design": ("design", "art", "media", "multimedia", "computer", "software", "information"),
}
TECH_KEYWORDS = ("computer", "software", "information", "data", "artificial", "intelligence", "engineering",
                 "cyber", "network", "electrical", "electronic", "aerospace", "avionics", "mathematics",
                 "statistics", "technology", "it ", "cs")
STOP_WORDS = {"a", "an", "the", "and", "of", "for", "in", "at", "to", "with"}


def _val(job, key, default=""):
    value = job.get(key, default) if hasattr(job, "get") else default
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return default
    return value


def _tokens(text):
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w
            for w in re.findall(r"[a-z0-9+#]+", str(text).lower())} - STOP_WORDS


def effective_prefs(prefs):
    """Fill gaps from career goals: 'Find Internship' implies Internship jobs, 'Get First Job' Entry Level."""
    prefs = dict(prefs or {})
    goals = set(prefs.get("goals") or ())
    prefs["goals"] = goals
    prefs["work_modes"] = set(prefs.get("work_modes") or ())
    prefs["job_types"] = set(prefs.get("job_types") or ())
    implied = []
    if not prefs["job_types"] and "Find Internship" in goals:
        prefs["job_types"] = {"Internship"}
        implied.append("job type Internship (from your goal Find Internship)")
    if not prefs.get("experience_level"):
        if "Get First Job" in goals or "Find Internship" in goals:
            prefs["experience_level"] = "Entry Level"
            implied.append("level Entry Level (from your goal)")
        elif "Find Higher-Level Job" in goals:
            prefs["experience_level"] = "Mid Level"
            implied.append("level Mid Level (from your goal Find Higher-Level Job)")
    prefs["implied"] = implied
    return prefs


def build_user(skills=None, education_level=2, degrees="", experience=0.0, evidence=(), interests=(),
               city="", prefs=None):
    return {"skills": dict(skills or {}), "education_level": education_level, "degrees": degrees.lower(),
            "experience": float(experience or 0), "evidence": set(evidence), "interests": set(interests),
            "city": (city or "").strip().lower(), "prefs": effective_prefs(prefs)}


# ------------------------------------------------------------------ individual factors -> (score, detail)
def _skills(job, user):
    required = list(job["skills"])
    if not required:
        return 0.0, "The job lists no required skills."
    have = [s for s in required if s in user["skills"]]
    credit = sum(config.LEVEL_WEIGHTS.get(user["skills"][s], 0.8) for s in have) / len(required)
    weak = [s for s in have if user["skills"][s] == "Beginner"]
    detail = f"You have {len(have)} of {len(required)} required skills"
    if have:
        detail += f" ({', '.join(have)})"
    if weak:
        detail += f". Beginner level in: {', '.join(weak)}, which earns partial credit"
    return credit, detail + "."


def _education(job, user):
    need = int(_val(job, "min_education", 2))
    level_fit = 1.0 if user["education_level"] >= need else 0.5
    if user["degrees"].strip():
        keys = DEGREE_KEYWORDS.get(job["category"], TECH_KEYWORDS)
        relevant = 1.0 if any(k in user["degrees"] for k in keys) else 0.3
        note = "your degree fits this field" if relevant == 1.0 else "your degree is in a different field"
    else:
        relevant, note = config.NEUTRAL, "no degree added yet"
    if "Change Career" in user["prefs"]["goals"] and relevant < config.NEUTRAL:
        relevant, note = config.NEUTRAL, "degree field is not held against you because your goal is Change Career"
    level_txt = "meets" if level_fit == 1.0 else "is below"
    return 0.6 * level_fit + 0.4 * relevant, (
        f"Your education level {level_txt} the job's minimum ({config.EDUCATION_LEVELS.get(need, need)}); {note}.")


def _experience(job, user):
    need = float(_val(job, "min_experience", 0))
    fit = 1.0 if need == 0 else min(1.0, user["experience"] / need)
    detail = f"You have {user['experience']:g} year(s); the job asks for {need:g}."
    pref = user["prefs"].get("experience_level")
    if pref in config.EXPERIENCE_LEVELS:
        dist = abs(config.EXPERIENCE_LEVELS.index(pref) - config.EXPERIENCE_LEVELS.index(
            config.experience_level(need)))
        level_fit = max(0.2, 1 - 0.4 * dist)
        return 0.7 * fit + 0.3 * level_fit, detail + f" Job level is {config.experience_level(need)}; you prefer {pref}."
    return fit, detail


def _projects(job, user):
    required = set(job["skills"])
    shown = required & user["evidence"]
    if not required:
        return 0.0, "The job lists no required skills."
    detail = (f"Your projects and past jobs show {len(shown)} of {len(required)} required skills"
              + (f" ({', '.join(sorted(shown))})." if shown else "."))
    return len(shown) / len(required), detail


def _interests(job, user):
    if not user["interests"]:
        return config.NEUTRAL, "You have not chosen career interests yet."
    if job["category"] in user["interests"]:
        return 1.0, f"{job['category']} is one of your career interests."
    return 0.0, f"{job['category']} is not among your career interests."


def _location(job, user):
    prefs = user["prefs"]
    where = (prefs.get("location") or user["city"]).strip().lower()
    mode = _val(job, "work_mode", "On-site")
    job_loc = str(_val(job, "location", "")).lower()
    if mode == "Remote" or job_loc == "remote":
        loc, loc_txt = 1.0, "the job is remote"
    elif where:
        loc = 1.0 if (where in job_loc or (job_loc and job_loc in where)) else 0.3
        loc_txt = f"the job is in {_val(job, 'location', 'an unspecified city')}, you prefer {where.title()}"
    else:
        loc, loc_txt = config.NEUTRAL, "no preferred location set"
    modes = prefs["work_modes"]
    if modes:
        mode_fit = 1.0 if mode in modes else 0.3
        mode_txt = f"{mode} work{'' if mode_fit == 1.0 else ', not in your preferred modes'}"
    else:
        mode_fit, mode_txt = config.NEUTRAL, f"{mode} work, no mode preference set"
    return 0.5 * loc + 0.5 * mode_fit, f"Location: {loc_txt}. Mode: {mode_txt}."


def _job_type(job, user):
    types = user["prefs"]["job_types"]
    kind = _val(job, "job_type", "Full-Time")
    if not types:
        return config.NEUTRAL, f"{kind}; you have no job type preference."
    return (1.0, f"{kind} is one of your preferred job types.") if kind in types else (
        0.2, f"{kind} is not among your preferred types ({', '.join(sorted(types))}).")


def _title_industry(job, user):
    prefs, parts, notes = user["prefs"], [], []
    want = _tokens(prefs.get("job_title", ""))
    if want:
        hit = len(want & _tokens(job["title"])) / len(want)
        parts.append(hit)
        notes.append(f"'{prefs['job_title']}' vs job title: {hit:.0%} of the words match")
    industry = prefs.get("industry", "")
    if industry and industry != "Any":
        same = str(_val(job, "industry", "")).lower() == industry.lower()
        parts.append(1.0 if same else 0.3)
        notes.append("industry matches" if same else f"industry differs from {industry}")
    if not parts:
        return config.NEUTRAL, "No desired job title or industry set."
    return sum(parts) / len(parts), "; ".join(notes).capitalize() + "."


def _salary(job, user):
    prefs = user["prefs"]
    lo, hi = int(prefs.get("salary_min") or 0), int(prefs.get("salary_max") or 0)
    jmin, jmax = int(_val(job, "salary_min", 0)), int(_val(job, "salary_max", 0))
    if not (lo or hi) or not jmax:
        return config.NEUTRAL, "Salary not compared (you or the job gave no range)."
    span = f"PKR {jmin:,}-{jmax:,}"
    if hi and jmin > hi:
        return 1.0, f"{span} is above your expected range."
    if jmax >= lo:
        return 1.0, f"{span} overlaps your expected range."
    return max(0.0, jmax / lo) ** 2, f"{span} is below your expected minimum of PKR {lo:,}."


FACTORS = [("skills", "Technical skills", _skills), ("education", "Education and degree", _education),
           ("experience", "Work experience", _experience), ("projects", "Projects", _projects),
           ("interests", "Career interests", _interests), ("location", "Location and work mode", _location),
           ("job_type", "Job type", _job_type), ("title_industry", "Desired title and industry", _title_industry),
           ("salary", "Salary range", _salary)]


ACTIVE_WEIGHTS = None     # set per request from the admin's AI configuration (settings_service.weights)


def score_job(job, user, similarity):
    """Return (score between 0 and 1, list of factor dicts). ``job['skills']`` is a list of skill names."""
    factors = []
    items = [(key, label, fn(job, user)) for key, label, fn in FACTORS]
    items.insert(1, ("similarity", "Profile similarity (KNN)",
                     (max(0.0, similarity), f"Cosine similarity between your skill vector and the job's is {max(0.0, similarity):.0%}.")))
    total = 0.0
    active = ACTIVE_WEIGHTS or config.WEIGHTS
    for key, label, (score, detail) in items:
        weight = active[key]
        total += weight * score
        factors.append({"key": key, "label": label, "weight": weight, "score": round(score, 3),
                        "points": round(weight * score * 100, 1), "detail": detail})
    return total, factors


def cosine(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0
