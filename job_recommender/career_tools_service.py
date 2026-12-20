"""Business logic for Pages 11-14: Skill Gap Analysis, Learning Resources, Saved & Applied Jobs."""
from collections import Counter
from datetime import date, datetime

import config
from ml.preprocessing import normalize_skills
from ml.recommender import JobRecommender
import recommendation_service as rs
from services import active_jobs_df

VALID_PLAN_STATUSES = tuple(config.RESOURCE_STATUSES)


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_optional_date(raw):
    raw = (raw or "").strip()
    if not raw:
        return "", None
    try:
        dt = datetime.strptime(raw, "%Y-%m-%d").date()
        return dt.isoformat(), None
    except ValueError:
        return "", "Enter a valid date (YYYY-MM-DD)."


# ================================================================ Page 11: Skill Gap Analysis
def _skill_demand_map(db):
    """Count how many active jobs require each skill (used to score real job-market importance)."""
    counts = Counter()
    for r in db.execute("SELECT required_skills FROM jobs WHERE is_active = 1"):
        for s in normalize_skills(r["required_skills"]):
            counts[s] += 1
    return counts


def _priority_for(skill, job_title, job_category, demand_counts, total_jobs):
    """Classify a missing skill as High / Medium / Low from job title relevance and active-job demand."""
    title_l = (job_title or "").lower()
    cat_l = (job_category or "").lower()
    score = 0
    reasons = []
    if skill in title_l or any(tok in skill for tok in title_l.split() if len(tok) >= 3):
        score += 3
        reasons.append("directly named in the job title")
    if skill in cat_l:
        score += 1
        reasons.append("core to this career field")
    freq = demand_counts.get(skill, 0)
    ratio = (freq / total_jobs) if total_jobs else 0
    if ratio >= 0.25 or freq >= 8:
        score += 2
        reasons.append(f"requested in {freq} of {total_jobs} open jobs")
    elif ratio >= 0.10 or freq >= 4:
        score += 1
        reasons.append(f"requested in {freq} open jobs")
    elif freq:
        reasons.append(f"listed in {freq} open job{'s' if freq != 1 else ''}")

    if score >= 3:
        level = "High Priority"
    elif score >= 1:
        level = "Medium Priority"
    else:
        level = "Low Priority"
    why = f"Required for {job_title}" + (f" ({'; '.join(reasons)})." if reasons else ".")
    return level, score, why


def _resources_for_skill(db, skill):
    return [dict(r) for r in db.execute(
        "SELECT * FROM learning_resources WHERE skill = ? AND is_active = 1 "
        "ORDER BY CASE difficulty WHEN 'Beginner' THEN 0 WHEN 'Intermediate' THEN 1 ELSE 2 END, id",
        (skill,),
    ).fetchall()]


