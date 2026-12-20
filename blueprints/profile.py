"""Page 7: My Profile. Save / edit / delete for every profile section, picture and resume uploads.

The page itself is rendered by ``seeker.profile`` (GET /seeker/profile). The routes here change data and
then redirect back to the right section. Every query is limited to the signed-in seeker's own rows.
"""
from datetime import datetime

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template, request,
                   send_file, url_for)

import config
import profile_service as ps
from blueprints.auth import role_required
from db import get_db
from services import skill_vocabulary

bp = Blueprint("profile", __name__, url_prefix="/seeker/profile")

# section -> (table, validator, columns, what to recalculate after a change, singular label)
SECTIONS = {
    "education": ("educations", ps.validate_education,
                  ("degree", "institute", "department", "level", "start_year", "end_year", "is_current",
                   "grade", "subjects"), ps.sync_education, "Education"),
    "skills": ("user_skills", ps.validate_skill, ("name", "category", "proficiency", "years"),
               ps.sync_skills, "Skill"),
    "experience": ("experiences", ps.validate_experience,
                   ("title", "company", "employment_type", "start_date", "end_date", "is_current",
                    "responsibilities", "skills_used"), ps.sync_experience, "Experience"),
    "projects": ("projects", ps.validate_project,
                 ("title", "description", "technologies", "project_url", "github_url", "duration"),
                 None, "Project"),
}


# ---------------------------------------------------------------- page context
def _order(section):
    return {"education": "start_year DESC, id DESC", "skills": "category, name",
            "experience": "is_current DESC, start_date DESC", "projects": "id DESC"}[section]


def page_context(db, form_state=None, query=""):
    """Everything seeker/profile.html needs. ``form_state`` says which form to open (and its values)."""
    uid = g.user["id"]
    profile = ps.ensure_profile(db, uid)
    rows = {s: db.execute(f"SELECT * FROM {SECTIONS[s][0]} WHERE user_id = ? ORDER BY {_order(s)}", (uid,)).fetchall()
            for s in SECTIONS}
    skills = rows["skills"]
    if query:
        skills = [r for r in skills if query.lower() in f"{r['name']} {r['category']} {r['proficiency']}".lower()]
    owned = {r["name"] for r in rows["skills"]}
    suggested = [{"name": n, "category": config.SKILL_CATEGORY_HINTS.get(n, "Programming")}
                 for n in skill_vocabulary(db) if n not in owned]
    return dict(
        profile=profile, completion=ps.completion(db, g.user, profile),
        educations=rows["education"], skills=skills, skill_total=len(rows["skills"]), skill_query=query,
        experiences=rows["experience"], projects=rows["projects"], suggested=suggested,
        selected=[i for i in profile["interests"].split(",") if i],
        fs=form_state, resume_size=ps.human_size(profile["resume_size"]),
        resume_ext=profile["resume_name"].rsplit(".", 1)[-1].lower() if profile["resume_name"] else "",
        skill_categories=config.SKILL_CATEGORIES, skill_levels=config.SKILL_LEVELS,
        employment_types=config.EMPLOYMENT_TYPES, max_resume_mb=config.MAX_RESUME_BYTES // (1024 * 1024),
        max_picture_mb=config.MAX_PICTURE_BYTES // (1024 * 1024),
        resume_accept=",".join("." + e for e in config.RESUME_TYPES),
        picture_accept=",".join("." + e for e in ("png", "jpg", "jpeg", "gif", "webp")),
        share_fields=__import__("recruiter_service").SHARE_FIELDS,
    )


def render_page(db, form_state=None, status=200):
    for err in (form_state or {}).get("errors", []):
        flash(err, "error")
    html = render_template("seeker/profile.html", **page_context(db, form_state))
    return html, status


def _back(anchor):
    return redirect(url_for("seeker.profile") + "#" + anchor)


def _wants_json():
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _reply(ok, message, anchor, status=None):
    """Flash + redirect for normal forms; flash + JSON for the upload progress script."""
    flash(message, "success" if ok else "error")
    if _wants_json():
        return jsonify(ok=ok, redirect=url_for("seeker.profile") + "#" + anchor), (status or (200 if ok else 400))
    return _back(anchor)


