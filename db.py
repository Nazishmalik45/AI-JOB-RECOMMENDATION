"""SQLite helpers: connection handling, schema and first-run seed data."""
import sqlite3
from pathlib import Path

from flask import current_app, g
from werkzeug.security import generate_password_hash

import config
from ml.preprocessing import load_jobs, normalize_skills

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('seeker','recruiter','admin')),
    is_active INTEGER NOT NULL DEFAULT 1,
    phone TEXT NOT NULL DEFAULT '',
    seeker_type TEXT NOT NULL DEFAULT '',
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS recruiter_profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    company_name TEXT NOT NULL DEFAULT '',
    company_email TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    designation TEXT NOT NULL DEFAULT '',
    website TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    about TEXT NOT NULL DEFAULT '',
    company_size TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    logo_file TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS password_resets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    ip TEXT NOT NULL,
    attempted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_attempts ON login_attempts (email, ip, attempted_at);
CREATE TABLE IF NOT EXISTS profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    headline TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    education INTEGER NOT NULL DEFAULT 2,
    experience REAL NOT NULL DEFAULT 0,
    skills TEXT NOT NULL DEFAULT '',
    interests TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS educations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    degree TEXT NOT NULL,
    institute TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT '',
    level INTEGER NOT NULL DEFAULT 2,
    start_year INTEGER NOT NULL,
    end_year INTEGER,
    is_current INTEGER NOT NULL DEFAULT 0,
    grade TEXT NOT NULL DEFAULT '',
    subjects TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS user_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    proficiency TEXT NOT NULL DEFAULT 'Intermediate',
    years REAL,
    UNIQUE (user_id, name)
);
CREATE TABLE IF NOT EXISTS experiences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    employment_type TEXT NOT NULL DEFAULT 'Full-time',
    start_date TEXT NOT NULL,
    end_date TEXT,
    is_current INTEGER NOT NULL DEFAULT 0,
    responsibilities TEXT NOT NULL DEFAULT '',
    skills_used TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    technologies TEXT NOT NULL DEFAULT '',
    project_url TEXT NOT NULL DEFAULT '',
    github_url TEXT NOT NULL DEFAULT '',
    duration TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_educations_user ON educations (user_id);
CREATE INDEX IF NOT EXISTS idx_experiences_user ON experiences (user_id);
CREATE INDEX IF NOT EXISTS idx_projects_user ON projects (user_id);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    required_skills TEXT NOT NULL,
    min_education INTEGER NOT NULL DEFAULT 2,
    min_experience REAL NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    work_mode TEXT NOT NULL DEFAULT 'On-site',
    job_type TEXT NOT NULL DEFAULT 'Full-Time',
    salary_min INTEGER NOT NULL DEFAULT 0,
    salary_max INTEGER NOT NULL DEFAULT 0,
    application_deadline TEXT NOT NULL DEFAULT '',
    vacancies INTEGER NOT NULL DEFAULT 1,
    experience_level TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'published',
    review_note TEXT NOT NULL DEFAULT '',
    posted_by INTEGER REFERENCES users(id) ON DELETE CASCADE,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS job_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    importance TEXT NOT NULL DEFAULT 'Required',
    proficiency TEXT NOT NULL DEFAULT 'Intermediate',
    min_years REAL,
    UNIQUE (job_id, name)
);
CREATE INDEX IF NOT EXISTS idx_job_skills_job ON job_skills (job_id);
CREATE TABLE IF NOT EXISTS job_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recruiter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_job_activity_rec ON job_activity (recruiter_id, created_at);
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'Applied',
    resume_file TEXT NOT NULL DEFAULT '',
    resume_name TEXT NOT NULL DEFAULT '',
    interview_date TEXT NOT NULL DEFAULT '',
    interview_info TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    hidden_by_seeker INTEGER NOT NULL DEFAULT 0,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, job_id)
);
CREATE TABLE IF NOT EXISTS external_applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_title TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    job_url TEXT NOT NULL DEFAULT '',
    job_description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Applied',
    match_percent REAL,
    resume_name TEXT NOT NULL DEFAULT '',
    interview_date TEXT NOT NULL DEFAULT '',
    interview_info TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ext_apps_user ON external_applications (user_id);
