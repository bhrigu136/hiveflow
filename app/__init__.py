from dotenv import load_dotenv
load_dotenv()

from flask import Flask, render_template, request
from datetime import datetime

from app.config import get_config
from app.extensions import db, login_manager, csrf, migrate, limiter
from app.logging_config import configure_logging


def _resolve_config(config_object):
    """Accept a config class, an instance, or a name; return an instance."""
    cfg = config_object if config_object is not None else get_config()
    if isinstance(cfg, str):
        cfg = get_config(cfg)
    if isinstance(cfg, type):
        cfg = cfg()
    return cfg


def _init_sentry(cfg):
    """Optional error monitoring; skipped entirely when no DSN is configured."""
    if not cfg.SENTRY_DSN:
        return
    import sentry_sdk
    sentry_sdk.init(
        dsn=cfg.SENTRY_DSN,
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        traces_sample_rate=0.1,  # 10% of requests for performance monitoring
        profiles_sample_rate=0.1,
        environment=cfg.ENV_NAME,
    )


def register_extensions(app):
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    csrf.init_app(app)
    if app.config['ENV_NAME'] == 'production':
        from app import rate_storage  # noqa: F401 - registers the storage scheme
        app.config['RATELIMIT_STORAGE_URI'] = 'worker-sqlite://' + app.instance_path + '/limits.db'
    limiter.init_app(app)


def register_jinja_globals(app):
    app.jinja_env.globals['current_year'] = datetime.now().year
    app.jinja_env.globals['pusher_key'] = app.config['PUSHER_KEY']
    app.jinja_env.globals['pusher_cluster'] = app.config['PUSHER_CLUSTER']


def register_hooks(app):
    """Per-request middleware: security headers, session tracking, activity log.

    NOTE: Flask runs after_request handlers in REVERSE registration order, so
    _log_activity runs before set_security_headers despite appearing later.
    """

    # ── HTTP Security Headers ──────────────────────────────────────
    @app.after_request
    def set_security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['X-XSS-Protection'] = '1; mode=block'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        from flask import request
        media = '(self "https://meet.jit.si")' if request.endpoint in {
            'meetings.meeting_room', 'meetings.project_meeting'
        } else '()'
        response.headers['Permissions-Policy'] = f'geolocation=(), microphone={media}, camera={media}'
        if request.endpoint != 'static':
            response.headers['Cache-Control'] = 'private, no-store'
        if not app.debug:
            response.headers['Strict-Transport-Security'] = (
                'max-age=31536000; includeSubDomains'
            )
        return response

    # ── Login-Session Tracking (Security / Your Devices) ───────────
    @app.before_request
    def _track_login_session():
        from flask import request as req, redirect, url_for, flash
        # Static assets don't need session tracking
        if req.endpoint in ('static', 'live', 'ready'):
            return None
        from app.security_utils import track_request
        try:
            still_logged_in = track_request()
        except Exception:
            db.session.rollback()
            return "Session verification unavailable", 503
        if not still_logged_in:
            # This device was logged out remotely from another session.
            if req.endpoint not in ('auth.login', 'auth.register'):
                flash('Your session was ended from another device. Please sign in again.', 'warning')
                return redirect(url_for('auth.login'))
        return None

    @app.after_request
    def _log_activity(response):
        from app.security_utils import log_activity
        if request.endpoint not in ('live', 'ready'):
            log_activity(response)
        return response


def register_errorhandlers(app):
    @app.errorhandler(404)
    def page_not_found(e):
        return render_template('errors/404.html'), 404

    @app.errorhandler(413)
    def request_entity_too_large(e):
        from flask import flash, redirect, request as req
        from app.output_safety import local_path
        flash('Upload too large. Maximum file size is 5 MB.', 'danger')
        return redirect(local_path(req.referrer) or '/'), 413

    @app.errorhandler(500)
    def internal_error(e):
        app.logger.error('Server Error')
        return render_template('errors/500.html'), 500


def register_blueprints(app):
    """Registered after extensions, so blueprint import side effects see them."""
    from app.routes.auth import auth_bp
    from app.routes.tasks import tasks_bp
    from app.routes.google import google_bp
    from app.routes.orgs import orgs_bp
    from app.routes.projects import projects_bp
    from app.routes.discussions import discussions_bp
    from app.routes.notifications import notifications_bp
    from app.routes.portal import portal
    from app.routes.files import files_bp
    from app.routes.realtime import realtime_bp
    from app.routes.meetings import meetings_bp
    from app.routes.tracker import tracker_bp
    from app.routes.calendar import calendar_bp
    from app.routes.meeting_intel import meeting_intel_bp
    from app.routes.docs import docs_bp
    from app.routes.github import github_bp

    for bp in (auth_bp, tasks_bp, google_bp, orgs_bp, projects_bp,
               discussions_bp, notifications_bp, portal, files_bp, realtime_bp, meetings_bp,
               tracker_bp, calendar_bp, meeting_intel_bp, docs_bp, github_bp):
        app.register_blueprint(bp)

    # Serve robots.txt from the static folder at the root path
    from flask import send_from_directory

    @app.route('/robots.txt')
    def robots_txt():
        return send_from_directory(app.static_folder, 'robots.txt')


def register_models():
    """Import the models so SQLAlchemy registers every table.

    models was previously loaded only as a side effect of blueprint
    registration, which left Alembic autogenerate depending on blueprint import
    order.

    NOTE: use `from app import ...` — `import app.models` would rebind the local
    name `app` to the package module.
    """
    from app import models  # noqa: F401
    from app import tracker_models  # noqa: F401


def create_app(config_object=None):
    """Application factory.

    `config_object` accepts a config class, an instance, or a name such as
    'testing'. Omitted, it resolves from FLASK_ENV and defaults to production.
    """
    cfg = _resolve_config(config_object)

    # Fail fast on a misconfigured environment rather than at first request.
    cfg.validate()
    if cfg.HOSTED and cfg.ENV_NAME == 'development':
        raise RuntimeError('Development mode is disabled on Render.')

    _init_sentry(cfg)

    app = Flask(__name__)
    app.config.from_object(cfg)
    if cfg.HOSTED and cfg.ENV_NAME == 'production':
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = cfg.engine_options

    # Configured early so everything below can log.
    configure_logging(app)

    from app.operations import register_operations
    register_operations(app)
    from app.attachment_audit import register_storage_check
    register_storage_check(app)
    register_extensions(app)
    register_jinja_globals(app)
    register_hooks(app)
    register_errorhandlers(app)
    register_blueprints(app)
    register_models()

    return app