# ---------------------------------------------------------------- A. personal information
@bp.route("/personal", methods=["POST"])
@role_required("seeker")
def save_personal():
    db = get_db()
    data, errors = ps.validate_personal(request.form, g.user, db)
    if errors:
        return render_page(db, {"section": "personal", "mode": "edit", "vals": request.form.to_dict(),
                                "errors": errors}, 400)
    uid = g.user["id"]
    ps.ensure_profile(db, uid)
    db.execute("UPDATE users SET name = ?, email = ?, phone = ? WHERE id = ?",
               (data["name"], data["email"], data["phone"], uid))
    db.execute("UPDATE profiles SET headline=?, city=?, location=?, country=?, linkedin=?, github=?, portfolio=? "
               "WHERE user_id = ?", (data["headline"], data["city"], data["city"], data["country"],
                                     data["linkedin"], data["github"], data["portfolio"], uid))
    ps.touch(db, uid)
    db.commit()
    flash("Profile updated.", "success")
    return _back("personal")


@bp.route("/picture", methods=["GET"])
@role_required("seeker")
def picture():
    row = ps.ensure_profile(get_db(), g.user["id"])
    if not row["picture"]:
        abort(404)
    path = ps.upload_dir("avatars") / row["picture"]
    if not path.is_file():
        abort(404)
    resp = send_file(path, mimetype=config.PICTURE_TYPES[row["picture"].rsplit(".", 1)[-1]])
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.route("/picture", methods=["POST"])
@role_required("seeker")
def upload_picture():
    db = get_db()
    old = ps.ensure_profile(db, g.user["id"])["picture"]
    name, error = ps.store_picture(request.files.get("picture"), g.user["id"])
    if error:
        return _reply(False, error, "personal")
    db.execute("UPDATE profiles SET picture = ? WHERE user_id = ?", (name, g.user["id"]))
    ps.touch(db, g.user["id"])
    db.commit()
    ps.delete_upload("avatars", old)
    return _reply(True, "Profile picture updated.", "personal")


@bp.route("/picture/remove", methods=["POST"])
@role_required("seeker")
def remove_picture():
    db = get_db()
    old = ps.ensure_profile(db, g.user["id"])["picture"]
    db.execute("UPDATE profiles SET picture = '' WHERE user_id = ?", (g.user["id"],))
    db.commit()
    ps.delete_upload("avatars", old)
    flash("Profile picture removed.", "info")
    return _back("personal")


# ---------------------------------------------------------------- B, C, D, E. add / edit / delete records
@bp.route("/<section>/save", methods=["POST"])
@role_required("seeker")
def save_item(section):
    if section not in SECTIONS:
        abort(404)
    table, validate, columns, after, label = SECTIONS[section]
    db = get_db()
    uid = g.user["id"]
    item_id = request.form.get("item_id", "").strip()
    editing = None
    if item_id:
        editing = db.execute(f"SELECT * FROM {table} WHERE id = ? AND user_id = ?",
                             (item_id if item_id.isdigit() else -1, uid)).fetchone()
        if editing is None:
            abort(404)

    data, errors = validate(request.form)
    if section == "skills" and not errors:
        clash = db.execute("SELECT id FROM user_skills WHERE user_id = ? AND name = ? AND id != ?",
                           (uid, data["name"], editing["id"] if editing else -1)).fetchone()
        if clash:
            errors.append(f"'{data['name']}' is already in your skills list. Edit it instead.")
    if errors:
        state = {"section": section, "mode": "edit" if editing else "add", "id": editing["id"] if editing else None,
                 "vals": request.form.to_dict(), "errors": errors}
        return render_page(db, state, 400)

    ps.ensure_profile(db, uid)
    if editing:
        sets = ", ".join(f"{c} = ?" for c in columns)
        db.execute(f"UPDATE {table} SET {sets} WHERE id = ? AND user_id = ?",
                   [data[c] for c in columns] + [editing["id"], uid])
    else:
        names = ", ".join(("user_id",) + columns)
        marks = ", ".join("?" * (len(columns) + 1))
        db.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", [uid] + [data[c] for c in columns])
    if section == "experience":        # adding a real job makes the "I am a fresher" switch meaningless
        db.execute("UPDATE profiles SET no_experience = 0 WHERE user_id = ?", (uid,))
    if after:
        after(db, uid)
    ps.touch(db, uid)
    db.commit()
    flash(f"{label} {'updated' if editing else 'added'}.", "success")
    return _back(section)


@bp.route("/<section>/<int:item_id>/delete", methods=["POST"])
@role_required("seeker")
def delete_item(section, item_id):
    if section not in SECTIONS:
        abort(404)
    table, _, _, after, label = SECTIONS[section]
    db = get_db()
    cur = db.execute(f"DELETE FROM {table} WHERE id = ? AND user_id = ?", (item_id, g.user["id"]))
    if cur.rowcount == 0:
        abort(404)
    if after:
        after(db, g.user["id"])
    ps.touch(db, g.user["id"])
    db.commit()
    flash(f"{label} deleted.", "info")
    return _back(section)


