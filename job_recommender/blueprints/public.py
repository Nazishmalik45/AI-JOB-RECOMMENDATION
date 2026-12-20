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
    reported = bool(g.user and db.execute("SELECT 1 FROM job_reports WHERE job_id = ? AND user_id = ? AND status = 'Open'",
                                          (job_id, g.user["id"])).fetchone())
    skill_rows = db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY "
                            "CASE importance WHEN 'Required' THEN 0 WHEN 'Preferred' THEN 1 ELSE 2 END, id",
                            (job_id,)).fetchall()
    return render_template("public/job_detail.html", job=job, company=company, skill_rows=skill_rows,
                           reported=reported, report_reasons=config.REPORT_REASONS,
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
    if not row["company_public"] and not (g.user and (g.user["id"] == company_id or g.user["role"] == "admin")):
        abort(404)                       # the recruiter hid the company page (Settings > Company visibility)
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


CONTACT_TYPES = {"feedback": "General Feedback", "issue": "Technical Issue", "suggestion": "Improvement Suggestion",
                 "support": "Support Request"}


@bp.route("/contact", methods=["GET", "POST"])
def contact():
    """Page 30: feedback, technical issues, suggestions and support requests, with a reference number."""
    import settings_service as ss
    db = get_db()
    if request.method == "POST":
        f = request.form
        name, email = f.get("name", "").strip(), f.get("email", "").strip().lower()
        subject, message = f.get("subject", "").strip()[:120], f.get("message", "").strip()
        category = f.get("category", "General Feedback")
        errors = []
        if not 2 <= len(name) <= 80:
            errors.append("Please enter your name (2-80 characters).")
        if not EMAIL_RE.match(email):
            errors.append("Please enter a valid email address so we can reply.")
        if category not in config.FEEDBACK_CATEGORIES:
            errors.append("Choose a feedback category.")
        subject = subject or category          # subject is optional; the category is used instead
        if not 10 <= len(message) <= 2000:
            errors.append("Please write a message of 10-2000 characters.")
        if f.get("website"):                       # hidden honeypot field: bots fill it, people do not
            errors.append("Your message could not be sent.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("public/contact.html", form=f, categories=config.FEEDBACK_CATEGORIES,
                                   support_email=ss.get(db, "support_email")), 400
        cur = db.execute("INSERT INTO messages (name, email, subject, message, category, status, user_id) VALUES (?,?,?,?,?, 'New', ?)",
                         (name[:80], email[:120], subject, message, category, g.user["id"] if g.user else None))
        db.commit()
        return redirect(url_for("public.contact_sent", ref=cur.lastrowid))
    prefill = {"name": g.user["name"], "email": g.user["email"]} if g.user else {}
    prefill["category"] = CONTACT_TYPES.get(request.args.get("type", ""), "General Feedback")
    if request.args.get("subject"):
        prefill["subject"] = request.args.get("subject")[:120]
    mine = db.execute("SELECT id, subject, category, status, created_at, reply_note FROM messages WHERE user_id = ? "
                      "ORDER BY id DESC LIMIT 5", (g.user["id"],)).fetchall() if g.user else []
    return render_template("public/contact.html", form=prefill, categories=config.FEEDBACK_CATEGORIES,
                           support_email=ss.get(db, "support_email"), mine=mine)


@bp.route("/contact/sent/<int:ref>")
def contact_sent(ref):
    m = get_db().execute("SELECT id, category, subject, created_at FROM messages WHERE id = ?", (ref,)).fetchone()
    if m is None:
        abort(404)
    return render_template("public/contact_sent.html", m=m, ref=f"JN-{m['id']:06d}")


@bp.route("/jobs/<int:job_id>/report", methods=["POST"])
def report_job(job_id):
    """Any signed-in user can report a job that looks misleading. One open report per person per job."""
    if not g.user:
        flash("Please sign in to report a job.", "info")
        return redirect(url_for("auth.login", next=f"/jobs/{job_id}"))
    db = get_db()
    job = db.execute("SELECT id, title, posted_by FROM jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone()
    if job is None:
        abort(404)
    reason, details = request.form.get("reason", ""), request.form.get("details", "").strip()[:1000]
    if job["posted_by"] == g.user["id"]:
        flash("You cannot report your own job.", "error")
    elif reason not in config.REPORT_REASONS:
        flash("Choose why you are reporting this job.", "error")
    elif reason == "Other" and len(details) < 10:
        flash("Please describe the problem (10+ characters).", "error")
    elif db.execute("SELECT 1 FROM job_reports WHERE job_id = ? AND user_id = ? AND status = 'Open'", (job_id, g.user["id"])).fetchone():
        flash("You already reported this job. Our team is reviewing it.", "info")
    else:
        db.execute("INSERT INTO job_reports (job_id, user_id, reason, details, created_at) VALUES (?,?,?,?,datetime('now','localtime'))",
                   (job_id, g.user["id"], reason, details))
        db.commit()
        flash("Thank you. The report was sent to the JobNexa team for review.", "success")
    return redirect(url_for("public.job_detail", job_id=job_id))


@bp.route("/privacy")
def privacy():
    return render_template("public/privacy.html")


@bp.route("/terms")
def terms():
    return render_template("public/terms.html")


@bp.route("/help")
def help_center():
    return render_template("public/help.html")
