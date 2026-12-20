"""Admin area: Page 23 dashboard, Page 24 users, Page 25 jobs (approval, reports, moderation), recruiter
verification, contact messages and Page 29 admin settings. Learning resources, AI management and reports
are in admin_tools.py.

Passwords are never shown: the database only holds a one-way hash and no admin page reads it.
"""
from datetime import datetime, timedelta

from flask import current_app, Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import config
import notification_service as ns
import settings_service as ss
from blueprints.auth import EMAIL_RE, PHONE_RE, password_problems, role_required, safe_next
from db import get_db
from profile_service import remove_all_uploads

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today():
    return datetime.now().strftime("%Y-%m-%d")


# ---------------------------------------------------------------- chart data from real records
def series(db, sql_date_expr, table, where="1=1", params=(), period="30d"):
    """Counts per day (last 30 days) or per month (last 12 months), with zero-filled gaps."""
    now = datetime.now()
    if period == "12m":
        keys = []
        y, m = now.year, now.month
        for _ in range(12):
            keys.append(f"{y:04d}-{m:02d}")
            m -= 1
            if m == 0:
                y, m = y - 1, 12
        keys.reverse()
        expr, labels = f"substr({sql_date_expr}, 1, 7)", [datetime.strptime(k, "%Y-%m").strftime("%b %Y") for k in keys]
    else:
        keys = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(29, -1, -1)]
        expr, labels = f"substr({sql_date_expr}, 1, 10)", [datetime.strptime(k, "%Y-%m-%d").strftime("%d %b") for k in keys]
    counts = {r[0]: r[1] for r in db.execute(
        f"SELECT {expr} AS k, COUNT(*) FROM {table} WHERE {where} AND {expr} >= ? GROUP BY k", (*params, keys[0]))}
    return labels, [counts.get(k, 0) for k in keys]


# ---------------------------------------------------------------- Page 23: dashboard
@bp.route("/dashboard")
@role_required("admin")
def dashboard():
    db = get_db()
    one = lambda sql, *a: db.execute(sql, a).fetchone()[0]
    stats = {
        "users": one("SELECT COUNT(*) FROM users"),
        "seekers": one("SELECT COUNT(*) FROM users WHERE role='seeker'"),
        "recruiters": one("SELECT COUNT(*) FROM users WHERE role='recruiter'"),
        "admins": one("SELECT COUNT(*) FROM users WHERE role='admin'"),
        "suspended": one("SELECT COUNT(*) FROM users WHERE is_active=0"),
        "jobs": one("SELECT COUNT(*) FROM jobs"),
        "active_jobs": one("SELECT COUNT(*) FROM jobs WHERE is_active=1"),
        "pending": one("SELECT COUNT(*) FROM jobs WHERE status='pending_review'"),
        "applications": one("SELECT COUNT(*) FROM applications"),
        "reported": one("SELECT COUNT(DISTINCT job_id) FROM job_reports WHERE status='Open'"),
        "reports_open": one("SELECT COUNT(*) FROM job_reports WHERE status='Open'"),
        "recruiters_pending": one("SELECT COUNT(*) FROM recruiter_profiles rp JOIN users u ON u.id = rp.user_id "
                                  "WHERE rp.verification_status='pending'"),
        "resources": one("SELECT COUNT(*) FROM learning_resources WHERE is_active=1"),
        "messages": one("SELECT COUNT(*) FROM messages"),
        "unread": one("SELECT COUNT(*) FROM messages WHERE status='New'"),
        "searches": one("SELECT COUNT(*) FROM search_logs"),
        "expired": one("SELECT COUNT(*) FROM jobs WHERE status='published' AND application_deadline != '' AND application_deadline < ?", _today()),
    }
    period = request.args.get("period", "30d") if request.args.get("period") in ("30d", "12m") else "30d"
    labels, seekers = series(db, "created_at", "users", "role='seeker'", period=period)
    _, recruiters = series(db, "created_at", "users", "role='recruiter'", period=period)
    _, posted = series(db, "created_at", "jobs", period=period)
    _, apps = series(db, "applied_at", "applications", period=period)
    charts = {
        "registrations": {"type": "line", "labels": labels, "unit": "sign-ups",
                          "series": [{"name": "Job seekers", "values": seekers}, {"name": "Recruiters", "values": recruiters}]},
        "postings": {"type": "bar", "labels": labels, "unit": "jobs", "series": [{"name": "Jobs posted", "values": posted}]},
        "applications": {"type": "line", "labels": labels, "unit": "applications",
                         "series": [{"name": "Applications", "values": apps}]},
        "categories": {"type": "hbar", "unit": "active jobs",
                       "labels": [], "series": [{"name": "Active jobs", "values": []}]},
    }
    for r in db.execute("SELECT category, COUNT(*) AS n FROM jobs WHERE is_active=1 GROUP BY category ORDER BY n DESC"):
        charts["categories"]["labels"].append(r["category"])
        charts["categories"]["series"][0]["values"].append(r["n"])
    top_searches = db.execute(
        "SELECT lower(query) AS term, COUNT(*) AS n, MAX(created_at) AS last FROM search_logs WHERE query != '' "
        "GROUP BY lower(query) ORDER BY n DESC, last DESC LIMIT 6").fetchall()
    top_viewed = db.execute("SELECT j.id, j.title, j.company, v.views FROM job_views v JOIN jobs j ON j.id = v.job_id "
                            "ORDER BY v.views DESC LIMIT 6").fetchall()
    return render_template("admin/dashboard.html", stats=stats, charts=charts, period=period,
                           top_searches=top_searches, top_viewed=top_viewed)


