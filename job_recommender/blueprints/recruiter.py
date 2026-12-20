"""Recruiter / Employer area (Pages 16-18).

Page 16  Dashboard with sidebar: Dashboard, Company Profile, Post a Job, Manage Jobs, Applicants, Shortlisted
         Candidates, Interview Management, Notifications, Settings, Logout.
Page 17  Company profile: name, logo, description, industry, size, website, e-mail, phone, location, address,
         with a public preview page.
Page 18  Post a job: job information, required skills (importance, proficiency, years), Save as Draft, Preview,
         Submit / Publish, Edit, Close, Delete Draft, validation before publishing and the admin review workflow:
         draft -> pending_review -> published, or -> changes_requested -> edit -> pending_review again.
A job is visible to seekers and the recommender only while status = 'published' (is_active = 1).
"""
from datetime import datetime, timedelta

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import career_tools_service as cts
import config
import notification_service as ns
import profile_service as ps
from blueprints.auth import PHONE_RE, password_problems, role_required, safe_next, validate_company
from db import get_db, save_job_skill_rows
from ml.preprocessing import normalize_skills
import recruiter_service as rsvc
from services import skill_vocabulary

bp = Blueprint("recruiter", __name__, url_prefix="/recruiter")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def approval_required():
    """Admin setting (Admin > Settings), unless the app was started with an explicit override (tests).
    Verified recruiters skip review when the admin enabled "Verified recruiters publish directly"."""
    import settings_service as ss
    db = get_db()
    if "JOB_APPROVAL_REQUIRED" in current_app.config:
        required = current_app.config["JOB_APPROVAL_REQUIRED"]
    else:
        required = ss.get(db, "job_approval_required")
    if required and g.get("user") is not None and ss.get(db, "verified_auto_publish"):
        row = db.execute("SELECT verification_status FROM recruiter_profiles WHERE user_id = ?", (g.user["id"],)).fetchone()
        if row and row["verification_status"] == "approved":
            return False
    return required


def _own_job(db, job_id):
    job = db.execute("SELECT * FROM jobs WHERE id = ? AND posted_by = ?", (job_id, g.user["id"])).fetchone()
    if job is None:
        abort(404)
    return job


def log_activity(db, job_id, action, detail=""):
    """Every change a recruiter makes to a job is recorded (Recent Job Activity on the dashboard)."""
    db.execute("INSERT INTO job_activity (recruiter_id, job_id, action, detail, created_at) VALUES (?,?,?,?,?)",
               (g.user["id"], job_id, action, detail[:200], _now()))


def _company(db, user_id=None):
    row = db.execute("SELECT * FROM recruiter_profiles WHERE user_id = ?", (user_id or g.user["id"],)).fetchone()
    return dict(row) if row else {}


# ---------------------------------------------------------------- job form parsing and validation
def parse_skill_rows(f):
    """Skill rows from the form (skill_name[], skill_importance[], skill_proficiency[], skill_years[]).
    Falls back to the plain comma-separated required_skills field (older forms and the API tests)."""
    names = f.getlist("skill_name") if hasattr(f, "getlist") else []
    imps = f.getlist("skill_importance") if hasattr(f, "getlist") else []
    profs = f.getlist("skill_proficiency") if hasattr(f, "getlist") else []
    years = f.getlist("skill_years") if hasattr(f, "getlist") else []
    rows, seen, errors = [], set(), []
    for i, raw in enumerate(names):
        clean = normalize_skills(raw)
        if not clean:
            continue
        name = clean[0][:40]
        if name in seen:
            continue
        seen.add(name)
        imp = imps[i] if i < len(imps) and imps[i] in config.SKILL_IMPORTANCE else "Required"
        prof = profs[i] if i < len(profs) and profs[i] in config.SKILL_LEVELS else "Intermediate"
        yrs = None
        if i < len(years) and str(years[i]).strip():
            try:
                yrs = float(years[i])
                if not 0 <= yrs <= 30:
                    raise ValueError
            except ValueError:
                errors.append(f"Years for '{name}' must be a number between 0 and 30.")
                yrs = None
        rows.append({"name": name, "importance": imp, "proficiency": prof, "min_years": yrs})
    if not rows:
        for name in normalize_skills(f.get("required_skills", "")):
            if name not in seen:
                seen.add(name)
                rows.append({"name": name, "importance": "Required", "proficiency": "Intermediate", "min_years": None})
    return rows, errors


