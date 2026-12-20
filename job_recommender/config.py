"""Central configuration for JobNexa AI (AI-Based Job Recommendation System)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(path):
    """Read KEY=VALUE lines from a .env file into the environment (values already set win)."""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    except OSError:
        pass


_load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
JOBS_CSV = DATA_DIR / "jobs.csv"
COURSES_CSV = DATA_DIR / "courses.csv"
DATABASE = BASE_DIR / "instance" / "careerai.db"    # SQLite file (also the folder for uploads); MySQL imports it once

# Database engine: "mysql" = MySQL / MariaDB from XAMPP (default), "sqlite" = local file
DB_ENGINE = os.environ.get("DB_ENGINE", "mysql").strip().lower()
MYSQL_HOST = os.environ.get("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(os.environ.get("MYSQL_PORT", "3306") or 3306)
MYSQL_USER = os.environ.get("MYSQL_USER", "root")
MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "jobnexa_ai")
IMPORT_SQLITE = os.environ.get("IMPORT_SQLITE", "1") != "0"      # copy instance/careerai.db into an empty MySQL DB

# Security / seeding (override with environment variables in real use)
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@careerai.local")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@12345")
SEED_DEMO_USERS = os.environ.get("SEED_DEMO_USERS", "1") == "1"

# Sessions / authentication
SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"   # set to 1 behind HTTPS
REMEMBER_DAYS = 30            # lifetime of a "Remember me" session
MAX_LOGIN_ATTEMPTS = 5        # failed logins allowed ...
LOCKOUT_MINUTES = 15          # ... within this window before temporary lockout
RESET_TOKEN_MINUTES = 30      # password-reset link lifetime
RESET_MAX_PER_HOUR = 5        # reset e-mails per account per hour

# Outgoing e-mail (password reset). Without MAIL_SERVER the message is printed to the
# console and appended to instance/outbox.log, which is enough for a demo.
MAIL_SERVER = os.environ.get("MAIL_SERVER", "")
MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
MAIL_SENDER = os.environ.get("MAIL_SENDER", "JobNexa AI <no-reply@jobnexa.local>")

ROLES = ("seeker", "recruiter", "admin")
SELF_REGISTER_ROLES = ("seeker", "recruiter")   # admin can never be self-registered
# Sign-up choices -> (stored role, job-seeker type)
SIGNUP_ROLES = {
    "student": ("seeker", "student"),
    "experienced": ("seeker", "experienced"),
    "recruiter": ("recruiter", ""),
}
SEEKER_TYPES = {"student": "Student / Fresh Graduate", "experienced": "Experienced Job Seeker"}
INDUSTRIES = ["Information Technology", "Software and Internet", "Artificial Intelligence and Data",
              "Telecommunications", "Banking and Finance", "Education", "Healthcare", "Manufacturing",
              "Retail and E-commerce", "Consulting and Services", "Government and Public Sector", "Other"]
APPLICATION_STATUSES = ("Applied", "Under Review", "Shortlisted", "Interview", "Rejected", "Offered", "Withdrawn")
TRACKING_STATUS_OPTIONS = APPLICATION_STATUSES
EMPLOYER_MANAGED_STATUSES = ("Applied", "Under Review", "Shortlisted", "Interview", "Rejected", "Offered")

EDUCATION_LEVELS = {1: "Intermediate / Diploma", 2: "Bachelor's", 3: "Master's or above"}

CATEGORIES = [
    "Web Development",
    "Software Engineering",
    "AI and Machine Learning",
    "Data Science",
    "Cybersecurity",
    "Mobile App Development",
    "Networking",
    "UI/UX Design",
    "Business and Management",
]
CATEGORY_ICONS = {
    "Web Development": "🌐",
    "Software Engineering": "💻",
    "AI and Machine Learning": "🤖",
    "Data Science": "📊",
    "Cybersecurity": "🔒",
    "Mobile App Development": "📱",
    "Networking": "📡",
    "UI/UX Design": "🎨",
    "Business and Management": "💼",
}
# Page 8: the career fields a user can choose (every job category except the generic business one)
CAREER_FIELDS = [c for c in CATEGORIES if c != "Business and Management"]
# Names used before the Page 8 release -> current names (applied to old databases on start)
CATEGORY_RENAMES = {"Software Development": "Software Engineering",
                    "Artificial Intelligence": "AI and Machine Learning"}

# KNN settings
KNN_CANDIDATES = 200     # neighbours retrieved before re-ranking (all jobs for a small dataset)
TOP_N = 5                # default number of recommendations

# Weights for the final match percentage (sum to 1.0). See ml/matching.py for how each factor is scored.
WEIGHTS = {
    "skills": 0.33,          # required skills you have, weighted by your proficiency
    "similarity": 0.08,      # KNN (cosine) similarity between your skill vector and the job's
    "education": 0.07,       # degree level and how relevant your degree is to the job field
    "experience": 0.10,      # work experience vs the job's minimum, and your preferred level
    "projects": 0.07,        # required skills shown in your projects and past jobs
    "interests": 0.12,       # the job's field is one of your career interests
    "location": 0.07,        # preferred location and Remote / On-site / Hybrid
    "job_type": 0.05,        # Full-Time / Part-Time / Internship
    "title_industry": 0.06,  # desired job title and preferred industry
    "salary": 0.05,          # job pay range vs your expected range
}
NEUTRAL = 0.6                # score for a factor when the user has not set that preference
LEVEL_WEIGHTS = {"Beginner": 0.5, "Intermediate": 0.8, "Advanced": 1.0}   # skill proficiency credit

# ---------------------------------------------------------------- Page 8 / 9: preferences and job attributes
WORK_MODES = ["Remote", "On-site", "Hybrid"]
JOB_TYPES = ["Full-Time", "Part-Time", "Internship"]
EXPERIENCE_LEVELS = ["Entry Level", "Junior", "Mid Level", "Senior"]
CAREER_GOALS = ["Get First Job", "Find Internship", "Change Career", "Improve Skills", "Find Higher-Level Job"]
CURRENCY = "PKR"             # salaries are monthly amounts
RECS_PER_PAGE = 10
SORT_OPTIONS = {"match": "Highest match", "latest": "Latest jobs", "experience": "Lowest experience requirement",
                "salary": "Salary (highest first)", "title": "Job title (A-Z)"}


def experience_level(min_experience):
    """Entry Level < 1 year, Junior 1-2.9, Mid Level 3-5.9, Senior 6+."""
    years = float(min_experience or 0)
    return ("Entry Level" if years < 1 else "Junior" if years < 3 else "Mid Level" if years < 6 else "Senior")


# ---------------------------------------------------------------- Page 7: My Profile
SKILL_CATEGORIES = ["Programming", "Web Development", "Database", "Artificial Intelligence",
                    "Networking", "Software Engineering", "Design", "Business"]
SKILL_LEVELS = ["Beginner", "Intermediate", "Advanced"]
EMPLOYMENT_TYPES = ["Full-time", "Part-time", "Internship", "Contract", "Freelance"]
# Category suggested when a skill is picked from the suggestion chips
SKILL_CATEGORY_HINTS = {
    "python": "Programming", "java": "Programming", "c++": "Programming",
    "html": "Web Development", "css": "Web Development", "javascript": "Web Development",
    "react": "Web Development", "django": "Web Development", "flask": "Web Development",
    "sql": "Database",
    "machine learning": "Artificial Intelligence", "deep learning": "Artificial Intelligence",
    "nlp": "Artificial Intelligence", "tensorflow": "Artificial Intelligence",
    "statistics": "Artificial Intelligence", "data analysis": "Artificial Intelligence",
    "networking": "Networking", "linux": "Networking", "cybersecurity": "Networking",
    "git": "Software Engineering", "docker": "Software Engineering", "testing": "Software Engineering",
    "agile": "Software Engineering", "aws": "Software Engineering",
    "figma": "Design", "ui design": "Design",
    "excel": "Business", "tableau": "Business", "power bi": "Business", "accounting": "Business",
    "project management": "Business", "communication": "Business", "digital marketing": "Business",
    "seo": "Business", "content writing": "Business",
}

# Profile completion score: weight of each section (sums to 100)
COMPLETION_WEIGHTS = {"personal": 20, "education": 20, "skills": 25, "experience": 15,
                      "projects": 10, "interests": 10}
SKILLS_FOR_FULL_SCORE = 5      # this many skills earn the full Skills share
PROJECTS_FOR_FULL_SCORE = 2    # this many projects earn the full Projects share

# ---------------------------------------------------------------- Pages 11-15: Skill Gap, Learning, Saved, Applied, Notifications
LEARNING_CATEGORIES = [
    "Programming",
    "Web Development",
    "Artificial Intelligence",
    "Database",
    "Networking",
    "Software Engineering",
    "Communication Skills",
    "Data Analysis",
]
LEARNING_TYPES = ["Course", "Tutorial", "Documentation"]
LEARNING_LEVELS = ["Beginner", "Intermediate", "Advanced"]
RESOURCE_STATUSES = ["Not Started", "In Progress", "Completed"]
PRICE_STATUSES = ["Free", "Paid", "Unknown"]

NOTIFICATION_TYPES = {
    "new_recommendations": ("New AI Job Recommendations", "When a new recommendation run finishes."),
    "profile_completion": ("Profile Completion Reminder", "When your profile is below 100% complete."),
    "saved_deadline": ("Saved Job Deadline Reminder", "When a saved job deadline is within 7 days."),
    "application_status": ("Application Status Updates", "When a recruiter updates your application status."),
    "new_matching_job": ("New Jobs Matching Career Interests", "When a recruiter posts a job in your chosen fields."),
    "learning_resources": ("Recommended Learning Resources", "When a skill gap analysis finds resources for missing skills."),
    "skill_improvement": ("Skill Improvement Suggestions", "When Beginner or missing skills are flagged in an analysis."),
}
DEADLINE_REMINDER_DAYS = 7

# ---------------------------------------------------------------- Pages 16-18: Recruiter / Employer
COMPANY_SIZES = [
    "1-10 employees",
    "11-50 employees",
    "51-200 employees",
    "201-500 employees",
    "501-1000 employees",
    "1000+ employees",
]
SKILL_IMPORTANCE = ["Required", "Preferred", "Bonus"]
JOB_STATUSES = ("draft", "pending_review", "changes_requested", "published", "closed", "rejected", "removed")
# Publishing workflow (Page 18 D): draft -> pending_review -> admin approves (published) or returns
# (changes_requested) -> recruiter edits and submits again. Set JOB_APPROVAL_REQUIRED=0 to let recruiters
# publish directly (the admin can still close or delete any job).
# ---------------------------------------------------------------- Gemini (Google AI) — key comes from .env, never from code
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip()
GEMINI_FALLBACK_MODEL = "gemini-flash-latest"
GEMINI_TIMEOUT = int(os.environ.get("GEMINI_TIMEOUT", "20"))
GEMINI_CACHE_DAYS = 7
JOB_APPROVAL_REQUIRED = os.environ.get("JOB_APPROVAL_REQUIRED", "1") == "1"
RECRUITER_NOTIFICATION_TYPES = {
    "new_applicant": ("New Applicant", "When someone applies to one of your jobs."),
    "job_review": ("Job Review Result", "When an admin approves your job or returns it for changes."),
    "interview_reminder": ("Interview Reminder", "When an interview you scheduled is within 2 days."),
}
INTERVIEW_TYPES = ["Online", "On-site", "Phone Interview"]
INTERVIEW_STATUSES = ["Scheduled", "Completed", "Cancelled"]
INTERVIEW_DURATIONS = [15, 30, 45, 60, 90, 120]
APPLICANTS_PER_PAGE = 20
JOB_STATUS_LABELS = {
    "draft": "Draft",
    "pending_review": "Pending Review",
    "changes_requested": "Changes Requested",
    "published": "Active",
    "closed": "Closed",
    "rejected": "Rejected",
    "removed": "Removed",
}
REPORT_REASONS = ["Misleading or fake job", "Asks for payment or fees", "Wrong salary or details", "Discriminatory content",
                  "Spam or duplicate", "Job no longer available", "Other"]
FEEDBACK_CATEGORIES = ["General Feedback", "Technical Issue", "Improvement Suggestion", "Support Request",
                       "Account Help", "Recruiter Enquiry"]
MESSAGE_STATUSES = ["New", "In Progress", "Resolved"]

# Uploads (stored under instance/uploads, never inside static/)
MAX_UPLOAD_MB = 6
MAX_PICTURE_BYTES = 2 * 1024 * 1024
MAX_RESUME_BYTES = 5 * 1024 * 1024
PICTURE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                 "gif": "image/gif", "webp": "image/webp"}
RESUME_TYPES = {"pdf": "application/pdf", "doc": "application/msword",
                "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "rtf": "application/rtf", "txt": "text/plain"}
