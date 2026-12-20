import hmac
import re
import time
from sqlalchemy.exc import IntegrityError
import os
import secrets
import requests
from datetime import datetime, timedelta
from app.output_safety import local_path

from werkzeug.utils import secure_filename
from flask import Blueprint, abort, render_template, request, redirect, url_for, flash, current_app, jsonify, session
from flask_login import login_user, logout_user, login_required, current_user
from app.models import User, Task, LoginSession, ActivityLog
from app.extensions import db, limiter
from app.mailer import send_via_brevo
from app.security_utils import record_login_session, revoke_current_session, SESSION_KEY

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')


# ─── Helpers ─────────────────────────────────────────────

_ALLOWED_IMAGE_EXTS = {'jpg', 'jpeg', 'png', 'gif', 'webp'}
MAX_PROFILE_SIZE = 5 * 1024 * 1024  # 5 MB

# Magic-byte signatures for allowed image types.
# imghdr was removed in Python 3.13; this replaces it with no extra deps.
_IMAGE_SIGNATURES: list[tuple[bytes, str]] = [
    (b'\xff\xd8\xff', 'jpeg'),
    (b'\x89PNG\r\n\x1a\n', 'png'),
    (b'GIF87a', 'gif'),
    (b'GIF89a', 'gif'),
    (b'RIFF', 'webp'),   # RIFF....WEBP — checked further below
]


def _detect_image_mime(header: bytes) -> str | None:
    """Return a MIME type string from raw file bytes, or None if unrecognised."""
    for sig, mime in _IMAGE_SIGNATURES:
        if header.startswith(sig):
            if mime == 'webp' and header[8:12] != b'WEBP':
                return None
            return mime
    return None


def _validate_image_upload(file) -> str | None:
    """Return an error message string, or None if the file is valid."""
    filename = file.filename
    if not filename or '.' not in filename:
        return 'File must have a valid image extension.'
    ext = filename.rsplit('.', 1)[1].lower()
    if ext not in _ALLOWED_IMAGE_EXTS:
        return f"Allowed image types: {', '.join(_ALLOWED_IMAGE_EXTS)}."
    # Read first 16 bytes to detect MIME type from content
    header = file.read(16)
    file.seek(0)
    detected = _detect_image_mime(header)
    if detected != ('jpeg' if ext == 'jpg' else ext):
        return 'File content does not match an allowed image type.'
    return None


def _upload_to_supabase(file, unique_filename: str) -> str | None:
    """Upload a file to Supabase Storage.

    Returns the public URL if successful, or None if credentials are missing
    or the upload fails.
    """
    supabase_url = os.environ.get('SUPABASE_URL')
    supabase_key = os.environ.get('SUPABASE_KEY')
    supabase_bucket = os.environ.get('SUPABASE_STORAGE_BUCKET', 'HiveFlow-assets')

    if not (supabase_url or "").startswith("https://") or not supabase_key:
        return None

    supabase_url = supabase_url.rstrip('/')
    file_path = f"profiles/{unique_filename}"
    upload_url = f"{supabase_url}/storage/v1/object/{supabase_bucket}/{file_path}"

    file.seek(0)
    file_data = file.read()
    file.seek(0)

    headers = {
        "Authorization": f"Bearer {supabase_key}",
        "apikey": supabase_key,
        "Content-Type": "image/" + _detect_image_mime(file_data[:16]),
        "x-upsert": "true"
    }

    try:
        resp = requests.post(upload_url, headers=headers, data=file_data, timeout=(3, 10), allow_redirects=False)
        if resp.status_code == 200:
            return f"{supabase_url}/storage/v1/object/public/{supabase_bucket}/{file_path}"
        else:
            current_app.logger.warning("Profile storage upload status=%s", resp.status_code)
            return None
    except requests.RequestException:
        current_app.logger.warning("Profile storage upload failed")
        return None