def parse_job_form(f):
    """Returns (data, errors). Every value in data is already safe to store, even when errors exist,
    so a draft can be saved with problems that must be fixed before publishing."""
    errors = []
    title = f.get("title", "").strip()[:100]
    category = f.get("category", "")
    if not 3 <= len(title) <= 100:
        errors.append("Job title must be 3-100 characters.")
    if category not in config.CATEGORIES:
        errors.append("Choose a valid category.")
        category = config.CATEGORIES[0]
    skill_rows, skill_errors = parse_skill_rows(f)
    errors += skill_errors
    if not skill_rows:
        errors.append("Add at least one required skill.")
    try:
        min_edu = int(f.get("min_education", 2))
        if min_edu not in config.EDUCATION_LEVELS:
            raise ValueError
    except ValueError:
        errors.append("Invalid minimum education.")
        min_edu = 2
    try:
        min_exp = float(f.get("min_experience") or 0)
        if not 0 <= min_exp <= 50:
            raise ValueError
    except ValueError:
        errors.append("Minimum experience must be between 0 and 50 years.")
        min_exp = 0
    work_mode = f.get("work_mode", "On-site")
    job_type = f.get("job_type", "Full-Time")
    if work_mode not in config.WORK_MODES:
        errors.append("Choose Remote, On-site or Hybrid.")
        work_mode = "On-site"
    if job_type not in config.JOB_TYPES:
        errors.append("Choose Full-Time, Part-Time or Internship.")
        job_type = "Full-Time"
    try:
        salary_min = int(f.get("salary_min") or 0)
        salary_max = int(f.get("salary_max") or 0)
        if not (0 <= salary_min <= 10_000_000 and 0 <= salary_max <= 10_000_000) or (salary_max and salary_max < salary_min):
            raise ValueError
    except ValueError:
        errors.append("Salary must be whole numbers (monthly), and the maximum cannot be below the minimum.")
        salary_min = salary_max = 0
    try:
        vacancies = int(f.get("vacancies") or 1)
        if not 1 <= vacancies <= 1000:
            raise ValueError
    except ValueError:
        errors.append("Vacancies must be a whole number between 1 and 1000.")
        vacancies = 1
    level = f.get("experience_level", "").strip()
    if level and level not in config.EXPERIENCE_LEVELS:
        errors.append("Choose a valid experience level.")
        level = ""
    level = level or config.experience_level(min_exp)
    deadline, dl_err = cts.parse_optional_date(f.get("application_deadline"))
    if dl_err:
        errors.append("Application deadline must be a valid date (YYYY-MM-DD).")
        deadline = ""
    data = {
        "title": title, "category": category, "company": f.get("company", "").strip()[:80],
        "location": f.get("location", "").strip()[:80],
        "required_skills": "|".join(r["name"] for r in skill_rows),
        "min_education": min_edu, "min_experience": min_exp,
        "description": f.get("description", "").strip()[:4000],
        "industry": f.get("industry", "").strip()[:80], "work_mode": work_mode, "job_type": job_type,
        "salary_min": salary_min, "salary_max": salary_max, "application_deadline": deadline,
        "vacancies": vacancies, "experience_level": level, "skill_rows": skill_rows,
    }
    return data, errors


def publish_problems(data):
    """Extra rules checked only before a job goes to review / is published."""
    problems = []
    if len(data["description"]) < 30:
        problems.append("Add a job description of at least 30 characters.")
    if not data["company"]:
        problems.append("Add the company name.")
    if not data["location"] and data["work_mode"] != "Remote":
        problems.append("Add the job location (or choose Remote).")
    if data["application_deadline"] and data["application_deadline"] < datetime.now().strftime("%Y-%m-%d"):
        problems.append("The application deadline is in the past.")
    return problems


JOB_FIELDS = ("title", "category", "company", "location", "required_skills", "min_education", "min_experience",
              "description", "industry", "work_mode", "job_type", "salary_min", "salary_max",
              "application_deadline", "vacancies", "experience_level")


def _save_job(db, data, job_id=None):
    values = [data[k] for k in JOB_FIELDS]
    if job_id is None:
        cur = db.execute(
            f"INSERT INTO jobs ({', '.join(JOB_FIELDS)}, status, is_active, posted_by, created_at, updated_at) "
            f"VALUES ({', '.join('?' * len(JOB_FIELDS))}, 'draft', 0, ?, ?, ?)",
            values + [g.user["id"], _now(), _now()])
        job_id = cur.lastrowid
    else:
        db.execute(f"UPDATE jobs SET {', '.join(k + '=?' for k in JOB_FIELDS)}, updated_at=? WHERE id=?",
                   values + [_now(), job_id])
    save_job_skill_rows(db, job_id, data["skill_rows"])
    return job_id


def _publish(db, job_id, title, category, company):
    """Make a job live. Seekers interested in the category are notified the first time."""
    first = not db.execute("SELECT published_at FROM jobs WHERE id = ?", (job_id,)).fetchone()["published_at"]
    db.execute("UPDATE jobs SET status='published', is_active=1, review_note='', published_at=? WHERE id=?",
               (_now(), job_id))
    if first:
        ns.notify_new_matching_job(db, job_id, title, category, company)


def _submit(db, job_id, data):
    """Send a job into the workflow: to admin review, or straight to published when approval is off."""
    if approval_required():
        db.execute("UPDATE jobs SET status='pending_review', is_active=0, submitted_at=? WHERE id=?", (_now(), job_id))
        log_activity(db, job_id, "submitted", data["title"])
        return "Job submitted for admin review. You will get a notification when it is approved."
    _publish(db, job_id, data["title"], data["category"], data["company"])
    log_activity(db, job_id, "published", data["title"])
    return "Job published. It is now visible to job seekers and the AI recommender."


def _form_context(db, job, editing, job_id=None, skill_rows=None, problems=None):
    return dict(job=job, editing=editing, job_id=job_id, vocabulary=skill_vocabulary(db),
                levels=config.EXPERIENCE_LEVELS, importance=config.SKILL_IMPORTANCE,
                proficiencies=config.SKILL_LEVELS, skill_rows=skill_rows or [],
                problems=problems or [], approval=approval_required(),
                status=(job.get("status") if hasattr(job, "get") else None) or "draft")


