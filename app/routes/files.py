"""Direct uploads with a signed receipt binding each object to its intended scope."""
import os
import re
import unicodedata
import secrets
from urllib.parse import urlsplit

import requests
from flask import Blueprint, abort, current_app, jsonify, request
from flask_login import current_user, login_required
from itsdangerous import BadData, URLSafeTimedSerializer
from werkzeug.utils import secure_filename

from app.authz import is_org_member
from app.extensions import db, limiter
from app.models import Discussion, Document, FileAttachment, Project, Task

files_bp = Blueprint("files", __name__)
MAX_BYTES = 10 * 1024 * 1024
SCOPES = ("project_id", "task_id", "discussion_id", "document_id")
BLOCKED = {"html", "htm", "xhtml", "svg", "svgz", "js", "mjs", "php", "exe", "bat", "cmd", "ps1",
           "hta", "msi", "com", "scr", "vbs", "jar", "lnk", "wsf", "xml", "xsl", "xht", "shtml"}


def _scope(data):
    scope = {}
    for key in SCOPES:
        value = data.get(key)
        if value is None:
            continue
        if not str(value).isascii() or not str(value).isdigit() or len(str(value)) > 10:
            abort(400)
        if not 0 < int(value) <= 2147483647:
            abort(400)
        scope[key] = int(value)
    if not scope or len(scope.keys() - {"project_id"}) > 1:
        abort(400)
    project = scope.get("project_id")
    for key, model in (("task_id", Task), ("discussion_id", Discussion), ("document_id", Document)):
        if key not in scope:
            continue
        target = db.session.get(model, scope[key])
        if target is None or (project and project != target.project_id):
            abort(403)
        if model is Document:
            if target.deleted_at or not is_org_member(target.org_id):
                abort(403)
        elif model is Task and not target.project_id and target.user_id != current_user.id:
            abort(403)
        project = target.project_id
    if project:
        parent = db.session.get(Project, project)
        if parent is None or not is_org_member(parent.org_id):
            abort(403)
    return scope


def _settings():
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    key = os.getenv("SUPABASE_KEY")
    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "project-assets")
    if not key or not url.startswith("https://"):
        abort(503)
    return url, key, bucket


def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="attachment-registration-v1")


@files_bp.post("/api/files/sign-upload")
@login_required
@limiter.limit("30 per minute")
def sign_upload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    scope = _scope(data)
    name = data.get("filename")
    size = data.get("file_size")
    mime = data.get("mime_type") or "application/octet-stream"
    if not isinstance(name, str) or not 0 < len(name) <= 255 or not secure_filename(name):
        return jsonify(error="Invalid filename"), 400
    if (any(unicodedata.category(c) in {"Cc", "Cf"} for c in name)
            or "/" in name or "\\" in name or name != name.strip(" .")):
        return jsonify(error="Choose a plain filename without paths or hidden characters."), 400
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        return jsonify(error="Choose a non-empty file up to 10 MB."), 400
    if not isinstance(mime, str) or len(mime) > 100:
        abort(400)
    mime = mime.split(";")[0].strip().lower()
    suffix = secure_filename(name).rsplit(".", 1)[-1].lower()
    if not re.fullmatch(r"[a-z0-9.+_-]+/[a-z0-9.+_-]+", mime) or mime.endswith("+xml"):
        return jsonify(error="Unsupported file type"), 400
    if suffix in BLOCKED or mime in {"text/html", "image/svg+xml", "application/javascript",
                                     "text/javascript", "text/xml", "application/xml", "application/x-msdownload",
                                     "application/x-javascript", "application/x-sh"}:
        return jsonify(error="Unsupported file type"), 400
    url, key, bucket = _settings()
    path = f"uploads/{current_user.id}/{secrets.token_hex(24)}"
    try:
        response = requests.post(
            f"{url}/storage/v1/object/upload/sign/{bucket}/{path}",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            json={}, timeout=10, allow_redirects=False,
        )
        if response.status_code not in (200, 201):
            raise ValueError()
        response.raise_for_status()
        upload = response.json()["url"]
        if upload.startswith("/"):
            upload = f"{url}/storage/v1{upload}"
        if urlsplit(upload).netloc != urlsplit(url).netloc or urlsplit(upload).scheme != "https":
            raise ValueError()
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        current_app.logger.warning("Storage signing failed")
        return jsonify(error="Storage unavailable"), 502
    receipt = _serializer().dumps(dict(user=current_user.id, scope=scope, path=path,
                                       filename=name, size=size, mime=mime))
    return jsonify(upload_url=upload, receipt=receipt)


@files_bp.post("/api/files/register")
@login_required
@limiter.limit("30 per minute")
def register_file():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    scope = _scope(data)
    receipt = data.get("receipt")
    if not isinstance(receipt, str) or len(receipt) > 4096:
        return jsonify(error="Missing upload receipt"), 400
    try:
        grant = _serializer().loads(receipt, max_age=900)
    except BadData:
        return jsonify(error="Invalid or expired upload receipt"), 403
    if grant["user"] != current_user.id or grant["scope"] != scope:
        abort(403)
    url, _, bucket = _settings()
    public_url = f"{url}/storage/v1/object/public/{bucket}/{grant['path']}"
    try:
        info = requests.head(public_url, allow_redirects=False, timeout=10)
        mime = info.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if (info.status_code != 200 or info.headers.get("Content-Length") != str(grant["size"])
                or mime != grant["mime"]):
            return jsonify(error="Stored file does not match the upload"), 400
    except requests.RequestException:
        return jsonify(error="Could not verify upload"), 502
    # Serialize registrations of this receipt across PostgreSQL workers.
    if db.session.get_bind().dialect.name == "postgresql":
        lock_id = int(grant["path"][-15:], 16)
        db.session.execute(db.text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
    if FileAttachment.query.filter_by(file_url=public_url).first():
        return jsonify(error="Already registered"), 409
    attachment = FileAttachment(filename=grant["filename"], file_url=public_url,
                                file_size=grant["size"], mime_type=grant["mime"],
                                uploaded_by=current_user.id, **scope)
    db.session.add(attachment)
    db.session.commit()
    return jsonify(success=True, file_id=attachment.id, filename=attachment.filename,
                   file_url=attachment.file_url, mime_type=attachment.mime_type)
