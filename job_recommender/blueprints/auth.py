"""Registration, login/logout, password reset and role-based access control.

Security notes
* Passwords are hashed with werkzeug (scrypt + per-password salt); plain text is never stored.
* Sessions are signed, HttpOnly, SameSite=Lax cookies. "Remember me" makes the cookie persistent
  (REMEMBER_DAYS); otherwise it ends with the browser session.
* ``users.session_version`` is bumped on password reset, which signs out every other device.
* Failed logins are counted per (email, IP); after MAX_LOGIN_ATTEMPTS the pair is locked out for
  LOCKOUT_MINUTES. Unknown e-mails are counted too, so lockout does not reveal which accounts exist.
* Password-reset tokens are random, stored only as a SHA-256 hash, single-use and expire after
  RESET_TOKEN_MINUTES. The forgot-password page answers identically whether or not the e-mail exists.
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import (Blueprint, abort, flash, g, jsonify, make_response, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import config
from db import get_db, IntegrityError
from mailer import send_mail

bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-()]{6,19}$")
TS_FORMAT = "%Y-%m-%d %H:%M:%S"
DASHBOARDS = {"seeker": "seeker.dashboard", "recruiter": "recruiter.dashboard", "admin": "admin.dashboard"}
_DUMMY_HASH = []          # lazily built; used to keep login timing similar for unknown e-mails


# ---------------------------------------------------------------- helpers
def dashboard_url(role):
    return url_for(DASHBOARDS[role])


def safe_next(target):
    """Only allow same-site relative redirects (prevents open redirects)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return None


def _now():
    return datetime.now(timezone.utc)


def _stamp(dt):
    return dt.strftime(TS_FORMAT)


def valid_email(email):
    return bool(EMAIL_RE.match(email)) and len(email) <= 254


def password_problems(password):
    """Return a list of reasons the password is not acceptable (empty list = OK)."""
    problems = []
    if len(password) < 8:
        problems.append("Password must be at least 8 characters.")
    if len(password) > 128:
        problems.append("Password must be at most 128 characters.")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        problems.append("Password must contain at least one letter and one number.")
    return problems


def validate_company(form):
    """Validate the recruiter / company fields. Returns (clean_dict, errors)."""
    data = {
        "company_name": form.get("company_name", "").strip(),
        "company_email": form.get("company_email", "").strip().lower(),
        "industry": form.get("industry", "").strip(),
        "designation": form.get("designation", "").strip(),
        "website": form.get("website", "").strip(),
        "location": form.get("location", "").strip(),
        "about": form.get("about", "").strip(),
        "company_size": form.get("company_size", "").strip(),
        "phone": form.get("company_phone", "").strip(),
        "address": form.get("address", "").strip()[:200],
    }
    errors = []
    if data["company_size"] and data["company_size"] not in config.COMPANY_SIZES:
        errors.append("Choose a valid company size.")
    if data["phone"] and not re.match(r"^\+?[0-9][0-9\s\-()]{6,19}$", data["phone"]):
        errors.append("Enter a valid company phone number, e.g. +92 51 1234567.")
    if not 2 <= len(data["company_name"]) <= 100:
        errors.append("Please enter your company name (2-100 characters).")
    if not valid_email(data["company_email"]):
        errors.append("Please enter a valid company email address.")
    if data["industry"] not in config.INDUSTRIES:
        errors.append("Please choose your company's industry.")
    if not 2 <= len(data["designation"]) <= 80:
        errors.append("Please enter your designation (2-80 characters).")
    if data["website"] and not re.match(r"^https?://\S+\.\S+$", data["website"]):
        errors.append("Website must start with http:// or https://")
    data["website"] = data["website"][:200]
    data["location"] = data["location"][:80]
    data["about"] = data["about"][:1000]
    return data, errors


@bp.before_app_request
def load_user():
    g.user = None
    uid = session.get("user_id")
    if uid:
        row = get_db().execute("SELECT * FROM users WHERE id = ? AND is_active = 1", (uid,)).fetchone()
        if row is None or session.get("sv", 0) != row["session_version"]:
            session.clear()           # disabled/deleted account or password was reset elsewhere
        else:
            g.user = row


@bp.after_app_request
def no_cache_for_signed_in_pages(response):
    """Stop the browser showing protected pages from its cache after logout (Back button)."""
    if getattr(g, "user", None) is not None and not request.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _login_redirect():
    flash("Please log in to continue.", "info")
    nxt = request.full_path.rstrip("?") if request.method == "GET" else None
    return redirect(url_for("auth.login", next=nxt))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return _login_redirect()
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return _login_redirect()
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def _start_session(user_id, session_version=0, remember=False):
    session.clear()
    session["user_id"] = user_id
    session["sv"] = session_version
    session.permanent = bool(remember)