def _handle_job_post(db, job_id=None):
    """Shared by new and edit: action = draft | preview | submit."""
    action = request.form.get("action", "submit")
    data, errors = parse_job_form(request.form)
    title_errors = [e for e in errors if e.startswith("Job title")]
    if action in ("draft", "preview"):
        if title_errors:
            for e in title_errors:
                flash(e, "error")
            ctx = _form_context(db, request.form, job_id is not None, job_id, data["skill_rows"])
            return render_template("recruiter/job_form.html", **ctx), 400
        existing = _own_job(db, job_id) if job_id else None
        job_id = _save_job(db, data, job_id)
        log_activity(db, job_id, "drafted" if existing is None else "edited", data["title"])
        db.commit()
        left = errors + publish_problems(data)
        if action == "preview":
            return redirect(url_for("recruiter.preview_job", job_id=job_id))
        flash("Draft saved." + (f" {len(left)} thing(s) to fix before submitting." if left else
                                " It is ready to submit."), "success" if not left else "info")
        return redirect(url_for("recruiter.edit_job", job_id=job_id))

    # submit / publish: everything must be valid
    problems = errors + publish_problems(data)
    if problems:
        for e in problems:
            flash(e, "error")
        ctx = _form_context(db, request.form, job_id is not None, job_id, data["skill_rows"], problems)
        return render_template("recruiter/job_form.html", **ctx), 400
    existing = _own_job(db, job_id) if job_id else None
    job_id = _save_job(db, data, job_id)
    if existing is not None and existing["status"] == "published":
        log_activity(db, job_id, "edited", data["title"])
        msg = "Job updated."
    elif existing is not None and existing["status"] == "closed":
        log_activity(db, job_id, "edited", data["title"])
        msg = "Job updated. It is still closed; reopen it from Manage Jobs."
    elif existing is not None and existing["status"] == "pending_review":
        log_activity(db, job_id, "edited", data["title"])
        msg = "Job updated. It is still waiting for admin review."
    else:
        if existing is None:
            log_activity(db, job_id, "created", data["title"])
        msg = _submit(db, job_id, data)
    db.commit()
    flash(msg, "success")
    return redirect(url_for("recruiter.manage_jobs"))


# ---------------------------------------------------------------- Page 16: dashboard
@bp.route("/dashboard")
@role_required("recruiter")
def dashboard():
    db = get_db()
    uid = g.user["id"]
    counts = {r["status"]: r["n"] for r in db.execute(
        "SELECT status, COUNT(*) AS n FROM jobs WHERE posted_by = ? GROUP BY status", (uid,))}
    app_counts = {r["status"]: r["n"] for r in db.execute(
        "SELECT a.status, COUNT(*) AS n FROM applications a JOIN jobs j ON j.id = a.job_id "
        "WHERE j.posted_by = ? GROUP BY a.status", (uid,))}
    stats = {"total": sum(counts.values()), "active": counts.get("published", 0),
             "closed": counts.get("closed", 0), "drafts": counts.get("draft", 0) + counts.get("changes_requested", 0),
             "pending": counts.get("pending_review", 0), "applicants": sum(app_counts.values()),
             "shortlisted": app_counts.get("Shortlisted", 0), "interviews": app_counts.get("Interview", 0)}
    recent_apps = applicant_rows(db, uid, limit=6)
    activity = db.execute(
        "SELECT a.action, a.detail, a.created_at, a.job_id FROM job_activity a WHERE a.recruiter_id = ? "
        "ORDER BY a.id DESC LIMIT 8", (uid,)).fetchall()
    jobs = db.execute(
        "SELECT j.*, (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS applicants "
        "FROM jobs j WHERE j.posted_by = ? ORDER BY j.id DESC LIMIT 5", (uid,)).fetchall()
    company = _company(db)
    filled = sum(bool(company.get(k)) for k in ("company_name", "about", "industry", "company_size", "website",
                                                 "company_email", "phone", "location", "address", "logo_file"))
    return render_template("recruiter/dashboard.html", stats=stats, recent_apps=recent_apps, activity=activity,
                           jobs=jobs, company=company, company_pct=filled * 10,
                           pipeline=[(s, app_counts.get(s, 0)) for s in config.EMPLOYER_MANAGED_STATUSES])


# ---------------------------------------------------------------- Page 17: company profile
@bp.route("/profile", methods=["GET", "POST"])
@role_required("recruiter")
def profile():
    db = get_db()
    current = _company(db)
    if request.method == "POST":
        data, errors = validate_company(request.form)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("recruiter/profile.html", company={**current, **request.form.to_dict()},
                                   industries=config.INDUSTRIES, sizes=config.COMPANY_SIZES, setup=False), 400
        db.execute(
            "INSERT INTO recruiter_profiles (user_id, company_name, company_email, industry, designation, "
            "website, location, about, company_size, phone, address) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET company_name=excluded.company_name, "
            "company_email=excluded.company_email, industry=excluded.industry, "
            "designation=excluded.designation, website=excluded.website, location=excluded.location, "
            "about=excluded.about, company_size=excluded.company_size, phone=excluded.phone, "
            "address=excluded.address",
            (g.user["id"], data["company_name"], data["company_email"], data["industry"],
             data["designation"], data["website"], data["location"], data["about"],
             data["company_size"], data["phone"], data["address"]))
        db.commit()
        flash("Company profile saved.", "success")
        return redirect(safe_next(request.form.get("next")) or url_for("recruiter.dashboard"))
    return render_template("recruiter/profile.html", company=current, industries=config.INDUSTRIES,
                           sizes=config.COMPANY_SIZES, setup=bool(request.args.get("setup")))


@bp.route("/profile/logo", methods=["POST"])
@role_required("recruiter")
def upload_logo():
    db = get_db()
    name, error = ps.store_picture(request.files.get("logo"), g.user["id"], kind="logos")
    if error:
        flash(error, "error")
        return redirect(url_for("recruiter.profile"))
    old = _company(db).get("logo_file")
    db.execute("INSERT INTO recruiter_profiles (user_id, logo_file) VALUES (?,?) "
               "ON CONFLICT(user_id) DO UPDATE SET logo_file = excluded.logo_file", (g.user["id"], name))
    db.commit()
    if old:
        ps.delete_upload("logos", old)
    flash("Company logo uploaded.", "success")
    return redirect(url_for("recruiter.profile"))


@bp.route("/profile/logo/remove", methods=["POST"])
@role_required("recruiter")
def remove_logo():
    db = get_db()
    old = _company(db).get("logo_file")
    db.execute("UPDATE recruiter_profiles SET logo_file = '' WHERE user_id = ?", (g.user["id"],))
    db.commit()
    if old:
        ps.delete_upload("logos", old)
    flash("Company logo removed.", "info")
    return redirect(url_for("recruiter.profile"))