def _delete_from_supabase(profile_picture_url: str) -> bool:
    """Delete a profile picture from Supabase Storage if it is a cloud URL."""
    supabase_url = os.environ.get('SUPABASE_URL')
    supabase_key = os.environ.get('SUPABASE_KEY')
    supabase_bucket = os.environ.get('SUPABASE_STORAGE_BUCKET', 'HiveFlow-assets')

    if not (supabase_url or "").startswith("https://") or not supabase_key or not profile_picture_url:
        return False

    supabase_url = supabase_url.rstrip('/')
    prefix = f"{supabase_url}/storage/v1/object/public/{supabase_bucket}/"

    if not profile_picture_url.startswith(prefix):
        return False

    file_path = profile_picture_url[len(prefix):]
    if not re.fullmatch(rf"profiles/user_{current_user.id}_[a-f0-9]{{16}}[.](jpg|jpeg|png|gif|webp)", file_path):
        return False
    delete_url = f"{supabase_url}/storage/v1/object/{supabase_bucket}/{file_path}"

    headers = {
        "Authorization": f"Bearer {supabase_key}",
        "apikey": supabase_key,
    }

    try:
        resp = requests.delete(delete_url, headers=headers, timeout=(3, 10), allow_redirects=False)
        if resp.status_code == 200:
            return True
        else:
            current_app.logger.warning("Profile storage delete status=%s", resp.status_code)
            return False
    except requests.RequestException:
        current_app.logger.warning("Profile storage delete failed")
        return False



def validate_password(password: str) -> str | None:
    """Return an error message if the password is weak, or None if acceptable.

    Rules (NIST-inspired):
    • At least 8 characters
    • At least one uppercase letter
    • At least one digit
    """
    if len(password) < 8:
        return 'Password must be at least 8 characters.'
    if not re.search(r'[A-Z]', password):
        return 'Password must contain at least one uppercase letter.'
    if not re.search(r'[0-9]', password):
        return 'Password must contain at least one number.'
    return None


def send_verification_email(to_email: str, username: str, verify_url: str) -> str:
    """Send an email-verification link via Brevo.

    Returns 'sent', 'unconfigured', or 'failed'.
    """
    html = f"""
    <div style="font-family:'Segoe UI',Arial,sans-serif;max-width:480px;margin:0 auto;padding:32px;">
        <div style="text-align:center;margin-bottom:24px;">
            <h2 style="color:#1a1a2e;margin:0;">HiveFlow</h2>
            <p style="color:#666;font-size:14px;">Email Verification</p>
        </div>
        <div style="background:#f8f9fa;border-radius:12px;padding:24px;text-align:center;">
            <p style="color:#333;font-size:15px;margin-bottom:8px;">Hi <strong>{username}</strong>,</p>
            <p style="color:#666;font-size:14px;margin-bottom:20px;">Click the button below to verify your email address. This link expires in 24 hours.</p>
            <a href="{verify_url}" style="display:inline-block;background:linear-gradient(135deg,#4361ee,#7c3aed);color:#fff;padding:14px 32px;border-radius:10px;text-decoration:none;font-weight:600;font-size:15px;">
                Verify Email
            </a>
            <p style="color:#999;font-size:12px;margin-top:20px;">Or copy this link:<br>{verify_url}</p>
        </div>
        <p style="color:#999;font-size:12px;text-align:center;margin-top:20px;">
            If you didn't create a HiveFlow account, please ignore this email.
        </p>
    </div>
    """
    return send_via_brevo(to_email, 'HiveFlow — Verify Your Email', html)


def generate_otp() -> str:
    """Generate a cryptographically secure 6-digit OTP code."""
    return str(secrets.randbelow(900000) + 100000)


