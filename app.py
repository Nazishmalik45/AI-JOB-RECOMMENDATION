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

    from blueprints import admin, auth, profile, public, recruiter, seeker, seeker_tools
    for module in (auth, public, seeker, seeker_tools, profile, recruiter, admin):
        app.register_blueprint(module.bp)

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

    @app.route("/favicon.ico")
    def favicon():
        from flask import send_from_directory
        return send_from_directory(app.static_folder, "img/favicon.ico", max_age=86400)

    @app.context_processor
    def inject_globals():
        unread = 0
        user = getattr(g, "user", None)
        pending_reviews = 0
        if user is not None and user["role"] in ("seeker", "recruiter"):
            import notification_service as ns
            unread = ns.unread_count(get_db(), user["id"])
        elif user is not None and user["role"] == "admin":
            pending_reviews = get_db().execute("SELECT COUNT(*) FROM jobs WHERE status='pending_review'").fetchone()[0]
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
            app_name="JobNexa AI",
        )

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def http_error(err):
        messages = {400: "Bad request", 403: "You do not have permission to view this page",
                    404: "Page not found", 413: "File too large"}
        return render_template("error.html", code=err.code, title=messages.get(err.code, "Error"),
                               detail=(f"The file is larger than the {config.MAX_UPLOAD_MB} MB upload limit." if err.code == 413
                                       else getattr(err, "description", ""))), err.code

    return app


if __name__ == "__main__":
    create_app().run(debug=True)
