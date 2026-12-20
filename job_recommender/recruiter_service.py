"""Recruiter-side logic for Pages 20-22: applicant search, AI candidate matching (cached), candidate profiles
that respect the seeker's sharing settings, recruiter notes and interviews.

AI matching is decision support only: the score explains how a profile compares with the job's requirements,
it never changes an application's status by itself.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta

import config
import recommendation_service as rs
from ml.matching import cosine, score_job
from ml.preprocessing import normalize_skills

URL_RE = re.compile(r"^https?://\S+\.\S+$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-()]{6,19}$")
SHARE_FIELDS = {"share_contact": "Email and phone", "share_links": "LinkedIn, GitHub and portfolio links",
                "share_picture": "Profile picture", "share_experience": "Work experience",
                "share_projects": "Projects", "share_resume": "Resume"}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- AI candidate matching
def _job_dict(job):
    d = dict(job)
    d["job_id"] = d["id"]
    d["skills"] = normalize_skills(d["required_skills"])
    return d


def _signature(db, user_id, job):
    """Changes whenever anything the score depends on changes (profile, skills, preferences or the job)."""
    p = db.execute("SELECT updated_at, education, experience, interests, city FROM profiles WHERE user_id = ?",
                   (user_id,)).fetchone()
    pref = db.execute("SELECT updated_at FROM preferences WHERE user_id = ?", (user_id,)).fetchone()
    sk = db.execute("SELECT COUNT(*), GROUP_CONCAT(name || ':' || proficiency) FROM "
                    "(SELECT name, proficiency FROM user_skills WHERE user_id = ? ORDER BY name)", (user_id,)).fetchone()
    raw = json.dumps([tuple(p) if p else None, pref[0] if pref else "", tuple(sk), job["required_skills"],
                      job["min_education"], job["min_experience"], job["category"], job["location"], job["work_mode"],
                      job["job_type"], job["salary_min"], job["salary_max"], job["updated_at"], job["title"],
                      job.get("industry", ""), job.get("experience_level", "")], default=str)
    return hashlib.sha1(raw.encode()).hexdigest()


def compute_match(db, user_id, job):
    """Fresh weighted match (same algorithm the seeker sees on their recommendations)."""
    user = rs.build_user_for(db, user_id)
    jd = _job_dict(job)
    vocab = sorted(set(jd["skills"]) | set(user["skills"]))
    sim = cosine([1.0 if s in user["skills"] else 0.0 for s in vocab], [1.0 if s in jd["skills"] else 0.0 for s in vocab])
    score, factors = score_job(jd, user, sim)
    required = set(jd["skills"])
    have = required & set(user["skills"])
    return {"score": round(score * 100, 1), "factors": factors, "matched": sorted(have),
            "missing": sorted(required - have),
            "weak": sorted(s for s in have if user["skills"][s] == "Beginner")}


def match_for_application(db, application_id, user_id, job):
    """Cached match: recomputed only when the candidate's profile or the job changed."""
    sig = _signature(db, user_id, job)
    row = db.execute("SELECT score, details, signature FROM application_matches WHERE application_id = ?",
                     (application_id,)).fetchone()
    if row and row["signature"] == sig:
        details = json.loads(row["details"])
        details["score"] = row["score"]
        return details
    result = compute_match(db, user_id, job)
    db.execute("INSERT INTO application_matches (application_id, score, details, signature, computed_at) "
               "VALUES (?,?,?,?,?) ON CONFLICT(application_id) DO UPDATE SET score=excluded.score, "
               "details=excluded.details, signature=excluded.signature, computed_at=excluded.computed_at",
               (application_id, result["score"], json.dumps({k: v for k, v in result.items() if k != "score"}), sig, now()))
    return result


def match_label(score):
    return ("Strong match" if score >= 70 else "Good match" if score >= 55 else
            "Partial match" if score >= 40 else "Low match")


# ---------------------------------------------------------------- Page 20: applicants
APPLICANT_SORTS = {"match": "Highest match", "newest": "Newest applications", "oldest": "Oldest applications",
                   "experience": "Most experience", "education": "Highest education", "name": "Name A-Z"}