# ---------------------------------------------------------------- Page 18: post / edit / preview jobs
@bp.route("/jobs")
@role_required("recruiter")
def manage_jobs():
    db = get_db()
    status = request.args.get("status", "")
    status = "published" if status == "active" else status
    q = request.args.get("q", "").strip()[:80]
    sort = request.args.get("sort", "newest")
    order = {"newest": "j.created_at DESC, j.id DESC", "oldest": "j.created_at ASC, j.id ASC",
             "deadline": "CASE WHEN j.application_deadline = '' THEN 1 ELSE 0 END, j.application_deadline ASC",
             "applicants": "applicants DESC, j.id DESC", "title": "j.title COLLATE NOCASE"}
    sort = sort if sort in order else "newest"
    sql = ("SELECT j.*, (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS applicants, "
           "(SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id AND a.status = 'Applied') AS new_applicants, "
           "(SELECT views FROM job_views v WHERE v.job_id = j.id) AS views FROM jobs j WHERE j.posted_by = ?")
    params = [g.user["id"]]
    if status in config.JOB_STATUSES:
        sql += " AND j.status = ?"
        params.append(status)
    if q:
        sql += " AND (j.title LIKE ? OR j.category LIKE ? OR j.location LIKE ?)"
        params += [f"%{q}%"] * 3
    jobs = db.execute(sql + f" ORDER BY {order[sort]}", params).fetchall()
    counts = {r["status"]: r["n"] for r in db.execute(
        "SELECT status, COUNT(*) AS n FROM jobs WHERE posted_by = ? GROUP BY status", (g.user["id"],))}
    return render_template("recruiter/jobs.html", jobs=jobs, status=status, q=q, counts=counts, sort=sort,
                           labels=config.JOB_STATUS_LABELS, today=datetime.now().strftime("%Y-%m-%d"))


@bp.route("/jobs/new", methods=["GET", "POST"])
@role_required("recruiter")
def new_job():
    db = get_db()
    if request.method == "POST":
        return _handle_job_post(db)
    company = _company(db)
    job = {"company": company.get("company_name", ""), "location": company.get("location", ""),
           "industry": company.get("industry", "")}
    return render_template("recruiter/job_form.html", **_form_context(db, job, False))


@bp.route("/jobs/<int:job_id>/edit", methods=["GET", "POST"])
@role_required("recruiter")
def edit_job(job_id):
    db = get_db()
    job = _own_job(db, job_id)
    if request.method == "POST":
        return _handle_job_post(db, job_id)
    rows = [dict(r) for r in db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY id", (job_id,))]
    if not rows:
        rows = [{"name": s, "importance": "Required", "proficiency": "Intermediate", "min_years": None}
                for s in normalize_skills(job["required_skills"])]
    values = dict(job)
    values["required_skills"] = ", ".join(normalize_skills(job["required_skills"]))
    data, errors = parse_job_form(_FormView(values, rows))
    return render_template("recruiter/job_form.html",
                           **_form_context(db, values, True, job_id, rows, errors + publish_problems(data)))


class _FormView(dict):
    """Lets a stored job be checked with the same rules as a submitted form."""
    def __init__(self, values, rows):
        super().__init__({k: ("" if v is None else str(v)) for k, v in values.items()})
        self._rows = rows

    def getlist(self, key):
        field = {"skill_name": "name", "skill_importance": "importance", "skill_proficiency": "proficiency",
                 "skill_years": "min_years"}.get(key)
        return ["" if r.get(field) is None else str(r.get(field)) for r in self._rows] if field else []


@bp.route("/jobs/<int:job_id>/preview")
@role_required("recruiter")
def preview_job(job_id):
    db = get_db()
    job = _own_job(db, job_id)
    rows = db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY "
                      "CASE importance WHEN 'Required' THEN 0 WHEN 'Preferred' THEN 1 ELSE 2 END, id",
                      (job_id,)).fetchall()
    values = dict(job)
    data, errors = parse_job_form(_FormView(values, [dict(r) for r in rows]))
    return render_template("recruiter/job_preview.html", job=job, skills=rows, company=_company(db),
                           problems=errors + publish_problems(data), labels=config.JOB_STATUS_LABELS,
                           approval=approval_required())


@bp.route("/jobs/<int:job_id>/submit", methods=["POST"])
@role_required("recruiter")
def submit_job(job_id):
    db = get_db()
    job = _own_job(db, job_id)
    if job["status"] not in ("draft", "changes_requested"):
        flash("Only drafts and jobs returned for changes can be submitted.", "info")
        return redirect(url_for("recruiter.manage_jobs"))
    rows = [dict(r) for r in db.execute("SELECT * FROM job_skills WHERE job_id = ?", (job_id,))]
    data, errors = parse_job_form(_FormView(dict(job), rows))
    problems = errors + publish_problems(data)
    if problems:
        for p in problems:
            flash(p, "error")
        return redirect(url_for("recruiter.edit_job", job_id=job_id))
    msg = _submit(db, job_id, data)
    db.commit()
    flash(msg, "success")
    return redirect(url_for("recruiter.manage_jobs"))


@bp.route("/jobs/<int:job_id>/toggle", methods=["POST"])
@role_required("recruiter")
def toggle_job(job_id):
    """Close a published job, or reopen a closed one (it was already approved)."""
    db = get_db()
    job = _own_job(db, job_id)
    if job["status"] == "published":
        db.execute("UPDATE jobs SET status='closed', is_active=0, updated_at=? WHERE id=?", (_now(), job_id))
        log_activity(db, job_id, "closed", job["title"])
        flash("Job closed. It no longer accepts applications.", "info")
    elif job["status"] == "closed":
        db.execute("UPDATE jobs SET status='published', is_active=1, updated_at=? WHERE id=?", (_now(), job_id))
        log_activity(db, job_id, "reopened", job["title"])
        flash("Job re-opened.", "info")
    else:
        flash("Only published or closed jobs can be closed or reopened.", "error")
    db.commit()
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.manage_jobs"))


