"""Page 15: Event-driven notifications and per-user notification preferences.

Notifications are only created when the matching real event occurs (never fabricated or seeded).
Dedupe keys prevent repeat reminders for the same state (e.g., same saved job deadline or same
profile completion percentage).
"""
from datetime import date, datetime

import config


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_preferences(db, user_id, types=None):
    """Return {kind: bool} for every known notification type (default True)."""
    stored = {r["kind"]: bool(r["enabled"]) for r in db.execute(
        "SELECT kind, enabled FROM notification_prefs WHERE user_id = ?", (user_id,))}
    return {kind: stored.get(kind, True) for kind in (types or config.NOTIFICATION_TYPES)}


def save_preferences(db, user_id, enabled_kinds, types=None):
    enabled = set(enabled_kinds)
    for kind in (types or config.NOTIFICATION_TYPES):
        db.execute(
            "INSERT INTO notification_prefs (user_id, kind, enabled) VALUES (?,?,?) "
            "ON CONFLICT(user_id, kind) DO UPDATE SET enabled=excluded.enabled",
            (user_id, kind, 1 if kind in enabled else 0),
        )


def is_enabled(db, user_id, kind):
    if kind not in config.NOTIFICATION_TYPES and kind not in config.RECRUITER_NOTIFICATION_TYPES:
        return False
    row = db.execute(
        "SELECT enabled FROM notification_prefs WHERE user_id = ? AND kind = ?",
        (user_id, kind),
    ).fetchone()
    return True if row is None else bool(row["enabled"])


def create_notification(db, user_id, kind, title, body="", link="", dedupe_key=""):
    """Insert a notification if the user has that kind enabled and no duplicate exists."""
    if not is_enabled(db, user_id, kind):
        return False
    if dedupe_key:
        exists = db.execute(
            "SELECT 1 FROM notifications WHERE user_id = ? AND kind = ? AND dedupe_key = ?",
            (user_id, kind, dedupe_key),
        ).fetchone()
        if exists:
            return False
    db.execute(
        "INSERT INTO notifications (user_id, kind, title, body, link, dedupe_key, is_read, created_at) "
        "VALUES (?,?,?,?,?,?,0,?)",
        (user_id, kind, title[:140], body[:500], link[:200], dedupe_key[:120], _now()),
    )
    return True


def unread_count(db, user_id):
    return db.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
        (user_id,),
    ).fetchone()[0]


def list_notifications(db, user_id, unread_only=False):
    sql = "SELECT * FROM notifications WHERE user_id = ?"
    params = [user_id]
    if unread_only:
        sql += " AND is_read = 0"
    sql += " ORDER BY created_at DESC, id DESC"
    return db.execute(sql, params).fetchall()


# ------------------------------------------------------------------ real-event triggers
def notify_recommendations_updated(db, user_id, count, top_match=None):
    detail = f"Scored {count} open job{'s' if count != 1 else ''} against your profile."
    if top_match is not None:
        detail += f" Top match: {top_match}%."
    dedupe = f"rec:{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}:{count}"
    return create_notification(
        db, user_id, "new_recommendations",
        "New AI job recommendations ready",
        detail, "/seeker/recommendations", dedupe,
    )


def notify_application_status(db, user_id, job_id, job_title, status, source="internal", ref_id=None):
    link = f"/seeker/applications/{source}/{ref_id}" if ref_id else "/seeker/applications"
    dedupe = f"status:{source}:{ref_id or job_id}:{status}"
    return create_notification(
        db, user_id, "application_status",
        f"Application status updated: {status}",
        f"Your application for {job_title} was updated to '{status}'.",
        link, dedupe,
    )


def notify_new_matching_job(db, job_id, job_title, category, company):
    """Notify every active seeker whose chosen career interests include this job's category."""
    import settings_service as _ss
    if not _ss.get(db, "notify_matching_jobs"):
        return False
    rows = db.execute(
        "SELECT p.user_id, p.interests FROM profiles p JOIN users u ON u.id = p.user_id "
        "WHERE u.role = 'seeker' AND u.is_active = 1 AND p.interests != ''"
    ).fetchall()
    created = 0
    for r in rows:
        interests = {x.strip() for x in r["interests"].split(",") if x.strip()}
        if category in interests:
            where = f" at {company}" if company else ""
            ok = create_notification(
                db, r["user_id"], "new_matching_job",
                f"New {category} job: {job_title}",
                f"{job_title}{where} matches your selected career interest ({category}).",
                f"/jobs/{job_id}", f"job:{job_id}",
            )
            if ok:
                created += 1
    return created


