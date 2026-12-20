"""Pages 8 and 9: career preferences, stored recommendation runs, filters and sorting.

A "run" is a snapshot of the match scores for one user. It is created the first time the user opens the
recommendations page and whenever they press Refresh. Two hashes are saved with it, one of the user's
profile + preferences and one of the open jobs, so the page can say exactly why a run is out of date.
"""
import hashlib
import json
from datetime import datetime

import config
from ml.matching import build_user
from ml.preprocessing import normalize_skills
from ml.recommender import JobRecommender
from services import active_jobs_df

csv = lambda raw: [x for x in (raw or "").split(",") if x]


# ------------------------------------------------------------------ Page 8: preferences
def load_preferences(db, user_id):
    row = db.execute("SELECT * FROM preferences WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def validate_preferences(form):
    """Return (clean values, errors) for the Career Interests form."""
    errors = []
    fields = [f for f in config.CAREER_FIELDS if f in form.getlist("fields")]
    if not fields:
        errors.append("Choose at least one career field.")
    pick = lambda name, allowed: [a for a in allowed if a in form.getlist(name)]
    level = form.get("experience_level", "")
    if level and level not in config.EXPERIENCE_LEVELS:
        errors.append("Choose a valid experience level.")
        level = ""
    industry = form.get("industry", "")
    if industry and industry != "Any" and industry not in config.INDUSTRIES:
        errors.append("Choose a valid industry.")
        industry = ""
    try:
        low = int(form.get("salary_min") or 0)
        high = int(form.get("salary_max") or 0)
        if not (0 <= low <= 10_000_000 and 0 <= high <= 10_000_000):
            raise ValueError
        if high and high < low:
            errors.append("The maximum salary cannot be below the minimum.")
    except ValueError:
        errors.append("Salary must be a whole number of rupees per month (0 to 10,000,000).")
        low = high = 0
    return {
        "fields": fields, "job_title": " ".join(form.get("job_title", "").split())[:80],
        "industry": "" if industry == "Any" else industry,
        "location": " ".join(form.get("location", "").split())[:80],
        "work_modes": pick("work_modes", config.WORK_MODES), "job_types": pick("job_types", config.JOB_TYPES),
        "salary_min": low, "salary_max": high, "experience_level": level,
        "goals": pick("goals", config.CAREER_GOALS),
    }, errors


def save_preferences(db, user_id, data):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.execute("INSERT OR IGNORE INTO profiles (user_id) VALUES (?)", (user_id,))
    db.execute("UPDATE profiles SET interests = ?, updated_at = ? WHERE user_id = ?",
               (",".join(data["fields"]), now, user_id))
    db.execute(
        "INSERT INTO preferences (user_id, job_title, industry, location, work_modes, job_types, salary_min, "
        "salary_max, experience_level, goals, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET job_title=excluded.job_title, industry=excluded.industry, "
        "location=excluded.location, work_modes=excluded.work_modes, job_types=excluded.job_types, "
        "salary_min=excluded.salary_min, salary_max=excluded.salary_max, "
        "experience_level=excluded.experience_level, goals=excluded.goals, updated_at=excluded.updated_at",
        (user_id, data["job_title"], data["industry"], data["location"], ",".join(data["work_modes"]),
         ",".join(data["job_types"]), data["salary_min"], data["salary_max"], data["experience_level"],
         ",".join(data["goals"]), now))


# ------------------------------------------------------------------ the user as the matching algorithm sees them
def build_user_for(db, user_id):
    profile = db.execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
    if profile is None:
        return build_user()
    skills = {r["name"]: r["proficiency"] for r in db.execute(
        "SELECT name, proficiency FROM user_skills WHERE user_id = ?", (user_id,))}
    if not skills:                                           # profiles saved before Page 7
        skills = {s: "Intermediate" for s in normalize_skills(profile["skills"])}
    degrees = " ".join(f"{r['degree']} {r['department']} {r['subjects']}" for r in db.execute(
        "SELECT degree, department, subjects FROM educations WHERE user_id = ?", (user_id,)))
    evidence = set()
    for r in db.execute("SELECT technologies FROM projects WHERE user_id = ?", (user_id,)):
        evidence.update(normalize_skills(r["technologies"]))
    for r in db.execute("SELECT skills_used FROM experiences WHERE user_id = ?", (user_id,)):
        evidence.update(normalize_skills(r["skills_used"]))
    pref = load_preferences(db, user_id) or {}
    prefs = {"job_title": pref.get("job_title", ""), "industry": pref.get("industry", ""),
             "location": pref.get("location", ""), "work_modes": csv(pref.get("work_modes")),
             "job_types": csv(pref.get("job_types")), "salary_min": pref.get("salary_min", 0),
             "salary_max": pref.get("salary_max", 0), "experience_level": pref.get("experience_level", ""),
             "goals": csv(pref.get("goals"))}
    return build_user(skills, profile["education"], degrees, profile["experience"], evidence,
                      csv(profile["interests"]), profile["city"] or profile["location"], prefs)


def _digest(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=lambda o: sorted(o)).encode()).hexdigest()


def jobs_digest(db):
    rows = db.execute("SELECT id, title, category, location, required_skills, min_education, min_experience, "
                      "industry, work_mode, job_type, salary_min, salary_max FROM jobs WHERE is_active = 1 "
                      "ORDER BY id").fetchall()
    return _digest([list(r) for r in rows])


