# Authentication pages (Pages 3-5)

## Page 3: Sign Up (`/register`)
| Requirement | Where |
|-------------|-------|
| Full name, e-mail, password, confirm password, optional phone, user role | `templates/auth/register.html`, `blueprints/auth.py::register` |
| Roles: Student / Fresh Graduate, Experienced Job Seeker, Recruiter / Employer | `config.SIGNUP_ROLES`; stored as `users.role` (`seeker` / `recruiter`) + `users.seeker_type` |
| E-mail format validation | browser (`auth.js`) and server (`valid_email`) |
| Password strength indicator | `static/js/auth.js` (meter) and rules in `password_problems` |
| Password visibility toggle | `partials/forms.html` macro + `auth.js` |
| Confirm password validation | live in `auth.js`, enforced on the server |
| E-mail uniqueness | live check `/register/check-email`, `UNIQUE` column + `IntegrityError` handling on submit |
| Required fields, clear errors | inline messages under each field plus flash messages from the server |
| Terms and Privacy acceptance | required checkbox linking to `/terms` and `/privacy` |
| Loading indicator | submit button shows a spinner and "Creating your account..." and blocks double submits |
| Success confirmation | flash message after registration |
| Secure password storage | werkzeug `generate_password_hash` (scrypt, salted) |
| Role-based registration | seekers -> `/seeker/profile`; recruiters give company name, company e-mail, industry, designation, then -> `/recruiter/profile?setup=1` |

Password rule: 8-128 characters with at least one letter and one number. The meter also rewards
length 12+, mixed case and symbols.

## Page 4: Login (`/login`)
Email, password, show/hide, Remember me, Forgot Password link, Create Account link, validation,
generic incorrect-credentials message, loading state.

Redirect after login: Job Seeker -> `/seeker/dashboard`, Recruiter -> `/recruiter/dashboard`,
Admin -> `/admin/dashboard` (a safe same-site `next` address wins if present).

Security: hashed passwords; signed HttpOnly SameSite=Lax session cookie (persistent only with
Remember me); `role_required` guards every dashboard (wrong role = 403, anonymous = redirect to login);
logout is a CSRF-protected POST that clears the session; signed-in pages are `no-store` so Back does
not reveal them; 5 failed attempts per e-mail+IP in 15 minutes -> HTTP 429 lockout (counted for unknown
e-mails as well); a dummy hash check keeps timing similar for unknown e-mails.

## Page 5: Forgot / Reset Password
1. `/forgot-password` asks for the registered e-mail. The page shows the same message for registered and
   unregistered addresses and returns the same status, so it cannot be used to find out who has an account.
2. For a real, active account a 256-bit random token is created, only its SHA-256 hash is stored, any earlier
   links are cancelled, it expires after 30 minutes, and the link is e-mailed (`mailer.py`). Max 5 e-mails per
   account per hour.
3. `/reset-password/<token>` shows New Password + Confirm with the strength meter. Invalid, used or expired
   links show "no longer valid" with a button to request a new one.
4. On success the password is re-hashed, the token is burnt, `session_version` is increased (every other
   signed-in device is logged out), failed-login counters are cleared, and the user is sent to Login.

## Database additions (`db.py`)
`users.phone`, `users.seeker_type`, `users.session_version`; tables `recruiter_profiles`,
`password_resets`, `login_attempts`. `_migrate()` upgrades databases created by earlier versions,
so existing `instance/careerai.db` files keep working.

## Tests
`tests/test_auth.py` (about 50 cases) covers validation, role redirects, lockout, remember-me cookie,
identical forgot-password responses, hashed/single-use/expiring tokens, session invalidation, rate limit,
recruiter profile and database migration.
