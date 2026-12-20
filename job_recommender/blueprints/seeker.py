"""Job Seeker dashboard: profile, AI recommendations, applications."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import career_tools_service as cts
import notification_service as ns
import profile_service as ps
import config
import recommendation_service as rs
from blueprints.auth import role_required, safe_next
from blueprints.profile import SECTIONS, page_context
from db import get_db
from ml.recommender import JobRecommender
from ml.skill_gap import courses_for_skills
from services import active_jobs_df, courses, profile_complete

bp = Blueprint("seeker", __name__, url_prefix="/seeker")


def _profile(db):
    return db.execute("SELECT * FROM profiles WHERE user_id = ?", (g.user["id"],)).fetchone()


@bp.route("/dashboard")
@role_required("seeker")
def dashboard():
    db = get_db()
    profile = _profile(db)
    complete = profile_complete(profile)
    top = []
    if complete:
        if rs.run_status(db, g.user["id"])["run"] is None:
            rs.refresh(db, g.user["id"], "first visit")
        top = rs.sort_results(rs.stored_results(db, g.user["id"]), "match")[:3]
    stats = db.execute(
        "SELECT COUNT(*) AS total, SUM(status='Shortlisted') AS shortlisted FROM applications WHERE user_id = ?",
        (g.user["id"],)).fetchone()
    done = ps.completion(db, g.user, ps.ensure_profile(db, g.user["id"]))
    ns.sync_reminders(db, g.user["id"], done["total"])
    saved_count = db.execute("SELECT COUNT(*) FROM saved_jobs WHERE user_id = ?", (g.user["id"],)).fetchone()[0]
    recent = db.execute(
        "SELECT a.status, a.applied_at, j.id AS job_id, j.title, j.company FROM applications a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.user_id = ? AND a.hidden_by_seeker = 0 "
        "ORDER BY a.applied_at DESC LIMIT 4", (g.user["id"],)).fetchall()
    uid = g.user["id"]
    one = lambda sql: db.execute(sql, (uid,)).fetchone()[0]
    has = {"edu": one("SELECT COUNT(*) FROM educations WHERE user_id = ?"), "skills": one("SELECT COUNT(*) FROM user_skills WHERE user_id = ?"),
           "rec": one("SELECT COUNT(*) FROM rec_runs WHERE user_id = ?"),
           "engaged": one("SELECT (SELECT COUNT(*) FROM saved_jobs WHERE user_id = ?1) + (SELECT COUNT(*) FROM applications WHERE user_id = ?1)"),
           "gap": one("SELECT (SELECT COUNT(*) FROM skill_gap_progress WHERE user_id = ?1) + (SELECT COUNT(*) FROM user_resources WHERE user_id = ?1)"),
           "learn": one("SELECT COUNT(*) FROM user_resources WHERE user_id = ? AND status IN ('In Progress', 'Completed')")}
    p = ps.ensure_profile(db, uid)
    journey = [
        ("User registers", True, url_for("seeker.profile")),
        ("Complete career profile", done["total"] >= 60, url_for("seeker.profile")),
        ("Add education, skills, experience", has["edu"] > 0 and has["skills"] > 0, url_for("seeker.profile") + "#skills"),
        ("Select career interests", bool(p["interests"]), url_for("seeker.interests")),
        ("AI analyzes profile & matches jobs", has["rec"] > 0, url_for("seeker.recommendations")),
        ("View recommended jobs & details", has["engaged"] > 0, url_for("seeker.recommendations")),
        ("Skill gap analysis", has["gap"] > 0, url_for("seeker_tools.skill_gap")),
        ("Learn & improve skills", has["learn"] > 0, url_for("seeker_tools.resources")),
        ("Update profile → better matches", has["learn"] > 0 and has["rec"] > 0, url_for("seeker.profile") + "#skills"),
    ]
    next_step = next((i for i, (_, ok, _) in enumerate(journey) if not ok), None)
    return render_template("seeker/dashboard.html", profile=profile, complete=complete, journey=journey, next_step=next_step,
                           top=top, stats=stats, completion=done, saved_count=saved_count, recent=recent,
                           applied=_ids(db, "applications"), saved=_ids(db, "saved_jobs"))


@bp.route("/profile")
@role_required("seeker")
def profile():
    """Page 7: My Profile. ?edit=<section>[&id=] or ?add=<section> opens that section's form."""
    db = get_db()
    state = None
    edit, add = request.args.get("edit"), request.args.get("add")
    if edit == "personal":
        state = {"section": "personal", "mode": "edit", "vals": None, "errors": []}
    elif edit in SECTIONS and request.args.get("id", "").isdigit():
        row = db.execute(f"SELECT * FROM {SECTIONS[edit][0]} WHERE id = ? AND user_id = ?",
                         (int(request.args["id"]), g.user["id"])).fetchone()
        if row is None:
            abort(404)
        values = {k: ("" if row[k] is None else row[k]) for k in row.keys()}
        if "is_current" in row.keys():
            values["is_current"] = "1" if row["is_current"] else ""
        state = {"section": edit, "mode": "edit", "id": row["id"], "vals": values, "errors": []}
    elif add in SECTIONS:
        prefill = {k: request.args[k] for k in ("name", "category") if k in request.args} if add == "skills" else {}
        state = {"section": add, "mode": "add", "id": None, "vals": prefill, "errors": []}
    return render_template("seeker/profile.html",
                           **page_context(db, state, request.args.get("q", "").strip()[:40]))


