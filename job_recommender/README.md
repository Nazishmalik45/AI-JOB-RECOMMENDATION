# JobNexa AI: Smart Job Recommendations for a Brighter Future

Artificial Intelligence CCA, Air University Kamra (BSCS-F24B)
Team: Nazish Nosheen (245385), Malik Uzair Bin Tariq (245388) | Instructor: Sir Mustajab Hussain

A Flask web platform that recommends jobs from a user's profile, shows a match percentage,
lists missing skills and suggests learning resources.

## Algorithm
K-Nearest Neighbors (cosine distance) on multi-hot skill vectors, followed by a weighted
re-ranking (skill coverage, similarity, education, experience, career interest).

## Feature 1: user roles, dashboards and permissions
| Role | What they can do |
|------|------------------|
| Job Seeker | Create profile, get AI recommendations with match % and skill gap, apply to jobs, track applications |
| Recruiter | Post / edit / close / delete own jobs, view applicants ranked by skill fit, mark Shortlisted / Rejected |
| Admin | Platform statistics, enable/disable/delete users, moderate jobs, read contact messages |

- Passwords are hashed (werkzeug scrypt); sessions are signed HttpOnly cookies; protected pages are sent with `Cache-Control: no-store`.
- Every POST form is CSRF-protected; `next` redirects are restricted to same-site paths.
- Role guards return 403 for the wrong role and redirect anonymous visitors to login.
- Admin accounts cannot be self-registered, and an admin cannot delete or disable themselves.
- Personalised recommendations require an account **and** a completed profile (at least one skill).
- Jobs posted by recruiters go straight into the KNN recommender.

## Feature 2: public website pages
Home / landing (sticky responsive nav, hero with search + location + Search Jobs + Get AI
Recommendations, How It Works, featured categories with live job counts, benefits, footer),
About Us, Find Jobs (search + filters), Job detail, Career Resources, Contact Us (saved for admin),
Privacy Policy, Terms and Conditions, Help Center.

## Feature 3: authentication pages (Sign Up, Login, Forgot / Reset Password)
Full details in `docs/auth_pages.md`.

| Page | Route | Highlights |
|------|-------|------------|
| Sign Up | `/register` | 3 roles (Student / Fresh Graduate, Experienced Job Seeker, Recruiter / Employer), optional phone, e-mail format + live uniqueness check, password strength meter, show/hide, confirm-password check, Terms and Privacy acceptance, inline errors, loading state, success message. Recruiters also give company name, company e-mail, industry and designation. Job seekers go to profile setup, recruiters to Company Profile setup |
| Login | `/login` | Show/hide password, Remember me (30-day cookie), Forgot password + Create account links, generic "incorrect credentials" message, lockout after 5 failed attempts in 15 min, role-based redirect |
| Forgot password | `/forgot-password` | Always shows the same "if an account exists..." answer, so e-mails cannot be probed |
| Reset password | `/reset-password/<token>` | Random single-use token (stored hashed), expires in 30 min, strength rules, signs out other devices |
| Company Profile | `/recruiter/profile` | Recruiter profile setup/edit; company name pre-fills new job postings |

Reset e-mails: with no mail settings the link is printed in the server console and saved in
`instance/outbox.log` (demo mode). For real e-mail set `MAIL_SERVER`, `MAIL_PORT`,
`MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_SENDER`. Set `SESSION_COOKIE_SECURE=1` when serving over HTTPS.

## Feature 4: My Profile page (`/seeker/profile`)
| Section | What it does |
|---------|--------------|
| A. Personal information | Name, picture, e-mail, phone, city, country, LinkedIn / GitHub / portfolio. Edit Profile, Save Changes, Cancel Changes. Picture upload, replace, remove (PNG/JPG/GIF/WebP, 2 MB, content checked). Changing the e-mail asks for the current password |
| B. Education | Multiple records: degree, institute, department, start/end year, current student, CGPA or %, subjects. The highest degree level feeds the recommender |
| C. Technical skills | Add / edit / delete, category, proficiency, years, search, suggested skills (from open jobs) and custom skills. These rows are the skills the KNN model uses |
| D. Work experience | Multiple records with current-job checkbox. Total years are calculated from the dates and feed the recommender. "I am a fresher" switch |
| E. Projects | Title, description, technologies, project and GitHub links (http/https only), duration |
| F. Resume | PDF, DOC, DOCX, RTF, TXT up to 5 MB. Upload with progress bar, status, view (PDF/TXT), download, replace, remove. Recruiters can download the resume of people who applied to their own jobs |
| G. Career interests | Category checkboxes used in the match score |
| Profile completion | Calculated from stored data: Personal 20, Education 20, Skills 25 (5 skills = full), Experience 15, Projects 10 (2 = full), Interests 10. Shown on the profile page and dashboard |