# ---------------------------------------------------------------- Page 24: users
@bp.route("/users")
@role_required("admin")
def users():
    db = get_db()
    q, role, status = request.args.get("q", "").strip()[:80], request.args.get("role", ""), request.args.get("status", "")
    sql, params = "SELECT id, name, email, role, is_active, created_at, suspended_reason FROM users WHERE 1=1", []
    if q:
        sql += " AND (name LIKE ? OR email LIKE ? OR CAST(id AS TEXT) = ?)"
        params += [f"%{q}%", f"%{q}%", q]
    if role in config.ROLES:
        sql += " AND role = ?"
        params.append(role)
    if status in ("active", "suspended"):
        sql += " AND is_active = ?"
        params.append(1 if status == "active" else 0)
    sort = request.args.get("sort", "newest")
    sql += {"oldest": " ORDER BY id", "name": " ORDER BY name COLLATE NOCASE"}.get(sort, " ORDER BY id DESC")
    rows = db.execute(sql, params).fetchall()
    counts = {r["role"]: r["n"] for r in db.execute("SELECT role, COUNT(*) AS n FROM users GROUP BY role")}
    return render_template("admin/users.html", users=rows, q=q, role=role, status=status, sort=sort, counts=counts)


def _user(db, user_id):
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        abort(404)
    return user


@bp.route("/users/<int:user_id>")
@role_required("admin")
def view_user(user_id):
    db = get_db()
    user = _user(db, user_id)
    info = {}
    if user["role"] == "seeker":
        import profile_service as ps
        profile = ps.ensure_profile(db, user_id)
        info = {"profile": profile, "completion": ps.completion(db, user, profile)["total"],
                "skills": db.execute("SELECT COUNT(*) FROM user_skills WHERE user_id = ?", (user_id,)).fetchone()[0],
                "applications": db.execute("SELECT COUNT(*) FROM applications WHERE user_id = ?", (user_id,)).fetchone()[0],
                "saved": db.execute("SELECT COUNT(*) FROM saved_jobs WHERE user_id = ?", (user_id,)).fetchone()[0],
                "last_rec": db.execute("SELECT generated_at FROM rec_runs WHERE user_id = ?", (user_id,)).fetchone()}
        db.commit()
    elif user["role"] == "recruiter":
        info = {"company": db.execute("SELECT * FROM recruiter_profiles WHERE user_id = ?", (user_id,)).fetchone(),
                "jobs": db.execute("SELECT status, COUNT(*) AS n FROM jobs WHERE posted_by = ? GROUP BY status", (user_id,)).fetchall(),
                "applicants": db.execute("SELECT COUNT(*) FROM applications a JOIN jobs j ON j.id = a.job_id WHERE j.posted_by = ?",
                                         (user_id,)).fetchone()[0]}
    reports = db.execute("SELECT COUNT(*) FROM job_reports WHERE user_id = ?", (user_id,)).fetchone()[0]
    return render_template("admin/user_view.html", user=user, info=info, reports=reports,
                           seeker_types=config.SEEKER_TYPES, can_delete=_delete_problem(db, user) is None,
                           delete_problem=_delete_problem(db, user))