def send_reset_email(to_email, code, username):
    """Send password reset code via Brevo.

    Returns 'sent' on success, 'unconfigured' if no API key, 'failed' on error.
    """
    html = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 480px; margin: 0 auto; padding: 32px;">
        <div style="text-align: center; margin-bottom: 24px;">
            <h2 style="color: #1a1a2e; margin: 0;">HiveFlow</h2>
            <p style="color: #666; font-size: 14px;">Password Reset Request</p>
        </div>
        <div style="background: #f8f9fa; border-radius: 12px; padding: 24px; text-align: center;">
            <p style="color: #333; font-size: 15px; margin-bottom: 8px;">Hi <strong>{username}</strong>,</p>
            <p style="color: #666; font-size: 14px; margin-bottom: 20px;">Use this code to reset your password. It expires in 10 minutes.</p>
            <div style="font-size: 32px; font-weight: 700; letter-spacing: 8px; color: #4361ee; padding: 16px; background: #fff; border-radius: 8px; display: inline-block;">
                {code}
            </div>
            <p style="color: #666; font-size: 14px; margin-bottom: 20px;">Please don't share this code with anyone.</p>
        </div>
        <p style="color: #999; font-size: 12px; text-align: center; margin-top: 20px;">
            If you didn't request this, please ignore this email.
        </p>
    </div>
    """
    return send_via_brevo(to_email, 'HiveFlow — Password Reset Code', html)


# ─── Register ────────────────────────────────────────────

@auth_bp.route('/register', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def register():
    if current_user.is_authenticated:
        return redirect(url_for('tasks.view_tasks'))

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password')
        confirm = request.form.get('confirm_password')

        if not name or not email or not password:
            flash('All fields are required.', 'danger')
            return redirect(url_for('auth.register'))

        if password != confirm:
            flash('Passwords do not match.', 'danger')
            return redirect(url_for('auth.register'))

        pw_error = validate_password(password)
        if pw_error:
            flash(pw_error, 'danger')
            return redirect(url_for('auth.register'))

        existing_email = User.query.filter_by(email=email).first()
        if existing_email:
            flash('An account with this email already exists.', 'warning')
            return redirect(url_for('auth.register'))

        # Use the part before @ as default username
        base_username = email.split('@')[0]
        username = base_username
        counter = 1
        while User.query.filter_by(username=username).first():
            username = f"{base_username}{counter}"
            counter += 1

        user = User(username=username, name=name, email=email)
        user.set_password(password)

        # Generate email verification token
        token = user.generate_verify_token()
        db.session.add(user)
        db.session.commit()

        # Send verification email
        verify_url = url_for('auth.verify_email', token=token, _external=True)
        email_status = send_verification_email(email, name, verify_url)

        if email_status == 'sent':
            flash(
                'Account created! Please check your email to verify your address before logging in.',
                'success'
            )
        else:
            # SMTP not working — still allow registration but warn
            if os.environ.get('FLASK_ENV') == 'development':
                flash(
                    f'[DEV] Account created. Verification link: {verify_url}',
                    'info'
                )
            else:
                current_app.logger.error(
                    "[REGISTER] Email delivery failed for %s (status: %s). "
                    "User registered but unverified.",
                    email, email_status,
                )
                flash(
                    'Account created! We could not send a verification email right now. '
                    'You can request one again from the login page.',
                    'warning'
                )

        return redirect(url_for('auth.login'))

    return render_template('register.html')


# ─── Email Verification ──────────────────────────────────

@auth_bp.route('/verify-email/<token>')
def verify_email(token):
    """Handle email verification link clicks."""
    user = User.query.filter_by(email_verify_token=token).first()

    if not user:
        flash('Invalid or expired verification link.', 'danger')
        return redirect(url_for('auth.login'))

    from datetime import timezone as tz
    if user.email_verify_expiry and user.email_verify_expiry.replace(tzinfo=tz.utc) < datetime.now(tz.utc):
        flash('Verification link has expired. Please request a new one.', 'danger')
        return redirect(url_for('auth.login'))

    user.email_verified = True
    user.email_verify_token = None
    user.email_verify_expiry = None
    db.session.commit()

    flash('Email verified successfully! You can now sign in.', 'success')
    return redirect(url_for('auth.login'))


@auth_bp.route('/resend-verification', methods=['POST'])
@limiter.limit("3 per minute")
def resend_verification():
    """Resend the verification email."""
    email = request.form.get('email', '').strip().lower()
    if not email:
        flash('Please enter your email address.', 'danger')
        return redirect(url_for('auth.login'))

    user = User.query.filter_by(email=email).first()
    if not user or user.email_verified:
        # Don't reveal whether the email exists
        flash('If an unverified account exists, a verification email has been sent.', 'info')
        return redirect(url_for('auth.login'))

    token = user.generate_verify_token()
    db.session.commit()

    verify_url = url_for('auth.verify_email', token=token, _external=True)
    send_verification_email(email, user.name or user.username, verify_url)

    flash('If an unverified account exists, a verification email has been sent.', 'info')
    return redirect(url_for('auth.login'))


# ─── Login ───────────────────────────────────────────────

@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("10 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(url_for('tasks.view_tasks'))

    if request.method == 'POST':
        email_or_username = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        # Try email first, then username
        user = User.query.filter_by(email=email_or_username.lower()).first()
        if not user:
            user = User.query.filter_by(username=email_or_username).first()

        if user and user.check_password(password):
            # Block login if email is not verified
            if not user.email_verified:
                flash(
                    'Please verify your email before signing in. '
                    'Check your inbox or request a new verification link below.',
                    'warning'
                )
                return render_template('login.html', show_resend=True, resend_email=email_or_username)

            # Discard anonymous state before binding the new identity and device.
            session.clear()
            login_user(user)
            # A successful sign-in must be revocable.
            try:
                record_login_session(user)
            except Exception as e:
                db.session.rollback()
                logout_user()
                session.clear()
                current_app.logger.warning('Session registration failed: %s', type(e).__name__)
                return 'Sign-in temporarily unavailable', 503
            flash('Login successful!', 'success')
            next_page = request.args.get('next')
            # Guard against open-redirect attacks — only follow same-host URLs
            if next_page and not local_path(next_page):
                next_page = None
            return redirect(next_page or url_for('tasks.view_tasks'))
        else:
            flash('Invalid email/username or password.', 'danger')

    return render_template('login.html')


# ─── Logout ──────────────────────────────────────────────

@auth_bp.post('/logout')
@login_required
def logout():
    # Mark this device's session as revoked before clearing the login
    revoke_current_session()
    logout_user()
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('auth.login'))


# ─── Security / Active Devices ───────────────────────────

@auth_bp.route('/security')
@login_required
def security():
    """Show every device signed into this account, plus a recent activity trail."""
    current_token = session.get(SESSION_KEY)

    sessions = (
        LoginSession.query
        .filter_by(user_id=current_user.id, revoked=False)
        .order_by(LoginSession.last_seen.desc())
        .all()
    )

    activities = (
        ActivityLog.query
        .filter_by(user_id=current_user.id)
        .order_by(ActivityLog.created_at.desc())
        .limit(100)
        .all()
    )

    return render_template(
        'security/devices.html',
        sessions=sessions,
        activities=activities,
        current_token=current_token,
        now=datetime.utcnow(),
    )


@auth_bp.route('/security/revoke/<int:session_id>', methods=['POST'])
@login_required
def revoke_session(session_id):
    """Remotely log out one device. If it's the current device, sign out here too."""
    ls = LoginSession.query.filter_by(id=session_id, user_id=current_user.id).first()
    if not ls:
        flash('That session was not found.', 'danger')
        return redirect(url_for('auth.security'))

    ls.revoked = True
    ls.revoked_at = datetime.utcnow()
    db.session.commit()

    if ls.session_token == session.get(SESSION_KEY):
        session.pop(SESSION_KEY, None)
        logout_user()
        flash('You signed out this device.', 'info')
        return redirect(url_for('auth.login'))

    flash(f'Logged out {ls.device_label}. That device will be signed out on its next action.', 'success')
    return redirect(url_for('auth.security'))