@bp.route("/jobs/<int:job_id>/delete", methods=["POST"])
@role_required("recruiter")
def delete_job(job_id):
    db = get_db()
    job = _own_job(db, job_id)
    log_activity(db, job_id, "deleted", job["title"])
    db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    db.commit()
    flash("Draft deleted." if job["status"] == "draft" else "Job and its applications deleted.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.manage_jobs"))


# ---------------------------------------------------------------- Page 20: applicants management
def applicant_rows(db, recruiter_id, job_id=None, statuses=None, q="", limit=None):
    """Compact list for the dashboard (newest first)."""
    rows, _, _ = rsvc.applicants(db, recruiter_id, {"job": job_id, "q": q, "sort": "newest", "page": 1},
                                 statuses, per_page=limit or 10_000)
    return rows


def _applicant_page(title, statuses=None, job=None, mode="all"):
    db = get_db()
    f = rsvc.parse_filters(request.args)
    if job:
        f["job"] = job["id"]
    people, total, pages = rsvc.applicants(db, g.user["id"], f, statuses)
    my_jobs = db.execute("SELECT id, title FROM jobs WHERE posted_by = ? ORDER BY title", (g.user["id"],)).fetchall()
    skill_options = [r["name"] for r in db.execute(
        "SELECT DISTINCT s.name FROM user_skills s JOIN applications a ON a.user_id = s.user_id "
        "JOIN jobs j ON j.id = a.job_id WHERE j.posted_by = ? ORDER BY s.name", (g.user["id"],))]
    counts = {r["status"]: r["n"] for r in db.execute(
        "SELECT a.status, COUNT(*) AS n FROM applications a JOIN jobs j ON j.id = a.job_id WHERE j.posted_by = ? "
        + ("AND a.job_id = ? " if job else "") + "GROUP BY a.status", [g.user["id"]] + ([job["id"]] if job else []))}
    args = request.args.to_dict()
    args.pop("page", None)
    return render_template("recruiter/applicants.html", people=people, total=total, pages=pages, page=f["page"],
                           f=f, page_title=title, job=job, mode=mode, my_jobs=my_jobs, skill_options=skill_options,
                           counts=counts, sorts=rsvc.APPLICANT_SORTS, statuses=config.EMPLOYER_MANAGED_STATUSES,
                           page_args=args)


@bp.route("/applicants")
@role_required("recruiter")
def all_applicants():
    return _applicant_page("Applicants")


@bp.route("/jobs/<int:job_id>/applicants")
@role_required("recruiter")
def applicants(job_id):
    job = _own_job(get_db(), job_id)
    return _applicant_page(f"Applicants for {job['title']}", job=job)


@bp.route("/shortlisted")
@role_required("recruiter")
def shortlisted():
    return _applicant_page("Shortlisted Candidates", statuses=["Shortlisted"], mode="shortlist")


def _own_application(db, application_id):
    row = db.execute(
        "SELECT a.id, a.job_id, a.user_id, a.status AS old_status, j.title FROM applications a "
        "JOIN jobs j ON j.id = a.job_id WHERE a.id = ? AND j.posted_by = ?",
        (application_id, g.user["id"])).fetchone()
    if row is None:
        abort(404)
    return row


def _change_status(db, row, status, note="Updated by recruiter."):
    db.execute("UPDATE applications SET status = ?, updated_at = ? WHERE id = ?", (status, _now(), row["id"]))
    if status != row["old_status"]:
        cts.log_history(db, row["user_id"], "internal", row["id"], status, note, "recruiter")
        ns.notify_application_status(db, row["user_id"], row["job_id"], row["title"], status,
                                     source="internal", ref_id=row["id"])


@bp.route("/applications/<int:application_id>/status", methods=["POST"])
@role_required("recruiter")
def set_status(application_id):
    db = get_db()
    row = _own_application(db, application_id)
    status = request.form.get("status")
    if status not in config.EMPLOYER_MANAGED_STATUSES:
        abort(400)
    _change_status(db, row, status)
    db.commit()
    flash({"Shortlisted": "Candidate shortlisted.", "Rejected": "Application rejected. The candidate was notified."}
          .get(status, f"Status updated to {status}."), "success" if status != "Rejected" else "info")
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.candidate", application_id=application_id))


@bp.route("/applications/<int:application_id>/notes", methods=["POST"])
@role_required("recruiter")
def add_note(application_id):
    db = get_db()
    _own_application(db, application_id)
    note = request.form.get("note", "").strip()
    if not 2 <= len(note) <= 2000:
        flash("A note must be 2-2000 characters.", "error")
    else:
        db.execute("INSERT INTO application_notes (application_id, recruiter_id, note, created_at) VALUES (?,?,?,?)",
                   (application_id, g.user["id"], note, _now()))
        db.commit()
        flash("Note saved. Only recruiters can see it.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.candidate", application_id=application_id) + "#notes")


@bp.route("/notes/<int:note_id>/delete", methods=["POST"])
@role_required("recruiter")
def delete_note(note_id):
    db = get_db()
    row = db.execute("SELECT n.application_id FROM application_notes n JOIN applications a ON a.id = n.application_id "
                     "JOIN jobs j ON j.id = a.job_id WHERE n.id = ? AND j.posted_by = ?", (note_id, g.user["id"])).fetchone()
    if row is None:
        abort(404)
    db.execute("DELETE FROM application_notes WHERE id = ?", (note_id,))
    db.commit()
    flash("Note deleted.", "info")
    return redirect(url_for("recruiter.candidate", application_id=row["application_id"]) + "#notes")