Uploads are stored in `instance/uploads/` (not publicly served) and deleted when replaced, removed or the user is deleted.
Older databases are migrated automatically on start; existing skills become skill records.

## Feature 5: Career Interests page (`/seeker/interests`, Page 8)
Career fields (Web Development, Software Engineering, AI and Machine Learning, Data Science, Cybersecurity, Mobile App
Development, Networking, UI/UX Design; several allowed), desired job title, preferred industry and location,
Remote / On-site / Hybrid, Full-Time / Part-Time / Internship, expected salary (PKR per month), preferred experience
level and career goals. The page shows a summary with **Edit preferences** and **Generate recommendations**; the edit form
has **Save changes** and **Save and generate recommendations**. Goals fill gaps: *Find Internship* implies Internship jobs
and Entry Level, *Get First Job* implies Entry Level, *Find Higher-Level Job* implies Mid Level, *Change Career* stops a
degree from another field lowering the score.

## Feature 6: AI Job Recommendations (`/seeker/recommendations`, Page 9)
**Match algorithm** (`ml/matching.py`, weights in `config.WEIGHTS`): KNN (cosine) retrieves every open job, then each job
gets a weighted score from ten factors. Nothing is random.

| Factor | Weight | How it is scored |
|--------|--------|------------------|
| Technical skills | 33% | required skills you have, credit by proficiency (Beginner 0.5, Intermediate 0.8, Advanced 1.0) |
| Profile similarity (KNN) | 8% | cosine similarity of skill vectors |
| Education and degree | 7% | degree level vs the job minimum + degree/department relevance to the job field |
| Work experience | 10% | years vs the job minimum + preferred level |
| Projects | 7% | required skills shown in your projects and past jobs |
| Career interests | 12% | the job's field is one you chose |
| Location and work mode | 7% | preferred location / city and Remote, On-site, Hybrid |
| Job type | 5% | Full-Time, Part-Time, Internship |
| Desired title and industry | 6% | word overlap with the title, industry match |
| Salary range | 5% | job pay range vs your expected range |

A preference you did not set scores a neutral 0.6, so missing information neither helps nor hurts.
**Filters:** category, location, Remote/On-site/Hybrid, salary range, job type, experience level, minimum match.
**Sorting:** highest match, latest jobs, lowest experience requirement, salary, job title. 10 jobs per page.
**Card actions:** View Details, Save Job, Apply Now, Analyze My Match (full factor-by-factor breakdown),
Find Missing Skills (status of each required skill, learning resources, one-click "Add to profile").
**Refresh:** recommendations are stored as a snapshot with a "Last updated" time and the reason. If you change your profile,
skills or interests, or jobs are added, edited or closed, a banner says why the list is out of date; **Refresh
Recommendations** scores everything again. Saved jobs have their own page (`/seeker/saved`).
Jobs now also have work mode, job type, salary range and industry (recruiters set them in the job form); the sample data has
41 jobs including mobile roles and internships. Categories were renamed to match Page 8 and old databases are migrated.

## Interactive UI and data storage update
**Interactive features** (`static/js/main.js`, `static/css/interactive.css`; every page still works with JavaScript off):
- Toast pop-ups for all messages, a styled confirm dialog for deletes and applying, a page-loading bar, back-to-top button.
- Dark / light mode toggle in the navbar (remembered in the browser).
- Save Job (heart), Apply, notification read/delete, resource progress, skill-gap progress, applicant status and all admin /
  recruiter actions run in the background: no page reload, the section refreshes in place. Status drop-downs save on change.
- Find Jobs: results update as you type, autocomplete (titles, skills, categories), work-mode / job-type chips, sorting,
  pagination, grid or list view, `/` shortcut to focus search. Recommendation, saved-job and resource filters apply on change.
- Animated numbers, match bars and cards; match % coloured by strength; clickable job cards; "Copy link" on job pages.
- Seeker dashboard: profile-strength ring with a section checklist, quick actions, recent applications, saved/alert counts.
- Recruiter job form: live preview card, toggle-on/off skill chips with a filter, character counters, unsaved-changes warning.
- Admin and recruiter tables: instant search box and click-to-sort columns.