# ---------------------------------------------------------------- Page 3: sign up
@bp.route("/register/check-email")
def check_email():
    """Live 'is this e-mail free?' check used by the sign-up form."""
    email = request.args.get("email", "").strip().lower()
    if not valid_email(email):
        return jsonify(valid=False, available=False)
    taken = get_db().execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
    return jsonify(valid=True, available=taken is None)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(dashboard_url(g.user["role"]))
    import settings_service as ss
    if not ss.get(get_db(), "registrations_open"):
        return render_template("auth/registrations_closed.html"), 503
    form = request.form
    if request.method == "POST":
        name = form.get("name", "").strip()
        email = form.get("email", "").strip().lower()
        phone = form.get("phone", "").strip()
        password = form.get("password", "")
        choice = form.get("role", "student")
        if choice == "seeker":                       # older forms posted plain "seeker"
            choice = "student"
        errors = []
        if not 2 <= len(name) <= 80:
            errors.append("Please enter your full name (2-80 characters).")
        if not valid_email(email):
            errors.append("Please enter a valid email address.")
        if phone and not PHONE_RE.match(phone):
            errors.append("Phone number may contain digits, spaces, +, - and brackets (7-20 characters).")
        errors.extend(password_problems(password))
        if password != form.get("confirm", ""):
            errors.append("Passwords do not match.")
        if choice not in config.SIGNUP_ROLES:
            errors.append("Please choose who you are registering as.")
        company = {}
        if choice == "recruiter":
            company, company_errors = validate_company(form)
            errors.extend(company_errors)
        if not form.get("accept_terms"):
            errors.append("You must accept the Terms and Conditions and Privacy Policy to register.")

        if not errors:
            role, seeker_type = config.SIGNUP_ROLES[choice]
            db = get_db()
            try:
                cur = db.execute(
                    "INSERT INTO users (name, email, password_hash, role, phone, seeker_type) VALUES (?,?,?,?,?,?)",
                    (name, email, generate_password_hash(password), role, phone, seeker_type))
                if role == "seeker":
                    db.execute("INSERT INTO profiles (user_id) VALUES (?)", (cur.lastrowid,))
                else:
                    db.execute(
                        "INSERT INTO recruiter_profiles (user_id, company_name, company_email, industry, "
                        "designation, website, location, about) VALUES (?,?,?,?,?,?,?,?)",
                        (cur.lastrowid, company["company_name"], company["company_email"], company["industry"],
                         company["designation"], company["website"], company["location"], company["about"]))
                db.commit()
            except IntegrityError:
                db.rollback()
                errors.append("An account with this email already exists. Try logging in instead.")
            else:
                _start_session(cur.lastrowid)
                flash(f"Registration successful. Welcome to JobNexa AI, {name.split()[0]}!", "success")
                if role == "seeker":
                    flash("Complete your profile to unlock AI job recommendations.", "info")
                    return redirect(url_for("seeker.profile"))
                flash("Review your company profile, then post your first job.", "info")
                return redirect(url_for("recruiter.profile", setup=1))
        for e in errors:
            flash(e, "error")
        return render_template("auth/register.html", form=form, industries=config.INDUSTRIES), 400
    return render_template("auth/register.html", form=form, industries=config.INDUSTRIES)


# ---------------------------------------------------------------- Page 4: login
def _recent_failures(db, email, ip):
    import settings_service as ss
    since = _stamp(_now() - timedelta(minutes=ss.get(db, "lockout_minutes")))
    return db.execute("SELECT COUNT(*) FROM login_attempts WHERE email = ? AND ip = ? AND attempted_at >= ?",
                      (email, ip, since)).fetchone()[0]