# ---------------------------------------------------------------- Page 21: candidate profile view
@bp.route("/applications/<int:application_id>")
@role_required("recruiter")
def candidate(application_id):
    db = get_db()
    app_row = rsvc.own_application(db, g.user["id"], application_id)
    if app_row is None:
        abort(404)
    profile = rsvc.candidate_profile(db, app_row)
    match = rsvc.match_for_application(db, application_id, app_row["user_id"], rsvc.job_for_match(db, app_row["job_id"]))
    db.commit()
    job_skills = db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY "
                            "CASE importance WHEN 'Required' THEN 0 WHEN 'Preferred' THEN 1 ELSE 2 END, id",
                            (app_row["job_id"],)).fetchall()
    have = {s["name"]: s for s in profile["skills"]}
    history = db.execute("SELECT * FROM application_history WHERE source = 'internal' AND ref_id = ? ORDER BY id DESC",
                         (application_id,)).fetchall()
    interviews = db.execute("SELECT * FROM interviews WHERE application_id = ? ORDER BY scheduled_at DESC",
                            (application_id,)).fetchall()
    others = db.execute("SELECT a.id, j.title, a.status FROM applications a JOIN jobs j ON j.id = a.job_id "
                        "WHERE a.user_id = ? AND j.posted_by = ? AND a.id != ?",
                        (app_row["user_id"], g.user["id"], application_id)).fetchall()
    return render_template("recruiter/candidate.html", app=app_row, c=profile, match=match,
                           label=rsvc.match_label(match["score"]), job_skills=job_skills, have=have,
                           history=history, interviews=interviews, notes=rsvc.notes_for(db, application_id),
                           others=others, statuses=config.EMPLOYER_MANAGED_STATUSES)


@bp.route("/applications/<int:application_id>/resume")
@role_required("recruiter")
def applicant_resume(application_id):
    """Only for people who applied to one of this recruiter's jobs, and only if they share their resume."""
    from blueprints.profile import send_resume
    row = get_db().execute(
        "SELECT p.resume_file, p.resume_name, p.share_resume FROM applications a JOIN jobs j ON j.id = a.job_id "
        "JOIN profiles p ON p.user_id = a.user_id WHERE a.id = ? AND j.posted_by = ?",
        (application_id, g.user["id"])).fetchone()
    if row is None or not row["resume_file"] or not row["share_resume"]:
        abort(404)
    return send_resume(row, inline=request.args.get("view") == "1" and row["resume_file"].endswith((".pdf", ".txt")))


@bp.route("/applications/<int:application_id>/picture")
@role_required("recruiter")
def applicant_picture(application_id):
    row = get_db().execute(
        "SELECT p.picture, p.share_picture FROM applications a JOIN jobs j ON j.id = a.job_id "
        "JOIN profiles p ON p.user_id = a.user_id WHERE a.id = ? AND j.posted_by = ?",
        (application_id, g.user["id"])).fetchone()
    if row is None or not row["picture"] or not row["share_picture"]:
        abort(404)
    path = ps.upload_dir("avatars") / row["picture"]
    if not path.is_file():
        abort(404)
    resp = send_file(path, mimetype=config.PICTURE_TYPES[row["picture"].rsplit(".", 1)[-1]], max_age=600)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


# ---------------------------------------------------------------- Page 22: interview management
def _own_interview(db, interview_id):
    row = db.execute(
        "SELECT i.*, a.user_id, a.job_id, a.status AS app_status, u.name, u.email, j.title AS job_title "
        "FROM interviews i JOIN applications a ON a.id = i.application_id JOIN users u ON u.id = a.user_id "
        "JOIN jobs j ON j.id = a.job_id WHERE i.id = ? AND i.recruiter_id = ? AND j.posted_by = ?",
        (interview_id, g.user["id"], g.user["id"])).fetchone()
    if row is None:
        abort(404)
    return row


def _notify_interview(db, iv, what):
    """In-app notification (and e-mail through the mailer) to the candidate about an interview."""
    import settings_service as ss
    if not ss.get(db, "notify_interviews"):
        return
    when = datetime.strptime(iv["scheduled_at"], "%Y-%m-%d %H:%M").strftime("%a %d %b %Y at %H:%M")
    titles = {"scheduled": f"Interview scheduled: {iv['job_title']}", "updated": f"Interview updated: {iv['job_title']}",
              "cancelled": f"Interview cancelled: {iv['job_title']}", "reminder": f"Interview reminder: {iv['job_title']}"}
    body = (f"{iv['interview_type']} interview on {when} ({iv['duration_min']} min). "
            + ("" if what == "cancelled" else f"Details: {iv['location']}. ") + (iv["message"] or ""))
    ns.create_notification(db, iv["user_id"], "application_status", titles[what], body.strip(),
                           f"/seeker/applications/internal/{iv['application_id']}", f"iv:{iv['id']}:{what}:{_now()}")
    try:
        from mailer import send_mail
        send_mail(iv["email"], titles[what] + " - JobNexa AI", f"Hello {iv['name']},\n\n{body}\n\nJobNexa AI")
    except Exception:          # e-mail is best effort; the in-app notification is the record
        current_app.logger.exception("interview e-mail failed")
    db.execute("UPDATE interviews SET notified_at = ? WHERE id = ?", (_now(), iv["id"]))


@bp.route("/interviews")
@role_required("recruiter")
def interviews():
    db = get_db()
    view = request.args.get("view", "upcoming")
    view = view if view in ("upcoming", "overdue", "Completed", "Cancelled", "all") else "upcoming"
    q = request.args.get("q", "").strip()[:80]
    rows = rsvc.interviews_for(db, g.user["id"], view, q)
    counts = {}
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    for r in db.execute("SELECT status, scheduled_at FROM interviews WHERE recruiter_id = ?", (g.user["id"],)):
        k = r["status"] if r["status"] != "Scheduled" else ("overdue" if r["scheduled_at"] < stamp else "upcoming")
        counts[k] = counts.get(k, 0) + 1
    days = {}
    for r in rows:
        days.setdefault(r["scheduled_at"][:10], []).append(r)
    waiting = rsvc.applicants(db, g.user["id"], {"sort": "match", "page": 1}, ["Shortlisted", "Interview"], per_page=200)[0]
    waiting = [p for p in waiting if not p["next_interview"]][:8]
    return render_template("recruiter/interviews.html", days=days, view=view, q=q, counts=counts,
                           total=sum(counts.values()), waiting=waiting, today=datetime.now().strftime("%Y-%m-%d"))


