"""Platform settings (Page 29 admin settings) and AI configuration (Page 27), stored in the database.

Every change is written to ``config_changes`` with who changed it, the old and new value and a version
number, so it is always possible to see how recommendation behaviour changed over time.
"""
import json
from datetime import datetime

from flask import g

import config

ALGORITHM_VERSION = "JobNexa Match 3.0 (KNN cosine similarity + weighted factor scoring)"

# key: (default, type, label, help)
SETTINGS = {
    # platform configuration
    "registrations_open": (True, bool, "Allow new registrations", "When off, the Register page explains that sign-ups are paused."),
    "job_approval_required": (config.JOB_APPROVAL_REQUIRED, bool, "Jobs need admin approval",
                              "Recruiters' jobs go to the review queue before they are published."),
    "verified_auto_publish": (False, bool, "Verified recruiters publish directly",
                              "Jobs from recruiters you approved skip the review queue."),
    "announcement": ("", str, "Site announcement banner", "Shown at the top of every page. Leave empty to hide."),
    "support_email": ("support@jobnexa.local", str, "Support e-mail", "Shown on the Contact page."),
    # notification configuration
    "email_enabled": (True, bool, "Send e-mails", "Turn off to keep every notification in the app only."),
    "notify_matching_jobs": (True, bool, "New matching job alerts", "Tell seekers when a new job matches their interests."),
    "notify_interviews": (True, bool, "Interview notifications", "Tell candidates when interviews are scheduled, changed or cancelled."),
    "notify_new_applicants": (True, bool, "New applicant alerts", "Tell recruiters when someone applies."),
    # security
    "max_login_attempts": (config.MAX_LOGIN_ATTEMPTS, int, "Failed sign-ins before lock-out", "3 to 20."),
    "lockout_minutes": (config.LOCKOUT_MINUTES, int, "Lock-out time (minutes)", "5 to 240."),
    "session_hours": (min(config.REMEMBER_DAYS * 24, 720), int, "\"Remember me\" keeps people signed in for (hours)", "1 to 720."),
    # AI / Gemini
    "gemini_enabled": (True, bool, "Use Gemini AI", "Adds AI career advice, learning plans, candidate summaries and report summaries."),
    "gemini_model": (config.GEMINI_MODEL, str, "Gemini model", "For example gemini-3.8-flash."),
}
RANGES = {"max_login_attempts": (3, 20), "lockout_minutes": (5, 240), "session_hours": (1, 720)}


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _decode(key, raw):
    default, kind = SETTINGS[key][0], SETTINGS[key][1]
    try:
        if kind is bool:
            return raw in ("1", "true", "True")
        if kind is int:
            return int(raw)
        return raw
    except (TypeError, ValueError):
        return default


def all_settings(db):
    cache = getattr(g, "_settings", None) if g else None
    if cache is not None:
        return cache
    stored = {r["key"]: r["value"] for r in db.execute("SELECT key, value FROM platform_settings")}
    out = {k: (_decode(k, stored[k]) if k in stored else v[0]) for k, v in SETTINGS.items()}
    try:
        g._settings = out
    except RuntimeError:
        pass
    return out


def get(db, key):
    return all_settings(db)[key]


def current_version(db):
    return db.execute("SELECT COALESCE(MAX(version), 0) FROM config_changes").fetchone()[0]


def log_change(db, area, item, old, new, reason, user_id, bump=True):
    version = current_version(db) + (1 if bump else 0)
    db.execute("INSERT INTO config_changes (area, item, old_value, new_value, reason, version, changed_by, created_at) "
               "VALUES (?,?,?,?,?,?,?,?)", (area, item, str(old)[:500], str(new)[:500], reason[:300], version, user_id, _now()))
    return version