@auth_bp.route('/security/revoke-others', methods=['POST'])
@login_required
def revoke_other_sessions():
    """Log out every device except the one making this request."""
    current_token = session.get(SESSION_KEY)
    others = LoginSession.query.filter(
        LoginSession.user_id == current_user.id,
        LoginSession.revoked == False,  # noqa: E712
        LoginSession.session_token != current_token,
    ).all()

    for ls in others:
        ls.revoked = True
        ls.revoked_at = datetime.utcnow()
    db.session.commit()

    flash(f'Logged out {len(others)} other device(s).', 'success')
    return redirect(url_for('auth.security'))


# ─── Forgot Password ────────────────────────────────────

def _deliver_reset_code(app, email):
    """Run after the redirect is sent so mail latency cannot change the response."""
    with app.app_context():
        try:
            user = User.query.filter_by(email=email).with_for_update().first()
            if user is None:
                return
            name = user.name or user.username
            code = generate_otp()
            user.reset_code = code
            user.reset_code_expiry = datetime.utcnow() + timedelta(minutes=10)
            db.session.commit()
            if send_reset_email(email, code, name) != 'sent':
                app.logger.warning('Password reset email was not delivered')
        except Exception:
            db.session.rollback()
            app.logger.error('Password reset processing failed')


@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
@limiter.limit("3 per minute")
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for('tasks.view_tasks'))

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()

        if not email:
            flash('Please enter your email address.', 'danger')
            return redirect(url_for('auth.forgot_password'))

        session['reset_email'] = email
        flash('If an account exists, check your email for a reset code.', 'info')
        response = redirect(url_for('auth.reset_password'))
        app = current_app._get_current_object()
        response.call_on_close(lambda: _deliver_reset_code(app, email))
        return response

    return render_template('forgot_password.html')