def parse_filters(args):
    f = {"q": args.get("q", "").strip()[:80], "job": args.get("job", type=int),
         "status": args.get("status", "") if args.get("status", "") in config.APPLICATION_STATUSES else "",
         "education": args.get("education", type=int) if args.get("education", type=int) in config.EDUCATION_LEVELS else None,
         "skill": " ".join(normalize_skills(args.get("skill", ""))[:1]),
         "min_exp": None, "min_match": None, "date_from": "", "date_to": "",
         "sort": args.get("sort", "match") if args.get("sort", "match") in APPLICANT_SORTS else "match",
         "page": max(1, args.get("page", 1, type=int) or 1)}
    for key, name, hi in (("min_exp", "min_exp", 50), ("min_match", "min_match", 100)):
        try:
            v = float(args.get(name) or "")
            f[key] = v if 0 <= v <= hi else None
        except ValueError:
            pass
    for key in ("date_from", "date_to"):
        v = args.get(key, "")
        if re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            f[key] = v
    return f


def applicants(db, recruiter_id, filters, statuses=None, per_page=None):
    """Applicants to this recruiter's jobs with filters, sorting and paging. Uses a fixed number of queries
    (no per-row lookups) plus the match cache, so it stays fast as applications grow."""
    sql = ("SELECT a.id AS application_id, a.job_id, a.user_id, a.status, a.applied_at, a.updated_at, "
           "j.title AS job_title, j.required_skills, j.min_education, j.min_experience, j.category, j.location, "
           "j.work_mode, j.job_type, j.salary_min, j.salary_max, j.updated_at AS job_updated, j.id AS jid, "
           "u.name, u.email, u.phone, p.education, p.experience, p.headline, p.city, p.picture, p.resume_file, "
           "p.resume_name, p.share_contact, p.share_picture, p.share_resume "
           "FROM applications a JOIN jobs j ON j.id = a.job_id JOIN users u ON u.id = a.user_id "
           "LEFT JOIN profiles p ON p.user_id = u.id WHERE j.posted_by = ?")
    params = [recruiter_id]
    if filters.get("job"):
        sql += " AND a.job_id = ?"
        params.append(filters["job"])
    use = statuses or ([filters["status"]] if filters.get("status") else None)
    if use:
        sql += f" AND a.status IN ({','.join('?' * len(use))})"
        params += list(use)
    if filters.get("q"):
        sql += " AND (u.name LIKE ? OR j.title LIKE ? OR (p.share_contact = 1 AND u.email LIKE ?))"
        params += [f"%{filters['q']}%"] * 3
    if filters.get("education"):
        sql += " AND COALESCE(p.education, 0) >= ?"
        params.append(filters["education"])
    if filters.get("min_exp") is not None:
        sql += " AND COALESCE(p.experience, 0) >= ?"
        params.append(filters["min_exp"])
    if filters.get("skill"):
        sql += " AND EXISTS (SELECT 1 FROM user_skills s WHERE s.user_id = a.user_id AND s.name = ?)"
        params.append(filters["skill"])
    if filters.get("date_from"):
        sql += " AND substr(a.applied_at, 1, 10) >= ?"
        params.append(filters["date_from"])
    if filters.get("date_to"):
        sql += " AND substr(a.applied_at, 1, 10) <= ?"
        params.append(filters["date_to"])
    rows = [dict(r) for r in db.execute(sql, params).fetchall()]
    if not rows:
        return [], 0, 1

    ids = [r["user_id"] for r in rows]
    marks = ",".join("?" * len(ids))
    skills = {}
    for s in db.execute(f"SELECT user_id, name, proficiency FROM user_skills WHERE user_id IN ({marks}) ORDER BY name", ids):
        skills.setdefault(s["user_id"], []).append((s["name"], s["proficiency"]))
    app_ids = [r["application_id"] for r in rows]
    amarks = ",".join("?" * len(app_ids))
    next_iv = {r["application_id"]: dict(r) for r in db.execute(
        f"SELECT application_id, MIN(scheduled_at) AS scheduled_at, interview_type FROM interviews "
        f"WHERE application_id IN ({amarks}) AND status = 'Scheduled' GROUP BY application_id", app_ids)}
    note_counts = {r["application_id"]: r["n"] for r in db.execute(
        f"SELECT application_id, COUNT(*) AS n FROM application_notes WHERE application_id IN ({amarks}) "
        f"GROUP BY application_id", app_ids)}
    job_ids = sorted({r["job_id"] for r in rows})
    jobs = {j["id"]: dict(j) for j in db.execute(
        f"SELECT * FROM jobs WHERE id IN ({','.join('?' * len(job_ids))})", job_ids)}
    for r in rows:
        m = match_for_application(db, r["application_id"], r["user_id"], jobs[r["job_id"]])
        r.update(match=m["score"], match_label=match_label(m["score"]), matched=m["matched"], missing=m["missing"],
                 skills=skills.get(r["user_id"], []), next_interview=next_iv.get(r["application_id"]),
                 notes=note_counts.get(r["application_id"], 0),
                 email=r["email"] if r["share_contact"] in (1, None) else "",
                 phone=r["phone"] if r["share_contact"] in (1, None) else "",
                 picture=r["picture"] if r["share_picture"] in (1, None) else "",
                 resume_file=r["resume_file"] if r["share_resume"] in (1, None) else "")
    db.commit()     # the match cache may have been refreshed
    if filters.get("min_match") is not None:
        rows = [r for r in rows if r["match"] >= filters["min_match"]]
    key = filters.get("sort", "match")
    sorters = {"match": lambda r: (-r["match"], r["applied_at"]), "newest": lambda r: r["applied_at"],
               "oldest": lambda r: r["applied_at"], "experience": lambda r: -(r["experience"] or 0),
               "education": lambda r: (-(r["education"] or 0), -r["match"]), "name": lambda r: r["name"].lower()}
    rows.sort(key=sorters[key], reverse=(key == "newest"))
    total = len(rows)
    per = per_page or config.APPLICANTS_PER_PAGE
    pages = max(1, -(-total // per))
    page = min(filters.get("page", 1), pages)
    return rows[(page - 1) * per: page * per], total, pages


# ---------------------------------------------------------------- Page 21: candidate profile
def own_application(db, recruiter_id, application_id):
    return db.execute(
        "SELECT a.*, j.title AS job_title, j.required_skills, j.min_education, j.min_experience, j.category, "
        "j.location, j.work_mode, j.job_type, j.salary_min, j.salary_max, j.updated_at AS job_updated, "
        "j.id AS jid, j.status AS job_status FROM applications a JOIN jobs j ON j.id = a.job_id "
        "WHERE a.id = ? AND j.posted_by = ?", (application_id, recruiter_id)).fetchone()


def candidate_profile(db, app_row):
    """Everything a recruiter may see about one applicant, filtered by the candidate's sharing settings."""
    uid = app_row["user_id"]
    user = db.execute("SELECT id, name, email, phone, seeker_type, created_at FROM users WHERE id = ?", (uid,)).fetchone()
    p = db.execute("SELECT * FROM profiles WHERE user_id = ?", (uid,)).fetchone()
    p = dict(p) if p else {}
    share = {k: bool(p.get(k, 1)) for k in SHARE_FIELDS}
    if p.get("profile_visibility") == "minimal":       # seeker chose "only name, education and skills"
        share = {k: False for k in SHARE_FIELDS}
    out = {
        "name": user["name"], "seeker_type": config.SEEKER_TYPES.get(user["seeker_type"], ""),
        "headline": p.get("headline", ""), "city": p.get("city", ""), "country": p.get("country", ""),
        "education_level": p.get("education"), "experience_years": p.get("experience") or 0,
        "share": share, "hidden": [label for k, label in SHARE_FIELDS.items() if not share[k]],
        "email": user["email"] if share["share_contact"] else "", "phone": user["phone"] if share["share_contact"] else "",
        "links": {k: p.get(k, "") for k in ("linkedin", "github", "portfolio") if share["share_links"] and p.get(k)},
        "picture": p.get("picture", "") if share["share_picture"] else "",
        "resume_file": p.get("resume_file", "") if share["share_resume"] else "",
        "resume_name": p.get("resume_name", "") if share["share_resume"] else "",
        "interests": [i for i in (p.get("interests") or "").split(",") if i],
        "educations": [dict(r) for r in db.execute(
            "SELECT * FROM educations WHERE user_id = ? ORDER BY is_current DESC, COALESCE(end_year, 9999) DESC, start_year DESC", (uid,))],
        "skills": [dict(r) for r in db.execute(
            "SELECT name, category, proficiency, years FROM user_skills WHERE user_id = ? ORDER BY "
            "CASE proficiency WHEN 'Advanced' THEN 0 WHEN 'Intermediate' THEN 1 ELSE 2 END, name", (uid,))],
        "experiences": [dict(r) for r in db.execute(
            "SELECT * FROM experiences WHERE user_id = ? ORDER BY is_current DESC, start_date DESC", (uid,))]
        if share["share_experience"] else [],
        "projects": [dict(r) for r in db.execute("SELECT * FROM projects WHERE user_id = ? ORDER BY id DESC", (uid,))]
        if share["share_projects"] else [],
    }
    return out


def job_for_match(db, job_id):
    """The full job row: every page scores against exactly the same data, so the number is the same everywhere."""
    return dict(db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


def notes_for(db, application_id):
    return db.execute("SELECT n.*, u.name AS author FROM application_notes n JOIN users u ON u.id = n.recruiter_id "
                      "WHERE n.application_id = ? ORDER BY n.id DESC", (application_id,)).fetchall()


# ---------------------------------------------------------------- Page 22: interviews
def validate_interview(form, existing_id=None):
    """Returns (data, errors). Date and time are separate fields, as on the page."""
    errors = []
    date, time = form.get("date", "").strip(), form.get("time", "").strip()
    try:
        when = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
    except ValueError:
        when = None
        errors.append("Choose a valid interview date and time.")
    kind = form.get("interview_type", "Online")
    if kind not in config.INTERVIEW_TYPES:
        errors.append("Choose Online, On-site or Phone Interview.")
        kind = "Online"
    location = form.get("location", "").strip()[:300]
    if kind == "Online" and not URL_RE.match(location):
        errors.append("Online interviews need a meeting link starting with http:// or https://.")
    elif kind == "On-site" and len(location) < 5:
        errors.append("Add the office address or room for an on-site interview.")
    elif kind == "Phone Interview" and not PHONE_RE.match(location):
        errors.append("Add the phone number you will call from or the candidate should call, e.g. +92 300 1234567.")
    try:
        duration = int(form.get("duration_min") or 30)
        if duration not in config.INTERVIEW_DURATIONS:
            raise ValueError
    except ValueError:
        errors.append("Choose a valid duration.")
        duration = 30
    if when and existing_id is None and when < datetime.now() - timedelta(minutes=5):
        errors.append("A new interview must be scheduled in the future.")
    data = {"scheduled_at": when.strftime("%Y-%m-%d %H:%M") if when else "", "interview_type": kind,
            "location": location, "duration_min": duration,
            "message": form.get("message", "").strip()[:500], "notes": form.get("notes", "").strip()[:2000]}
    return data, errors


def conflicts(db, recruiter_id, scheduled_at, duration, skip_id=None):
    """Other scheduled interviews of this recruiter that overlap the given slot."""
    start = datetime.strptime(scheduled_at, "%Y-%m-%d %H:%M")
    end = start + timedelta(minutes=duration)
    out = []
    day = scheduled_at[:10]
    for r in db.execute("SELECT i.id, i.scheduled_at, i.duration_min, u.name FROM interviews i "
                        "JOIN applications a ON a.id = i.application_id JOIN users u ON u.id = a.user_id "
                        "WHERE i.recruiter_id = ? AND i.status = 'Scheduled' AND substr(i.scheduled_at, 1, 10) = ?",
                        (recruiter_id, day)):
        if r["id"] == skip_id:
            continue
        s = datetime.strptime(r["scheduled_at"], "%Y-%m-%d %H:%M")
        if s < end and start < s + timedelta(minutes=r["duration_min"]):
            out.append(r)
    return out


def sync_application_interview(db, application_id):
    """Keep the seeker-visible interview fields on the application in step with the next scheduled interview."""
    nxt = db.execute("SELECT * FROM interviews WHERE application_id = ? AND status = 'Scheduled' "
                     "ORDER BY scheduled_at LIMIT 1", (application_id,)).fetchone()
    if nxt:
        info = f"{nxt['interview_type']} at {nxt['scheduled_at'][11:]}: {nxt['location']}"
        db.execute("UPDATE applications SET interview_date = ?, interview_info = ?, interview_at = ? WHERE id = ?",
                   (nxt["scheduled_at"][:10], info[:500], nxt["scheduled_at"], application_id))
    else:
        db.execute("UPDATE applications SET interview_at = '' WHERE id = ?", (application_id,))


def interviews_for(db, recruiter_id, view="upcoming", q=""):
    sql = ("SELECT i.*, a.status AS app_status, a.user_id, a.job_id, u.name, j.title AS job_title, p.picture, "
           "p.share_picture FROM interviews i JOIN applications a ON a.id = i.application_id "
           "JOIN users u ON u.id = a.user_id JOIN jobs j ON j.id = a.job_id LEFT JOIN profiles p ON p.user_id = a.user_id "
           "WHERE i.recruiter_id = ?")
    params = [recruiter_id]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    if view == "upcoming":
        sql += " AND i.status = 'Scheduled' AND i.scheduled_at >= ?"
        params.append((datetime.now() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M"))
    elif view == "overdue":
        sql += " AND i.status = 'Scheduled' AND i.scheduled_at < ?"
        params.append(stamp)
    elif view in ("Completed", "Cancelled"):
        sql += " AND i.status = ?"
        params.append(view)
    if q:
        sql += " AND (u.name LIKE ? OR j.title LIKE ?)"
        params += [f"%{q}%"] * 2
    sql += " ORDER BY i.scheduled_at " + ("ASC" if view in ("upcoming", "overdue") else "DESC")
    return db.execute(sql, params).fetchall()