# ------------------------------------------------------------------ runs
def refresh(db, user_id, reason="manual refresh"):
    """Score every open job for this user and store the snapshot. Returns the number of jobs scored.
    Every run (and every failure) is written to rec_logs for the admin's AI Recommendation Management page."""
    import time
    import settings_service as ss
    started = time.perf_counter()
    version = ss.current_version(db)
    try:
        user = build_user_for(db, user_id)
        results = JobRecommender(active_jobs_df(db)).recommend(user=user, top_n=None)
    except Exception as exc:          # logged, then shown to the user as a friendly error
        db.rollback()
        db.execute("INSERT INTO rec_logs (user_id, created_at, reason, duration_ms, config_version, ok, error) "
                   "VALUES (?,?,?,?,?,0,?)", (user_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), reason,
                                              int((time.perf_counter() - started) * 1000), version,
                                              f"{type(exc).__name__}: {exc}"[:300]))
        db.commit()
        raise
    db.execute("DELETE FROM rec_results WHERE user_id = ?", (user_id,))
    for r in results:
        details = {k: r[k] for k in ("matched_skills", "missing_skills", "weak_skills", "factors")}
        db.execute("INSERT INTO rec_results (user_id, job_id, match_percent, details) VALUES (?,?,?,?)",
                   (user_id, r["job_id"], r["match_percent"], json.dumps(details)))
    stats = db.execute("SELECT COALESCE(MAX(id), 0) AS m, COUNT(*) AS c FROM jobs WHERE is_active = 1").fetchone()
    db.execute(
        "INSERT INTO rec_runs (user_id, generated_at, profile_hash, jobs_hash, max_job_id, job_count, reason, config_version) "
        "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET generated_at=excluded.generated_at, "
        "profile_hash=excluded.profile_hash, jobs_hash=excluded.jobs_hash, max_job_id=excluded.max_job_id, "
        "job_count=excluded.job_count, reason=excluded.reason, config_version=excluded.config_version",
        (user_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), _digest(user), jobs_digest(db),
         stats["m"], stats["c"], reason, version))
    scores = [r["match_percent"] for r in results]
    db.execute("INSERT INTO rec_logs (user_id, created_at, reason, jobs_scored, top_score, avg_score, duration_ms, "
               "config_version, ok) VALUES (?,?,?,?,?,?,?,?,1)",
               (user_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), reason, len(results),
                max(scores) if scores else 0, round(sum(scores) / len(scores), 1) if scores else 0,
                int((time.perf_counter() - started) * 1000), version))
    if results:
        import notification_service as ns
        top_match = max(r["match_percent"] for r in results)
        ns.notify_recommendations_updated(db, user_id, len(results), top_match)
    db.commit()
    return len(results)


def run_status(db, user_id):
    """{'run': row or None, 'reasons': [why the stored run is out of date]}"""
    run = db.execute("SELECT * FROM rec_runs WHERE user_id = ?", (user_id,)).fetchone()
    if run is None:
        return {"run": None, "reasons": []}
    reasons = []
    if run["profile_hash"] != _digest(build_user_for(db, user_id)):
        reasons.append("You changed your profile, skills or career preferences.")
    import settings_service as ss
    if run["config_version"] != ss.current_version(db):
        reasons.append("The matching settings were updated by the JobNexa team.")
    if run["jobs_hash"] != jobs_digest(db):
        new = db.execute("SELECT COUNT(*) FROM jobs WHERE is_active = 1 AND id > ?", (run["max_job_id"],)).fetchone()[0]
        reasons.append(f"{new} new job{'s were' if new != 1 else ' was'} posted." if new
                       else "Job listings were updated or closed.")
    return {"run": run, "reasons": reasons}


def stored_results(db, user_id):
    """Stored match scores joined with the current job records (closed jobs are left out)."""
    rows = db.execute(
        "SELECT r.match_percent, r.details, j.* FROM rec_results r JOIN jobs j ON j.id = r.job_id "
        "WHERE r.user_id = ? AND j.is_active = 1", (user_id,)).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d.update(json.loads(d.pop("details")))
        d["job_id"] = d["id"]
        d["experience_level"] = config.experience_level(d["min_experience"])
        out.append(d)
    return out


# ------------------------------------------------------------------ filters and sorting
def _int(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def filter_results(results, a):
    """``a`` is a dict of query arguments (see seeker/recommendations.html for the form)."""
    low, high, floor = _int(a.get("salary_min")), _int(a.get("salary_max")), _int(a.get("min_match"))
    out = []
    for r in results:
        if a.get("category") and r["category"] != a["category"]:
            continue
        if a.get("location") and r["location"] != a["location"]:
            continue
        if a.get("work_mode") and r["work_mode"] != a["work_mode"]:
            continue
        if a.get("job_type") and r["job_type"] != a["job_type"]:
            continue
        if a.get("level") and r["experience_level"] != a["level"]:
            continue
        if r["match_percent"] < floor:
            continue
        if low or high:
            if not r["salary_max"] or r["salary_max"] < low or (high and r["salary_min"] > high):
                continue
        out.append(r)
    return out


def sort_results(results, key):
    if key == "latest":
        return sorted(results, key=lambda r: (r["created_at"], r["job_id"]), reverse=True)
    if key == "experience":
        return sorted(results, key=lambda r: (r["min_experience"], -r["match_percent"]))
    if key == "salary":
        return sorted(results, key=lambda r: (-r["salary_max"], -r["match_percent"]))
    if key == "title":
        return sorted(results, key=lambda r: r["title"].lower())
    return sorted(results, key=lambda r: (-r["match_percent"], r["job_id"]))