@bp.route("/users/<int:user_id>/edit", methods=["POST"])
@role_required("admin")
def edit_user(user_id):
    """Only name, e-mail, phone and seeker type can be changed. Never the password or the role."""
    db = get_db()
    user = _user(db, user_id)
    name, email, phone = (request.form.get(k, "").strip() for k in ("name", "email", "phone"))
    email = email.lower()
    errors = []
    if not 2 <= len(name) <= 80:
        errors.append("Name must be 2-80 characters.")
    if not EMAIL_RE.match(email):
        errors.append("Enter a valid e-mail address.")
    elif db.execute("SELECT 1 FROM users WHERE email = ? AND id != ?", (email, user_id)).fetchone():
        errors.append("Another account already uses that e-mail.")
    if phone and not PHONE_RE.match(phone):
        errors.append("Enter a valid phone number.")
    seeker_type = request.form.get("seeker_type", user["seeker_type"])
    if user["role"] == "seeker" and seeker_type not in config.SEEKER_TYPES:
        errors.append("Choose a valid seeker type.")
    if errors:
        for e in errors:
            flash(e, "error")
    else:
        db.execute("UPDATE users SET name=?, email=?, phone=?, seeker_type=? WHERE id=?",
                   (name, email, phone, seeker_type if user["role"] == "seeker" else user["seeker_type"], user_id))
        ss.log_change(db, "accounts", f"user:{user_id}", f"{user['name']} <{user['email']}>", f"{name} <{email}>",
                      "Account details edited by admin", g.user["id"], bump=False)
        db.commit()
        flash("Account details saved.", "success")
    return redirect(url_for("admin.view_user", user_id=user_id))


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_user(user_id):
    """Suspend (with a reason the user sees when they try to sign in) or reactivate an account."""
    db = get_db()
    if user_id == g.user["id"]:
        flash("You cannot suspend your own account.", "error")
        return redirect(safe_next(request.form.get("next")) or url_for("admin.users"))
    user = _user(db, user_id)
    if user["is_active"]:
        reason = request.form.get("reason", "").strip()[:200] or "Suspended by an administrator."
        db.execute("UPDATE users SET is_active = 0, suspended_reason = ?, suspended_at = ?, "
                   "session_version = session_version + 1 WHERE id = ?", (reason, _now(), user_id))
        msg = f"{user['name']} suspended. They are signed out and cannot sign in until reactivated."
    else:
        db.execute("UPDATE users SET is_active = 1, suspended_reason = '', suspended_at = '' WHERE id = ?", (user_id,))
        msg = f"{user['name']} reactivated."
    ss.log_change(db, "accounts", f"user:{user_id}", "active" if user["is_active"] else "suspended",
                  "suspended" if user["is_active"] else "active", request.form.get("reason", ""), g.user["id"], bump=False)
    db.commit()
    flash(msg, "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.users"))


def _delete_problem(db, user):
    """Deletion policy: never yourself, never another admin, and recruiters with live jobs must close them first."""
    if g.get("user") is not None and user["id"] == g.user["id"]:
        return "You cannot delete your own account."
    if user["role"] == "admin":
        return "Admin accounts cannot be deleted here. Suspend the account instead."
    if user["role"] == "recruiter" and db.execute(
            "SELECT 1 FROM jobs WHERE posted_by = ? AND status IN ('published', 'pending_review')", (user["id"],)).fetchone():
        return "This recruiter has active or pending jobs. Close or remove them first, or suspend the account."
    return None


@bp.route("/users/<int:user_id>/delete", methods=["POST"])
@role_required("admin")
def delete_user(user_id):
    db = get_db()
    user = _user(db, user_id)
    problem = _delete_problem(db, user)
    if problem:
        flash(problem, "error")
        return redirect(safe_next(request.form.get("next")) or url_for("admin.users"))
    remove_all_uploads(db, user_id)
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    ss.log_change(db, "accounts", f"user:{user_id}", f"{user['name']} ({user['role']})", "deleted",
                  "Account deleted by admin", g.user["id"], bump=False)
    db.commit()
    flash(f"User {user['name']} deleted (their profile, jobs and applications were removed).", "info")
    return redirect(url_for("admin.users"))


# ---------------------------------------------------------------- recruiter verification ("Approve Recruiters")
@bp.route("/recruiters")
@role_required("admin")
def recruiters():
    db = get_db()
    status = request.args.get("status", "pending")
    status = status if status in ("pending", "approved", "rejected", "all") else "pending"
    sql = ("SELECT u.id, u.name, u.email, u.created_at, u.is_active, rp.*, "
           "(SELECT COUNT(*) FROM jobs j WHERE j.posted_by = u.id) AS jobs FROM users u "
           "JOIN recruiter_profiles rp ON rp.user_id = u.id WHERE u.role = 'recruiter'")
    rows = db.execute(sql + ("" if status == "all" else " AND rp.verification_status = ?") + " ORDER BY u.id DESC",
                      () if status == "all" else (status,)).fetchall()
    counts = {r["verification_status"]: r["n"] for r in db.execute(
        "SELECT verification_status, COUNT(*) AS n FROM recruiter_profiles GROUP BY verification_status")}
    return render_template("admin/recruiters.html", recruiters=rows, status=status, counts=counts)