**New data stored in the database** (old databases are upgraded automatically on start, nothing is lost):
| What | Where |
|------|-------|
| Job vacancies and experience level (auto from years if left blank) | `jobs.vacancies`, `jobs.experience_level` |
| Each required skill of a job, kept in sync on post / edit | `job_skills` |
| Recruiter actions: posted, edited, closed, reopened, deleted (shown on the dashboard) | `job_activity` |
| Company size, phone and office address | `recruiter_profiles` |
| Contact subject, read / unread (admin can mark read and delete) | `messages.subject`, `messages.is_read` |
| Every job search (shown to admin as "What people search for") | `search_logs` |
| Job page views (shown on the job page and admin dashboard) | `job_views` |
| New rows added to `data/jobs.csv` are inserted on the next start (no duplicates, edits kept) | `jobs` |

Tests for all of this are in `tests/test_persistence.py`.

## Branding, animations and pictures
- App name **JobNexa AI** with the official logo (`static/img/jobnexa-logo.png`, icon `jobnexa-mark*.png`, favicons).
- Animated wallpaper on every page (drifting colour blobs + dot grid), animated aurora gradients and an "AI network"
  particle animation in headers, an animated hero with the logo orb and orbiting job cards. All animations stop for
  users who turn on "reduce motion" and pause when off-screen.
- Illustrations (`static/img/illus-*.svg`, `step-*.svg`): sign-in pages, How It Works steps, recruiter section,
  About page, empty states and the 404 page. Company logos appear on job cards, job pages and company pages.

## Feature 7: Recruiter / Employer area (Pages 16-18)
| Page | Route | What it does |
|------|-------|--------------|
| 16 Dashboard | `/recruiter/dashboard` | Welcome, company summary, total / active / closed jobs, total and shortlisted applicants, hiring pipeline, recent applications, recent job activity, quick actions. Sidebar: Dashboard, Company Profile, Post a Job, Manage Jobs, Applicants, Shortlisted Candidates, Interview Management, Notifications, Settings, Logout |
| 17 Company Profile | `/recruiter/profile`, public `/companies/<id>` | Name, logo upload (checked PNG/JPG/GIF/WebP, 2 MB), description, industry, size, website, contact email, phone, location, address, live preview and public preview page |
| 18 Post a Job | `/recruiter/jobs/new`, `/recruiter/jobs/<id>/edit`, `/preview` | All job fields incl. vacancies, experience level, deadline. Skills table: search predefined skills, add custom ones, importance (Required / Preferred / Bonus), proficiency, minimum years. Save as Draft, Preview, Submit / Publish, Edit, Close, Reopen, Delete Draft, validation before publishing |
| Manage Jobs | `/recruiter/jobs` | Status tabs (Draft, Pending Review, Changes Requested, Published, Closed), search, applicant and view counts |
| Applicants / Shortlisted / Interviews | `/recruiter/applicants`, `/shortlisted`, `/interviews` | Skill-fit ranking, status changes, shortlist, schedule interviews (date-time, link/location, private notes), resume download |
| Notifications / Settings | `/recruiter/notifications`, `/settings` | New applicant, review result and interview reminders; account, password change, notification preferences |

**Publishing workflow:** draft -> submit for review -> admin approves (published) or returns with a note (changes
requested) -> recruiter edits and resubmits. The admin works from `/admin/reviews`. Only published jobs are shown to
seekers and the recommender. Set `JOB_APPROVAL_REQUIRED=0` to let recruiters publish directly (the academic-project
alternative); admin moderation stays available.

## Feature 8: Pages 19-22 (Manage Jobs, Applicants, Candidate Profile, Interviews)
| Page | Route | What it does |
|------|-------|--------------|
| 19 Manage Jobs | `/recruiter/jobs` | Table: Job Title, Posted Date, Deadline, Status (Draft / Pending Review / Changes Requested / Active / Closed), Applicants (with "new" count), Actions (View, Edit, Applicants, Close / Reopen, Submit, Delete Draft). Search, status tabs, sort by newest / oldest / deadline / applicants / title |
| 20 Applicants | `/recruiter/applicants`, `/recruiter/jobs/<id>/applicants`, `/recruiter/shortlisted` | Card per candidate: name, picture, education, skills (matched / missing / other), experience, resume, application date, **AI match %**, status. Filters: highest match (sort + minimum %), education, skill, experience, application date range, status. Actions: view profile, view resume, shortlist, reject, schedule interview, update status, add recruiter note. 20 per page |
| 21 Candidate Profile | `/recruiter/applications/<id>` | Name, contact, education, technical skills vs. job requirements, work experience, projects, resume, application info, other applications, factor-by-factor job match analysis, recruiter notes (add / delete), history. Shortlist, schedule interview, view resume, update status |
| 22 Interviews | `/recruiter/interviews`, `/recruiter/interviews/new`, `/recruiter/interviews/<id>/edit` | Candidate, job, date, time, duration, type (Online / On-site / Phone Interview), meeting link / address / phone, status (Scheduled / Completed / Cancelled). Schedule, edit, cancel, send notification (in-app + e-mail), mark completed with notes and an optional outcome, record notes. Views: upcoming, needs outcome, completed, cancelled. Overlap warning for clashing interviews |

