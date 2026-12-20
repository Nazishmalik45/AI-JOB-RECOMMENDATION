"""Page 29 job-seeker settings, recruiter account extras, recommendation feedback and the Gemini helpers
(AI career coach, AI learning plan, AI candidate summary). Every AI helper falls back to JobNexa's built-in
explanation when Gemini is not configured or does not answer, so the buttons always do something useful."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import config
import gemini_service as gem
import notification_service as ns
import recommendation_service as rs
import recruiter_service as rsvc
from blueprints.auth import EMAIL_RE, password_problems, role_required, safe_next
from db import get_db
from profile_service import ensure_profile, remove_all_uploads

bp = Blueprint("account", __name__)

FEEDBACK_REASONS = ["Not my field", "Too senior or too junior", "Wrong location or work mode", "Salary too low",
                    "Missing skills are wrong", "Other"]


def _wants_json():
    return request.headers.get("X-Ajax") == "1" or "application/json" in request.headers.get("Accept", "")


# ---------------------------------------------------------------- shared account actions
def change_email(db, user):
    new, pw = request.form.get("email", "").strip().lower(), request.form.get("current_password", "")
    if not EMAIL_RE.match(new):
        flash("Enter a valid e-mail address.", "error")
    elif new == user["email"]:
        flash("That is already your e-mail.", "info")
    elif not check_password_hash(user["password_hash"], pw):
        flash("Your current password is not correct.", "error")
    elif db.execute("SELECT 1 FROM users WHERE email = ? AND id != ?", (new, user["id"])).fetchone():
        flash("Another account already uses that e-mail.", "error")
    else:
        db.execute("UPDATE users SET email = ? WHERE id = ?", (new, user["id"]))
        db.commit()
        flash(f"E-mail changed to {new}. Use it the next time you sign in.", "success")


def change_password(db, user):
    current, new, confirm = (request.form.get(k, "") for k in ("current_password", "new_password", "confirm"))
    if not check_password_hash(user["password_hash"], current):
        flash("Your current password is not correct.", "error")
    elif new != confirm:
        flash("The new passwords do not match.", "error")
    elif password_problems(new):
        for e in password_problems(new):
            flash(e, "error")
    else:
        db.execute("UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                   (generate_password_hash(new), user["id"]))
        db.commit()
        session["sv"] = user["session_version"] + 1
        flash("Password changed. Other devices were signed out.", "success")


# ---------------------------------------------------------------- Page 29: job seeker settings
@bp.route("/seeker/settings", methods=["GET", "POST"])
@role_required("seeker")
def seeker_settings():
    db = get_db()
    profile = ensure_profile(db, g.user["id"])
    if request.method == "POST":
        section = request.form.get("section")
        if section == "email":
            change_email(db, g.user)
        elif section == "password":
            change_password(db, g.user)
        elif section == "notifications":
            ns.save_preferences(db, g.user["id"], [k[5:] for k in request.form if k.startswith("pref_")])
            db.commit()
            flash("Notification preferences saved.", "success")
        elif section == "privacy":
            values = {k: 1 if request.form.get(k) == "1" else 0 for k in rsvc.SHARE_FIELDS if k != "share_resume"}
            vis = request.form.get("profile_visibility", "applied")
            vis = vis if vis in ("applied", "minimal") else "applied"
            db.execute(f"UPDATE profiles SET {', '.join(k + ' = ?' for k in values)}, profile_visibility = ? WHERE user_id = ?",
                       list(values.values()) + [vis, g.user["id"]])
            db.commit()
            flash("Privacy settings saved.", "success")
        elif section == "resume":
            db.execute("UPDATE profiles SET share_resume = ? WHERE user_id = ?",
                       (1 if request.form.get("share_resume") == "1" else 0, g.user["id"]))
            db.commit()
            flash("Resume visibility saved.", "success")
        elif section == "delete":
            if not check_password_hash(g.user["password_hash"], request.form.get("current_password", "")):
                flash("Your password is not correct. Your account was not deleted.", "error")
            elif request.form.get("confirm_text", "").strip().upper() != "DELETE":
                flash("Type DELETE to confirm.", "error")
            else:
                remove_all_uploads(db, g.user["id"])
                db.execute("DELETE FROM users WHERE id = ?", (g.user["id"],))
                db.commit()
                session.clear()
                flash("Your account and all your data were deleted. We are sorry to see you go.", "info")
                return redirect(url_for("public.home"))
        return redirect(url_for("account.seeker_settings") + f"#{section}")
    return render_template("seeker/settings.html", profile=profile, prefs=ns.get_preferences(db, g.user["id"]),
                           notif_types=config.NOTIFICATION_TYPES, share_fields=rsvc.SHARE_FIELDS)


# ---------------------------------------------------------------- recruiter account extras (Page 29)
@bp.route("/recruiter/settings/account", methods=["POST"])
@role_required("recruiter")
def recruiter_account():
    db = get_db()
    section = request.form.get("section")
    if section == "email":
        change_email(db, g.user)
    elif section == "visibility":
        public = 1 if request.form.get("company_public") == "1" else 0
        db.execute("INSERT INTO recruiter_profiles (user_id, company_public) VALUES (?, ?) "
                   "ON CONFLICT(user_id) DO UPDATE SET company_public = excluded.company_public", (g.user["id"], public))
        db.commit()
        flash("Your company page is now " + ("public." if public else "hidden. Your jobs still show the company name."), "success")
    return redirect(url_for("recruiter.settings") + f"#{section}")


# ---------------------------------------------------------------- feedback on recommendations (Page 27)
@bp.route("/seeker/recommendations/<int:job_id>/feedback", methods=["POST"])
@role_required("seeker")
def rec_feedback(job_id):
    db = get_db()
    helpful = request.form.get("helpful")
    if helpful not in ("1", "0"):
        abort(400)
    reason = request.form.get("reason", "")
    reason = reason if reason in FEEDBACK_REASONS else ""
    row = db.execute("SELECT match_percent FROM rec_results WHERE user_id = ? AND job_id = ?", (g.user["id"], job_id)).fetchone()
    if row is None:
        abort(404)
    db.execute("INSERT INTO rec_feedback (user_id, job_id, helpful, reason, match_percent, created_at) "
               "VALUES (?,?,?,?,?,datetime('now','localtime')) ON CONFLICT(user_id, job_id) DO UPDATE SET "
               "helpful=excluded.helpful, reason=excluded.reason, created_at=excluded.created_at",
               (g.user["id"], job_id, int(helpful), reason, row["match_percent"]))
    db.commit()
    flash("Thanks! Your feedback helps us improve recommendations." if helpful == "1"
          else "Thanks for telling us. We use this to tune the matching.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("seeker.recommendations"))


# ---------------------------------------------------------------- AI helpers (Gemini with built-in fallback)
def _respond(text, source, error, back):
    if _wants_json():
        return jsonify(ok=bool(text), text=text or "", source=source, notice=error or "")
    flash(text if text else (error or "No answer."), "info")
    return redirect(back)


def _seeker_match(db, job_id):
    job = db.execute("SELECT * FROM jobs WHERE id = ? AND is_active = 1", (job_id,)).fetchone()
    if job is None:
        abort(404)
    user = rs.build_user_for(db, g.user["id"])
    match = rsvc.compute_match(db, g.user["id"], job)
    return job, user, match


def _builtin_advice(job, match):
    lines = [f"Your match for {job['title']} is {match['score']:.0f}%."]
    if match["matched"]:
        lines.append("You already have: " + ", ".join(match["matched"]) + ".")
    if match["missing"]:
        lines.append("Next steps: learn " + ", ".join(match["missing"][:3]) + ", build one small project that uses them, "
                     "and add them to your profile so the score updates.")
    else:
        lines.append("You have every required skill. Add a project that shows them and apply.")
    weak = [f for f in match["factors"] if f["score"] < 0.5 and f["key"] not in ("skills", "similarity")]
    if weak:
        lines.append("Also lowering the score: " + "; ".join(f"{f['label'].lower()} ({f['detail']})" for f in weak[:2]))
    lines.append("Tip: in your application, mention the required skills by name and link your best project.")
    return "\n".join(lines)


@bp.route("/seeker/ai/job/<int:job_id>", methods=["POST"])
@role_required("seeker")
def ai_job_advice(job_id):
    db = get_db()
    job, user, match = _seeker_match(db, job_id)
    text, err = gem.generate(db, "job_advice", gem.job_advice_prompt(user, job, match),
                             [job_id, job["updated_at"], match["score"], sorted(user["skills"].items()), user.get("experience")])
    back = url_for("seeker.analyze_match", job_id=job_id)
    if text:
        return _respond(text, "gemini", None, back)
    return _respond(_builtin_advice(job, match), "builtin", err, back)


@bp.route("/seeker/ai/plan/<int:job_id>", methods=["POST"])
@role_required("seeker")
def ai_learning_plan(job_id):
    db = get_db()
    job, user, match = _seeker_match(db, job_id)
    text, err = gem.generate(db, "learning_plan", gem.learning_plan_prompt(user, job["title"], match["missing"], match["weak"]),
                             [job_id, match["missing"], match["weak"], sorted(user["skills"].items())], 700)
    if not text:
        weeks = (match["missing"] + match["weak"])[:4] or ["your strongest required skill"]
        text = "\n".join(f"Week {i + 1}: learn {s} with one free course from Learning Resources, then use it in a mini project."
                         for i, s in enumerate(weeks))
        text += "\nAdd each skill to your profile when you finish it, and list the projects on your CV with links."
        return _respond(text, "builtin", err, url_for("seeker_tools.skill_gap", job_id=job_id))
    return _respond(text, "gemini", None, url_for("seeker_tools.skill_gap", job_id=job_id))


@bp.route("/recruiter/ai/candidate/<int:application_id>", methods=["POST"])
@role_required("recruiter")
def ai_candidate_summary(application_id):
    db = get_db()
    app_row = rsvc.own_application(db, g.user["id"], application_id)
    if app_row is None:
        abort(404)
    profile = rsvc.candidate_profile(db, app_row)
    match = rsvc.match_for_application(db, application_id, app_row["user_id"], rsvc.job_for_match(db, app_row["job_id"]))
    job_skills = db.execute("SELECT * FROM job_skills WHERE job_id = ?", (app_row["job_id"],)).fetchall()
    text, err = gem.generate(db, "candidate_summary", gem.candidate_summary_prompt(profile, app_row["job_title"], match, job_skills),
                             [application_id, match["score"], [s["name"] + s["proficiency"] for s in profile["skills"]],
                              len(profile["experiences"]), len(profile["projects"])], 700)
    back = url_for("recruiter.candidate", application_id=application_id)
    if text:
        return _respond(text, "gemini", None, back)
    strengths = ", ".join(match["matched"]) or "none of the required skills yet"
    gaps = ", ".join(match["missing"]) or "no missing required skills"
    builtin = (f"Strengths: has {strengths}; {profile['experience_years']} years experience; "
               f"{len(profile['projects'])} project(s) shared.\nGaps to verify: {gaps}.\n"
               "Interview questions: " + " ".join(f"How have you used {s} in a real task?" for s in (match["missing"] or match["matched"])[:3]))
    return _respond(builtin, "builtin", err, back)