# ---------------------------------------------------------------- Page 8: career interests
def _prefs_form_values(db):
    """Current interests + preferences as the form shows them (lists for the multi-choice fields)."""
    prof = ps.ensure_profile(db, g.user["id"])
    pref = rs.load_preferences(db, g.user["id"])
    values = {"fields": rs.csv(prof["interests"]), "job_title": "", "industry": "", "location": "",
              "work_modes": [], "job_types": [], "salary_min": 0, "salary_max": 0, "experience_level": "",
              "goals": []}
    if pref:
        values.update(pref)
        for key in ("work_modes", "job_types", "goals"):
            values[key] = rs.csv(pref[key])
    return values, bool(pref), (pref or {}).get("updated_at", "")


def _interests_page(db, values, has_saved, updated, editing, status=200):
    locations = [r[0] for r in db.execute(
        "SELECT DISTINCT location FROM jobs WHERE is_active = 1 AND location != '' ORDER BY location")]
    return render_template("seeker/interests.html", v=values, has_saved=has_saved, updated=updated,
                           editing=editing, locations=locations, fields=config.CAREER_FIELDS,
                           work_modes=config.WORK_MODES, job_types=config.JOB_TYPES,
                           levels=config.EXPERIENCE_LEVELS, goals=config.CAREER_GOALS), status


@bp.route("/interests", methods=["GET", "POST"])
@role_required("seeker")
def interests():
    db = get_db()
    if request.method == "POST":
        data, errors = rs.validate_preferences(request.form)
        if errors:
            for e in errors:
                flash(e, "error")
            _, has_saved, updated = _prefs_form_values(db)
            shown = dict(data)
            shown["industry"] = request.form.get("industry", "")
            return _interests_page(db, shown, has_saved, updated, True, 400)
        rs.save_preferences(db, g.user["id"], data)
        db.commit()
        if request.form.get("action") == "generate" and profile_complete(ps.ensure_profile(db, g.user["id"])):
            count = rs.refresh(db, g.user["id"], "you updated your career preferences")
            flash(f"Preferences saved. Recommendations regenerated for {count} jobs.", "success")
            return redirect(url_for("seeker.recommendations"))
        flash("Career interests saved." + (" Add at least one skill on your profile to get recommendations."
              if not profile_complete(ps.ensure_profile(db, g.user["id"])) else ""), "success")
        return redirect(url_for("seeker.interests"))
    values, has_saved, updated = _prefs_form_values(db)
    editing = request.args.get("edit") == "1" or not has_saved
    return _interests_page(db, values, has_saved, updated, editing)


