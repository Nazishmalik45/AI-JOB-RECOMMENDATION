"""Public (no login) pages."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

import config
from blueprints.auth import EMAIL_RE
from db import get_db
from ml.preprocessing import normalize_skills
from services import courses

bp = Blueprint("public", __name__)


@bp.route("/")
def home():
    db = get_db()
    counts = {r["category"]: r["n"] for r in db.execute(
        "SELECT category, COUNT(*) AS n FROM jobs WHERE is_active = 1 GROUP BY category")}
    cats = [{"name": c, "icon": config.CATEGORY_ICONS[c], "count": counts.get(c, 0)}
            for c in config.CATEGORIES]
    return render_template("public/home.html", categories=cats, total_jobs=sum(counts.values()))


JOB_SORTS = {"latest": "created_at DESC, id DESC", "salary": "salary_max DESC, id DESC",
             "experience": "min_experience ASC, id DESC", "title": "title COLLATE NOCASE ASC"}
JOBS_PER_PAGE = 12


@bp.route("/jobs")
def jobs():
    a = request.args
    q, location, category = a.get("q", "").strip(), a.get("location", "").strip(), a.get("category", "").strip()
    work_mode, job_type = a.get("work_mode", "").strip(), a.get("job_type", "").strip()
    sort = a.get("sort", "latest") if a.get("sort") in JOB_SORTS else "latest"
    page = max(1, a.get("page", 1, type=int) or 1)
    sql, params = " FROM jobs WHERE is_active = 1", []
    if q:
        sql += " AND (title LIKE ? OR required_skills LIKE ? OR category LIKE ? OR company LIKE ? OR description LIKE ?)"
        params += [f"%{q}%"] * 5
    if location:
        sql += " AND location LIKE ?"
        params.append(f"%{location}%")
    if category:
        sql += " AND category = ?"
        params.append(category)
    if work_mode in config.WORK_MODES:
        sql += " AND work_mode = ?"
        params.append(work_mode)
    if job_type in config.JOB_TYPES:
        sql += " AND job_type = ?"
        params.append(job_type)
    db = get_db()
    total = db.execute("SELECT COUNT(*)" + sql, params).fetchone()[0]
    pages = max(1, -(-total // JOBS_PER_PAGE))
    page = min(page, pages)
    rows = db.execute("SELECT *" + sql + f" ORDER BY {JOB_SORTS[sort]} LIMIT ? OFFSET ?",
                      params + [JOBS_PER_PAGE, (page - 1) * JOBS_PER_PAGE]).fetchall()
    saved = set()
    if g.user and g.user["role"] == "seeker":
        saved = {r["job_id"] for r in db.execute("SELECT job_id FROM saved_jobs WHERE user_id = ?", (g.user["id"],))}
    # every real search (not plain paging) is stored, so the admin can see what people look for
    if (q or location or category) and page == 1:
        db.execute("INSERT INTO search_logs (user_id, query, location, category, results) VALUES (?,?,?,?,?)",
                   (g.user["id"] if g.user else None, q[:100], location[:80], category[:80], total))
        db.commit()
    logos = {r["user_id"]: r["logo_file"] for r in db.execute(
        "SELECT user_id, logo_file FROM recruiter_profiles WHERE logo_file != ''")}
    ctx = dict(logos=logos, jobs=rows, q=q, location=location, category=category, work_mode=work_mode, job_type=job_type,
               sort=sort, page=page, pages=pages, total=total, saved=saved,
               work_modes=config.WORK_MODES, job_types=config.JOB_TYPES)
    if request.args.get("partial") == "1":           # live search: only the results block
        return render_template("public/_job_results.html", **ctx)
    return render_template("public/jobs.html", **ctx)


@bp.route("/jobs/suggest")
def suggest():
    """Autocomplete for the search boxes: matching job titles, skills and categories."""
    term = request.args.get("q", "").strip().lower()
    if len(term) < 2:
        return jsonify([])
    db = get_db()
    out = []
    for r in db.execute("SELECT DISTINCT title FROM jobs WHERE is_active = 1 AND lower(title) LIKE ? LIMIT 5",
                        (f"%{term}%",)):
        out.append({"label": r["title"], "kind": "Job title"})
    from services import skill_vocabulary
    out += [{"label": s, "kind": "Skill"} for s in skill_vocabulary(db) if term in s][:4]
    out += [{"label": c, "kind": "Category"} for c in config.CATEGORIES if term in c.lower()][:2]
    return jsonify(out[:10])


@bp.route("/jobs/<int:job_id>")
def job_detail(job_id):
    db = get_db()
    job = db.execute("SELECT * FROM jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone()
    if job is None:
        abort(404)
    db.execute("INSERT INTO job_views (job_id, views, last_viewed_at) VALUES (?, 1, datetime('now','localtime')) "
               "ON CONFLICT(job_id) DO UPDATE SET views = views + 1, last_viewed_at = excluded.last_viewed_at",
               (job_id,))
    db.commit()
    views = db.execute("SELECT views FROM job_views WHERE job_id = ?", (job_id,)).fetchone()[0]
    applied = saved = False
    my_skills = set()
    if g.user and g.user["role"] == "seeker":
        my_skills = {r["name"] for r in db.execute("SELECT name FROM user_skills WHERE user_id = ?", (g.user["id"],))}
        applied = db.execute("SELECT 1 FROM applications WHERE user_id = ? AND job_id = ?",
                             (g.user["id"], job_id)).fetchone() is not None
        saved = db.execute("SELECT 1 FROM saved_jobs WHERE user_id = ? AND job_id = ?",
                           (g.user["id"], job_id)).fetchone() is not None
    company = db.execute("SELECT * FROM recruiter_profiles WHERE user_id = ?", (job["posted_by"],)).fetchone() \
        if job["posted_by"] else None
    skill_rows = db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY "
                            "CASE importance WHEN 'Required' THEN 0 WHEN 'Preferred' THEN 1 ELSE 2 END, id",
                            (job_id,)).fetchall()
    return render_template("public/job_detail.html", job=job, company=company, skill_rows=skill_rows,
                           skills=normalize_skills(job["required_skills"]), applied=applied, saved=saved,
                           views=views, my_skills=my_skills)


@bp.route("/resources")
def resources():
    grouped = {}
    for _, r in courses().iterrows():
        grouped.setdefault(r["skill"], []).append(r)
    return render_template("public/resources.html", grouped=dict(sorted(grouped.items())))


@bp.route("/companies/<int:company_id>")
def company(company_id):
    """Public company profile (also the recruiter's "Preview Company Profile")."""
    db = get_db()
    row = db.execute("SELECT rp.*, u.name AS contact_name FROM recruiter_profiles rp JOIN users u ON u.id = rp.user_id "
                     "WHERE rp.user_id = ? AND u.is_active = 1", (company_id,)).fetchone()
    if row is None:
        abort(404)
    jobs = db.execute("SELECT * FROM jobs WHERE posted_by = ? AND is_active = 1 ORDER BY created_at DESC, id DESC",
                      (company_id,)).fetchall()
    is_owner = bool(g.user and g.user["id"] == company_id)
    return render_template("public/company.html", company=row, jobs=jobs, is_owner=is_owner,
                           saved=set(), logos={company_id: row["logo_file"]})


@bp.route("/companies/<int:company_id>/logo")
def company_logo(company_id):
    import profile_service as ps
    from flask import send_file
    row = get_db().execute("SELECT logo_file FROM recruiter_profiles WHERE user_id = ?", (company_id,)).fetchone()
    if row is None or not row["logo_file"]:
        abort(404)
    path = ps.upload_dir("logos") / row["logo_file"]
    if not path.is_file():
        abort(404)
    resp = send_file(path, mimetype=config.PICTURE_TYPES[row["logo_file"].rsplit(".", 1)[-1]], max_age=3600)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.route("/about")
def about():
    return render_template("public/about.html")


@bp.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        message = request.form.get("message", "").strip()
        subject = request.form.get("subject", "").strip()[:120]
        if not name or not EMAIL_RE.match(email) or len(message) < 10:
            flash("Please enter your name, a valid email and a message (10+ characters).", "error")
            return render_template("public/contact.html", form=request.form), 400
        db = get_db()
        db.execute("INSERT INTO messages (name, email, subject, message) VALUES (?,?,?,?)",
                   (name[:80], email[:120], subject, message[:2000]))
        db.commit()
        flash("Thanks! Your message has been sent.", "success")
        return redirect(url_for("public.contact"))
    prefill = {"name": g.user["name"], "email": g.user["email"]} if g.user else {}
    return render_template("public/contact.html", form=prefill)


@bp.route("/privacy")
def privacy():
    return render_template("public/privacy.html")


@bp.route("/terms")
def terms():
    return render_template("public/terms.html")


@bp.route("/help")
def help_center():
    return render_template("public/help.html")
