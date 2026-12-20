"""Pages 11, 12, 14 (details/external tracking), and 15 for Job Seekers."""
from datetime import datetime
import re

from flask import (Blueprint, Response, abort, flash, g, redirect, render_template,
                   request, url_for)

import career_tools_service as cts
import config
import notification_service as ns
import profile_service as ps
from blueprints.auth import role_required, safe_next
from db import get_db

bp = Blueprint("seeker_tools", __name__, url_prefix="/seeker")


# ================================================================ Page 11: Skill Gap Analysis
@bp.route("/skill-gap")
@role_required("seeker")
def skill_gap():
    db = get_db()
    uid = g.user["id"]
    q = request.args.get("q", "").strip()[:80]
    raw_job_id = request.args.get("job_id", "").strip()

    # Job selection sources
    recommended = db.execute(
        "SELECT j.id, j.title, j.company, j.category, r.match_percent FROM rec_results r "
        "JOIN jobs j ON j.id = r.job_id WHERE r.user_id = ? AND j.is_active = 1 "
        "ORDER BY r.match_percent DESC LIMIT 10",
        (uid,),
    ).fetchall()
    saved_jobs = db.execute(
        "SELECT j.id, j.title, j.company, j.category, r.match_percent FROM saved_jobs s "
        "JOIN jobs j ON j.id = s.job_id "
        "LEFT JOIN rec_results r ON r.job_id = j.id AND r.user_id = s.user_id "
        "WHERE s.user_id = ? AND j.is_active = 1 ORDER BY s.saved_at DESC",
        (uid,),
    ).fetchall()

    if q:
        all_jobs = db.execute(
            "SELECT id, title, company, category, location FROM jobs "
            "WHERE is_active = 1 AND (title LIKE ? OR company LIKE ? OR category LIKE ? OR required_skills LIKE ?) "
            "ORDER BY title LIMIT 50",
            (f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"),
        ).fetchall()
    else:
        all_jobs = db.execute(
            "SELECT id, title, company, category, location FROM jobs WHERE is_active = 1 ORDER BY title"
        ).fetchall()

    selected_id = int(raw_job_id) if raw_job_id.isdigit() else None
    if selected_id is None:
        if recommended:
            selected_id = recommended[0]["id"]
        elif saved_jobs:
            selected_id = saved_jobs[0]["id"]
        elif all_jobs:
            selected_id = all_jobs[0]["id"]

    analysis = None
    if selected_id is not None:
        analysis = cts.build_skill_gap_analysis(db, uid, selected_id)
        if analysis is None and raw_job_id:
            abort(404)

    return render_template(
        "seeker/skill_gap.html",
        analysis=analysis,
        recommended=recommended,
        saved_jobs=saved_jobs,
        all_jobs=all_jobs,
        selected_id=selected_id,
        q=q,
        plan_statuses=config.RESOURCE_STATUSES,
    )


@bp.route("/skill-gap/generate", methods=["POST"])
@role_required("seeker")
def generate_skill_gap():
    db = get_db()
    uid = g.user["id"]
    raw_id = request.form.get("job_id", "").strip()
    if not raw_id.isdigit():
        flash("Choose a job to analyze.", "error")
        return redirect(url_for("seeker_tools.skill_gap"))
    job_id = int(raw_id)
    analysis = cts.build_skill_gap_analysis(db, uid, job_id)
    if analysis is None:
        abort(404)
    missing_names = [m["name"] for m in analysis["missing_skills"]]
    ns.notify_skill_gap_events(
        db, uid, job_id, analysis["job"]["title"],
        missing_names, analysis["weak_skills"], analysis["resource_count"],
    )
    db.commit()
    flash(f"Skill gap analysis generated for {analysis['job']['title']}.", "success")
    return redirect(url_for("seeker_tools.skill_gap", job_id=job_id))


@bp.route("/skill-gap/progress", methods=["POST"])
@role_required("seeker")
def update_skill_progress():
    db = get_db()
    raw_id = request.form.get("job_id", "").strip()
    skill = " ".join(request.form.get("skill", "").lower().split())[:40]
    status = request.form.get("status", "Not Started")
    if not raw_id.isdigit() or not skill or status not in cts.VALID_PLAN_STATUSES:
        abort(400)
    job_id = int(raw_id)
    if db.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone() is None:
        abort(404)
    db.execute(
        "INSERT INTO skill_gap_progress (user_id, job_id, skill, status, updated_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(user_id, job_id, skill) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at",
        (g.user["id"], job_id, skill, status, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    db.commit()
    flash(f"Marked '{skill}' as {status}.", "success")
    return redirect(url_for("seeker_tools.skill_gap", job_id=job_id) + "#improvement-plan")


@bp.route("/skill-gap/<int:job_id>/report")
@role_required("seeker")
def download_skill_gap_report(job_id):
    db = get_db()
    analysis = cts.build_skill_gap_analysis(db, g.user["id"], job_id)
    if analysis is None:
        abort(404)
    text = cts.format_skill_gap_report(analysis, g.user["name"])
    slug = re.sub(r"[^a-z0-9]+", "-", analysis["job"]["title"].lower()).strip("-") or "job"
    return Response(
        text,
        mimetype="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="skill-gap-{slug}.txt"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# ================================================================ Page 12: Learning Resources
@bp.route("/resources")
@role_required("seeker")
def resources():
    db = get_db()
    uid = g.user["id"]
    filters = {
        "q": request.args.get("q", "").strip()[:80],
        "category": request.args.get("category", "").strip(),
        "skill": request.args.get("skill", "").strip().lower(),
        "difficulty": request.args.get("difficulty", "").strip(),
        "price": request.args.get("price", "").strip(),
        "view": request.args.get("view", "").strip(),
    }
    raw_job_id = request.args.get("job_id", "").strip()
    job_id = int(raw_job_id) if raw_job_id.isdigit() else None

    items = cts.query_resources(db, uid, filters)
    missing, missing_source = cts.missing_skills_for_user(db, uid, job_id)
    suggested = cts.suggested_resources(db, uid, missing)
    all_skills = [r[0] for r in db.execute("SELECT DISTINCT skill FROM learning_resources ORDER BY skill")]
    stats = cts.learning_stats(db, uid)

    return render_template(
        "seeker/resources.html",
        resources=items,
        suggested=suggested,
        missing_skills=missing,
        missing_source=missing_source,
        categories=config.LEARNING_CATEGORIES,
        difficulties=config.LEARNING_LEVELS,
        price_options=config.PRICE_STATUSES,
        statuses=config.RESOURCE_STATUSES,
        all_skills=all_skills,
        filters=filters,
        filtered=any(filters.values()),
        stats=stats,
    )


@bp.route("/resources/<int:resource_id>/save", methods=["POST"])
@role_required("seeker")
def toggle_save_resource(resource_id):
    db = get_db()
    if db.execute("SELECT 1 FROM learning_resources WHERE id = ?", (resource_id,)).fetchone() is None:
        abort(404)
    uid = g.user["id"]
    row = db.execute("SELECT is_saved FROM user_resources WHERE user_id = ? AND resource_id = ?",
                     (uid, resource_id)).fetchone()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if row is None:
        db.execute("INSERT INTO user_resources (user_id, resource_id, is_saved, updated_at) VALUES (?,?,1,?)",
                   (uid, resource_id, now))
        flash("Resource saved to your learning list.", "success")
    else:
        new_val = 0 if row["is_saved"] else 1
        db.execute("UPDATE user_resources SET is_saved = ?, updated_at = ? WHERE user_id = ? AND resource_id = ?",
                   (new_val, now, uid, resource_id))
        flash("Resource saved." if new_val else "Resource removed from saved list.", "success" if new_val else "info")
    db.commit()
    return redirect(safe_next(request.form.get("next")) or url_for("seeker_tools.resources"))


@bp.route("/resources/<int:resource_id>/status", methods=["POST"])
@role_required("seeker")
def set_resource_status(resource_id):
    db = get_db()
    if db.execute("SELECT 1 FROM learning_resources WHERE id = ?", (resource_id,)).fetchone() is None:
        abort(404)
    status = request.form.get("status", "Not Started")
    if status not in config.RESOURCE_STATUSES:
        abort(400)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    done_at = now if status == "Completed" else ""
    db.execute(
        "INSERT INTO user_resources (user_id, resource_id, status, completed_at, updated_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(user_id, resource_id) DO UPDATE SET status=excluded.status, "
        "completed_at=excluded.completed_at, updated_at=excluded.updated_at",
        (g.user["id"], resource_id, status, done_at, now),
    )
    db.commit()
    flash(f"Learning progress updated: {status}.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("seeker_tools.resources"))


# ================================================================ Page 14: Applied Jobs details & external
@bp.route("/applications/external/new", methods=["GET", "POST"])
@role_required("seeker")
def new_external_application():
    if request.method == "POST":
        f = request.form
        errors = []
        title = " ".join(f.get("job_title", "").split())[:100]
        company = " ".join(f.get("company", "").split())[:100]
        if not title:
            errors.append("Job title is required.")
        if not company:
            errors.append("Company name is required.")
        status = f.get("status", "Applied")
        if status not in config.APPLICATION_STATUSES:
            errors.append("Choose a valid application status.")
        job_url, url_err = ps.clean_url(f.get("job_url"), "Job link")
        if url_err:
            errors.append(url_err)
        applied_date, err1 = cts.parse_optional_date(f.get("applied_date"))
        interview_date, err2 = cts.parse_optional_date(f.get("interview_date"))
        errors += [e for e in (err1, err2) if e]
        match_raw = f.get("match_percent", "").strip()
        match_val = None
        if match_raw:
            try:
                match_val = round(float(match_raw), 1)
                if not 0 <= match_val <= 100:
                    raise ValueError
            except ValueError:
                errors.append("Match percentage must be between 0 and 100.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("seeker/external_application_form.html", form=f,
                                   statuses=config.APPLICATION_STATUSES), 400
        db = get_db()
        applied_at = (applied_date + " 00:00:00") if applied_date else datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = db.execute(
            "INSERT INTO external_applications (user_id, job_title, company, location, job_url, "
            "job_description, category, status, match_percent, resume_name, interview_date, "
            "interview_info, notes, applied_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (g.user["id"], title, company, f.get("location", "").strip()[:80], job_url,
             f.get("job_description", "").strip()[:2000], f.get("category", "").strip()[:80],
             status, match_val, f.get("resume_name", "").strip()[:120],
             interview_date, f.get("interview_info", "").strip()[:500],
             f.get("notes", "").strip()[:1500], applied_at, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        cts.log_history(db, g.user["id"], "external", cur.lastrowid, status,
                        "Added external application.", "seeker")
        db.commit()
        flash("External application added to your tracking list.", "success")
        return redirect(url_for("seeker.applications"))
    return render_template("seeker/external_application_form.html", form={},
                           statuses=config.APPLICATION_STATUSES)


@bp.route("/applications/<source>/<int:app_id>")
@role_required("seeker")
def application_detail(source, app_id):
    if source not in ("internal", "external"):
        abort(404)
    db = get_db()
    uid = g.user["id"]
    if source == "internal":
        row = db.execute(
            "SELECT a.id AS app_id, a.status, a.applied_at, a.updated_at, a.resume_name, "
            "a.interview_date, a.interview_info, a.notes, j.id AS job_id, j.title, j.company, "
            "j.location, j.category, j.description, j.is_active, j.application_deadline, rr.match_percent "
            "FROM applications a JOIN jobs j ON j.id = a.job_id "
            "LEFT JOIN rec_results rr ON rr.job_id = j.id AND rr.user_id = a.user_id "
            "WHERE a.id = ? AND a.user_id = ? AND a.hidden_by_seeker = 0",
            (app_id, uid),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT id AS app_id, job_title AS title, company, location, category, job_url, "
            "job_description AS description, status, match_percent, resume_name, interview_date, "
            "interview_info, notes, applied_at, updated_at "
            "FROM external_applications WHERE id = ? AND user_id = ?",
            (app_id, uid),
        ).fetchone()
    if row is None:
        abort(404)
    history = cts.get_history(db, uid, source, app_id)
    interviews = db.execute(
        "SELECT scheduled_at, duration_min, interview_type, location, status, message FROM interviews "
        "WHERE application_id = ? ORDER BY scheduled_at DESC", (app_id,)).fetchall() if source == "internal" else []
    return render_template(
        "seeker/application_detail.html",
        interviews=interviews,
        app=dict(row),
        source=source,
        history=history,
        statuses=config.APPLICATION_STATUSES,
    )


@bp.route("/applications/<source>/<int:app_id>/update", methods=["POST"])
@role_required("seeker")
def update_application(source, app_id):
    if source not in ("internal", "external"):
        abort(404)
    db = get_db()
    uid = g.user["id"]
    interview_date, err = cts.parse_optional_date(request.form.get("interview_date"))
    if err:
        flash(err, "error")
        return redirect(url_for("seeker_tools.application_detail", source=source, app_id=app_id))
    interview_info = request.form.get("interview_info", "").strip()[:500]
    notes = request.form.get("notes", "").strip()[:1500]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if source == "internal":
        row = db.execute("SELECT id, status FROM applications WHERE id = ? AND user_id = ? AND hidden_by_seeker = 0",
                         (app_id, uid)).fetchone()
        if row is None:
            abort(404)
        # For internal platform applications, only employer (recruiter) updates hiring status;
        # the seeker can withdraw their own application or update personal tracking notes/interview info.
        requested_status = request.form.get("status", row["status"])
        new_status = "Withdrawn" if requested_status == "Withdrawn" else row["status"]
        db.execute(
            "UPDATE applications SET status=?, interview_date=?, interview_info=?, notes=?, updated_at=? "
            "WHERE id=? AND user_id=?",
            (new_status, interview_date, interview_info, notes, now, app_id, uid),
        )
        if new_status != row["status"]:
            cts.log_history(db, uid, "internal", app_id, new_status, "Withdrawn by applicant.", "seeker")
        else:
            cts.log_history(db, uid, "internal", app_id, new_status, "Updated tracking notes / interview info.", "seeker")
    else:
        row = db.execute("SELECT id, status FROM external_applications WHERE id = ? AND user_id = ?",
                         (app_id, uid)).fetchone()
        if row is None:
            abort(404)
        new_status = request.form.get("status", row["status"])
        if new_status not in config.APPLICATION_STATUSES:
            abort(400)
        db.execute(
            "UPDATE external_applications SET status=?, interview_date=?, interview_info=?, notes=?, updated_at=? "
            "WHERE id=? AND user_id=?",
            (new_status, interview_date, interview_info, notes, now, app_id, uid),
        )
        note_txt = "Updated status." if new_status != row["status"] else "Updated tracking notes / interview info."
        cts.log_history(db, uid, "external", app_id, new_status, note_txt, "seeker")
    db.commit()
    flash("Application tracking updated.", "success")
    return redirect(url_for("seeker_tools.application_detail", source=source, app_id=app_id))


@bp.route("/applications/<source>/<int:app_id>/remove", methods=["POST"])
@role_required("seeker")
def remove_application(source, app_id):
    if source not in ("internal", "external"):
        abort(404)
    db = get_db()
    uid = g.user["id"]
    if source == "internal":
        cur = db.execute("UPDATE applications SET hidden_by_seeker = 1 WHERE id = ? AND user_id = ?",
                         (app_id, uid))
    else:
        cur = db.execute("DELETE FROM external_applications WHERE id = ? AND user_id = ?",
                         (app_id, uid))
    if cur.rowcount == 0:
        abort(404)
    db.commit()
    flash("Application removed from your personal tracking list.", "info")
    return redirect(url_for("seeker.applications"))


# ================================================================ Page 15: Notifications
@bp.route("/notifications")
@role_required("seeker")
def notifications():
    db = get_db()
    uid = g.user["id"]
    profile = ps.ensure_profile(db, uid)
    comp = ps.completion(db, g.user, profile)
    ns.sync_reminders(db, uid, comp["total"])

    unread_only = request.args.get("filter") == "unread"
    items = ns.list_notifications(db, uid, unread_only=unread_only)
    prefs = ns.get_preferences(db, uid)
    return render_template(
        "seeker/notifications.html",
        notifications=items,
        unread_total=ns.unread_count(db, uid),
        unread_only=unread_only,
        prefs=prefs,
        notif_types=config.NOTIFICATION_TYPES,
    )


@bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
@role_required("seeker")
def mark_notification_read(notif_id):
    db = get_db()
    cur = db.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
                     (notif_id, g.user["id"]))
    if cur.rowcount == 0:
        abort(404)
    db.commit()
    return redirect(safe_next(request.form.get("next")) or url_for("seeker_tools.notifications"))


@bp.route("/notifications/read-all", methods=["POST"])
@role_required("seeker")
def mark_all_notifications_read():
    db = get_db()
    db.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (g.user["id"],))
    db.commit()
    flash("All notifications marked as read.", "success")
    return redirect(url_for("seeker_tools.notifications"))


@bp.route("/notifications/<int:notif_id>/delete", methods=["POST"])
@role_required("seeker")
def delete_notification(notif_id):
    db = get_db()
    cur = db.execute("DELETE FROM notifications WHERE id = ? AND user_id = ?",
                     (notif_id, g.user["id"]))
    if cur.rowcount == 0:
        abort(404)
    db.commit()
    flash("Notification deleted.", "info")
    return redirect(url_for("seeker_tools.notifications"))


@bp.route("/notifications/prefs", methods=["POST"])
@role_required("seeker")
def save_notification_prefs():
    db = get_db()
    enabled = [k for k in config.NOTIFICATION_TYPES if request.form.get(f"pref_{k}")]
    ns.save_preferences(db, g.user["id"], enabled)
    db.commit()
    flash("Notification preferences saved.", "success")
    return redirect(url_for("seeker_tools.notifications") + "#prefs")