@bp.route("/interviews/new", methods=["GET", "POST"])
@role_required("recruiter")
def new_interview():
    db = get_db()
    application_id = request.values.get("application", type=int)
    app_row = rsvc.own_application(db, g.user["id"], application_id) if application_id else None
    if app_row is None:
        flash("Choose a candidate to schedule an interview with.", "info")
        return redirect(url_for("recruiter.shortlisted"))
    cand = db.execute("SELECT name FROM users WHERE id = ?", (app_row["user_id"],)).fetchone()
    if request.method == "POST":
        data, errors = rsvc.validate_interview(request.form)
        clash = [] if errors else rsvc.conflicts(db, g.user["id"], data["scheduled_at"], data["duration_min"])
        if clash and not request.form.get("allow_overlap"):
            errors.append("This time overlaps with your interview with " + ", ".join(c["name"] for c in clash) +
                          ". Pick another time or tick “Schedule anyway”.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("recruiter/interview_form.html", iv=request.form, app=app_row, cand=cand,
                                   editing=False, show_overlap=bool(clash)), 400
        cur = db.execute(
            "INSERT INTO interviews (application_id, recruiter_id, scheduled_at, duration_min, interview_type, location, "
            "status, notes, message, created_at, updated_at) VALUES (?,?,?,?,?,?, 'Scheduled', ?,?,?,?)",
            (application_id, g.user["id"], data["scheduled_at"], data["duration_min"], data["interview_type"],
             data["location"], data["notes"], data["message"], _now(), _now()))
        row = _own_application(db, application_id)
        if row["old_status"] != "Interview":
            _change_status(db, row, "Interview", f"Interview scheduled for {data['scheduled_at']}.")
        rsvc.sync_application_interview(db, application_id)
        if request.form.get("notify", "1") == "1":
            _notify_interview(db, _own_interview(db, cur.lastrowid), "scheduled")
        db.commit()
        flash(f"Interview with {cand['name']} scheduled for {data['scheduled_at'].replace(' ', ' at ')}.", "success")
        return redirect(safe_next(request.form.get("next")) or url_for("recruiter.interviews"))
    defaults = {"date": (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d"), "time": "10:00",
                "interview_type": "Online", "duration_min": "30"}
    return render_template("recruiter/interview_form.html", iv=defaults, app=app_row, cand=cand, editing=False,
                           show_overlap=False)


@bp.route("/interviews/<int:interview_id>/edit", methods=["GET", "POST"])
@role_required("recruiter")
def edit_interview(interview_id):
    db = get_db()
    iv = _own_interview(db, interview_id)
    app_row = rsvc.own_application(db, g.user["id"], iv["application_id"])
    cand = {"name": iv["name"]}
    if request.method == "POST":
        data, errors = rsvc.validate_interview(request.form, existing_id=interview_id)
        clash = [] if errors else rsvc.conflicts(db, g.user["id"], data["scheduled_at"], data["duration_min"], interview_id)
        if clash and not request.form.get("allow_overlap"):
            errors.append("This time overlaps with your interview with " + ", ".join(c["name"] for c in clash) + ".")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("recruiter/interview_form.html", iv={**dict(iv), **request.form.to_dict()},
                                   app=app_row, cand=cand, editing=True, interview_id=interview_id,
                                   show_overlap=bool(clash)), 400
        moved = data["scheduled_at"] != iv["scheduled_at"] or data["location"] != iv["location"] \
            or data["interview_type"] != iv["interview_type"]
        db.execute("UPDATE interviews SET scheduled_at=?, duration_min=?, interview_type=?, location=?, notes=?, "
                   "message=?, status=CASE WHEN status='Cancelled' THEN 'Scheduled' ELSE status END, updated_at=? WHERE id=?",
                   (data["scheduled_at"], data["duration_min"], data["interview_type"], data["location"], data["notes"],
                    data["message"], _now(), interview_id))
        rsvc.sync_application_interview(db, iv["application_id"])
        if moved and request.form.get("notify", "1") == "1":
            _notify_interview(db, _own_interview(db, interview_id), "updated")
        db.commit()
        flash("Interview updated." + (" The candidate was notified." if moved and request.form.get("notify", "1") == "1" else ""), "success")
        return redirect(safe_next(request.form.get("next")) or url_for("recruiter.interviews"))
    values = dict(iv)
    values["date"], values["time"] = iv["scheduled_at"][:10], iv["scheduled_at"][11:16]
    return render_template("recruiter/interview_form.html", iv=values, app=app_row, cand=cand, editing=True,
                           interview_id=interview_id, show_overlap=False)


@bp.route("/interviews/<int:interview_id>/cancel", methods=["POST"])
@role_required("recruiter")
def cancel_interview(interview_id):
    db = get_db()
    iv = _own_interview(db, interview_id)
    if iv["status"] != "Scheduled":
        flash("Only scheduled interviews can be cancelled.", "error")
    else:
        reason = request.form.get("reason", "").strip()[:300]
        db.execute("UPDATE interviews SET status='Cancelled', message=?, updated_at=? WHERE id=?",
                   (reason or iv["message"], _now(), interview_id))
        rsvc.sync_application_interview(db, iv["application_id"])
        _notify_interview(db, _own_interview(db, interview_id), "cancelled")
        db.commit()
        flash("Interview cancelled and the candidate was notified.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.interviews"))