@bp.route("/recruiters/<int:user_id>/verify", methods=["POST"])
@role_required("admin")
def verify_recruiter(user_id):
    db = get_db()
    row = db.execute("SELECT rp.*, u.name FROM recruiter_profiles rp JOIN users u ON u.id = rp.user_id WHERE rp.user_id = ?",
                     (user_id,)).fetchone()
    if row is None:
        abort(404)
    decision = request.form.get("decision")
    note = request.form.get("note", "").strip()[:300]
    if decision not in ("approved", "rejected", "pending"):
        abort(400)
    if decision == "rejected" and len(note) < 5:
        flash("Tell the recruiter why (at least 5 characters).", "error")
        return redirect(url_for("admin.recruiters", status=row["verification_status"]))
    db.execute("UPDATE recruiter_profiles SET verification_status = ?, verification_note = ?, verified_at = ? WHERE user_id = ?",
               (decision, note, _now() if decision == "approved" else "", user_id))
    title = {"approved": "Your company is verified", "rejected": "Company verification not approved",
             "pending": "Company verification reopened"}[decision]
    body = {"approved": "Your jobs now show a Verified badge.",
            "rejected": f"Reason: {note}. Update your company profile and contact support to try again.",
            "pending": "An admin will review your company again."}[decision]
    ns.create_notification(db, user_id, "job_review", title, body, "/recruiter/profile", f"verify:{user_id}:{_now()}")
    ss.log_change(db, "accounts", f"recruiter:{user_id}", row["verification_status"], decision, note, g.user["id"], bump=False)
    db.commit()
    flash(f"{row['company_name'] or row['name']}: {decision}.", "success" if decision == "approved" else "info")
    return redirect(url_for("admin.recruiters", status=request.form.get("back", "pending")))


# ---------------------------------------------------------------- Page 25: jobs
@bp.route("/jobs")
@role_required("admin")
def jobs():
    db = get_db()
    q, status, flag = request.args.get("q", "").strip()[:80], request.args.get("status", ""), request.args.get("flag", "")
    sql = ("SELECT j.*, u.name AS poster, rp.company_name, rp.verification_status, "
           "(SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS applicants, "
           "(SELECT COUNT(*) FROM job_reports r WHERE r.job_id = j.id AND r.status = 'Open') AS reports "
           "FROM jobs j LEFT JOIN users u ON u.id = j.posted_by LEFT JOIN recruiter_profiles rp ON rp.user_id = j.posted_by WHERE 1=1")
    params = []
    if q:
        sql += " AND (j.title LIKE ? OR j.company LIKE ? OR u.name LIKE ? OR j.category LIKE ?)"
        params += [f"%{q}%"] * 4
    if status in config.JOB_STATUSES:
        sql += " AND j.status = ?"
        params.append(status)
    if flag == "reported":
        sql += " AND EXISTS (SELECT 1 FROM job_reports r WHERE r.job_id = j.id AND r.status = 'Open')"
    elif flag == "expired":
        sql += " AND j.status = 'published' AND j.application_deadline != '' AND j.application_deadline < ?"
        params.append(_today())
    rows = db.execute(sql + " ORDER BY j.id DESC", params).fetchall()
    counts = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")}
    expired = db.execute("SELECT COUNT(*) FROM jobs WHERE status='published' AND application_deadline != '' "
                         "AND application_deadline < ?", (_today(),)).fetchone()[0]
    reported = db.execute("SELECT COUNT(DISTINCT job_id) FROM job_reports WHERE status='Open'").fetchone()[0]
    return render_template("admin/jobs.html", jobs=rows, q=q, status=status, flag=flag, counts=counts,
                           labels=config.JOB_STATUS_LABELS, expired=expired, reported=reported, today=_today())


def _job(db, job_id):
    job = db.execute("SELECT j.*, u.name AS poster, u.email AS poster_email FROM jobs j LEFT JOIN users u ON u.id = j.posted_by "
                     "WHERE j.id = ?", (job_id,)).fetchone()
    if job is None:
        abort(404)
    return job


def _moderate(db, job, status, note, action, notify_title=None, notify_body=None):
    db.execute("UPDATE jobs SET status = ?, is_active = ?, moderation_note = ?, moderated_at = ?, "
               "review_note = CASE WHEN ? != '' THEN ? ELSE review_note END WHERE id = ?",
               (status, 1 if status == "published" else 0, note, _now(), note, note, job["id"]))
    if job["posted_by"]:
        db.execute("INSERT INTO job_activity (recruiter_id, job_id, action, detail, created_at) VALUES (?,?,?,?,?)",
                   (job["posted_by"], job["id"], action, job["title"], _now()))
        if notify_title:
            ns.create_notification(db, job["posted_by"], "job_review", notify_title, notify_body or note,
                                   f"/recruiter/jobs/{job['id']}/preview", f"mod:{job['id']}:{action}:{_now()}")