# ─── Reset Password ─────────────────────────────────────

@auth_bp.route('/reset-password', methods=['GET', 'POST'])
@limiter.limit("5 per minute")
def reset_password():
    if current_user.is_authenticated:
        return redirect(url_for('tasks.view_tasks'))

    email = session.get('reset_email') or request.args.get('email', '')

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        session['reset_email'] = email
        # Collect OTP digits
        code_digits = [request.form.get(f'code{i}', '') for i in range(1, 7)]
        code = ''.join(code_digits)
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not email or not code or not new_password:
            flash('All fields are required.', 'danger')
            return redirect(url_for('auth.reset_password'))

        if new_password != confirm_password:
            flash('Passwords do not match.', 'danger')
            return redirect(url_for('auth.reset_password'))

        pw_error = validate_password(new_password)
        if pw_error:
            flash(pw_error, 'danger')
            return redirect(url_for('auth.reset_password'))

        user = User.query.filter_by(email=email).with_for_update().first()
        if not user or not user.reset_code or not code.isascii() or not hmac.compare_digest(user.reset_code, code):
            flash('Invalid reset code.', 'danger')
            return redirect(url_for('auth.reset_password'))

        if not user.reset_code_expiry or user.reset_code_expiry <= datetime.utcnow():
            flash('Reset code has expired. Please request a new one.', 'danger')
            return redirect(url_for('auth.forgot_password'))

        # Update password
        user.set_password(new_password)
        user.reset_code = None
        user.reset_code_expiry = None
        LoginSession.query.filter_by(user_id=user.id, revoked=False).update(
            {'revoked': True, 'revoked_at': datetime.utcnow()})
        db.session.commit()

        session.pop('reset_email', None)
        flash('Password reset successful! Please sign in.', 'success')
        return redirect(url_for('auth.login'))

    return render_template('reset_password.html', email=email)


# ─── Profile Page ────────────────────────────────────────
@auth_bp.route('/profile', methods=['GET'])
@login_required
def profile():
    # Keep track of stats for personal tasks only
    my_tasks = [t for t in current_user.tasks if t.project_id is None]

    today = datetime.now().date()
    total_tasks = len(my_tasks)
    completed_tasks = sum(1 for t in my_tasks if t.status == 'Completed')
    orgs_joined = len(current_user.org_memberships)

    # Calculate tasks due today (not completed)
    due_today = sum(1 for t in my_tasks if t.deadline == today and t.status != 'Completed')

    # --- Activity Log and Streaks ---
    # The heatmap tracks ALL tasks completed (both personal and team tasks)
    overall_tasks = Task.query.filter(
        db.or_(
            db.and_(Task.user_id == current_user.id, Task.project_id.is_(None)),
            Task.assigned_to == current_user.id
        )
    ).all()

    activity_counts = {}
    for task in overall_tasks:
        if task.status == 'Completed':
            if task.deadline:
                d_str = task.deadline.isoformat()
            elif task.created_at:
                if isinstance(task.created_at, datetime):
                    d_str = task.created_at.date().isoformat()
                else:
                    d_str = task.created_at.isoformat()
            else:
                continue
            activity_counts[d_str] = activity_counts.get(d_str, 0) + 1

    # Current streak (going backwards from today or yesterday)
    streak = 0
    check_date = today
    if activity_counts.get(check_date.isoformat(), 0) > 0:
        while activity_counts.get(check_date.isoformat(), 0) > 0:
            streak += 1
            check_date -= timedelta(days=1)
    else:
        check_date = today - timedelta(days=1)
        while activity_counts.get(check_date.isoformat(), 0) > 0:
            streak += 1
            check_date -= timedelta(days=1)

    # Longest streak calculation
    max_streak = 0
    temp_streak = 0
    sorted_dates = sorted([datetime.strptime(d, "%Y-%m-%d").date() for d in activity_counts.keys()])
    if sorted_dates:
        last_date = None
        for d in sorted_dates:
            if last_date is None:
                temp_streak = 1
            elif (d - last_date).days == 1:
                temp_streak += 1
            elif (d - last_date).days > 1:
                if temp_streak > max_streak:
                    max_streak = temp_streak
                temp_streak = 1
            last_date = d
        if temp_streak > max_streak:
            max_streak = temp_streak

    # Generate 53 weeks of activity blocks (371 days) ending on today's week saturday
    # Let's align start_date to the Sunday of 52 weeks ago
    start_date = today - timedelta(days=364 + (today.weekday() + 1) % 7)

    flat_days = []
    current_date = start_date
    while current_date <= today:
        date_str = current_date.isoformat()
        count = activity_counts.get(date_str, 0)

        # Level mapping: 0, 1, 2, 3, 4
        if count == 0:
            level = 0
        elif count <= 2:
            level = 1
        elif count <= 4:
            level = 2
        elif count <= 6:
            level = 3
        else:
            level = 4

        flat_days.append({
            'date': date_str,
            'count': count,
            'level': level,
            'day': current_date.day,
            'weekday': current_date.weekday(),
            'month': current_date.strftime('%b') if current_date.day == 1 or current_date == start_date else ''
        })
        current_date += timedelta(days=1)

    return render_template('profile.html',
                           total_tasks=total_tasks,
                           completed_tasks=completed_tasks,
                           orgs_joined=orgs_joined,
                           due_today=due_today,
                           streak=streak,
                           max_streak=max_streak,
                           flat_days=flat_days)