def build_skill_gap_analysis(db, user_id, job_id):
    """Build complete Page 11 analysis dict for one open job and signed-in seeker."""
    job = db.execute("SELECT * FROM jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone()
    if job is None:
        return None

    user_rows = db.execute(
        "SELECT name, category, proficiency, years FROM user_skills WHERE user_id = ? ORDER BY name",
        (user_id,),
    ).fetchall()
    user_skills = {r["name"]: dict(r) for r in user_rows}
    if not user_skills:
        prof = db.execute("SELECT skills FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
        if prof and prof["skills"]:
            for name in normalize_skills(prof["skills"]):
                user_skills[name] = {"name": name, "category": config.SKILL_CATEGORY_HINTS.get(name, "Programming"),
                                     "proficiency": "Intermediate", "years": None}

    required = normalize_skills(job["required_skills"])
    req_set = set(required)
    user_set = set(user_skills)

    matched = []
    missing = []
    for skill in required:
        if skill in user_skills:
            info = user_skills[skill]
            matched.append({
                "name": skill,
                "proficiency": info["proficiency"],
                "years": info["years"],
                "category": info["category"],
                "weak": info["proficiency"] == "Beginner",
                "credit": config.LEVEL_WEIGHTS.get(info["proficiency"], 0.8),
            })
        else:
            missing.append(skill)

    additional = [
        {"name": name, "proficiency": user_skills[name]["proficiency"], "category": user_skills[name]["category"]}
        for name in sorted(user_set - req_set)
    ]

    total_req = len(required)
    n_matched = len(matched)
    n_missing = len(missing)
    compatibility = round(100 * sum(m["credit"] for m in matched) / total_req, 1) if total_req else 0.0
    raw_coverage = round(100 * n_matched / total_req, 1) if total_req else 0.0

    # Overall weighted match % from the existing 10-factor recommender
    match_result = JobRecommender(active_jobs_df(db)).analyze(job_id, rs.build_user_for(db, user_id))
    overall_match = match_result["match_percent"] if match_result else compatibility

    demand_counts = _skill_demand_map(db)
    total_jobs = db.execute("SELECT COUNT(*) FROM jobs WHERE is_active = 1").fetchone()[0]
    progress_rows = {
        r["skill"]: r["status"]
        for r in db.execute("SELECT skill, status FROM skill_gap_progress WHERE user_id = ? AND job_id = ?",
                            (user_id, job_id))
    }

    priority_order = {"High Priority": 0, "Medium Priority": 1, "Low Priority": 2}
    missing_detailed = []
    all_resources_count = 0
    for skill in missing:
        level, weight_score, why = _priority_for(skill, job["title"], job["category"], demand_counts, total_jobs)
        resources = _resources_for_skill(db, skill)
        all_resources_count += len(resources)
        first_res = resources[0] if resources else None
        topic = first_res["topic"] if (first_res and first_res["topic"]) else f"{skill.title()} Fundamentals"
        missing_detailed.append({
            "name": skill,
            "category": config.SKILL_CATEGORY_HINTS.get(skill, "Programming"),
            "priority": level,
            "priority_key": level.split()[0].lower(),
            "priority_score": weight_score,
            "why": why,
            "topic": topic,
            "resource": first_res,
            "resources": resources,
            "status": progress_rows.get(skill, "Not Started"),
        })

    # Order High -> Medium -> Low, then by importance score desc, then name
    missing_detailed.sort(key=lambda s: (priority_order[s["priority"]], -s["priority_score"], s["name"]))
    for idx, item in enumerate(missing_detailed, start=1):
        item["sequence"] = idx

    plan_completed = sum(1 for item in missing_detailed if item["status"] == "Completed")
    plan_pct = round(100 * plan_completed / n_missing) if n_missing else 100

    return {
        "job": dict(job),
        "total_required": total_req,
        "matched_count": n_matched,
        "missing_count": n_missing,
        "additional_count": len(additional),
        "compatibility_percent": compatibility,
        "raw_coverage_percent": raw_coverage,
        "overall_match_percent": overall_match,
        "matched_skills": matched,
        "missing_skills": missing_detailed,
        "weak_skills": [m["name"] for m in matched if m["weak"]],
        "additional_skills": additional,
        "resource_count": all_resources_count,
        "plan_completed": plan_completed,
        "plan_progress_pct": plan_pct,
        "generated_at": _now(),
    }


def format_skill_gap_report(analysis, user_name):
    """Build a clean downloadable plain-text skill gap report."""
    job = analysis["job"]
    lines = [
        "JobNexa AI - Skill Gap Analysis Report",
        "=" * 48,
        f"Candidate: {user_name}",
        f"Target Job: {job['title']} ({job['company'] or 'Company'})",
        f"Category: {job['category']} | Location: {job['location'] or 'Not specified'}",
        f"Generated: {analysis['generated_at']}",
        "",
        "SUMMARY",
        "-" * 48,
        f"Total Required Skills: {analysis['total_required']}",
        f"Matched Skills: {analysis['matched_count']}",
        f"Missing Skills: {analysis['missing_count']}",
        f"Additional Skills: {analysis['additional_count']}",
        f"Skill Compatibility: {analysis['compatibility_percent']}% (proficiency-weighted)",
        f"Overall Job Match: {analysis['overall_match_percent']}% (10-factor AI score)",
        f"Learning Plan Progress: {analysis['plan_completed']} / {analysis['missing_count']} completed ({analysis['plan_progress_pct']}%)",
        "",
        "MATCHED SKILLS",
        "-" * 48,
    ]
    if analysis["matched_skills"]:
        for m in analysis["matched_skills"]:
            yr = f", {m['years']:g} yr" if m["years"] is not None else ""
            lines.append(f"- {m['name']} ({m['proficiency']}{yr})")
    else:
        lines.append("- None yet")

    lines += ["", "MISSING SKILLS & IMPROVEMENT PLAN", "-" * 48]
    if analysis["missing_skills"]:
        for item in analysis["missing_skills"]:
            res = item["resource"]
            res_txt = f"{res['title']} ({res['platform']}) - {res['url']}" if res else "No verified resource listed yet"
            lines += [
                f"{item['sequence']}. {item['name']} [{item['priority']}] - Status: {item['status']}",
                f"   Why required: {item['why']}",
                f"   Recommended topic: {item['topic']}",
                f"   Learning resource: {res_txt}",
            ]
    else:
        lines.append("- No missing skills! You cover every requirement for this job.")

    lines += ["", "ADDITIONAL SKILLS (NOT REQUIRED FOR THIS JOB)", "-" * 48]
    if analysis["additional_skills"]:
        lines.append(", ".join(f"{s['name']} ({s['proficiency']})" for s in analysis["additional_skills"]))
    else:
        lines.append("None")
    lines.append("")
    return "\n".join(lines)


# ================================================================ Page 12: Learning Resources
def missing_skills_for_user(db, user_id, job_id=None):
    """Return missing skill names from a chosen job, or across the user's top recommended jobs."""
    owned = {r["name"] for r in db.execute("SELECT name FROM user_skills WHERE user_id = ?", (user_id,))}
    if not owned:
        prof = db.execute("SELECT skills FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
        if prof:
            owned = set(normalize_skills(prof["skills"]))

    if job_id:
        row = db.execute("SELECT id, title, required_skills FROM jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone()
        if row:
            missing = [s for s in normalize_skills(row["required_skills"]) if s not in owned]
            return missing, row["title"]

    # Otherwise gather missing skills from the user's top 3 stored recommendations
    top = db.execute(
        "SELECT j.required_skills FROM rec_results r JOIN jobs j ON j.id = r.job_id "
        "WHERE r.user_id = ? AND j.is_active = 1 ORDER BY r.match_percent DESC LIMIT 3",
        (user_id,),
    ).fetchall()
    seen, out = set(), []
    for row in top:
        for s in normalize_skills(row["required_skills"]):
            if s not in owned and s not in seen:
                seen.add(s)
                out.append(s)
    return out, "your top job recommendations"


def query_resources(db, user_id, filters):
    sql = (
        "SELECT lr.*, COALESCE(ur.is_saved, 0) AS is_saved, "
        "COALESCE(ur.status, 'Not Started') AS progress_status, "
        "COALESCE(ur.completed_at, '') AS completed_at "
        "FROM learning_resources lr "
        "LEFT JOIN user_resources ur ON ur.resource_id = lr.id AND ur.user_id = ? "
        "WHERE lr.is_active = 1"
    )
    params = [user_id]
    q = (filters.get("q") or "").strip()
    if q:
        sql += " AND (lr.title LIKE ? OR lr.skill LIKE ? OR lr.description LIKE ? OR lr.platform LIKE ? OR lr.topic LIKE ?)"
        params += [f"%{q}%"] * 5
    if filters.get("category") in config.LEARNING_CATEGORIES:
        sql += " AND lr.category = ?"
        params.append(filters["category"])
    if filters.get("skill"):
        sql += " AND lr.skill = ?"
        params.append(filters["skill"].lower().strip())
    if filters.get("difficulty") in config.LEARNING_LEVELS:
        sql += " AND lr.difficulty = ?"
        params.append(filters["difficulty"])
    if filters.get("price") in config.PRICE_STATUSES:
        sql += " AND lr.price_status = ?"
        params.append(filters["price"])
    if filters.get("view") == "saved":
        sql += " AND COALESCE(ur.is_saved, 0) = 1"
    elif filters.get("view") == "completed":
        sql += " AND COALESCE(ur.status, 'Not Started') = 'Completed'"
    elif filters.get("view") == "in_progress":
        sql += " AND COALESCE(ur.status, 'Not Started') = 'In Progress'"

    sql += " ORDER BY lr.category, lr.skill, CASE lr.difficulty WHEN 'Beginner' THEN 0 WHEN 'Intermediate' THEN 1 ELSE 2 END, lr.id"
    return [dict(r) for r in db.execute(sql, params).fetchall()]


def suggested_resources(db, user_id, missing_skills, limit=12):
    if not missing_skills:
        return []
    marks = ",".join("?" * len(missing_skills))
    rows = db.execute(
        f"SELECT lr.*, COALESCE(ur.is_saved, 0) AS is_saved, "
        f"COALESCE(ur.status, 'Not Started') AS progress_status "
        f"FROM learning_resources lr "
        f"LEFT JOIN user_resources ur ON ur.resource_id = lr.id AND ur.user_id = ? "
        f"WHERE lr.is_active = 1 AND lr.skill IN ({marks}) "
        f"ORDER BY CASE lr.difficulty WHEN 'Beginner' THEN 0 WHEN 'Intermediate' THEN 1 ELSE 2 END, lr.id",
        [user_id] + list(missing_skills),
    ).fetchall()
    # Keep skill priority order from missing_skills
    rank = {s: i for i, s in enumerate(missing_skills)}
    items = [dict(r) for r in rows]
    items.sort(key=lambda r: (rank.get(r["skill"], 999),
                              0 if r["difficulty"] == "Beginner" else 1 if r["difficulty"] == "Intermediate" else 2,
                              r["id"]))
    return items[:limit]


def learning_stats(db, user_id):
    row = db.execute(
        "SELECT SUM(is_saved) AS saved, "
        "SUM(CASE WHEN status='Completed' THEN 1 ELSE 0 END) AS completed, "
        "SUM(CASE WHEN status='In Progress' THEN 1 ELSE 0 END) AS in_progress "
        "FROM user_resources WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    total_available = db.execute("SELECT COUNT(*) FROM learning_resources WHERE is_active = 1").fetchone()[0]
    saved = row["saved"] or 0
    completed = row["completed"] or 0
    in_progress = row["in_progress"] or 0
    denom = saved if saved > 0 else total_available
    pct = round(100 * completed / denom) if denom else 0
    return {"saved": saved, "completed": completed, "in_progress": in_progress,
            "total_available": total_available, "progress_pct": min(100, pct)}


# ================================================================ Page 13: Saved Jobs
def saved_jobs_list(db, user_id, q="", category="", sort="date"):
    sql = (
        "SELECT j.*, s.saved_at, r.match_percent FROM saved_jobs s "
        "JOIN jobs j ON j.id = s.job_id "
        "LEFT JOIN rec_results r ON r.job_id = j.id AND r.user_id = s.user_id "
        "WHERE s.user_id = ?"
    )
    params = [user_id]
    if q:
        sql += " AND (j.title LIKE ? OR j.company LIKE ? OR j.location LIKE ? OR j.required_skills LIKE ?)"
        params += [f"%{q}%"] * 4
    if category:
        sql += " AND j.category = ?"
        params.append(category)
    if sort == "match":
        sql += " ORDER BY COALESCE(r.match_percent, -1) DESC, s.saved_at DESC"
    else:
        sql += " ORDER BY s.saved_at DESC, j.id DESC"
    rows = []
    today = date.today()
    for r in db.execute(sql, params).fetchall():
        d = dict(r)
        days_left = None
        if d.get("application_deadline"):
            try:
                due = datetime.strptime(d["application_deadline"], "%Y-%m-%d").date()
                days_left = (due - today).days
            except ValueError:
                days_left = None
        d["days_left"] = days_left
        rows.append(d)
    return rows


# ================================================================ Page 14: Applied Jobs
def unified_applications(db, user_id, status_filter=""):
    items = []
    for r in db.execute(
        "SELECT a.id AS app_id, a.status, a.applied_at, a.updated_at, a.resume_name, "
        "a.interview_date, a.interview_info, a.notes, j.id AS job_id, j.title, j.company, "
        "j.location, j.category, j.is_active, rr.match_percent "
        "FROM applications a JOIN jobs j ON j.id = a.job_id "
        "LEFT JOIN rec_results rr ON rr.job_id = j.id AND rr.user_id = a.user_id "
        "WHERE a.user_id = ? AND a.hidden_by_seeker = 0",
        (user_id,),
    ).fetchall():
        d = dict(r)
        d["source"] = "internal"
        items.append(d)

    for r in db.execute(
        "SELECT id AS app_id, job_title AS title, company, location, category, status, "
        "match_percent, resume_name, interview_date, interview_info, notes, applied_at, updated_at "
        "FROM external_applications WHERE user_id = ?",
        (user_id,),
    ).fetchall():
        d = dict(r)
        d["source"] = "external"
        d["job_id"] = None
        d["is_active"] = 1
        items.append(d)

    if status_filter and status_filter in config.APPLICATION_STATUSES:
        items = [i for i in items if i["status"] == status_filter]
    items.sort(key=lambda x: (x["applied_at"] or "", x["app_id"]), reverse=True)
    return items


def log_history(db, user_id, source, ref_id, status, note="", changed_by="seeker"):
    db.execute(
        "INSERT INTO application_history (user_id, source, ref_id, status, note, changed_by, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (user_id, source, ref_id, status, note[:300], changed_by, _now()),
    )


def get_history(db, user_id, source, ref_id):
    return db.execute(
        "SELECT * FROM application_history WHERE user_id = ? AND source = ? AND ref_id = ? "
        "ORDER BY created_at DESC, id DESC",
        (user_id, source, ref_id),
    ).fetchall()