@bp.route("/jobs/<int:job_id>")
@role_required("admin")
def view_job(job_id):
    db = get_db()
    job = _job(db, job_id)
    skills = db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY id", (job_id,)).fetchall()
    reports = db.execute("SELECT r.*, u.name AS reporter FROM job_reports r LEFT JOIN users u ON u.id = r.user_id "
                         "WHERE r.job_id = ? ORDER BY r.status = 'Open' DESC, r.id DESC", (job_id,)).fetchall()
    company = db.execute("SELECT * FROM recruiter_profiles WHERE user_id = ?", (job["posted_by"],)).fetchone() if job["posted_by"] else None
    activity = db.execute("SELECT * FROM job_activity WHERE job_id = ? ORDER BY id DESC LIMIT 12", (job_id,)).fetchall()
    apps = db.execute("SELECT status, COUNT(*) AS n FROM applications WHERE job_id = ? GROUP BY status", (job_id,)).fetchall()
    return render_template("admin/job_view.html", job=job, skills=skills, reports=reports, company=company,
                           activity=activity, apps=apps, labels=config.JOB_STATUS_LABELS, today=_today(),
                           categories=config.CATEGORIES)


@bp.route("/jobs/<int:job_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_job(job_id):
    db = get_db()
    job = _job(db, job_id)
    if job["status"] not in ("published", "closed"):
        flash("Only active or closed jobs can be closed or reopened. Use Approve / Reject for pending jobs.", "error")
        return redirect(safe_next(request.form.get("next")) or url_for("admin.jobs"))
    closing = job["status"] == "published"
    _moderate(db, job, "closed" if closing else "published", job["moderation_note"], "closed" if closing else "reopened")
    db.commit()
    flash(f"Job \"{job['title']}\" {'closed' if closing else 're-opened'}.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.jobs"))


@bp.route("/jobs/<int:job_id>/reject", methods=["POST"])
@role_required("admin")
def reject_job(job_id):
    """Final rejection of a pending job (use "Return for changes" in the review queue for fixable problems)."""
    db = get_db()
    job = _job(db, job_id)
    note = request.form.get("note", "").strip()[:500]
    if job["status"] not in ("pending_review", "changes_requested", "draft"):
        flash("Only jobs that are not published yet can be rejected. Use Remove for live jobs.", "error")
    elif len(note) < 5:
        flash("Give the recruiter a reason (at least 5 characters).", "error")
    else:
        _moderate(db, job, "rejected", note, "rejected", f"Job rejected: {job['title']}", note)
        db.commit()
        flash(f"Job rejected: {job['title']}. The recruiter was notified.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.view_job", job_id=job_id))


@bp.route("/jobs/<int:job_id>/remove", methods=["POST"])
@role_required("admin")
def remove_job(job_id):
    """Take down a misleading job. It stays in the database (for the record) but nobody can see or apply."""
    db = get_db()
    job = _job(db, job_id)
    note = request.form.get("note", "").strip()[:500]
    if len(note) < 5:
        flash("Explain why the job is removed (at least 5 characters).", "error")
        return redirect(safe_next(request.form.get("next")) or url_for("admin.view_job", job_id=job_id))
    _moderate(db, job, "removed", note, "removed", f"Job removed: {job['title']}",
              f"An admin removed this job because: {note}")
    for rep in db.execute("SELECT id, user_id FROM job_reports WHERE job_id = ? AND status = 'Open'", (job_id,)).fetchall():
        if rep["user_id"]:
            ns.create_notification(db, rep["user_id"], "application_status", "Thanks for your report",
                                   "We reviewed the job you reported and removed it.", "/jobs", f"report:{rep['id']}:Resolved")
    db.execute("UPDATE job_reports SET status = 'Resolved', admin_note = ?, resolved_at = ? WHERE job_id = ? AND status = 'Open'",
               (f"Job removed: {note}", _now(), job_id))
    db.commit()
    flash(f"Job removed: {job['title']}. Open reports were resolved and the recruiter was notified.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.view_job", job_id=job_id))


@bp.route("/jobs/<int:job_id>/moderation", methods=["POST"])
@role_required("admin")
def edit_moderation(job_id):
    """Edit moderation details: internal note, and correct the category if the recruiter picked the wrong one."""
    db = get_db()
    job = _job(db, job_id)
    note = request.form.get("moderation_note", "").strip()[:500]
    category = request.form.get("category", job["category"])
    if category not in config.CATEGORIES:
        flash("Choose a valid category.", "error")
        return redirect(url_for("admin.view_job", job_id=job_id))
    db.execute("UPDATE jobs SET moderation_note = ?, category = ?, moderated_at = ?, updated_at = ? WHERE id = ?",
               (note, category, _now(), _now(), job_id))
    if category != job["category"]:
        ss.log_change(db, "moderation", f"job:{job_id}", job["category"], category, "Category corrected by admin", g.user["id"], bump=False)
    db.commit()
    flash("Moderation details saved.", "success")
    return redirect(url_for("admin.view_job", job_id=job_id))