def save_settings(db, form, user_id, keys):
    """Validate and store the given setting keys from a form. Returns (changed, errors)."""
    current = all_settings(db)
    changed, errors = [], []
    for key in keys:
        default, kind, label, _ = SETTINGS[key]
        if kind is bool:
            value = form.get(key) == "1"
        elif kind is int:
            try:
                value = int(form.get(key, ""))
                lo, hi = RANGES.get(key, (0, 10 ** 6))
                if not lo <= value <= hi:
                    raise ValueError
            except ValueError:
                errors.append(f"{label}: enter a whole number between {RANGES.get(key, (0, 0))[0]} and {RANGES.get(key, (0, 0))[1]}.")
                continue
        else:
            value = form.get(key, "").strip()[:300]
            if key == "gemini_model" and value and not all(c.isalnum() or c in "-._" for c in value):
                errors.append("Gemini model names only use letters, numbers, dots and dashes.")
                continue
            if key == "gemini_model" and not value:
                value = config.GEMINI_MODEL
        if value != current[key]:
            raw = ("1" if value else "0") if kind is bool else str(value)
            db.execute("INSERT INTO platform_settings (key, value, updated_by, updated_at) VALUES (?,?,?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, "
                       "updated_at=excluded.updated_at", (key, raw, user_id, _now()))
            log_change(db, "ai_config" if key.startswith("gemini") else "platform", key, current[key], value,
                       "Changed in admin settings", user_id, bump=key.startswith("gemini"))
            changed.append(label)
    g._settings = None
    return changed, errors


# ---------------------------------------------------------------- AI matching weights (Page 27)
def weights(db):
    cache = getattr(g, "_weights", None) if g else None
    if cache is not None:
        return cache
    row = db.execute("SELECT value FROM platform_settings WHERE key = 'match_weights'").fetchone()
    w = dict(config.WEIGHTS)
    if row:
        try:
            stored = json.loads(row["value"])
            if set(stored) == set(config.WEIGHTS) and abs(sum(stored.values()) - 1) < 0.001:
                w = {k: float(v) for k, v in stored.items()}
        except (ValueError, TypeError):
            pass
    try:
        g._weights = w
    except RuntimeError:
        pass
    return w


def save_weights(db, form, user_id):
    """Weights are entered as whole percentages that must add up to 100."""
    errors, new = [], {}
    for key in config.WEIGHTS:
        try:
            v = int(form.get(f"w_{key}", ""))
            if not 0 <= v <= 60:
                raise ValueError
            new[key] = v
        except ValueError:
            errors.append(f"{key.replace('_', ' ').title()}: enter a whole number from 0 to 60.")
    if not errors and sum(new.values()) != 100:
        errors.append(f"The weights must add up to 100% (they add up to {sum(new.values())}%).")
    if not errors and new.get("skills", 0) < 10:
        errors.append("Technical skills should keep at least 10% so matches still reflect the job's requirements.")
    reason = form.get("reason", "").strip()
    if not errors and len(reason) < 5:
        errors.append("Write a short reason for the change (at least 5 characters). It is kept in the change log.")
    if errors:
        return None, errors
    old = weights(db)
    frac = {k: v / 100 for k, v in new.items()}
    if all(abs(old[k] - frac[k]) < 1e-9 for k in frac):
        return None, ["Nothing changed."]
    db.execute("INSERT INTO platform_settings (key, value, updated_by, updated_at) VALUES ('match_weights', ?, ?, ?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
               (json.dumps(frac), user_id, _now()))
    diff = ", ".join(f"{k} {round(old[k] * 100)}→{new[k]}" for k in new if round(old[k] * 100) != new[k])
    version = log_change(db, "ai_weights", "match_weights", json.dumps({k: round(v * 100) for k, v in old.items()}),
                         json.dumps(new), f"{reason} ({diff})", user_id)
    # every stored score is now out of date
    db.execute("DELETE FROM application_matches")
    g._weights = None
    return version, []


def reset_weights(db, user_id, reason="Reset to defaults"):
    old = weights(db)
    db.execute("DELETE FROM platform_settings WHERE key = 'match_weights'")
    version = log_change(db, "ai_weights", "match_weights", json.dumps({k: round(v * 100) for k, v in old.items()}),
                         json.dumps({k: round(v * 100) for k, v in config.WEIGHTS.items()}), reason, user_id)
    db.execute("DELETE FROM application_matches")
    g._weights = None
    return version


# ---------------------------------------------------------------- skill categories (Page 27)
def skill_category(db, skill):
    row = db.execute("SELECT category FROM skill_categories WHERE skill = ?", (skill,)).fetchone()
    return row["category"] if row else config.SKILL_CATEGORY_HINTS.get(skill, "Other")


def skill_category_map(db):
    m = dict(config.SKILL_CATEGORY_HINTS)
    m.update({r["skill"]: r["category"] for r in db.execute("SELECT skill, category FROM skill_categories")})
    return m