# ─── Theme Update (AJAX) ─────────────────────────────────

@auth_bp.route('/theme_update', methods=['POST'])
@login_required
def theme_update():
    """Persist the user's theme preference without reloading the page."""
    data = request.get_json(silent=True) or {}
    theme = (data.get('theme') or '').strip().lower()
    if theme not in ('dark', 'light', 'system'):
        return jsonify(ok=False, error='invalid theme'), 400
    current_user.theme_preference = theme
    db.session.commit()
    return jsonify(ok=True, theme=theme)


# ─── Profile Update ──────────────────────────────────────

def _commit_credentials():
    """Replace the current device token atomically with the credential change."""
    user_id = current_user.id
    token = session[SESSION_KEY]
    fresh = secrets.token_hex(32)
    active = LoginSession.query.filter_by(user_id=user_id, revoked=False)
    if active.filter_by(session_token=token).update({"session_token": fresh}) != 1:
        db.session.rollback()
        abort(403)
    active.filter(LoginSession.session_token != fresh).update(
        {"revoked": True, "revoked_at": datetime.utcnow()})
    db.session.commit()
    session[SESSION_KEY] = fresh
    session.pop("email_change", None)


def _proof(address, code):
    # Flask cookies are signed but readable. Never place the actual code in one.
    payload = f"email-change:{current_user.id}:{session[SESSION_KEY]}:{address}:{code}"
    return hmac.digest(current_app.secret_key.encode(), payload.encode(), "sha256").hex()


@auth_bp.post("/change-email")
@login_required
@limiter.limit("5 per minute")
def change_email():
    target = url_for("auth.profile", _anchor="change-email")
    action = request.form.get("action")
    if action == "cancel":
        session.pop("email_change", None)
    elif action == "send":
        address = request.form.get("address", "").strip().lower()
        if not current_user.check_password(request.form.get("password", "")):
            flash("Check your current password.", "danger")
        elif (len(address) > 120 or not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+[.][^@\s,;<>]+", address)
              or User.query.filter_by(email=address).first()):
            flash("Choose a different, valid email address.", "danger")
        else:
            code = f"{secrets.randbelow(100000000):08d}"
            result = send_via_brevo(address, "Confirm your HiveFlow email change",
                                    f"<p>Your confirmation code is <b>{code}</b>. It expires in 10 minutes.</p>")
            if result == "sent":
                session["email_change"] = [address, _proof(address, code), int(time.time()) + 600]
                flash("Enter the code sent to your new address.", "success")
            else:
                flash("Email delivery unavailable. Your address has not changed.", "danger")
    elif action == "confirm":
        pending = session.get("email_change")
        code = request.form.get("code", "").strip()
        if not pending or pending[2] <= time.time():
            session.pop("email_change", None)
            flash("Request a new code. The previous code expired.", "danger")
        elif not hmac.compare_digest(pending[1], _proof(pending[0], code)):
            flash("Incorrect code. Check the email and try again.", "danger")
        else:
            current_user.email = pending[0]
            current_user.email_verified = True
            current_user.email_verify_token = current_user.email_verify_expiry = None
            current_user.reset_code = current_user.reset_code_expiry = None
            try:
                _commit_credentials()
            except IntegrityError:
                db.session.rollback()
                session.pop("email_change", None)
                flash("Email address unavailable. Try another address.", "danger")
            else:
                flash("Email updated. Other devices have been signed out.", "success")
    return redirect(target)