@bp.route("/jobs/<int:job_id>/close-expired", methods=["POST"])
@role_required("admin")
def close_expired_job(job_id):
    db = get_db()
    job = _job(db, job_id)
    if not (job["status"] == "published" and job["application_deadline"] and job["application_deadline"] < _today()):
        flash("This job's deadline has not passed.", "error")
    else:
        _moderate(db, job, "closed", job["moderation_note"], "closed", f"Job closed: {job['title']}",
                  f"The application deadline ({job['application_deadline']}) has passed, so the job was closed.")
        db.commit()
        flash("Expired job closed.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.jobs"))


@bp.route("/jobs/close-expired", methods=["POST"])
@role_required("admin")
def close_all_expired():
    db = get_db()
    rows = db.execute("SELECT * FROM jobs WHERE status='published' AND application_deadline != '' AND application_deadline < ?",
                      (_today(),)).fetchall()
    for job in rows:
        _moderate(db, job, "closed", job["moderation_note"], "closed", f"Job closed: {job['title']}",
                  f"The application deadline ({job['application_deadline']}) has passed, so the job was closed.")
    db.commit()
    flash(f"{len(rows)} expired job{'s' if len(rows) != 1 else ''} closed." if rows else "No expired jobs to close.", "info")
    return redirect(url_for("admin.jobs"))


@bp.route("/jobs/<int:job_id>/delete", methods=["POST"])
@role_required("admin")
def delete_job(job_id):
    db = get_db()
    db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    db.commit()
    flash("Job deleted.", "info")
    return redirect(url_for("admin.jobs"))


# ---------------------------------------------------------------- job reports ("Review Job Reports")
@bp.route("/reports")
@role_required("admin")
def job_reports():
    db = get_db()
    status = request.args.get("status", "Open")
    status = status if status in ("Open", "Resolved", "Dismissed", "all") else "Open"
    sql = ("SELECT r.*, j.title, j.company, j.status AS job_status, u.name AS reporter FROM job_reports r "
           "JOIN jobs j ON j.id = r.job_id LEFT JOIN users u ON u.id = r.user_id")
    rows = db.execute(sql + ("" if status == "all" else " WHERE r.status = ?") + " ORDER BY r.id DESC",
                      () if status == "all" else (status,)).fetchall()
    counts = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM job_reports GROUP BY status")}
    return render_template("admin/job_reports.html", reports=rows, status=status, counts=counts)


@bp.route("/reports/<int:report_id>", methods=["POST"])
@role_required("admin")
def handle_report(report_id):
    db = get_db()
    report = db.execute("SELECT * FROM job_reports WHERE id = ?", (report_id,)).fetchone()
    if report is None:
        abort(404)
    decision = request.form.get("decision")
    if decision not in ("Resolved", "Dismissed", "Open"):
        abort(400)
    db.execute("UPDATE job_reports SET status = ?, admin_note = ?, resolved_at = ? WHERE id = ?",
               (decision, request.form.get("admin_note", "").strip()[:300], _now() if decision != "Open" else "", report_id))
    if report["user_id"] and decision != "Open":
        ns.create_notification(db, report["user_id"], "application_status", "Thanks for your report",
                               f"We reviewed the job you reported and marked the report as {decision.lower()}.",
                               f"/jobs/{report['job_id']}", f"report:{report_id}:{decision}")
    db.commit()
    flash(f"Report marked as {decision}.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.job_reports"))


# ---------------------------------------------------------------- review queue (from Page 18)
@bp.route("/reviews")
@role_required("admin")
def reviews():
    db = get_db()
    pending = db.execute(
        "SELECT j.*, u.name AS poster, rp.company_name, rp.logo_file, rp.verification_status, rp.user_id AS company_id FROM jobs j "
        "LEFT JOIN users u ON u.id = j.posted_by LEFT JOIN recruiter_profiles rp ON rp.user_id = j.posted_by "
        "WHERE j.status = 'pending_review' ORDER BY j.submitted_at, j.id").fetchall()
    skills = {j["id"]: db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY id", (j["id"],)).fetchall() for j in pending}
    returned = db.execute("SELECT j.id, j.title, j.review_note, u.name AS poster FROM jobs j "
                          "LEFT JOIN users u ON u.id = j.posted_by WHERE j.status = 'changes_requested' "
                          "ORDER BY j.id DESC LIMIT 10").fetchall()
    return render_template("admin/reviews.html", pending=pending, skills=skills, returned=returned)


@bp.route("/jobs/<int:job_id>/approve", methods=["POST"])
@role_required("admin")
def approve_job(job_id):
    db = get_db()
    job = db.execute("SELECT * FROM jobs WHERE id = ? AND status = 'pending_review'", (job_id,)).fetchone()
    if job is None:
        abort(404)
    first = not job["published_at"]
    db.execute("UPDATE jobs SET status='published', is_active=1, review_note='', published_at=? WHERE id=?",
               (job["published_at"] or _now(), job_id))
    if job["posted_by"]:
        db.execute("INSERT INTO job_activity (recruiter_id, job_id, action, detail, created_at) VALUES (?,?,?,?,?)",
                   (job["posted_by"], job_id, "approved", job["title"], _now()))
    ns.notify_job_review(db, job_id, True)
    if first:
        ns.notify_new_matching_job(db, job_id, job["title"], job["category"], job["company"])
    db.commit()
    flash(f"Approved and published: {job['title']}.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.reviews"))