@bp.route("/experience/fresher", methods=["POST"])
@role_required("seeker")
def toggle_fresher():
    """'I have no work experience yet' counts the Work Experience section as done."""
    db = get_db()
    ps.ensure_profile(db, g.user["id"])
    has_records = db.execute("SELECT 1 FROM experiences WHERE user_id = ?", (g.user["id"],)).fetchone()
    on = 1 if request.form.get("fresher") == "1" and not has_records else 0
    db.execute("UPDATE profiles SET no_experience = ? WHERE user_id = ?", (on, g.user["id"]))
    ps.touch(db, g.user["id"])
    db.commit()
    flash("Marked as fresher with no work experience yet." if on else "Fresher mark removed.", "info")
    return _back("experience")


# ---------------------------------------------------------------- Page 21: what recruiters can see
@bp.route("/privacy", methods=["POST"])
@role_required("seeker")
def save_privacy():
    """Sharing settings for recruiters of jobs you applied to. Name, education and skills are always shared."""
    from recruiter_service import SHARE_FIELDS
    db = get_db()
    ps.ensure_profile(db, g.user["id"])
    values = [1 if request.form.get(k) == "1" else 0 for k in SHARE_FIELDS]
    db.execute(f"UPDATE profiles SET {', '.join(k + ' = ?' for k in SHARE_FIELDS)} WHERE user_id = ?",
               values + [g.user["id"]])
    db.commit()
    flash("Sharing settings saved. Recruiters see only what you allow.", "success")
    return _back("privacy")


# ---------------------------------------------------------------- career interests
@bp.route("/interests", methods=["POST"])
@role_required("seeker")
def save_interests():
    db = get_db()
    chosen = [c for c in config.CAREER_FIELDS if c in request.form.getlist("interests")]
    ps.ensure_profile(db, g.user["id"])
    db.execute("UPDATE profiles SET interests = ? WHERE user_id = ?", (",".join(chosen), g.user["id"]))
    ps.touch(db, g.user["id"])
    db.commit()
    flash("Career interests saved.", "success")
    return _back("interests")


# ---------------------------------------------------------------- F. resume
def _resume_path(profile):
    if not profile["resume_file"]:
        abort(404)
    path = ps.upload_dir("resumes") / profile["resume_file"]
    if not path.is_file():
        abort(404)
    return path


def send_resume(profile, inline):
    """Shared by the seeker's own view/download links and the recruiter applicant link."""
    ext = profile["resume_file"].rsplit(".", 1)[-1]
    show = inline and ext in ("pdf", "txt")        # browsers cannot display DOC / DOCX / RTF
    resp = send_file(_resume_path(profile), mimetype=config.RESUME_TYPES[ext], as_attachment=not show,
                     download_name=profile["resume_name"])
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.route("/resume", methods=["POST"])
@role_required("seeker")
def upload_resume():
    db = get_db()
    old = ps.ensure_profile(db, g.user["id"])["resume_file"]
    stored, error = ps.store_resume(request.files.get("resume"), g.user["id"])
    if error:
        return _reply(False, error, "resume")
    name, original, size = stored
    db.execute("UPDATE profiles SET resume_file=?, resume_name=?, resume_size=?, resume_uploaded_at=? "
               "WHERE user_id = ?", (name, original, size, datetime.now().strftime("%Y-%m-%d %H:%M"), g.user["id"]))
    ps.touch(db, g.user["id"])
    db.commit()
    ps.delete_upload("resumes", old)
    return _reply(True, f"Resume uploaded: {original}", "resume")


@bp.route("/resume/view")
@role_required("seeker")
def view_resume():
    return send_resume(ps.ensure_profile(get_db(), g.user["id"]), inline=True)


@bp.route("/resume/download")
@role_required("seeker")
def download_resume():
    return send_resume(ps.ensure_profile(get_db(), g.user["id"]), inline=False)


@bp.route("/resume/remove", methods=["POST"])
@role_required("seeker")
def remove_resume():
    db = get_db()
    old = ps.ensure_profile(db, g.user["id"])["resume_file"]
    db.execute("UPDATE profiles SET resume_file='', resume_name='', resume_size=0, resume_uploaded_at='' "
               "WHERE user_id = ?", (g.user["id"],))
    db.commit()
    ps.delete_upload("resumes", old)
    flash("Resume removed.", "info")
    return _back("resume")