def _retire_picture(previous):
    if not previous or previous == "default.png":
        return
    if previous.startswith("https://"):
        _delete_from_supabase(previous)
    elif re.fullmatch(rf"user_{current_user.id}_[a-f0-9]{{16}}[.](jpg|jpeg|png|gif|webp)", previous):
        try:
            os.remove(os.path.join(current_app.root_path, "static", "uploads", "profiles", previous))
        except FileNotFoundError:
            pass
        except OSError:
            current_app.logger.warning("Profile cleanup failed")


@auth_bp.route('/profile_update', methods=['POST'])
@login_required
@limiter.limit("10 per minute")
def profile_update():
    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').strip().lower()
    theme = request.form.get('theme', 'dark').strip()
    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    confirm_password = request.form.get('confirm_password', '')

    # Validate the whole request before touching files or ORM state. The
    # activity logger can commit pending changes even on a redirect.
    if email and email != current_user.email:
        flash("Use Change email to verify your new address.", "danger")
        return redirect(url_for("auth.profile", _anchor="change-email"))

    changing_password = bool(current_password or new_password or confirm_password)
    if changing_password:
        if not current_user.check_password(current_password):
            flash('Incorrect current password.', 'danger')
            return redirect(local_path(request.referrer) or url_for('tasks.view_tasks'))
        if new_password != confirm_password:
            flash('New passwords do not match.', 'danger')
            return redirect(local_path(request.referrer) or url_for('tasks.view_tasks'))
        pw_error = validate_password(new_password)
        if pw_error:
            flash(pw_error, 'danger')
            return redirect(local_path(request.referrer) or url_for('tasks.view_tasks'))

    remove_picture = request.form.get('remove_picture') == 'true'

    previous = current_user.profile_picture
    if remove_picture:
        current_user.profile_picture = 'default.png'
    else:
        file = request.files.get('profile_picture')
        if file and file.filename != '':
            # ── Validate file size ────────────────────────────────────────
            file.seek(0, 2)  # seek to end
            file_size = file.tell()
            file.seek(0)
            if file_size > MAX_PROFILE_SIZE:
                flash('Profile picture must be 5 MB or smaller.', 'danger')
                return redirect(local_path(request.referrer) or url_for('tasks.view_tasks'))

            # ── Validate extension + actual MIME content ──────────────────
            upload_error = _validate_image_upload(file)
            if upload_error:
                flash(upload_error, 'danger')
                return redirect(local_path(request.referrer) or url_for('tasks.view_tasks'))

            filename = secure_filename(file.filename)
            # Create a collision-proof unique filename
            ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else 'jpg'
            unique_filename = f"user_{current_user.id}_{secrets.token_hex(8)}.{ext}"

            # Try uploading to Supabase first if credentials are set
            cloud_url = _upload_to_supabase(file, unique_filename)
            if cloud_url:
                current_user.profile_picture = cloud_url
            elif os.getenv("SUPABASE_URL") or current_app.config["ENV_NAME"] == "production":
                flash("Storage unavailable. Your previous picture is unchanged.", "danger")
                return redirect(url_for("auth.profile"))
            else:
                upload_folder = os.path.join(current_app.root_path, 'static', 'uploads', 'profiles')
                os.makedirs(upload_folder, exist_ok=True)

                file_path = os.path.join(upload_folder, unique_filename)
                file.save(file_path)
                current_user.profile_picture = unique_filename

    # Update theme preference
    if theme in ['dark', 'light', 'system']:
        current_user.theme_preference = theme

    # Update basic info
    if name:
        current_user.name = name

    replaced = current_user.profile_picture != previous
    if changing_password:
        current_user.set_password(new_password)
        current_user.reset_code = current_user.reset_code_expiry = None
        _commit_credentials()
        flash('Profile and password updated successfully.', 'success')
    else:
        db.session.commit()
        flash('Profile updated successfully.', 'success')

    if replaced:
        _retire_picture(previous)
    return redirect(local_path(request.referrer) or url_for('tasks.view_tasks'))


# ─── Legal Pages ─────────────────────────────────────────

@auth_bp.route('/privacy')
def privacy():
    return render_template('privacy.html')


@auth_bp.route('/terms')
def terms():
    return render_template('terms.html')