@bp.route("/jobs/<int:job_id>/return", methods=["POST"])
@role_required("admin")
def return_job(job_id):
    db = get_db()
    job = db.execute("SELECT * FROM jobs WHERE id = ? AND status = 'pending_review'", (job_id,)).fetchone()
    if job is None:
        abort(404)
    note = request.form.get("note", "").strip()[:500]
    if len(note) < 5:
        flash("Tell the recruiter what to change (at least 5 characters).", "error")
        return redirect(url_for("admin.reviews"))
    db.execute("UPDATE jobs SET status='changes_requested', is_active=0, review_note=? WHERE id=?", (note, job_id))
    if job["posted_by"]:
        db.execute("INSERT INTO job_activity (recruiter_id, job_id, action, detail, created_at) VALUES (?,?,?,?,?)",
                   (job["posted_by"], job_id, "returned", job["title"], _now()))
    ns.notify_job_review(db, job_id, False, note)
    db.commit()
    flash(f"Returned to the recruiter for changes: {job['title']}.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.reviews"))


# ---------------------------------------------------------------- Page 30 messages (admin side)
@bp.route("/messages")
@role_required("admin")
def messages():
    db = get_db()
    status, category = request.args.get("status", ""), request.args.get("category", "")
    sql, params = "SELECT * FROM messages WHERE 1=1", []
    if status in config.MESSAGE_STATUSES:
        sql += " AND status = ?"
        params.append(status)
    if category in config.FEEDBACK_CATEGORIES:
        sql += " AND category = ?"
        params.append(category)
    rows = db.execute(sql + " ORDER BY id DESC", params).fetchall()
    counts = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM messages GROUP BY status")}
    return render_template("admin/messages.html", messages=rows, status=status, category=category, counts=counts,
                           categories=config.FEEDBACK_CATEGORIES, statuses=config.MESSAGE_STATUSES)


@bp.route("/messages/<int:message_id>/update", methods=["POST"])
@role_required("admin")
def update_message(message_id):
    db = get_db()
    m = db.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    if m is None:
        abort(404)
    status = request.form.get("status", m["status"])
    if status not in config.MESSAGE_STATUSES:
        abort(400)
    note = request.form.get("reply_note", m["reply_note"]).strip()[:1000]
    db.execute("UPDATE messages SET status = ?, reply_note = ?, is_read = 1 WHERE id = ?", (status, note, message_id))
    if m["user_id"] and status != m["status"]:
        ns.create_notification(db, m["user_id"], "application_status", f"Your message: {status}",
                               (note or f"Your message '{m['subject'] or m['category']}' is now {status.lower()}.")[:300],
                               "/contact", f"msg:{message_id}:{status}")
    db.commit()
    flash(f"Message marked {status}.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.messages"))


@bp.route("/messages/<int:message_id>/read", methods=["POST"])
@role_required("admin")
def toggle_message_read(message_id):
    db = get_db()
    m = db.execute("SELECT is_read FROM messages WHERE id = ?", (message_id,)).fetchone()
    if m is None:
        abort(404)
    db.execute("UPDATE messages SET is_read = ? WHERE id = ?", (0 if m["is_read"] else 1, message_id))
    db.commit()
    flash("Message marked as " + ("unread." if m["is_read"] else "read."), "info")
    return redirect(url_for("admin.messages"))


@bp.route("/messages/<int:message_id>/delete", methods=["POST"])
@role_required("admin")
def delete_message(message_id):
    db = get_db()
    db.execute("DELETE FROM messages WHERE id = ?", (message_id,))
    db.commit()
    flash("Message deleted.", "info")
    return redirect(url_for("admin.messages"))


# ---------------------------------------------------------------- Page 29: admin settings
PLATFORM_KEYS = ["registrations_open", "job_approval_required", "verified_auto_publish", "announcement", "support_email"]
NOTIFY_KEYS = ["email_enabled", "notify_matching_jobs", "notify_interviews", "notify_new_applicants"]
SECURITY_KEYS = ["max_login_attempts", "lockout_minutes", "session_hours"]