# ---------------------------------------------------------------- Page 9: AI job recommendations
def _require_skills(db):
    if not profile_complete(ps.ensure_profile(db, g.user["id"])):
        flash("Add at least one skill to your profile first. Personalized recommendations need your skills.", "info")
        return redirect(url_for("seeker.profile"))
    return None


def _ids(db, table):
    return {r["job_id"] for r in db.execute(f"SELECT job_id FROM {table} WHERE user_id = ?", (g.user["id"],))}


@bp.route("/recommendations")
@role_required("seeker")
def recommendations():
    db = get_db()
    gate = _require_skills(db)
    if gate:
        return gate
    uid = g.user["id"]
    if rs.run_status(db, uid)["run"] is None:
        rs.refresh(db, uid, "first visit")
    status = rs.run_status(db, uid)
    everything = rs.stored_results(db, uid)
    args = {k: request.args.get(k, "").strip() for k in
            ("category", "location", "work_mode", "job_type", "level", "salary_min", "salary_max", "min_match")}
    sort = request.args.get("sort", "match")
    sort = sort if sort in config.SORT_OPTIONS else "match"
    shown = rs.sort_results(rs.filter_results(everything, args), sort)
    pages = max(1, -(-len(shown) // config.RECS_PER_PAGE))
    raw_page = request.args.get("page", "1")
    page = min(max(int(raw_page) if raw_page.isdigit() else 1, 1), pages)
    chunk = shown[(page - 1) * config.RECS_PER_PAGE: page * config.RECS_PER_PAGE]
    query = {k: v for k, v in request.args.items() if k != "page" and v}
    return render_template(
        "seeker/recommendations.html", results=chunk, total=len(everything), count=len(shown), page=page,
        pages=pages, args=args, sort=sort, sort_options=config.SORT_OPTIONS, query=query,
        run=status["run"], reasons=status["reasons"], applied=_ids(db, "applications"), saved=_ids(db, "saved_jobs"),
        locations=sorted({r["location"] for r in everything if r["location"]}),
        work_modes=config.WORK_MODES, job_types=config.JOB_TYPES, levels=config.EXPERIENCE_LEVELS,
        filtered=any(args.values()), profile=ps.ensure_profile(db, uid))


@bp.route("/recommendations/refresh", methods=["POST"])
@role_required("seeker")
def refresh_recommendations():
    db = get_db()
    gate = _require_skills(db)
    if gate:
        return gate
    count = rs.refresh(db, g.user["id"], "you pressed Refresh")
    flash(f"Recommendations refreshed. {count} open jobs were scored against your latest profile.", "success")
    return redirect(url_for("seeker.recommendations"))


def _analysis(job_id):
    """Fresh factor breakdown of one open job for the signed-in seeker (404 if the job is closed)."""
    db = get_db()
    if db.execute("SELECT 1 FROM jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone() is None:
        abort(404)
    result = JobRecommender(active_jobs_df(db)).analyze(job_id, rs.build_user_for(db, g.user["id"]))
    if result is None:
        abort(404)
    return db, result


@bp.route("/recommendations/<int:job_id>/analysis")
@role_required("seeker")
def analyze_match(job_id):
    db, result = _analysis(job_id)
    gate = _require_skills(db)
    if gate:
        return gate
    ranked = sorted(result["factors"], key=lambda f: f["score"])
    return render_template("seeker/analysis.html", r=result, weakest=ranked[:2], strongest=ranked[::-1][:2],
                           implied=rs.build_user_for(db, g.user["id"])["prefs"]["implied"],
                           saved=job_id in _ids(db, "saved_jobs"), applied=job_id in _ids(db, "applications"))


@bp.route("/recommendations/<int:job_id>/missing-skills")
@role_required("seeker")
def missing_skills(job_id):
    db, result = _analysis(job_id)
    gate = _require_skills(db)
    if gate:
        return gate
    need = result["missing_skills"] + result["weak_skills"]
    resources = {}
    for c in courses_for_skills(need, courses()):
        resources.setdefault(c["skill"], []).append(c)
    required = [dict(name=n, status="missing" if n in result["missing_skills"] else
                     "weak" if n in result["weak_skills"] else "have",
                     category=config.SKILL_CATEGORY_HINTS.get(n, "Programming"))
                for n in db.execute("SELECT required_skills FROM jobs WHERE id = ?", (job_id,)).fetchone()
                ["required_skills"].replace("|", ",").split(",") if n.strip()]
    return render_template("seeker/missing_skills.html", r=result, required=required, resources=resources,
                           applied=job_id in _ids(db, "applications"))


# ---------------------------------------------------------------- saved jobs and applying
@bp.route("/jobs/<int:job_id>/save", methods=["POST"])
@role_required("seeker")
def toggle_save(job_id):
    db = get_db()
    if db.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone() is None:
        abort(404)
    cur = db.execute("DELETE FROM saved_jobs WHERE user_id = ? AND job_id = ?", (g.user["id"], job_id))
    if cur.rowcount:
        flash("Job removed from your saved list.", "info")
    else:
        db.execute("INSERT INTO saved_jobs (user_id, job_id) VALUES (?,?)", (g.user["id"], job_id))
        flash("Job saved.", "success")
    db.commit()
    return redirect(safe_next(request.form.get("next")) or url_for("seeker.saved"))


@bp.route("/saved")
@role_required("seeker")
def saved():
    db = get_db()
    q = request.args.get("q", "").strip()[:80]
    category = request.args.get("category", "").strip()
    sort = request.args.get("sort", "date")
    sort = sort if sort in ("date", "match") else "date"
    rows = cts.saved_jobs_list(db, g.user["id"], q=q, category=category, sort=sort)
    total_saved = db.execute("SELECT COUNT(*) FROM saved_jobs WHERE user_id = ?", (g.user["id"],)).fetchone()[0]
    return render_template("seeker/saved.html", jobs=rows, total_saved=total_saved, q=q, category=category,
                           sort=sort, filtered=bool(q or category), applied=_ids(db, "applications"))


@bp.route("/apply/<int:job_id>", methods=["POST"])
@role_required("seeker")
def apply(job_id):
    db = get_db()
    if db.execute("SELECT 1 FROM jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone() is None:
        abort(404)
    prof = ps.ensure_profile(db, g.user["id"])
    cur = db.execute(
        "INSERT OR IGNORE INTO applications (user_id, job_id, resume_file, resume_name) VALUES (?,?,?,?)",
        (g.user["id"], job_id, prof["resume_file"], prof["resume_name"]),
    )
    if cur.rowcount:
        cts.log_history(db, g.user["id"], "internal", cur.lastrowid, "Applied",
                        "Submitted application through JobNexa AI.", "seeker")
        ns.notify_new_applicant(db, job_id, g.user["name"], cur.lastrowid)
    db.commit()
    flash("Application submitted." if cur.rowcount else "You already applied to this job.",
          "success" if cur.rowcount else "info")
    return redirect(safe_next(request.form.get("next")) or url_for("public.job_detail", job_id=job_id))


@bp.route("/applications")
@role_required("seeker")
def applications():
    status_filter = request.args.get("status", "").strip()
    items = cts.unified_applications(get_db(), g.user["id"], status_filter=status_filter)
    return render_template("seeker/applications.html", applications=items,
                           status_filter=status_filter, statuses=config.APPLICATION_STATUSES)
