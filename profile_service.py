"""Page 7 (My Profile): validation, profile-completion score, derived recommender inputs, uploads.

The KNN recommender still reads three plain columns of ``profiles`` (skills, education, experience).
They are no longer typed in by hand: they are derived from the structured records the user manages on
the profile page, by the ``sync_*`` helpers below, every time those records change.
"""
import io
import re
import secrets
import zipfile
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

from flask import current_app
from werkzeug.utils import secure_filename

import config
from ml.preprocessing import normalize_skills

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-()]{6,19}$")
SKILL_RE = re.compile(r"^[a-z0-9][a-z0-9 +#.\-/&]*$")
GRADE_RE = re.compile(r"^(\d{1,3}(?:\.\d{1,2})?)\s*(%|/\s*(\d{1,3}(?:\.\d{1,2})?))?$")


# ------------------------------------------------------------------ small helpers
def _csv(raw, limit):
    """'React,  node ,react' -> 'react, node' (lower-cased, unique, length-limited)."""
    return ", ".join(normalize_skills(raw))[:limit]


def clean_url(raw, label, host=None):
    """Return (url, error). Only http(s) links are accepted; 'github.com/x' gets 'https://' added."""
    raw = (raw or "").strip()
    if not raw:
        return "", None
    if not re.match(r"^https?://", raw, re.I):
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
        hostname = (parsed.hostname or "").lower()
        _ = parsed.port
    except ValueError:
        return "", f"{label} is not a valid link."
    if (parsed.scheme not in ("http", "https") or "." not in hostname or len(raw) > 300
            or re.search(r"\s", raw)):
        return "", f"{label} is not a valid link."
    if host and not (hostname == host or hostname.endswith("." + host)):
        return "", f"{label} must be a {host} link."
    return raw, None


def _int(value, low, high):
    try:
        n = int(str(value).strip())
    except ValueError:
        return None
    return n if low <= n <= high else None


def _parse_date(value):
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


