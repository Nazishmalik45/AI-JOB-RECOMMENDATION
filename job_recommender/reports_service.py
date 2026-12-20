"""Page 28 reports. Every report is aggregated (counts, averages, top lists); none contains names, e-mails
or other personal details, so reports can be downloaded and shared safely."""
import json
from collections import Counter
from datetime import datetime, timedelta

REPORTS = {
    "registrations": "User Registration Report",
    "job_postings": "Job Posting Report",
    "applications": "Application Report",
    "popular_skills": "Popular Skills Report",
    "categories": "Most Requested Job Categories",
    "recommendations": "Recommendation Usage Report",
    "skill_gaps": "Skill Gap Trends",
}


def date_range(args):
    """Validated (from, to) as YYYY-MM-DD, defaulting to the last 30 days."""
    today = datetime.now().date()
    def parse(v, default):
        try:
            return datetime.strptime(v, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return default
    start = parse(args.get("from"), today - timedelta(days=29))
    end = parse(args.get("to"), today)
    if start > end:
        start, end = end, start
    if (end - start).days > 730:
        start = end - timedelta(days=730)
    return start.isoformat(), end.isoformat()


def _days(start, end):
    d0, d1 = datetime.strptime(start, "%Y-%m-%d"), datetime.strptime(end, "%Y-%m-%d")
    out = []
    while d0 <= d1:
        out.append(d0.strftime("%Y-%m-%d"))
        d0 += timedelta(days=1)
    return out


def _daily(db, table, col, start, end, where="1=1", params=()):
    rows = db.execute(f"SELECT substr({col},1,10) AS d, COUNT(*) FROM {table} WHERE {where} AND substr({col},1,10) BETWEEN ? AND ? "
                      f"GROUP BY d", (*params, start, end)).fetchall()
    return {r[0]: r[1] for r in rows}


def build(db, key, start, end):
    """Returns {title, columns, rows, chart, totals}. rows are plain lists (CSV-ready)."""
    days = _days(start, end)
    if key == "registrations":
        s = _daily(db, "users", "created_at", start, end, "role='seeker'")
        r = _daily(db, "users", "created_at", start, end, "role='recruiter'")
        rows = [[d, s.get(d, 0), r.get(d, 0), s.get(d, 0) + r.get(d, 0)] for d in days]
        return {"columns": ["Date", "Job seekers", "Recruiters", "Total"], "rows": rows,
                "chart": {"type": "line", "labels": days, "unit": "sign-ups",
                          "series": [{"name": "Job seekers", "values": [x[1] for x in rows]},
                                     {"name": "Recruiters", "values": [x[2] for x in rows]}]},
                "totals": {"Job seekers": sum(x[1] for x in rows), "Recruiters": sum(x[2] for x in rows)}}
    if key == "job_postings":
        posted = _daily(db, "jobs", "created_at", start, end)
        status = db.execute("SELECT status, COUNT(*) FROM jobs WHERE substr(created_at,1,10) BETWEEN ? AND ? GROUP BY status",
                            (start, end)).fetchall()
        rows = [[d, posted.get(d, 0)] for d in days]
        return {"columns": ["Date", "Jobs posted"], "rows": rows,
                "chart": {"type": "bar", "labels": days, "unit": "jobs", "series": [{"name": "Jobs posted", "values": [x[1] for x in rows]}]},
                "totals": {"Jobs posted": sum(x[1] for x in rows), **{f"Now {k}": v for k, v in status}}}
    if key == "applications":
        a = _daily(db, "applications", "applied_at", start, end)
        status = db.execute("SELECT status, COUNT(*) FROM applications WHERE substr(applied_at,1,10) BETWEEN ? AND ? GROUP BY status",
                            (start, end)).fetchall()
        rows = [[d, a.get(d, 0)] for d in days]
        return {"columns": ["Date", "Applications"], "rows": rows,
                "chart": {"type": "line", "labels": days, "unit": "applications", "series": [{"name": "Applications", "values": [x[1] for x in rows]}]},
                "totals": {"Applications": sum(x[1] for x in rows), **{k: v for k, v in status}}}
    if key == "popular_skills":
        have = dict(db.execute("SELECT s.name, COUNT(DISTINCT s.user_id) FROM user_skills s JOIN users u ON u.id = s.user_id "
                               "WHERE u.role = 'seeker' GROUP BY s.name").fetchall())
        need = dict(db.execute("SELECT js.name, COUNT(*) FROM job_skills js JOIN jobs j ON j.id = js.job_id "
                               "WHERE substr(j.created_at,1,10) BETWEEN ? AND ? GROUP BY js.name", (start, end)).fetchall())
        names = sorted(set(have) | set(need), key=lambda n: -(need.get(n, 0) * 2 + have.get(n, 0)))[:25]
        rows = [[n, need.get(n, 0), have.get(n, 0), need.get(n, 0) - have.get(n, 0)] for n in names]
        top = rows[:12]
        return {"columns": ["Skill", "Jobs requiring it", "Seekers who have it", "Demand minus supply"], "rows": rows,
                "chart": {"type": "hbar", "labels": [x[0] for x in top], "unit": "jobs",
                          "series": [{"name": "Jobs requiring it", "values": [x[1] for x in top]}]},
                "totals": {"Skills listed": len(rows)}}
    if key == "categories":
        apps = dict(db.execute("SELECT j.category, COUNT(*) FROM applications a JOIN jobs j ON j.id = a.job_id "
                               "WHERE substr(a.applied_at,1,10) BETWEEN ? AND ? GROUP BY j.category", (start, end)).fetchall())
        searches = dict(db.execute("SELECT category, COUNT(*) FROM search_logs WHERE category != '' AND substr(created_at,1,10) "
                                   "BETWEEN ? AND ? GROUP BY category", (start, end)).fetchall())
        interest = Counter()
        for (i,) in db.execute("SELECT interests FROM profiles WHERE interests != ''"):
            interest.update(x for x in i.split(",") if x)
        jobs = dict(db.execute("SELECT category, COUNT(*) FROM jobs WHERE is_active = 1 GROUP BY category").fetchall())
        names = sorted(set(apps) | set(searches) | set(interest) | set(jobs), key=lambda n: -(apps.get(n, 0) * 3 + searches.get(n, 0) + interest[n]))
        rows = [[n, apps.get(n, 0), searches.get(n, 0), interest[n], jobs.get(n, 0)] for n in names]
        top = rows[:12]
        return {"columns": ["Category", "Applications", "Searches", "Seekers interested", "Active jobs"], "rows": rows,
                "chart": {"type": "hbar", "labels": [x[0] for x in top], "unit": "applications",
                          "series": [{"name": "Applications", "values": [x[1] for x in top]}]},
                "totals": {"Applications": sum(apps.values()), "Searches": sum(searches.values())}}
    if key == "recommendations":
        runs = db.execute("SELECT substr(created_at,1,10) AS d, COUNT(*), COUNT(DISTINCT user_id), AVG(top_score), AVG(duration_ms), "
                          "SUM(1 - ok) FROM rec_logs WHERE substr(created_at,1,10) BETWEEN ? AND ? GROUP BY d", (start, end)).fetchall()
        by_day = {r[0]: r for r in runs}
        fb = db.execute("SELECT COUNT(*), COALESCE(SUM(helpful),0) FROM rec_feedback WHERE substr(created_at,1,10) BETWEEN ? AND ?",
                        (start, end)).fetchone()
        rows = [[d, by_day[d][1] if d in by_day else 0, by_day[d][2] if d in by_day else 0,
                 round(by_day[d][3] or 0, 1) if d in by_day else 0, int(by_day[d][4] or 0) if d in by_day else 0,
                 by_day[d][5] if d in by_day else 0] for d in days]
        return {"columns": ["Date", "Runs", "Seekers", "Avg top match %", "Avg time (ms)", "Errors"], "rows": rows,
                "chart": {"type": "bar", "labels": days, "unit": "runs", "series": [{"name": "Recommendation runs", "values": [x[1] for x in rows]}]},
                "totals": {"Runs": sum(x[1] for x in rows), "Errors": sum(x[5] for x in rows), "Feedback": fb[0],
                           "Helpful %": round(100 * fb[1] / fb[0]) if fb[0] else "-"}}
    if key == "skill_gaps":
        missing = Counter()
        for uid, details in db.execute(
                "SELECT r.user_id, r.details FROM rec_results r JOIN rec_runs rr ON rr.user_id = r.user_id "
                "WHERE substr(rr.generated_at,1,10) BETWEEN ? AND ? ORDER BY r.user_id, r.match_percent DESC", (start, end)):
            missing.update(json.loads(details or "{}").get("missing_skills", [])[:5])
        progress = dict(db.execute("SELECT status, COUNT(*) FROM skill_gap_progress GROUP BY status").fetchall())
        learning = dict(db.execute("SELECT status, COUNT(*) FROM user_resources WHERE substr(updated_at,1,10) BETWEEN ? AND ? "
                                   "GROUP BY status", (start, end)).fetchall())
        rows = [[s, n] for s, n in missing.most_common(25)]
        top = rows[:12]
        return {"columns": ["Missing skill", "Times missing in seekers' recommended jobs"], "rows": rows,
                "chart": {"type": "hbar", "labels": [x[0] for x in top], "unit": "times missing",
                          "series": [{"name": "Times missing", "values": [x[1] for x in top]}]},
                "totals": {**{f"Skill gap: {k}": v for k, v in progress.items()}, **{f"Learning: {k}": v for k, v in learning.items()}}}
    raise KeyError(key)


def summary(db, start, end):
    """Rule-based summary of all reports (always available; Gemini can rewrite it in prose)."""
    figures = {}
    lines = []
    for key in REPORTS:
        rep = build(db, key, start, end)
        figures[REPORTS[key]] = {"totals": rep["totals"], "top": rep["rows"][:5] if key in ("popular_skills", "categories", "skill_gaps") else None}
    reg = figures["User Registration Report"]["totals"]
    lines.append(f"{reg['Job seekers'] + reg['Recruiters']} new accounts ({reg['Job seekers']} job seekers, {reg['Recruiters']} recruiters).")
    lines.append(f"{figures['Job Posting Report']['totals']['Jobs posted']} jobs posted and "
                 f"{figures['Application Report']['totals']['Applications']} applications submitted.")
    cats = figures["Most Requested Job Categories"]["top"]
    if cats:
        lines.append(f"Most requested category: {cats[0][0]} ({cats[0][1]} applications, {cats[0][3]} interested seekers).")
    skills = figures["Popular Skills Report"]["top"]
    if skills:
        gap = max(skills, key=lambda r: r[3])
        lines.append(f"Most required skill: {skills[0][0]} (in {skills[0][1]} jobs). Biggest shortage: {gap[0]} "
                     f"({gap[1]} jobs need it, {gap[2]} seekers have it).")
    rec = figures["Recommendation Usage Report"]["totals"]
    helpful = f" ({rec['Helpful %']}% helpful)" if rec["Feedback"] else ""
    lines.append(f"{rec['Runs']} recommendation runs with {rec['Errors']} errors; {rec['Feedback']} feedback votes{helpful}.")
    gaps = figures["Skill Gap Trends"]["top"]
    if gaps:
        lines.append("Most common missing skills: " + ", ".join(f"{g[0]} ({g[1]})" for g in gaps[:3]) + ".")
    return lines, figures
