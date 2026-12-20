"""Admin tools: Page 26 learning resources, Page 27 AI recommendation management, Page 28 reports & analytics."""
import csv
import io
import json
import urllib.error
import urllib.request
from datetime import datetime

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

import config
import gemini_service as gem
import reports_service as rpt
import settings_service as ss
from blueprints.auth import role_required, safe_next
from db import get_db
from ml.preprocessing import normalize_skills

bp = Blueprint("admin_tools", __name__, url_prefix="/admin")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- Page 26: learning resources
RES_FIELDS = ("title", "skill", "category", "resource_type", "platform", "url", "description", "difficulty",
              "duration", "price_status", "topic")


def _validate_resource(form):
    errors = []
    data = {k: form.get(k, "").strip() for k in RES_FIELDS}
    data["skill"] = (normalize_skills(data["skill"]) or [""])[0]
    if not 3 <= len(data["title"]) <= 150:
        errors.append("Title must be 3-150 characters.")
    if not data["skill"]:
        errors.append("Enter the skill this resource teaches.")
    if data["category"] not in config.LEARNING_CATEGORIES:
        errors.append("Choose a valid category.")
    if data["resource_type"] not in config.LEARNING_TYPES:
        errors.append("Choose a valid resource type.")
    if data["difficulty"] not in config.LEARNING_LEVELS:
        errors.append("Choose a valid difficulty level.")
    if data["price_status"] not in config.PRICE_STATUSES:
        errors.append("Choose Free, Paid or Unknown.")
    if not data["url"].startswith(("http://", "https://")) or len(data["url"]) > 500 or " " in data["url"]:
        errors.append("Enter a full link starting with https://")
    data["description"] = data["description"][:1000]
    data["platform"], data["duration"], data["topic"] = data["platform"][:80], data["duration"][:40], data["topic"][:80]
    data["is_active"] = 1 if form.get("is_active", "1") == "1" else 0
    return data, errors