# ------------------------------------------------------------------ section validators
# Every validator returns (clean_values, errors). `clean_values` are ready for the database.
def validate_personal(form, user, db):
    errors = []
    name = " ".join(form.get("name", "").split())
    if not 2 <= len(name) <= 80:
        errors.append("Full name must be 2 to 80 characters.")
    email = form.get("email", "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        errors.append("Enter a valid e-mail address.")
    elif db.execute("SELECT 1 FROM users WHERE email = ? AND id != ?", (email, user["id"])).fetchone():
        errors.append("That e-mail address is already used by another account.")
    phone = form.get("phone", "").strip()
    if phone and not PHONE_RE.match(phone):
        errors.append("Enter a valid phone number, for example +92 300 1234567.")
    linkedin, e1 = clean_url(form.get("linkedin"), "LinkedIn profile", "linkedin.com")
    github, e2 = clean_url(form.get("github"), "GitHub profile", "github.com")
    portfolio, e3 = clean_url(form.get("portfolio"), "Portfolio website")
    errors += [e for e in (e1, e2, e3) if e]
    if email != user["email"] and not errors:
        from werkzeug.security import check_password_hash
        if not check_password_hash(user["password_hash"], form.get("current_password", "")):
            errors.append("Enter your current password to change your e-mail address.")
    return {
        "name": name, "email": email, "phone": phone,
        "headline": " ".join(form.get("headline", "").split())[:120],
        "city": " ".join(form.get("city", "").split())[:80],
        "country": " ".join(form.get("country", "").split())[:80],
        "linkedin": linkedin, "github": github, "portfolio": portfolio,
    }, errors


def validate_education(form):
    errors = []
    degree = " ".join(form.get("degree", "").split())[:100]
    institute = " ".join(form.get("institute", "").split())[:120]
    department = " ".join(form.get("department", "").split())[:100]
    if not degree:
        errors.append("Degree name is required.")
    if not institute:
        errors.append("University / institute is required.")
    if not department:
        errors.append("Department is required.")
    level = _int(form.get("level", 2), 1, 3)
    if level is None:
        errors.append("Choose a valid degree level.")
    this_year = date.today().year
    start = _int(form.get("start_year", ""), 1970, this_year + 10)
    if start is None:
        errors.append(f"Start year must be between 1970 and {this_year + 10}.")
    current = 1 if form.get("is_current") else 0
    end_raw = form.get("end_year", "").strip()
    end = None
    if end_raw or not current:
        end = _int(end_raw, 1970, this_year + 10)
        if end is None:
            errors.append("End year is required (or tick Current student and give the expected year)."
                          if not end_raw else f"End year must be between 1970 and {this_year + 10}.")
        elif start is not None and end < start:
            errors.append("End year cannot be before the start year.")
    grade = " ".join(form.get("grade", "").split())[:20]
    if grade:
        m = GRADE_RE.match(grade)
        ok = False
        if m:
            value = float(m.group(1))
            if m.group(2) == "%":
                ok = value <= 100
            elif m.group(3):
                ok = 0 < float(m.group(3)) and value <= float(m.group(3))
            else:
                ok = value <= 100
        if not ok:
            errors.append("CGPA / percentage looks wrong. Examples: 3.4, 3.4/4.0 or 82%.")
    return {"degree": degree, "institute": institute, "department": department, "level": level or 2,
            "start_year": start, "end_year": end, "is_current": current, "grade": grade,
            "subjects": _csv(form.get("subjects", ""), 300)}, errors


def validate_skill(form):
    errors = []
    name = " ".join(form.get("name", "").lower().split())
    if not name or len(name) > 40 or not SKILL_RE.match(name):
        errors.append("Skill name is required (letters, numbers and + # . - / & only, up to 40 characters).")
    category = form.get("category", "")
    if category not in config.SKILL_CATEGORIES:
        errors.append("Choose a skill category.")
    level = form.get("proficiency", "")
    if level not in config.SKILL_LEVELS:
        errors.append("Choose a proficiency level.")
    years = None
    if form.get("years", "").strip():
        try:
            years = float(form["years"])
            if not 0 <= years <= 50:
                raise ValueError
            years = round(years, 1)
        except ValueError:
            errors.append("Years of experience must be a number between 0 and 50.")
    return {"name": name, "category": category, "proficiency": level, "years": years}, errors


def validate_experience(form):
    errors = []
    title = " ".join(form.get("title", "").split())[:100]
    company = " ".join(form.get("company", "").split())[:100]
    if not title:
        errors.append("Job title is required.")
    if not company:
        errors.append("Company name is required.")
    etype = form.get("employment_type", "")
    if etype not in config.EMPLOYMENT_TYPES:
        errors.append("Choose an employment type.")
    start = _parse_date(form.get("start_date", ""))
    if start is None:
        errors.append("Start date is required.")
    current = 1 if form.get("is_current") else 0
    end = None
    if not current:
        end = _parse_date(form.get("end_date", ""))
        if end is None:
            errors.append("End date is required (or tick Currently working here).")
        elif start and end < start:
            errors.append("End date cannot be before the start date.")
    return {"title": title, "company": company, "employment_type": etype,
            "start_date": start.isoformat() if start else "",
            "end_date": end.isoformat() if end else None, "is_current": current,
            "responsibilities": form.get("responsibilities", "").strip()[:1500],
            "skills_used": _csv(form.get("skills_used", ""), 300)}, errors


def validate_project(form):
    errors = []
    title = " ".join(form.get("title", "").split())[:100]
    if not title:
        errors.append("Project title is required.")
    description = form.get("description", "").strip()[:1000]
    if not description:
        errors.append("Project description is required.")
    url, e1 = clean_url(form.get("project_url"), "Project URL")
    github, e2 = clean_url(form.get("github_url"), "GitHub link", "github.com")
    errors += [e for e in (e1, e2) if e]
    return {"title": title, "description": description, "technologies": _csv(form.get("technologies", ""), 300),
            "project_url": url, "github_url": github,
            "duration": " ".join(form.get("duration", "").split())[:60]}, errors


# ------------------------------------------------------------------ profile row + derived columns
def ensure_profile(db, user_id):
    db.execute("INSERT OR IGNORE INTO profiles (user_id) VALUES (?)", (user_id,))
    return db.execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,)).fetchone()


