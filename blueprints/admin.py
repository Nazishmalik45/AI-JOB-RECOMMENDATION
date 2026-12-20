"""Admin dashboard: platform statistics and moderation."""
from datetime import datetime

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

import config
import notification_service as ns

from blueprints.auth import role_required
from db import get_db
from profile_service import remove_all_uploads

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/dashboard")
@role_required("admin")
def dashboard():
    db = get_db()
    one = lambda sql: db.execute(sql).fetchone()[0]
    stats = {
        "seekers": one("SELECT COUNT(*) FROM users WHERE role='seeker'"),
        "recruiters": one("SELECT COUNT(*) FROM users WHERE role='recruiter'"),
        "admins": one("SELECT COUNT(*) FROM users WHERE role='admin'"),
        "jobs": one("SELECT COUNT(*) FROM jobs"),
        "active_jobs": one("SELECT COUNT(*) FROM jobs WHERE is_active=1"),
        "applications": one("SELECT COUNT(*) FROM applications"),
        "messages": one("SELECT COUNT(*) FROM messages"),
        "unread": one("SELECT COUNT(*) FROM messages WHERE is_read = 0"),
        "searches": one("SELECT COUNT(*) FROM search_logs"),
        "pending": one("SELECT COUNT(*) FROM jobs WHERE status='pending_review'"),
    }
    top_searches = db.execute(
        "SELECT lower(query) AS term, COUNT(*) AS n, MAX(created_at) AS last FROM search_logs WHERE query != '' "
        "GROUP BY lower(query) ORDER BY n DESC, last DESC LIMIT 8").fetchall()
    top_viewed = db.execute(
        "SELECT j.id, j.title, j.company, v.views FROM job_views v JOIN jobs j ON j.id = v.job_id "
        "ORDER BY v.views DESC LIMIT 6").fetchall()
    signups = db.execute(
        "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS n FROM users "
        "GROUP BY day ORDER BY day DESC LIMIT 14").fetchall()
    by_category = db.execute(
        "SELECT category, COUNT(*) AS n FROM jobs WHERE is_active=1 GROUP BY category ORDER BY n DESC").fetchall()
    return render_template("admin/dashboard.html", stats=stats, by_category=by_category,
                           top_searches=top_searches, top_viewed=top_viewed, signups=list(reversed(signups)))


@bp.route("/users")
@role_required("admin")
def users():
    rows = get_db().execute("SELECT id, name, email, role, is_active, created_at FROM users ORDER BY id").fetchall()
    return render_template("admin/users.html", users=rows)


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_user(user_id):
    db = get_db()
    if user_id == g.user["id"]:
        flash("You cannot disable your own account.", "error")
        return redirect(url_for("admin.users"))
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        abort(404)
    db.execute("UPDATE users SET is_active = ? WHERE id = ?", (0 if user["is_active"] else 1, user_id))
    db.commit()
    flash(f"{user['name']} {'disabled' if user['is_active'] else 'enabled'}.", "info")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/delete", methods=["POST"])
@role_required("admin")
def delete_user(user_id):
    db = get_db()
    if user_id == g.user["id"]:
        flash("You cannot delete your own account.", "error")
        return redirect(url_for("admin.users"))
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        abort(404)
    remove_all_uploads(db, user_id)
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    flash(f"User {user['name']} deleted (their profile, jobs and applications were removed).", "info")
    return redirect(url_for("admin.users"))


@bp.route("/jobs")
@role_required("admin")
def jobs():
    rows = get_db().execute(
        "SELECT j.*, u.name AS poster, (SELECT COUNT(*) FROM applications a WHERE a.job_id=j.id) AS applicants "
        "FROM jobs j LEFT JOIN users u ON u.id = j.posted_by ORDER BY j.id DESC").fetchall()
    return render_template("admin/jobs.html", jobs=rows)


@bp.route("/jobs/<int:job_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_job(job_id):
    db = get_db()
    job = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        abort(404)
    if job["status"] not in ("published", "closed"):
        flash("Use the review queue for drafts and jobs waiting for review.", "error")
        return redirect(url_for("admin.jobs"))
    closing = job["status"] == "published"
    db.execute("UPDATE jobs SET status = ?, is_active = ? WHERE id = ?",
               ("closed" if closing else "published", 0 if closing else 1, job_id))
    db.commit()
    flash(f"Job \"{job['title']}\" {'closed' if closing else 're-opened'}.", "info")
    return redirect(url_for("admin.jobs"))


@bp.route("/jobs/<int:job_id>/delete", methods=["POST"])
@role_required("admin")
def delete_job(job_id):
    db = get_db()
    db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    db.commit()
    flash("Job deleted.", "info")
    return redirect(url_for("admin.jobs"))


@bp.route("/messages")
@role_required("admin")
def messages():
    rows = get_db().execute("SELECT * FROM messages ORDER BY id DESC").fetchall()
    return render_template("admin/messages.html", messages=rows)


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


# ---------------------------------------------------------------- job review workflow (Page 18 D)
@bp.route("/reviews")
@role_required("admin")
def reviews():
    db = get_db()
    pending = db.execute(
        "SELECT j.*, u.name AS poster, rp.company_name, rp.logo_file, rp.user_id AS company_id FROM jobs j "
        "LEFT JOIN users u ON u.id = j.posted_by LEFT JOIN recruiter_profiles rp ON rp.user_id = j.posted_by "
        "WHERE j.status = 'pending_review' ORDER BY j.submitted_at, j.id").fetchall()
    skills = {}
    for j in pending:
        skills[j["id"]] = db.execute("SELECT * FROM job_skills WHERE job_id = ? ORDER BY id", (j["id"],)).fetchall()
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
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    first = not job["published_at"]
    db.execute("UPDATE jobs SET status='published', is_active=1, review_note='', published_at=? WHERE id=?",
               (job["published_at"] or now, job_id))
    if job["posted_by"]:
        db.execute("INSERT INTO job_activity (recruiter_id, job_id, action, detail, created_at) VALUES (?,?,?,?,?)",
                   (job["posted_by"], job_id, "approved", job["title"], now))
    ns.notify_job_review(db, job_id, True)
    if first:
        ns.notify_new_matching_job(db, job_id, job["title"], job["category"], job["company"])
    db.commit()
    flash(f"Approved and published: {job['title']}.", "success")
    return redirect(url_for("admin.reviews"))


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
                   (job["posted_by"], job_id, "returned", job["title"], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    ns.notify_job_review(db, job_id, False, note)
    db.commit()
    flash(f"Returned to the recruiter for changes: {job['title']}.", "info")
    return redirect(url_for("admin.reviews"))