def notify_skill_gap_events(db, user_id, job_id, job_title, missing_skills, weak_skills, resource_count):
    """Emit notifications after a real skill gap analysis finds actionable gaps/resources."""
    if missing_skills and resource_count:
        sample = ", ".join(missing_skills[:4])
        create_notification(
            db, user_id, "learning_resources",
            f"Learning resources suggested for {job_title}",
            f"Found {resource_count} resource(s) for missing skills: {sample}.",
            f"/seeker/resources?job_id={job_id}",
            f"learn:{job_id}:{','.join(sorted(missing_skills))}",
        )
    if missing_skills or weak_skills:
        parts = []
        if missing_skills:
            parts.append(f"missing: {', '.join(missing_skills[:4])}")
        if weak_skills:
            parts.append(f"beginner level: {', '.join(weak_skills[:4])}")
        create_notification(
            db, user_id, "skill_improvement",
            f"Skill improvement suggestions for {job_title}",
            f"Focus on {'; '.join(parts)} to raise your match score.",
            f"/seeker/skill-gap?job_id={job_id}",
            f"gap:{job_id}:{','.join(sorted(missing_skills))}|{','.join(sorted(weak_skills))}",
        )


def sync_reminders(db, user_id, completion_total):
    """Check real current state for profile-completion and saved-job-deadline reminders."""
    changed = False
    if completion_total < 100:
        bucket = (completion_total // 10) * 10
        if create_notification(
            db, user_id, "profile_completion",
            f"Your profile is {completion_total}% complete",
            "Complete the remaining sections to improve your AI job match accuracy.",
            "/seeker/profile", f"profile_pct:{bucket}",
        ):
            changed = True

    today = date.today()
    rows = db.execute(
        "SELECT j.id, j.title, j.company, j.application_deadline FROM saved_jobs s "
        "JOIN jobs j ON j.id = s.job_id "
        "WHERE s.user_id = ? AND j.is_active = 1 AND j.application_deadline != ''",
        (user_id,),
    ).fetchall()
    for r in rows:
        try:
            due = datetime.strptime(r["application_deadline"], "%Y-%m-%d").date()
        except ValueError:
            continue
        days_left = (due - today).days
        if 0 <= days_left <= config.DEADLINE_REMINDER_DAYS:
            when = "today" if days_left == 0 else ("tomorrow" if days_left == 1 else f"in {days_left} days")
            if create_notification(
                db, user_id, "saved_deadline",
                f"Deadline soon: {r['title']}",
                f"Saved job {r['title']} ({r['company'] or 'Company'}) closes {when} ({r['application_deadline']}).",
                f"/jobs/{r['id']}", f"deadline:{r['id']}:{r['application_deadline']}",
            ):
                changed = True
    if changed:
        db.commit()


# ---------------------------------------------------------------- recruiter notifications
def notify_new_applicant(db, job_id, applicant_name, application_id):
    import settings_service as _ss
    if not _ss.get(db, "notify_new_applicants"):
        return False
    job = db.execute("SELECT title, posted_by FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None or job["posted_by"] is None:
        return False
    return create_notification(db, job["posted_by"], "new_applicant", f"New applicant for {job['title']}",
                               f"{applicant_name} applied. Review their profile and skill fit.",
                               f"/recruiter/jobs/{job_id}/applicants", f"app:{application_id}")


def notify_job_review(db, job_id, approved, note=""):
    job = db.execute("SELECT title, posted_by FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None or job["posted_by"] is None:
        return False
    if approved:
        return create_notification(db, job["posted_by"], "job_review", f"Approved: {job['title']}",
                                   "Your job is now published and visible to job seekers.",
                                   f"/recruiter/jobs/{job_id}/preview", f"review:{job_id}:{_now()}")
    return create_notification(db, job["posted_by"], "job_review", f"Changes requested: {job['title']}",
                               note or "An admin asked for changes before publishing.",
                               f"/recruiter/jobs/{job_id}/edit", f"review:{job_id}:{_now()}")