**AI candidate matching** uses the same weighted algorithm the seeker sees (skills and proficiency, KNN similarity,
education, experience, projects, interests, preferences). It is shown as decision support only and never changes an
application by itself. Scores are cached in `application_matches` and recomputed only when the candidate's profile or
the job changes.

**Privacy (Page 21):** seekers choose on My Profile -> "What recruiters can see" whether to share contact details,
links, picture, experience, projects and resume. Name, education and skills are always shared because the match uses
them. Only recruiters of jobs the seeker applied to can open the profile.

**New tables:** `interviews`, `application_notes`, `application_matches`; new `profiles.share_*` columns; indexes on
applications, jobs, user_skills, notifications and interviews. Older interview and note data is migrated automatically.

**Performance:** the applicants page uses a fixed number of queries (no per-candidate lookups) plus the score cache.
With 100 applicants the page renders in about 10 ms when cached and 45 ms on first view (`tests/test_pages_19_22.py`).

## Feature 9: Pages 23-31 (Admin, AI management, reports, settings, feedback, error states) and Gemini AI
- **Page 23 Admin dashboard** (`/admin/dashboard`): 8 live counters, 4 charts from the database (registrations,
  job postings, applications, categories; 30 days or 12 months) and the 5 quick actions.
- **Page 24 Manage Users** (`/admin/users`): search, role/status filters, view, edit allowed fields, suspend with a
  reason (the user is logged out at once), reactivate, delete with a safety policy. Passwords are never shown.
- **Page 25 Manage Jobs** (`/admin/jobs`, `/admin/reports`): approve, reject, edit moderation notes, remove misleading
  jobs, close expired jobs (one or all), review job reports sent by seekers ("Report this job" on every job page).
  New recruiters are verified on `/admin/recruiters`.
- **Page 26 Learning Resources** (`/admin/resources`): add, edit, delete, activate/deactivate, verify links.
  Hidden resources disappear for seekers at once; deleted CSV resources stay deleted.
- **Page 27 AI Recommendation Management** (`/admin/ai`): matching weights (sliders, must total 100), skill database
  and categories, job categories, resource mapping, recommendation logs, error logs, seeker feedback (👍/👎 on
  recommendation cards), algorithm and configuration version. Every change is saved in the change log.
- **Page 28 Reports & Analytics** (`/admin/analytics`): 7 reports, date range, charts, CSV download, written summary
  (optionally by Gemini). Only aggregated counts, no names or e-mails.
- **Page 29 Settings**: seekers `/seeker/settings` (email, password, notifications, profile and resume visibility,
  delete account); recruiters `/recruiter/settings` (account, password, notifications, company visibility);
  admins `/admin/settings` (platform, notifications, security limits, account, add admin).
- **Page 30 Contact & Feedback** (`/contact`): category, confirmation page with a reference number (JN-000001);
  admins set the status (New / In Progress / Resolved) and the sender is notified.
- **Page 31 Error and empty states**: 404, 403, 500, 503, 429 pages, offline page with a service worker, loading
  bar, and friendly empty states (no results, no recommendations, no saved jobs, no notifications).
- **Workflow:** the seeker dashboard shows "Your career journey" (register → profile → skills → interests → AI match →
  job details → skill gap → learning → update profile) with the next step highlighted.

### Gemini AI (optional)
Buttons "Ask JobNexa AI" on the match analysis, skill-gap and recruiter candidate pages use Google Gemini.
1. Get a key at https://aistudio.google.com/apikey
2. Copy `.env.example` to `.env` and set `GEMINI_API_KEY=your-key`
3. Restart the app. Check it on Admin → AI Management → Overview → "Test Gemini connection".