CREATE TABLE IF NOT EXISTS application_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('internal','external')),
    ref_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    changed_by TEXT NOT NULL DEFAULT 'seeker',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_app_history ON application_history (source, ref_id);
CREATE TABLE IF NOT EXISTS skill_gap_progress (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    skill TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Not Started',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, job_id, skill)
);
CREATE TABLE IF NOT EXISTS learning_resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    skill TEXT NOT NULL,
    category TEXT NOT NULL,
    resource_type TEXT NOT NULL DEFAULT 'Tutorial',
    platform TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    difficulty TEXT NOT NULL DEFAULT 'Beginner',
    duration TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL,
    price_status TEXT NOT NULL DEFAULT 'Unknown',
    topic TEXT NOT NULL DEFAULT '',
    UNIQUE (title, skill, url)
);
CREATE INDEX IF NOT EXISTS idx_learning_skill ON learning_resources (skill);
CREATE TABLE IF NOT EXISTS user_resources (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resource_id INTEGER NOT NULL REFERENCES learning_resources(id) ON DELETE CASCADE,
    is_saved INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Not Started',
    completed_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, resource_id)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    dedupe_key TEXT NOT NULL DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications (user_id, is_read, created_at);
CREATE TABLE IF NOT EXISTS notification_prefs (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, kind)
);
CREATE TABLE IF NOT EXISTS preferences (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    job_title TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    work_modes TEXT NOT NULL DEFAULT '',
    job_types TEXT NOT NULL DEFAULT '',
    salary_min INTEGER NOT NULL DEFAULT 0,
    salary_max INTEGER NOT NULL DEFAULT 0,
    experience_level TEXT NOT NULL DEFAULT '',
    goals TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS saved_jobs (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    saved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, job_id)
);
CREATE TABLE IF NOT EXISTS rec_runs (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    generated_at TEXT NOT NULL,
    profile_hash TEXT NOT NULL,
    jobs_hash TEXT NOT NULL,
    max_job_id INTEGER NOT NULL DEFAULT 0,
    job_count INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS rec_results (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    match_percent REAL NOT NULL,
    details TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (user_id, job_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    message TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS search_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    query TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    results INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_search_logs_time ON search_logs (created_at);
CREATE TABLE IF NOT EXISTS interviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    recruiter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    scheduled_at TEXT NOT NULL,                       -- 'YYYY-MM-DD HH:MM' local time
    duration_min INTEGER NOT NULL DEFAULT 30,
    interview_type TEXT NOT NULL DEFAULT 'Online',    -- Online | On-site | Phone Interview
    location TEXT NOT NULL DEFAULT '',                -- meeting link, address or phone number
    status TEXT NOT NULL DEFAULT 'Scheduled',         -- Scheduled | Completed | Cancelled
    notes TEXT NOT NULL DEFAULT '',                   -- interview notes (recruiter only)
    message TEXT NOT NULL DEFAULT '',                 -- message shown to the candidate
    notified_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_interviews_rec ON interviews (recruiter_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_interviews_app ON interviews (application_id);
CREATE TABLE IF NOT EXISTS application_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    recruiter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_app_notes ON application_notes (application_id);
CREATE TABLE IF NOT EXISTS application_matches (
    application_id INTEGER PRIMARY KEY REFERENCES applications(id) ON DELETE CASCADE,
    score REAL NOT NULL,
    details TEXT NOT NULL DEFAULT '{}',
    signature TEXT NOT NULL,
    computed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_applications_job ON applications (job_id, status);
CREATE INDEX IF NOT EXISTS idx_applications_user ON applications (user_id);
CREATE INDEX IF NOT EXISTS idx_jobs_owner ON jobs (posted_by, status);
CREATE INDEX IF NOT EXISTS idx_user_skills_user ON user_skills (user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications (user_id, is_read);
CREATE TABLE IF NOT EXISTS job_views (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    views INTEGER NOT NULL DEFAULT 0,
    last_viewed_at TEXT NOT NULL DEFAULT ''
);
"""


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db():
    """Create tables and seed first-run data (admin, demo users, sample jobs)."""
    path = Path(current_app.config["DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    conn.executescript(SCHEMA)
    _migrate(conn)
    _seed(conn)
    _seed_learning_resources(conn)
    _backfill_skills(conn)
    _sync_new_csv_jobs(conn)
    _backfill_job_skills(conn)
    _backfill_job_levels(conn)
    _migrate_interviews_and_notes(conn)
    _rename_brand_in_history(conn)
    conn.commit()
    conn.close()


def _migrate(conn):
    """Add columns introduced after the first release to databases created earlier."""
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    for column, ddl in (("phone", "TEXT NOT NULL DEFAULT ''"),
                        ("seeker_type", "TEXT NOT NULL DEFAULT ''"),
                        ("session_version", "INTEGER NOT NULL DEFAULT 0")):
        if column not in existing:
            conn.execute(f"ALTER TABLE users ADD COLUMN {column} {ddl}")

    profile_cols = {r["name"] for r in conn.execute("PRAGMA table_info(profiles)")}
    for column, ddl in (("city", "TEXT NOT NULL DEFAULT ''"),
                        ("country", "TEXT NOT NULL DEFAULT ''"),
                        ("linkedin", "TEXT NOT NULL DEFAULT ''"),
                        ("github", "TEXT NOT NULL DEFAULT ''"),
                        ("portfolio", "TEXT NOT NULL DEFAULT ''"),
                        ("picture", "TEXT NOT NULL DEFAULT ''"),
                        ("resume_file", "TEXT NOT NULL DEFAULT ''"),
                        ("resume_name", "TEXT NOT NULL DEFAULT ''"),
                        ("resume_size", "INTEGER NOT NULL DEFAULT 0"),
                        ("resume_uploaded_at", "TEXT NOT NULL DEFAULT ''"),
                        ("no_experience", "INTEGER NOT NULL DEFAULT 0"),
                        ("updated_at", "TEXT NOT NULL DEFAULT ''")):
        if column not in profile_cols:
            conn.execute(f"ALTER TABLE profiles ADD COLUMN {column} {ddl}")
            if column == "city":      # older databases stored the city in `location`
                conn.execute("UPDATE profiles SET city = location")


    job_cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    for column, ddl in (("industry", "TEXT NOT NULL DEFAULT ''"),
                        ("work_mode", "TEXT NOT NULL DEFAULT 'On-site'"),
                        ("job_type", "TEXT NOT NULL DEFAULT 'Full-Time'"),
                        ("salary_min", "INTEGER NOT NULL DEFAULT 0"),
                        ("salary_max", "INTEGER NOT NULL DEFAULT 0"),
                        ("application_deadline", "TEXT NOT NULL DEFAULT ''"),
                        ("vacancies", "INTEGER NOT NULL DEFAULT 1"),
                        ("experience_level", "TEXT NOT NULL DEFAULT ''"),
                        ("status", "TEXT NOT NULL DEFAULT 'published'"),
                        ("review_note", "TEXT NOT NULL DEFAULT ''")):
        if column not in job_cols:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {ddl}")

    rec_cols = {r["name"] for r in conn.execute("PRAGMA table_info(recruiter_profiles)")}
    for column, ddl in (("company_size", "TEXT NOT NULL DEFAULT ''"),
                        ("phone", "TEXT NOT NULL DEFAULT ''"),
                        ("address", "TEXT NOT NULL DEFAULT ''"),
                        ("logo_file", "TEXT NOT NULL DEFAULT ''")):
        if column not in rec_cols:
            conn.execute(f"ALTER TABLE recruiter_profiles ADD COLUMN {column} {ddl}")

    app_cols = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
    for column, ddl in (("resume_file", "TEXT NOT NULL DEFAULT ''"),
                        ("resume_name", "TEXT NOT NULL DEFAULT ''"),
                        ("interview_date", "TEXT NOT NULL DEFAULT ''"),
                        ("interview_info", "TEXT NOT NULL DEFAULT ''"),
                        ("notes", "TEXT NOT NULL DEFAULT ''"),
                        ("updated_at", "TEXT NOT NULL DEFAULT ''"),
                        ("hidden_by_seeker", "INTEGER NOT NULL DEFAULT 0")):
        if column not in app_cols:
            conn.execute(f"ALTER TABLE applications ADD COLUMN {column} {ddl}")
    # job status and is_active must agree: only published jobs are visible (is_active = 1)
    conn.execute("UPDATE jobs SET status = 'closed' WHERE is_active = 0 AND status = 'published'")
    conn.execute("UPDATE jobs SET is_active = 0 WHERE status != 'published'")
    job_cols2 = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    for column, ddl in (("submitted_at", "TEXT NOT NULL DEFAULT ''"),
                        ("published_at", "TEXT NOT NULL DEFAULT ''"),
                        ("updated_at", "TEXT NOT NULL DEFAULT ''")):
        if column not in job_cols2:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {ddl}")
    app_cols2 = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
    for column, ddl in (("interview_at", "TEXT NOT NULL DEFAULT ''"),          # recruiter: date + time
                        ("recruiter_notes", "TEXT NOT NULL DEFAULT ''")):      # recruiter-only notes
        if column not in app_cols2:
            conn.execute(f"ALTER TABLE applications ADD COLUMN {column} {ddl}")
    # Page 21: what a candidate shares with recruiters of jobs they applied to (name, education and skills are
    # always shared because the match uses them; everything else can be switched off)
    prof_cols2 = {r["name"] for r in conn.execute("PRAGMA table_info(profiles)")}
    for column in ("share_contact", "share_links", "share_picture", "share_experience", "share_projects",
                   "share_resume"):
        if column not in prof_cols2:
            conn.execute(f"ALTER TABLE profiles ADD COLUMN {column} INTEGER NOT NULL DEFAULT 1")
    msg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
    for column, ddl in (("subject", "TEXT NOT NULL DEFAULT ''"),
                        ("is_read", "INTEGER NOT NULL DEFAULT 0")):
        if column not in msg_cols:
            conn.execute(f"ALTER TABLE messages ADD COLUMN {column} {ddl}")
    # category names changed with Page 8 (job categories and saved career interests)
    for old, new in config.CATEGORY_RENAMES.items():
        conn.execute("UPDATE jobs SET category = ? WHERE category = ?", (new, old))
    for p in conn.execute("SELECT user_id, interests FROM profiles WHERE interests != ''").fetchall():
        names = [config.CATEGORY_RENAMES.get(i, i) for i in p["interests"].split(",") if i]
        if ",".join(names) != p["interests"]:
            conn.execute("UPDATE profiles SET interests = ? WHERE user_id = ?", (",".join(names), p["user_id"]))


def _backfill_skills(conn):
    """Profiles saved before Page 7 kept skills as one text column. Turn them into skill rows once."""
    for p in conn.execute("SELECT user_id, skills FROM profiles WHERE skills != ''").fetchall():
        if conn.execute("SELECT 1 FROM user_skills WHERE user_id = ?", (p["user_id"],)).fetchone():
            continue
        for name in normalize_skills(p["skills"]):
            conn.execute("INSERT OR IGNORE INTO user_skills (user_id, name, category, proficiency) VALUES (?,?,?,?)",
                         (p["user_id"], name, config.SKILL_CATEGORY_HINTS.get(name, "Programming"), "Intermediate"))


def _seed_learning_resources(conn):
    """Sync structured learning resources from data/courses.csv (idempotent)."""
    from ml.preprocessing import load_courses
    df = load_courses()
    for _, r in df.iterrows():
        get = lambda key, default="": ("" if (key not in r or r[key] != r[key]) else str(r[key]).strip()) or default
        title = get("course_title")
        skill = get("skill").lower()
        url = get("url")
        if not title or not skill or not url:
            continue
        category = get("category", "Programming")
        if category not in config.LEARNING_CATEGORIES:
            category = "Programming"
        rtype = get("resource_type", "Tutorial")
        if rtype not in config.LEARNING_TYPES:
            rtype = "Tutorial"
        difficulty = get("difficulty", "Beginner")
        if difficulty not in config.LEARNING_LEVELS:
            difficulty = "Beginner"
        price = get("price_status", "Unknown")
        if price not in config.PRICE_STATUSES:
            price = "Unknown"
        conn.execute(
            "INSERT INTO learning_resources (title, skill, category, resource_type, platform, "
            "description, difficulty, duration, url, price_status, topic) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(title, skill, url) DO UPDATE SET "
            "category=excluded.category, resource_type=excluded.resource_type, "
            "platform=excluded.platform, description=excluded.description, "
            "difficulty=excluded.difficulty, duration=excluded.duration, "
            "price_status=excluded.price_status, topic=excluded.topic",
            (title, skill, category, rtype, get("provider"), get("description"),
             difficulty, get("duration"), url, price, get("topic")),
        )


def _add_user(conn, name, email, password, role, seeker_type=""):
    cur = conn.execute(
        "INSERT INTO users (name, email, password_hash, role, seeker_type) VALUES (?,?,?,?,?)",
        (name, email.lower(), generate_password_hash(password), role, seeker_type),
    )
    return cur.lastrowid


def _seed(conn):
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        admin_id = _add_user(conn, "Platform Admin", config.ADMIN_EMAIL,
                             config.ADMIN_PASSWORD, "admin")
        owner_id = admin_id
        if config.SEED_DEMO_USERS:
            owner_id = _add_user(conn, "Demo Recruiter", "recruiter@careerai.local",
                                 "Recruit@123", "recruiter")
            conn.execute(
                "INSERT INTO recruiter_profiles (user_id, company_name, company_email, industry, designation) "
                "VALUES (?,?,?,?,?)",
                (owner_id, "Demo Company", "hr@democompany.example", "Information Technology", "HR Manager"),
            )
            seeker_id = _add_user(conn, "Demo Seeker", "seeker@careerai.local",
                                  "Seeker@123", "seeker", "student")
            conn.execute(
                "INSERT INTO profiles (user_id, headline, location, city, country, education, experience, skills, interests) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (seeker_id, "Computer Science graduate", "Islamabad", "Islamabad", "Pakistan", 2, 1,
                 "python, sql, git", "Data Science,AI and Machine Learning"),
            )
    else:
        owner_id = None

    if conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0:
        if owner_id is None:
            row = conn.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
            owner_id = row["id"] if row else None
        for _, j in load_jobs().iterrows():
            conn.execute(
                "INSERT INTO jobs (title, category, company, location, required_skills, "
                "min_education, min_experience, description, industry, work_mode, job_type, salary_min, "
                "salary_max, posted_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (j["title"], j["category"], j["company"], j["location"], j["required_skills"],
                 int(j["min_education"]), float(j["min_experience"]), j["description"], j["industry"],
                 j["work_mode"], j["job_type"], int(j["salary_min"]), int(j["salary_max"]), owner_id),
            )


def sync_job_skills(conn, job_id, required_skills, min_years=None):
    """Keep the job_skills rows in step with a job's required_skills text (pipe or comma separated)."""
    names = normalize_skills(required_skills)
    existing = {r["name"] for r in conn.execute("SELECT name FROM job_skills WHERE job_id = ?", (job_id,))}
    for gone in existing - set(names):
        conn.execute("DELETE FROM job_skills WHERE job_id = ? AND name = ?", (job_id, gone))
    for name in names:
        if name not in existing:
            conn.execute("INSERT OR IGNORE INTO job_skills (job_id, name, importance, proficiency, min_years) "
                         "VALUES (?,?,?,?,?)", (job_id, name, "Required", "Intermediate", min_years))


def save_job_skill_rows(conn, job_id, rows):
    """Replace a job's skill rows with [{name, importance, proficiency, min_years}, ...]."""
    conn.execute("DELETE FROM job_skills WHERE job_id = ?", (job_id,))
    for r in rows:
        conn.execute("INSERT OR IGNORE INTO job_skills (job_id, name, importance, proficiency, min_years) "
                     "VALUES (?,?,?,?,?)", (job_id, r["name"], r["importance"], r["proficiency"], r["min_years"]))


def _backfill_job_levels(conn):
    """Older jobs have no stored experience level: derive it from the minimum years once."""
    for j in conn.execute("SELECT id, min_experience FROM jobs WHERE experience_level = ''").fetchall():
        conn.execute("UPDATE jobs SET experience_level = ? WHERE id = ?",
                     (config.experience_level(j["min_experience"]), j["id"]))


def _backfill_job_skills(conn):
    """Jobs created before job_skills was filled in get their skill rows once."""
    for j in conn.execute("SELECT id, required_skills FROM jobs WHERE id NOT IN "
                          "(SELECT DISTINCT job_id FROM job_skills)").fetchall():
        sync_job_skills(conn, j["id"], j["required_skills"])


def _sync_new_csv_jobs(conn):
    """Rows added to data/jobs.csv after the first run are inserted (matched on title + company).
    Existing jobs are never changed or duplicated, so recruiter edits are kept."""
    if conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0:
        return            # first run: _seed already loaded the whole file
    have = {(r["title"].strip().lower(), (r["company"] or "").strip().lower())
            for r in conn.execute("SELECT title, company FROM jobs")}
    owner = conn.execute("SELECT id FROM users WHERE role='recruiter' ORDER BY id LIMIT 1").fetchone() or \
        conn.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    owner_id = owner["id"] if owner else None
    df = load_jobs()
    for col in ("min_education", "min_experience", "salary_min", "salary_max"):
        df[col] = df[col].fillna(0)
    df = df.fillna("")
    for _, j in df.iterrows():
        if not str(j["title"]).strip() or not str(j["required_skills"]).strip():
            continue
        key = (str(j["title"]).strip().lower(), str(j["company"]).strip().lower())
        if key in have:
            continue
        have.add(key)
        conn.execute(
            "INSERT INTO jobs (title, category, company, location, required_skills, "
            "min_education, min_experience, description, industry, work_mode, job_type, salary_min, "
            "salary_max, posted_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (j["title"], j["category"], j["company"], j["location"], j["required_skills"],
             int(j["min_education"]), float(j["min_experience"]), j["description"], j["industry"],
             j["work_mode"], j["job_type"], int(j["salary_min"]), int(j["salary_max"]), owner_id))


def _rename_brand_in_history(conn):
    conn.execute("UPDATE application_history SET note = replace(note, 'CareerAI', 'JobNexa AI') WHERE note LIKE '%CareerAI%'")


def _migrate_interviews_and_notes(conn):
    """Interviews and recruiter notes stored on the application row (earlier release) move to their tables once."""
    rows = conn.execute(
        "SELECT a.id, a.interview_at, a.interview_info, a.recruiter_notes, a.updated_at, j.posted_by "
        "FROM applications a JOIN jobs j ON j.id = a.job_id WHERE j.posted_by IS NOT NULL "
        "AND (a.interview_at != '' OR a.recruiter_notes != '')").fetchall()
    for r in rows:
        if r["interview_at"] and not conn.execute("SELECT 1 FROM interviews WHERE application_id = ?", (r["id"],)).fetchone():
            info = (r["interview_info"] or "").split(" (at ")[0]
            kind = "Online" if info.lower().startswith(("http", "meet", "zoom", "google", "teams")) else "On-site"
            conn.execute("INSERT INTO interviews (application_id, recruiter_id, scheduled_at, interview_type, location, "
                         "status, created_at, updated_at) VALUES (?,?,?,?,?, 'Scheduled', ?, ?)",
                         (r["id"], r["posted_by"], r["interview_at"], kind, info, r["updated_at"], r["updated_at"]))
        if r["recruiter_notes"] and not conn.execute("SELECT 1 FROM application_notes WHERE application_id = ?", (r["id"],)).fetchone():
            conn.execute("INSERT INTO application_notes (application_id, recruiter_id, note, created_at) VALUES (?,?,?,?)",
                         (r["id"], r["posted_by"], r["recruiter_notes"], r["updated_at"]))
