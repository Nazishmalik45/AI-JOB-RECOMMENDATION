"""Flask application factory for JobNexa AI.

Run:  python app.py        (or: flask --app app run --debug)
"""
import secrets
from datetime import datetime, timedelta

from flask import Flask, abort, g, jsonify, render_template, request, session

import config
from db import close_db, get_db, init_db


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=config.SECRET_KEY,
        DATABASE=str(config.DATABASE),
        MAX_CONTENT_LENGTH=config.MAX_UPLOAD_MB * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=config.SESSION_COOKIE_SECURE,
        PERMANENT_SESSION_LIFETIME=timedelta(days=config.REMEMBER_DAYS),   # "Remember me"
    )
    if overrides:
        app.config.update(overrides)

    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    from blueprints import account, admin, admin_tools, auth, profile, public, recruiter, seeker, seeker_tools
    for module in (auth, public, seeker, seeker_tools, profile, recruiter, admin, admin_tools, account):
        app.register_blueprint(module.bp)

    @app.before_request
    def apply_platform_settings():
        """Admin settings and AI weights apply from the next request on (no restart needed)."""
        if request.endpoint == "static":
            return
        import settings_service as ss
        from ml import matching
        db = get_db()
        matching.ACTIVE_WEIGHTS = ss.weights(db)
        app.permanent_session_lifetime = timedelta(hours=ss.get(db, "session_hours"))

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
                abort(400, description="Your session expired or the form was invalid. Please go back and try again.")

    @app.after_request
    def ajax_redirects(response):
        """Forms sent by main.js (header X-Ajax: 1) get JSON instead of a redirect, so the page can
        update in place and show the flash messages as toasts. Normal form posts are unchanged."""
        if request.headers.get("X-Ajax") == "1" and response.status_code in (301, 302, 303):
            flashes = session.pop("_flashes", [])
            return jsonify(ok=True, redirect=response.headers.get("Location", ""),
                           messages=[{"category": c, "text": m} for c, m in flashes])
        return response

    @app.route("/sw.js")
    def service_worker():
        """Page 31 "No internet connection": caches a small offline page and shows it when the network is gone."""
        js = """
const CACHE = 'jobnexa-offline-v1';
const OFFLINE = '/offline';
self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll([OFFLINE,
  '/static/css/style.css', '/static/css/brand.css', '/static/img/jobnexa-mark-160.png', '/static/img/illus-empty.svg']))));
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
  }
});
"""
        return app.response_class(js, mimetype="application/javascript", headers={"Cache-Control": "no-cache",
                                                                                 "Service-Worker-Allowed": "/"})

    @app.route("/offline")
    def offline_page():
        return render_template("offline.html")

    @app.route("/favicon.ico")
    def favicon():
        from flask import send_from_directory
        return send_from_directory(app.static_folder, "img/favicon.ico", max_age=86400)

    @app.context_processor
    def inject_globals():
        unread = 0
        user = getattr(g, "user", None)
        pending_reviews = 0
        admin_counts = {}
        rec_feedback = {}
        if user is not None and user["role"] == "seeker" and request.endpoint in ("seeker.recommendations", "seeker.dashboard"):
            rec_feedback = {r[0]: r[1] for r in get_db().execute(
                "SELECT job_id, helpful FROM rec_feedback WHERE user_id = ?", (user["id"],))}
        if user is not None and user["role"] in ("seeker", "recruiter"):
            import notification_service as ns
            unread = ns.unread_count(get_db(), user["id"])
        elif user is not None and user["role"] == "admin":
            db = get_db()
            pending_reviews = db.execute("SELECT COUNT(*) FROM jobs WHERE status='pending_review'").fetchone()[0]
            row = db.execute(
                "SELECT (SELECT COUNT(*) FROM recruiter_profiles WHERE verification_status='pending'), "
                "(SELECT COUNT(*) FROM job_reports WHERE status='Open'), (SELECT COUNT(*) FROM messages WHERE status='New'), "
                "(SELECT COUNT(*) FROM ai_logs WHERE ok=0 AND created_at >= datetime('now','localtime','-1 day')) + "
                "(SELECT COUNT(*) FROM rec_logs WHERE ok=0 AND created_at >= datetime('now','localtime','-1 day'))").fetchone()
            admin_counts = {"recruiters": row[0], "reports": row[1], "messages": row[2], "ai_errors": row[3]}
        return dict(
            csrf_token=csrf_token,
            education_levels=config.EDUCATION_LEVELS,
            all_categories=config.CATEGORIES,
            industries=config.INDUSTRIES,
            category_icons=config.CATEGORY_ICONS,
            year=datetime.now().year,
            reset_minutes=config.RESET_TOKEN_MINUTES,
            unread_notifications=unread,
            pending_reviews=pending_reviews,
            admin_counts=admin_counts,
            rec_feedback=rec_feedback,
            announcement=__import__("settings_service").get(get_db(), "announcement"),
            app_name="JobNexa AI",
        )

    try:
        from mysql_backend import DatabaseUnavailable
    except ImportError:
        DatabaseUnavailable = None
    if DatabaseUnavailable is not None:
        @app.errorhandler(DatabaseUnavailable)
        def database_down(err):
            g.pop("db", None)
            page = ("<!doctype html><meta charset='utf-8'><title>Database not running - JobNexa AI</title>"
                    "<body style=\"font-family:system-ui,sans-serif;background:#0f1b3d;color:#fff;display:grid;place-items:center;"
                    "min-height:100vh;margin:0\"><div style=\"max-width:560px;padding:32px;background:#16244f;border-radius:18px\">"
                    "<h1 style='margin-top:0'>🔌 The database is not running</h1><p>{}</p>"
                    "<ol><li>Open the <b>XAMPP Control Panel</b>.</li><li>Click <b>Start</b> next to <b>MySQL</b> "
                    "(it turns green).</li><li>Reload this page.</li></ol>"
                    "<p><a style='color:#9cc3ff' href=''>Reload</a></p></div></body>").format(
                        str(err).replace("<", "&lt;"))
            return page, 503

    @app.errorhandler(500)
    def server_error(err):
        app.logger.exception("server error")
        return render_template("error.html", code=500, title="Something went wrong on our side",
                               detail="The error was recorded. Please try again in a moment."), 500

    @app.errorhandler(405)
    @app.errorhandler(429)
    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def http_error(err):
        messages = {400: "Bad request", 405: "That action is not allowed here", 429: "Too many requests",
                    403: "You do not have permission to view this page",
                    404: "Page not found", 413: "File too large"}
        return render_template("error.html", code=err.code, title=messages.get(err.code, "Error"),
                               detail=(f"The file is larger than the {config.MAX_UPLOAD_MB} MB upload limit." if err.code == 413
                                       else getattr(err, "description", ""))), err.code

    return app


def main():
    import sys
    try:
        application = create_app()
    except Exception as exc:                      # a clear message instead of a long traceback
        if type(exc).__name__ == "DatabaseUnavailable":
            print("\n  JobNexa AI could not start: " + str(exc) + "\n", file=sys.stderr)
            sys.exit(1)
        raise
    with application.app_context():
        from db import engine, mysql_settings
        if engine() == "mysql":
            s = mysql_settings()
            print(f" * Database: MySQL '{s['database']}' at {s['host']}:{s['port']} (phpMyAdmin: http://localhost/phpmyadmin)")
        else:
            print(f" * Database: SQLite file {application.config['DATABASE']}")
    application.run(debug=True)


if __name__ == "__main__":
    main()