def sync_skills(db, user_id):
    """profiles.skills (read by the KNN recommender) = names of the user's skill rows."""
    names = [r["name"] for r in db.execute(
        "SELECT name FROM user_skills WHERE user_id = ? ORDER BY name", (user_id,))]
    db.execute("UPDATE profiles SET skills = ? WHERE user_id = ?", (", ".join(names), user_id))


def sync_education(db, user_id):
    """Highest degree level among the education records. With no records the old value is kept."""
    row = db.execute("SELECT MAX(level) AS lvl FROM educations WHERE user_id = ?", (user_id,)).fetchone()
    if row["lvl"]:
        db.execute("UPDATE profiles SET education = ? WHERE user_id = ?", (row["lvl"], user_id))


def experience_years(rows, today=None):
    today = today or date.today()
    days = 0
    for r in rows:
        start = _parse_date(r["start_date"])
        end = today if r["is_current"] else _parse_date(r["end_date"] or "")
        if start and end and end >= start:
            days += (end - start).days
    return min(50.0, round(days / 365.25 * 2) / 2)     # nearest half year


def sync_experience(db, user_id):
    """Total years of work experience, summed from the experience records (0 when none remain)."""
    rows = db.execute("SELECT * FROM experiences WHERE user_id = ?", (user_id,)).fetchall()
    db.execute("UPDATE profiles SET experience = ? WHERE user_id = ?", (experience_years(rows), user_id))


def touch(db, user_id):
    db.execute("UPDATE profiles SET updated_at = ? WHERE user_id = ?",
               (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), user_id))


# ------------------------------------------------------------------ profile completion score
def completion(db, user, profile):
    """Score from the data actually stored. Returns {'total': int, 'sections': [...]}.

    Weights are in config.COMPLETION_WEIGHTS. Inside a section the share earned is the fraction of its
    items that are filled in, so nothing is random and the score moves as soon as a field is saved.
    """
    uid = user["id"]
    count = lambda table: db.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (uid,)).fetchone()[0]
    w = config.COMPLETION_WEIGHTS

    personal_items = [
        ("full name", bool(user["name"])), ("e-mail", bool(user["email"])),
        ("phone number", bool(user["phone"])), ("city", bool(profile["city"])),
        ("country", bool(profile["country"])), ("profile picture", bool(profile["picture"])),
        ("LinkedIn, GitHub or portfolio link",
         bool(profile["linkedin"] or profile["github"] or profile["portfolio"])),
    ]
    n_edu, n_skills, n_exp, n_proj = count("educations"), count("user_skills"), count("experiences"), count("projects")
    interests = [i for i in profile["interests"].split(",") if i]

    sections = []

    def add(key, label, fraction, missing, anchor=None):
        fraction = max(0.0, min(1.0, fraction))
        sections.append({"key": key, "label": label, "weight": w[key], "fraction": fraction,
                         "earned": round(w[key] * fraction, 1), "missing": missing,
                         "done": fraction >= 1.0, "anchor": anchor or key})

    done = sum(1 for _, ok in personal_items if ok)
    add("personal", "Personal details", done / len(personal_items),
        [f"Add your {label}" for label, ok in personal_items if not ok])
    add("education", "Education", 1.0 if n_edu else 0.0, [] if n_edu else ["Add at least one education record"])
    need = config.SKILLS_FOR_FULL_SCORE
    add("skills", "Skills", n_skills / need,
        [] if n_skills >= need else [f"Add {need - n_skills} more skill{'s' if need - n_skills != 1 else ''}"
                                     f" ({need} gives the full score)"])
    has_exp = bool(n_exp or profile["no_experience"])
    add("experience", "Work experience", 1.0 if has_exp else 0.0,
        [] if has_exp else ["Add work experience, or mark that you are a fresher"])
    need = config.PROJECTS_FOR_FULL_SCORE
    add("projects", "Projects", n_proj / need,
        [] if n_proj >= need else [f"Add {need - n_proj} more project{'s' if need - n_proj != 1 else ''}"])
    add("interests", "Career interests", 1.0 if interests else 0.0,
        [] if interests else ["Choose at least one career interest"])
    return {"total": int(round(sum(s["earned"] for s in sections))), "sections": sections}