@bp.route("/interviews/<int:interview_id>/complete", methods=["POST"])
@role_required("recruiter")
def complete_interview(interview_id):
    db = get_db()
    iv = _own_interview(db, interview_id)
    notes = request.form.get("notes", "").strip()[:2000]
    db.execute("UPDATE interviews SET status='Completed', notes=CASE WHEN ? != '' THEN ? ELSE notes END, updated_at=? "
               "WHERE id=?", (notes, notes, _now(), interview_id))
    rsvc.sync_application_interview(db, iv["application_id"])
    outcome = request.form.get("outcome", "")
    if outcome in ("Offered", "Rejected", "Shortlisted"):
        _change_status(db, _own_application(db, iv["application_id"]), outcome, "Decision after interview.")
    db.commit()
    flash("Interview marked as completed." + (f" Application set to {outcome}." if outcome in ("Offered", "Rejected", "Shortlisted") else ""), "success")
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.interviews", view="Completed"))


@bp.route("/interviews/<int:interview_id>/notes", methods=["POST"])
@role_required("recruiter")
def interview_notes(interview_id):
    db = get_db()
    _own_interview(db, interview_id)
    db.execute("UPDATE interviews SET notes=?, updated_at=? WHERE id=?",
               (request.form.get("notes", "").strip()[:2000], _now(), interview_id))
    db.commit()
    flash("Interview notes saved.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.interviews"))


@bp.route("/interviews/<int:interview_id>/notify", methods=["POST"])
@role_required("recruiter")
def notify_interview(interview_id):
    db = get_db()
    iv = _own_interview(db, interview_id)
    if iv["status"] != "Scheduled":
        flash("Only scheduled interviews can be sent to the candidate.", "error")
    else:
        _notify_interview(db, iv, "reminder")
        db.commit()
        flash(f"Interview details sent to {iv['name']}.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("recruiter.interviews"))


# ---------------------------------------------------------------- notifications
def _interview_reminders(db):
    soon = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    for r in db.execute(
            "SELECT i.id, i.scheduled_at, u.name, j.title FROM interviews i JOIN applications a ON a.id = i.application_id "
            "JOIN jobs j ON j.id = a.job_id JOIN users u ON u.id = a.user_id WHERE i.recruiter_id = ? "
            "AND i.status = 'Scheduled' AND i.scheduled_at BETWEEN ? AND ?", (g.user["id"], now, soon)):
        ns.create_notification(db, g.user["id"], "interview_reminder", f"Interview soon: {r['name']}",
                               f"{r['title']} on {r['scheduled_at']}.", "/recruiter/interviews",
                               f"int:{r['id']}:{r['scheduled_at']}")


@bp.route("/notifications")
@role_required("recruiter")
def notifications():
    db = get_db()
    _interview_reminders(db)
    db.commit()
    unread_only = request.args.get("filter") == "unread"
    return render_template("recruiter/notifications.html",
                           notifications=ns.list_notifications(db, g.user["id"], unread_only=unread_only),
                           unread_only=unread_only, unread_total=ns.unread_count(db, g.user["id"]))


@bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
@role_required("recruiter")
def read_notification(notif_id):
    db = get_db()
    db.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (notif_id, g.user["id"]))
    db.commit()
    return redirect(url_for("recruiter.notifications"))


@bp.route("/notifications/read-all", methods=["POST"])
@role_required("recruiter")
def read_all_notifications():
    db = get_db()
    db.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (g.user["id"],))
    db.commit()
    flash("All notifications marked as read.", "info")
    return redirect(url_for("recruiter.notifications"))


@bp.route("/notifications/<int:notif_id>/delete", methods=["POST"])
@role_required("recruiter")
def delete_notification(notif_id):
    db = get_db()
    db.execute("DELETE FROM notifications WHERE id = ? AND user_id = ?", (notif_id, g.user["id"]))
    db.commit()
    flash("Notification deleted.", "info")
    return redirect(url_for("recruiter.notifications"))


# ---------------------------------------------------------------- settings
@bp.route("/settings", methods=["GET", "POST"])
@role_required("recruiter")
def settings():
    db = get_db()
    types = config.RECRUITER_NOTIFICATION_TYPES
    if request.method == "POST":
        section = request.form.get("section")
        if section == "account":
            name = request.form.get("name", "").strip()
            phone = request.form.get("phone", "").strip()
            errors = []
            if not 2 <= len(name) <= 80:
                errors.append("Name must be 2-80 characters.")
            if phone and not PHONE_RE.match(phone):
                errors.append("Enter a valid phone number, e.g. +92 300 1234567.")
            if errors:
                for e in errors:
                    flash(e, "error")
            else:
                db.execute("UPDATE users SET name = ?, phone = ? WHERE id = ?", (name, phone, g.user["id"]))
                db.commit()
                flash("Account details saved.", "success")
        elif section == "password":
            current, new, confirm = (request.form.get(k, "") for k in ("current_password", "new_password", "confirm"))
            if not check_password_hash(g.user["password_hash"], current):
                flash("Your current password is not correct.", "error")
            elif new != confirm:
                flash("The new passwords do not match.", "error")
            elif password_problems(new):
                for e in password_problems(new):
                    flash(e, "error")
            else:
                db.execute("UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                           (generate_password_hash(new), g.user["id"]))
                db.commit()
                from flask import session
                session["sv"] = g.user["session_version"] + 1     # stay signed in here, sign out other devices
                flash("Password changed.", "success")
        elif section == "notifications":
            ns.save_preferences(db, g.user["id"], [k[5:] for k in request.form if k.startswith("pref_")], types)
            db.commit()
            flash("Notification settings saved.", "success")
        return redirect(url_for("recruiter.settings"))
    rp = db.execute("SELECT company_public FROM recruiter_profiles WHERE user_id = ?", (g.user["id"],)).fetchone()
    return render_template("recruiter/settings.html", prefs=ns.get_preferences(db, g.user["id"], types), types=types,
                           company_public=rp["company_public"] if rp else 1)