Without a key (or if Gemini fails) the app uses its built-in advice, so nothing breaks. Prompts only contain skills,
levels and job requirements, never names, e-mails or phone numbers. Answers are cached for 7 days and every call is
logged (Admin → AI Management → Error logs). Keep `.env` private; it is excluded by `.gitignore`.

## Database: MySQL with XAMPP
All data (users, profiles, skills, jobs, applications, interviews, notifications, learning resources, AI settings,
logs, messages...) is stored in **MySQL / MariaDB**: 39 InnoDB tables, utf8mb4, 41 foreign keys with
`ON DELETE CASCADE`, unique keys and indexes.

1. Install XAMPP 8.x (it includes MariaDB 10.4; any MariaDB 10.2+ or MySQL 8.0.13+ works).
2. Open the **XAMPP Control Panel** and click **Start** next to **MySQL**. Apache is only needed for phpMyAdmin.
3. Run the app (`run_windows.bat`). On the first start it creates the database `jobnexa_ai` and all tables by itself.
   If `instance/careerai.db` has data from earlier versions, all of it is copied into MySQL once (the old file is
   not changed). Every later start uses MySQL only.
4. See the data in phpMyAdmin: http://localhost/phpmyadmin → `jobnexa_ai`. Admin → Settings → Database shows the
   same counts inside the app.

Settings live in `.env` (`MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE`). XAMPP's default
is user `root` with an empty password. `database/jobnexa_ai_schema.sql` is the full table design (you don't need to
import it). If MySQL is not running, the app says so and tells you to start it in XAMPP. `DB_ENGINE=sqlite` still
works for a quick test without XAMPP.

**Common problems**
- "Cannot connect to MySQL": MySQL is not started in XAMPP, or it uses another port (set `MYSQL_PORT`).
- "MySQL refused the login": you set a root password in XAMPP; put it in `MYSQL_PASSWORD`.
- MySQL won't start in XAMPP: another MySQL already uses port 3306. Stop it, or change the port in XAMPP and in `.env`.

## Demo accounts (seeded on first run; change or disable for any real deployment)
| Role | Email | Password |
|------|-------|----------|
| Admin | admin@careerai.local | Admin@12345 |
| Recruiter | recruiter@careerai.local | Recruit@123 |
| Job Seeker | seeker@careerai.local | Seeker@123 |

Set `SEED_DEMO_USERS=0`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` and `SECRET_KEY` environment variables
to override. Delete `instance/careerai.db` to reset all data.

## Structure
```
job_recommender/
├── app.py               application factory, CSRF, error pages
├── config.py            categories, weights, seed settings
├── db.py                schema, migrations, first-run seed, MySQL/SQLite switch, import of old data
├── mysql_backend.py     MySQL / MariaDB (XAMPP) connection, SQL and schema translation
├── database/            jobnexa_ai_schema.sql (MySQL table design)
├── mailer.py            reset-link e-mail (SMTP / console / test outbox)
├── services.py          DB <-> ML glue
├── profile_service.py   Page 7 validation, completion score, uploads
├── recommendation_service.py  Pages 8 and 9: preferences, stored runs, filters, sorting
├── blueprints/          auth (sign up, login, reset, role guards), public, seeker, profile, recruiter, admin
├── ml/                  preprocessing, matching (weighted score), recommender (KNN), skill_gap, evaluate
├── templates/           base, public/, auth/, seeker/, recruiter/, admin/, partials/
├── static/              css, js (main.js, auth.js)
├── data/                jobs.csv (41 sample jobs), courses.csv
├── tests/               267 tests (all pages 1-31, MySQL layer, import, Gemini mocked); run on SQLite and on MySQL
└── docs/                CCA evidence matrix, workflow notes
```

## Setup (how to run)
First start MySQL in the XAMPP Control Panel. Then on Windows double-click `run_windows.bat`
(macOS/Linux: `./run.sh`). Or by hand:
```
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp .env.example .env, then add your Gemini key
python app.py                   # open http://127.0.0.1:5000
```

## Tests and evaluation
```
pytest                      # fast, temporary SQLite databases
set TEST_DB=mysql && pytest # Windows: same tests on temporary MySQL databases (MySQL must be running)
python -m ml.evaluate
```

## Status
Roles, public site and authentication pages complete. Sample dataset is small and synthetic; course links are search
pages. To do: real dataset, CCA matrix, report, slides, deployment.