# ------------------------------------------------------------------ uploads
def upload_dir(kind):
    path = Path(current_app.config["DATABASE"]).parent / "uploads" / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def delete_upload(kind, filename):
    if filename and "/" not in filename and "\\" not in filename:
        try:
            (upload_dir(kind) / filename).unlink()
        except OSError:
            pass


def sniff_image(head):
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def sniff_resume(data, claimed_ext):
    """Check the file content really is the type its extension claims."""
    if claimed_ext == "pdf":
        return data[:1024].find(b"%PDF-") != -1
    if claimed_ext == "doc":
        return data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    if claimed_ext == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return "word/document.xml" in z.namelist()
        except zipfile.BadZipFile:
            return False
    if claimed_ext == "rtf":
        return data.lstrip().startswith(b"{\\rtf")
    if claimed_ext == "txt":
        if b"\x00" in data:
            return False
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return True
    return False


def store_picture(file_storage, user_id, kind="avatars"):
    """Validate and save an uploaded picture. Returns (stored_filename, error)."""
    if not file_storage or not file_storage.filename:
        return None, "Choose a picture to upload."
    data = file_storage.read(config.MAX_PICTURE_BYTES + 1)
    if len(data) > config.MAX_PICTURE_BYTES:
        return None, f"The picture is too large. The limit is {config.MAX_PICTURE_BYTES // (1024 * 1024)} MB."
    ext = sniff_image(data[:16])
    claimed = file_storage.filename.rsplit(".", 1)[-1].lower() if "." in file_storage.filename else ""
    if ext is None or claimed not in config.PICTURE_TYPES:
        return None, "Upload a PNG, JPG, GIF or WebP image."
    name = f"{user_id}_{secrets.token_hex(8)}.{ext}"
    (upload_dir(kind) / name).write_bytes(data)
    return name, None


def store_resume(file_storage, user_id):
    """Validate and save an uploaded resume. Returns ((stored, original_name, size), error)."""
    if not file_storage or not file_storage.filename:
        return None, "Choose a resume file to upload."
    original = secure_filename(file_storage.filename) or "resume"
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in config.RESUME_TYPES:
        return None, "Upload a PDF, DOC, DOCX, RTF or TXT file."
    data = file_storage.read(config.MAX_RESUME_BYTES + 1)
    if len(data) > config.MAX_RESUME_BYTES:
        return None, f"The resume is too large. The limit is {config.MAX_RESUME_BYTES // (1024 * 1024)} MB."
    if not data:
        return None, "That file is empty."
    if not sniff_resume(data, ext):
        return None, f"That file does not look like a real .{ext} document."
    name = f"{user_id}_{secrets.token_hex(8)}.{ext}"
    (upload_dir("resumes") / name).write_bytes(data)
    return (name, original[:120], len(data)), None


def human_size(n):
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / (1024 * 1024):.1f} MB"


def remove_all_uploads(db, user_id):
    """Delete a user's files from disk (used when an admin deletes the account)."""
    row = db.execute("SELECT picture, resume_file FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
    if row:
        delete_upload("avatars", row["picture"])
        delete_upload("resumes", row["resume_file"])
    logo = db.execute("SELECT logo_file FROM recruiter_profiles WHERE user_id = ?", (user_id,)).fetchone()
    if logo:
        delete_upload("logos", logo["logo_file"])