@bp.route("/resources")
@role_required("admin")
def resources():
    db = get_db()
    a = request.args
    q, skill, status, link, rtype = (a.get(k, "").strip()[:80] for k in ("q", "skill", "status", "link", "type"))
    sql, params = ("SELECT lr.*, (SELECT COUNT(*) FROM user_resources ur WHERE ur.resource_id = lr.id AND ur.is_saved = 1) AS saves "
                   "FROM learning_resources lr WHERE 1=1"), []
    if q:
        sql += " AND (lr.title LIKE ? OR lr.platform LIKE ? OR lr.description LIKE ?)"
        params += [f"%{q}%"] * 3
    if skill:
        sql += " AND lr.skill = ?"
        params.append(skill.lower())
    if status in ("active", "inactive"):
        sql += " AND lr.is_active = ?"
        params.append(1 if status == "active" else 0)
    if link in ("OK", "Broken", "Unchecked"):
        sql += " AND lr.link_status = ?"
        params.append(link)
    if rtype in config.LEARNING_TYPES:
        sql += " AND lr.resource_type = ?"
        params.append(rtype)
    page = max(1, a.get("page", 1, type=int) or 1)
    total = db.execute("SELECT COUNT(*) FROM (" + sql + ")", params).fetchone()[0]
    per = 25
    pages = max(1, -(-total // per))
    page = min(page, pages)
    rows = db.execute(sql + " ORDER BY lr.skill, lr.id LIMIT ? OFFSET ?", params + [per, (page - 1) * per]).fetchall()
    skills = [r[0] for r in db.execute("SELECT DISTINCT skill FROM learning_resources ORDER BY skill")]
    counts = db.execute("SELECT COUNT(*), SUM(is_active), SUM(link_status='Broken'), SUM(link_status='Unchecked') "
                        "FROM learning_resources").fetchone()
    args = a.to_dict()
    args.pop("page", None)
    return render_template("admin/resources.html", resources=rows, skills=skills, f=a, total=total, page=page, pages=pages,
                           counts=counts, page_args=args, types=config.LEARNING_TYPES)


def _resource_form(resource, editing, status=200):
    return render_template("admin/resource_form.html", r=resource, editing=editing, categories=config.LEARNING_CATEGORIES,
                           types=config.LEARNING_TYPES, levels=config.LEARNING_LEVELS, prices=config.PRICE_STATUSES), status


@bp.route("/resources/new", methods=["GET", "POST"])
@role_required("admin")
def new_resource():
    db = get_db()
    if request.method == "POST":
        data, errors = _validate_resource(request.form)
        if not errors and db.execute("SELECT 1 FROM learning_resources WHERE title=? AND skill=? AND url=?",
                                     (data["title"], data["skill"], data["url"])).fetchone():
            errors.append("This resource already exists for that skill.")
        if errors:
            for e in errors:
                flash(e, "error")
            return _resource_form(request.form, False, 400)
        db.execute(f"INSERT INTO learning_resources ({', '.join(RES_FIELDS)}, is_active, admin_edited, updated_at) "
                   f"VALUES ({', '.join('?' * len(RES_FIELDS))}, ?, 1, ?)",
                   [data[k] for k in RES_FIELDS] + [data["is_active"], _now()])
        db.execute("DELETE FROM resource_tombstones WHERE title=? AND skill=? AND url=?", (data["title"], data["skill"], data["url"]))
        db.commit()
        flash(f"Resource added: {data['title']}.", "success")
        return redirect(url_for("admin_tools.resources", skill=data["skill"]))
    prefill = {"skill": request.args.get("skill", ""), "category": "Programming", "resource_type": "Course",
               "difficulty": "Beginner", "price_status": "Free", "is_active": 1}
    return _resource_form(prefill, False)


def _resource(db, rid):
    row = db.execute("SELECT * FROM learning_resources WHERE id = ?", (rid,)).fetchone()
    if row is None:
        abort(404)
    return row


@bp.route("/resources/<int:rid>/edit", methods=["GET", "POST"])
@role_required("admin")
def edit_resource(rid):
    db = get_db()
    row = _resource(db, rid)
    if request.method == "POST":
        data, errors = _validate_resource(request.form)
        if errors:
            for e in errors:
                flash(e, "error")
            return _resource_form({**dict(row), **request.form.to_dict()}, True, 400)
        link_changed = data["url"] != row["url"]
        db.execute(f"UPDATE learning_resources SET {', '.join(k + '=?' for k in RES_FIELDS)}, is_active=?, admin_edited=1, "
                   f"updated_at=?, link_status=CASE WHEN ? THEN 'Unchecked' ELSE link_status END WHERE id=?",
                   [data[k] for k in RES_FIELDS] + [data["is_active"], _now(), 1 if link_changed else 0, rid])
        db.commit()
        flash("Resource saved.", "success")
        return redirect(safe_next(request.form.get("next")) or url_for("admin_tools.resources", skill=data["skill"]))
    return _resource_form(dict(row), True)


@bp.route("/resources/<int:rid>/toggle", methods=["POST"])
@role_required("admin")
def toggle_resource(rid):
    db = get_db()
    row = _resource(db, rid)
    db.execute("UPDATE learning_resources SET is_active = ?, admin_edited = 1, updated_at = ? WHERE id = ?",
               (0 if row["is_active"] else 1, _now(), rid))
    db.commit()
    flash(f"{'Deactivated' if row['is_active'] else 'Activated'}: {row['title']}." +
          (" Seekers no longer see it." if row["is_active"] else ""), "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin_tools.resources"))


@bp.route("/resources/<int:rid>/delete", methods=["POST"])
@role_required("admin")
def delete_resource(rid):
    db = get_db()
    row = _resource(db, rid)
    db.execute("INSERT OR IGNORE INTO resource_tombstones (title, skill, url) VALUES (?,?,?)", (row["title"], row["skill"], row["url"]))
    db.execute("DELETE FROM learning_resources WHERE id = ?", (rid,))
    db.commit()
    flash(f"Deleted: {row['title']}. It will not come back from the courses file.", "info")
    return redirect(safe_next(request.form.get("next")) or url_for("admin_tools.resources"))


def check_link(url):
    """Returns ('OK' | 'Broken', detail). Tries HEAD, then GET (some sites refuse HEAD)."""
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": "Mozilla/5.0 JobNexaLinkChecker/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return ("OK", f"HTTP {resp.status}") if resp.status < 400 else ("Broken", f"HTTP {resp.status}")
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code in (403, 405, 429, 501):
                continue
            if e.code in (401, 403, 429):
                return "OK", f"HTTP {e.code} (site blocks automatic checks, the page exists)"
            return "Broken", f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            return "Broken", f"Could not open: {getattr(e, 'reason', e)}"
    return "Broken", "No response"


@bp.route("/resources/<int:rid>/verify", methods=["POST"])
@role_required("admin")
def verify_resource(rid):
    db = get_db()
    row = _resource(db, rid)
    result, detail = check_link(row["url"])
    db.execute("UPDATE learning_resources SET link_status = ?, link_checked_at = ? WHERE id = ?", (result, _now(), rid))
    db.commit()
    flash(f"Link {'works' if result == 'OK' else 'is broken'}: {row['title']} ({detail}).", "success" if result == "OK" else "error")
    return redirect(safe_next(request.form.get("next")) or url_for("admin_tools.resources"))


@bp.route("/resources/verify-batch", methods=["POST"])
@role_required("admin")
def verify_batch():
    """Checks up to 15 unchecked (or oldest-checked) links per click so the page never hangs."""
    db = get_db()
    rows = db.execute("SELECT id, url FROM learning_resources ORDER BY link_status != 'Unchecked', link_checked_at LIMIT 15").fetchall()
    ok = broken = 0
    for r in rows:
        result, _ = check_link(r["url"])
        ok, broken = ok + (result == "OK"), broken + (result == "Broken")
        db.execute("UPDATE learning_resources SET link_status = ?, link_checked_at = ? WHERE id = ?", (result, _now(), r["id"]))
    db.commit()
    flash(f"Checked {len(rows)} links: {ok} working, {broken} broken.", "success" if not broken else "info")
    return redirect(url_for("admin_tools.resources", link="Broken" if broken else None))


# ---------------------------------------------------------------- Page 27: AI recommendation management
AI_TABS = ("overview", "weights", "skills", "categories", "mapping", "logs", "errors", "feedback", "changes")


@bp.route("/ai")
@role_required("admin")
def ai():
    db = get_db()
    tab = request.args.get("tab", "overview")
    tab = tab if tab in AI_TABS else "overview"
    ctx = {"tab": tab, "version": ss.current_version(db), "algorithm": ss.ALGORITHM_VERSION}
    gem_ok, gem_msg = gem.status(db)
    ctx.update(gem_ok=gem_ok, gem_msg=gem_msg, gem_model=ss.get(db, "gemini_model"), gem_key=bool(gem.api_key()))
    stats = db.execute("SELECT COUNT(*), COUNT(DISTINCT user_id), AVG(top_score), AVG(avg_score), AVG(duration_ms), "
                       "SUM(1 - ok) FROM rec_logs WHERE created_at >= datetime('now', 'localtime', '-30 days')").fetchone()
    fb = db.execute("SELECT COUNT(*), COALESCE(SUM(helpful), 0) FROM rec_feedback").fetchone()
    ai_calls = db.execute("SELECT COUNT(*), SUM(cached), SUM(1 - ok), AVG(CASE WHEN cached = 0 AND ok = 1 THEN duration_ms END) "
                          "FROM ai_logs WHERE created_at >= datetime('now', 'localtime', '-30 days')").fetchone()
    ctx.update(stats=stats, fb=fb, ai_calls=ai_calls)
    if tab == "overview":
        from blueprints.admin import series
        labels, runs = series(db, "created_at", "rec_logs")
        _, errs = series(db, "created_at", "rec_logs", "ok = 0")
        ctx["chart"] = {"type": "bar", "labels": labels, "unit": "runs", "series": [{"name": "Recommendation runs", "values": runs}]}
        ctx["err_total"] = sum(errs) + (ai_calls[2] or 0)
    if tab == "weights":
        ctx["weights"] = ss.weights(db)
        ctx["defaults"] = config.WEIGHTS
        ctx["labels"] = {"skills": "Technical skills", "similarity": "Profile similarity (KNN)", "education": "Education and degree",
                         "experience": "Work experience", "projects": "Projects", "interests": "Career interests",
                         "location": "Location and work mode", "job_type": "Job type",
                         "title_industry": "Desired title and industry", "salary": "Salary range"}
    if tab == "skills":
        cat_map = ss.skill_category_map(db)
        q = request.args.get("q", "").strip().lower()
        rows = db.execute("SELECT name, SUM(seekers) AS seekers, SUM(jobs) AS jobs FROM ("
                          "SELECT name, COUNT(DISTINCT user_id) AS seekers, 0 AS jobs FROM user_skills GROUP BY name UNION ALL "
                          "SELECT name, 0, COUNT(DISTINCT job_id) FROM job_skills GROUP BY name) GROUP BY name ORDER BY jobs DESC, seekers DESC").fetchall()
        ctx["skills"] = [{"name": r["name"], "seekers": r["seekers"], "jobs": r["jobs"], "category": cat_map.get(r["name"], "Other")}
                         for r in rows if not q or q in r["name"]]
        ctx["q"] = q
        ctx["skill_cats"] = sorted(set(config.SKILL_CATEGORIES) | {r[0] for r in db.execute("SELECT DISTINCT category FROM skill_categories")})
    if tab == "categories":
        interest = {}
        for (i,) in db.execute("SELECT interests FROM profiles WHERE interests != ''"):
            for c in i.split(","):
                interest[c] = interest.get(c, 0) + 1
        jobs = {r[0]: (r[1], r[2]) for r in db.execute("SELECT category, COUNT(*), SUM(is_active) FROM jobs GROUP BY category")}
        apps = dict(db.execute("SELECT j.category, COUNT(*) FROM applications a JOIN jobs j ON j.id = a.job_id GROUP BY j.category").fetchall())
        ctx["categories"] = [{"name": c, "icon": config.CATEGORY_ICONS.get(c, "💼"), "jobs": jobs.get(c, (0, 0))[0],
                              "active": jobs.get(c, (0, 0))[1] or 0, "interested": interest.get(c, 0), "applications": apps.get(c, 0)}
                             for c in config.CATEGORIES]
    if tab == "mapping":
        demand = db.execute("SELECT js.name, COUNT(DISTINCT js.job_id) AS jobs FROM job_skills js JOIN jobs j ON j.id = js.job_id "
                            "WHERE j.is_active = 1 GROUP BY js.name ORDER BY jobs DESC").fetchall()
        res = {r[0]: (r[1], r[2]) for r in db.execute("SELECT skill, COUNT(*), SUM(is_active) FROM learning_resources GROUP BY skill")}
        ctx["mapping"] = [{"skill": d["name"], "jobs": d["jobs"], "resources": res.get(d["name"], (0, 0))[0],
                           "active": res.get(d["name"], (0, 0))[1] or 0} for d in demand]
        ctx["unmapped"] = sum(1 for m in ctx["mapping"] if not m["active"])
    if tab == "logs":
        ctx["logs"] = db.execute("SELECT * FROM rec_logs ORDER BY id DESC LIMIT 100").fetchall()
        ctx["ai_logs"] = db.execute("SELECT * FROM ai_logs ORDER BY id DESC LIMIT 50").fetchall()
    if tab == "errors":
        ctx["rec_errors"] = db.execute("SELECT * FROM rec_logs WHERE ok = 0 ORDER BY id DESC LIMIT 100").fetchall()
        ctx["ai_errors"] = db.execute("SELECT * FROM ai_logs WHERE ok = 0 ORDER BY id DESC LIMIT 100").fetchall()
    if tab == "feedback":
        ctx["feedback"] = db.execute("SELECT f.*, j.title, j.category FROM rec_feedback f JOIN jobs j ON j.id = f.job_id "
                                     "ORDER BY f.created_at DESC LIMIT 100").fetchall()
        ctx["by_reason"] = db.execute("SELECT reason, COUNT(*) AS n FROM rec_feedback WHERE helpful = 0 AND reason != '' "
                                      "GROUP BY reason ORDER BY n DESC").fetchall()
        ctx["by_category"] = db.execute("SELECT j.category, COUNT(*) AS n, SUM(f.helpful) AS up FROM rec_feedback f "
                                        "JOIN jobs j ON j.id = f.job_id GROUP BY j.category ORDER BY n DESC").fetchall()
    if tab == "changes":
        ctx["changes"] = db.execute("SELECT c.*, u.name AS who FROM config_changes c LEFT JOIN users u ON u.id = c.changed_by "
                                    "WHERE c.area IN ('ai_weights', 'skill_category', 'ai_config') ORDER BY c.id DESC LIMIT 100").fetchall()
    return render_template("admin/ai.html", **ctx)


@bp.route("/ai/weights", methods=["POST"])
@role_required("admin")
def save_weights():
    db = get_db()
    if request.form.get("reset") == "1":
        version = ss.reset_weights(db, g.user["id"], request.form.get("reason", "").strip() or "Reset to defaults")
        db.commit()
        flash(f"Weights reset to the defaults (configuration version {version}). Recommendations refresh on next visit.", "success")
        return redirect(url_for("admin_tools.ai", tab="weights"))
    version, errors = ss.save_weights(db, request.form, g.user["id"])
    if errors:
        for e in errors:
            flash(e, "error" if e != "Nothing changed." else "info")
    else:
        db.commit()
        flash(f"Matching weights saved as configuration version {version}. Every seeker's recommendations will refresh "
              "with the new weights.", "success")
    return redirect(url_for("admin_tools.ai", tab="weights"))


@bp.route("/ai/skills", methods=["POST"])
@role_required("admin")
def save_skill_category():
    db = get_db()
    skill = (normalize_skills(request.form.get("skill", "")) or [""])[0]
    category = request.form.get("category", "").strip()
    new_cat = request.form.get("new_category", "").strip()
    if new_cat:
        category = new_cat[:40]
    if not skill or not 2 <= len(category) <= 40:
        flash("Choose a skill and a category (2-40 characters).", "error")
        return redirect(url_for("admin_tools.ai", tab="skills"))
    old = ss.skill_category(db, skill)
    if old != category:
        db.execute("INSERT INTO skill_categories (skill, category) VALUES (?,?) ON CONFLICT(skill) DO UPDATE SET category=excluded.category",
                   (skill, category))
        db.execute("UPDATE user_skills SET category = ? WHERE name = ?", (category, skill))
        ss.log_change(db, "skill_category", skill, old, category, "Skill category changed", g.user["id"])
        db.commit()
        flash(f"“{skill}” is now in {category}.", "success")
    return redirect(url_for("admin_tools.ai", tab="skills", q=request.form.get("q") or None))


@bp.route("/ai/test", methods=["POST"])
@role_required("admin")
def test_gemini():
    db = get_db()
    ok, detail = gem.test_connection(db)
    flash(f"Gemini works: {detail}" if ok else f"Gemini test failed: {detail}", "success" if ok else "error")
    return redirect(url_for("admin_tools.ai"))


# ---------------------------------------------------------------- Page 28: reports and analytics
@bp.route("/analytics")
@role_required("admin")
def analytics():
    db = get_db()
    start, end = rpt.date_range(request.args)
    key = request.args.get("report", "registrations")
    key = key if key in rpt.REPORTS else "registrations"
    report = rpt.build(db, key, start, end)
    lines, _ = rpt.summary(db, start, end)
    ai_text = None
    if request.args.get("ai") == "1":
        _, figures = rpt.summary(db, start, end)
        ai_text, err = gem.generate(db, "report_summary", gem.report_summary_prompt({"from": start, "to": end, **figures}),
                                    [start, end, figures], 700)
        if err:
            flash(f"AI summary unavailable: {err} The built-in summary is shown instead.", "info")
    ok, _ = gem.status(db)
    return render_template("admin/analytics.html", reports=rpt.REPORTS, key=key, report=report, start=start, end=end,
                           summary=lines, ai_text=ai_text, gem_ok=ok)


@bp.route("/analytics/<key>.csv")
@role_required("admin")
def analytics_csv(key):
    if key not in rpt.REPORTS:
        abort(404)
    db = get_db()
    start, end = rpt.date_range(request.args)
    report = rpt.build(db, key, start, end)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"{rpt.REPORTS[key]} - JobNexa AI", f"{start} to {end}", "aggregated data, no personal information"])
    w.writerow(report["columns"])
    w.writerows(report["rows"])
    w.writerow([])
    for k, v in report["totals"].items():
        w.writerow([k, v])
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=jobnexa_{key}_{start}_to_{end}.csv"})