@bp.route("/settings", methods=["GET", "POST"])
@role_required("admin")
def settings():
    db = get_db()
    if request.method == "POST":
        section = request.form.get("section")
        if section in ("platform", "notifications", "security"):
            keys = {"platform": PLATFORM_KEYS, "notifications": NOTIFY_KEYS, "security": SECURITY_KEYS}[section]
            changed, errors = ss.save_settings(db, request.form, g.user["id"], keys)
            for e in errors:
                flash(e, "error")
            if changed:
                db.commit()
                flash("Saved: " + ", ".join(changed) + ".", "success")
            elif not errors:
                flash("Nothing changed.", "info")
        elif section == "account":
            _save_own_account(db)
        elif section == "password":
            _change_own_password(db)
        elif section == "new_admin":
            _create_admin(db)
        return redirect(url_for("admin.settings") + f"#{section}")
    admins = db.execute("SELECT id, name, email, is_active, created_at FROM users WHERE role='admin' ORDER BY id").fetchall()
    changes = db.execute("SELECT c.*, u.name AS who FROM config_changes c LEFT JOIN users u ON u.id = c.changed_by "
                         "WHERE c.area IN ('platform', 'accounts', 'ai_config') ORDER BY c.id DESC LIMIT 15").fetchall()
    return render_template("admin/settings.html", s=ss.all_settings(db), meta=ss.SETTINGS, platform_keys=PLATFORM_KEYS,
                           notify_keys=NOTIFY_KEYS, security_keys=SECURITY_KEYS, admins=admins, changes=changes,
                           database=_database_status(db))


DB_TABLES = (("users", "Users"), ("profiles", "Seeker profiles"), ("recruiter_profiles", "Companies"), ("jobs", "Jobs"),
             ("applications", "Applications"), ("interviews", "Interviews"), ("saved_jobs", "Saved jobs"),
             ("learning_resources", "Learning resources"), ("notifications", "Notifications"), ("messages", "Messages"),
             ("rec_results", "Stored recommendations"), ("config_changes", "Configuration changes"))


def _database_status(db):
    """Read-only facts for the admin: which database holds the data and how much is stored."""
    from db import engine, mysql_settings
    info = {"engine": engine(), "rows": []}
    if info["engine"] == "mysql":
        st = mysql_settings()
        info.update(name=st["database"], server=f"{st['host']}:{st['port']}",
                    version=db.execute("SELECT VERSION()").fetchone()[0],
                    tables=db.execute("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()").fetchone()[0])
    else:
        info.update(name=current_app.config["DATABASE"], server="local file", version="SQLite",
                    tables=db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0])
    for table, label in DB_TABLES:
        info["rows"].append((label, db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]))
    return info


def _save_own_account(db):
    name, email = request.form.get("name", "").strip(), request.form.get("email", "").strip().lower()
    if not 2 <= len(name) <= 80 or not EMAIL_RE.match(email):
        flash("Enter a name (2-80 characters) and a valid e-mail.", "error")
    elif db.execute("SELECT 1 FROM users WHERE email = ? AND id != ?", (email, g.user["id"])).fetchone():
        flash("Another account already uses that e-mail.", "error")
    elif email != g.user["email"] and not check_password_hash(g.user["password_hash"], request.form.get("current_password", "")):
        flash("Enter your current password to change your e-mail.", "error")
    else:
        db.execute("UPDATE users SET name = ?, email = ? WHERE id = ?", (name, email, g.user["id"]))
        db.commit()
        flash("Your account details were saved.", "success")


def _change_own_password(db):
    current, new, confirm = (request.form.get(k, "") for k in ("current_password", "new_password", "confirm"))
    if not check_password_hash(g.user["password_hash"], current):
        flash("Your current password is not correct.", "error")
    elif new != confirm:
        flash("The new passwords do not match.", "error")
    elif password_problems(new):
        for e in password_problems(new):
            flash(e, "error")
    else:
        from flask import session
        db.execute("UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                   (generate_password_hash(new), g.user["id"]))
        db.commit()
        session["sv"] = g.user["session_version"] + 1
        flash("Password changed. Other devices were signed out.", "success")


def _create_admin(db):
    name, email, pw = request.form.get("name", "").strip(), request.form.get("email", "").strip().lower(), request.form.get("password", "")
    problems = []
    if not 2 <= len(name) <= 80:
        problems.append("Name must be 2-80 characters.")
    if not EMAIL_RE.match(email):
        problems.append("Enter a valid e-mail.")
    elif db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        problems.append("That e-mail is already registered.")
    problems += password_problems(pw)
    if problems:
        for p in problems:
            flash(p, "error")
        return
    db.execute("INSERT INTO users (name, email, password_hash, role) VALUES (?,?,?, 'admin')",
               (name, email, generate_password_hash(pw)))
    ss.log_change(db, "accounts", "admin", "", email, "New admin account created", g.user["id"], bump=False)
    db.commit()
    flash(f"Admin account created for {email}.", "success")