def _dummy_check(password):
    if not _DUMMY_HASH:
        _DUMMY_HASH.append(generate_password_hash(secrets.token_hex(8)))
    check_password_hash(_DUMMY_HASH[0], password)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(dashboard_url(g.user["role"]))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        remember = bool(request.form.get("remember"))
        db = get_db()
        ip = request.remote_addr or "unknown"

        import settings_service as ss
        if _recent_failures(db, email, ip) >= ss.get(db, "max_login_attempts"):
            flash(f"Too many failed attempts. Please wait {ss.get(db, 'lockout_minutes')} minutes or "
                  "reset your password.", "error")
            return render_template("auth/login.html", email=email, remember=remember), 429

        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None:
            _dummy_check(password)
        if user and user["is_active"] and check_password_hash(user["password_hash"], password):
            db.execute("DELETE FROM login_attempts WHERE email = ? AND ip = ?", (email, ip))
            db.commit()
            _start_session(user["id"], user["session_version"], remember)
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(safe_next(request.args.get("next")) or dashboard_url(user["role"]))

        if user and not user["is_active"] and check_password_hash(user["password_hash"], password):
            # right password, suspended account: say so (only the owner can see this message)
            reason = f" Reason: {user['suspended_reason']}" if user["suspended_reason"] else ""
            flash("Your account is suspended." + reason + " Please contact support through the Contact page.", "error")
            return render_template("auth/login.html", email=email, remember=remember), 403
        db.execute("INSERT INTO login_attempts (email, ip, attempted_at) VALUES (?,?,?)",
                   (email, ip, _stamp(_now())))
        db.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (_stamp(_now() - timedelta(days=1)),))
        db.commit()
        flash("Incorrect email or password, or the account is disabled.", "error")
        return render_template("auth/login.html", email=email, remember=remember), 401
    return render_template("auth/login.html", email="", remember=False)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("public.home"))


# ---------------------------------------------------------------- Page 5: forgot / reset password
def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _find_reset(db, token):
    """Return the unused, unexpired reset row for this token (joined with an active user) or None."""
    row = db.execute(
        "SELECT r.id, r.user_id, r.expires_at, u.is_active FROM password_resets r "
        "JOIN users u ON u.id = r.user_id WHERE r.token_hash = ? AND r.used = 0",
        (_hash_token(token),)).fetchone()
    if row is None or not row["is_active"] or row["expires_at"] < _stamp(_now()):
        return None
    return row


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if g.user:
        return redirect(dashboard_url(g.user["role"]))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not valid_email(email):
            flash("Please enter a valid email address.", "error")
            return render_template("auth/forgot_password.html", email=email), 400
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ? AND is_active = 1", (email,)).fetchone()
        if user:
            hour_ago = _stamp(_now() - timedelta(hours=1))
            recent = db.execute("SELECT COUNT(*) FROM password_resets WHERE user_id = ? AND created_at >= ?",
                                (user["id"], hour_ago)).fetchone()[0]
            if recent < config.RESET_MAX_PER_HOUR:
                token = secrets.token_urlsafe(32)
                db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ?", (user["id"],))
                db.execute("INSERT INTO password_resets (user_id, token_hash, expires_at, created_at) "
                           "VALUES (?,?,?,?)",
                           (user["id"], _hash_token(token),
                            _stamp(_now() + timedelta(minutes=config.RESET_TOKEN_MINUTES)), _stamp(_now())))
                db.commit()
                link = url_for("auth.reset_password", token=token, _external=True)
                send_mail(email, "Reset your JobNexa AI password",
                          f"Hello {user['name']},\n\nWe received a request to reset your JobNexa AI password.\n"
                          f"Open this link within {config.RESET_TOKEN_MINUTES} minutes to choose a new one:\n\n"
                          f"{link}\n\nIf you did not ask for this, you can ignore this email. "
                          "Your password will not change.\n\nJobNexa AI")
        # Identical response whether or not the account exists.
        return render_template("auth/forgot_password.html", sent=True, email="")
    return render_template("auth/forgot_password.html", email="")


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    db = get_db()
    reset = _find_reset(db, token)
    if reset is None:
        resp = make_response(render_template("auth/reset_password.html", invalid=True), 400)
    elif request.method == "POST":
        password = request.form.get("password", "")
        errors = password_problems(password)
        if password != request.form.get("confirm", ""):
            errors.append("Passwords do not match.")
        if errors:
            for e in errors:
                flash(e, "error")
            resp = make_response(render_template("auth/reset_password.html", token=token), 400)
        else:
            db.execute("UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                       (generate_password_hash(password), reset["user_id"]))
            db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ?", (reset["user_id"],))
            db.execute("DELETE FROM login_attempts WHERE email = (SELECT email FROM users WHERE id = ?)",
                       (reset["user_id"],))
            db.commit()
            session.clear()
            flash("Your password has been reset. Please log in with your new password.", "success")
            return redirect(url_for("auth.login"))
    else:
        resp = make_response(render_template("auth/reset_password.html", token=token))
    resp.headers["Referrer-Policy"] = "no-referrer"      # keep the token out of Referer headers
    resp.headers["Cache-Control"] = "no-store"
    return resp
