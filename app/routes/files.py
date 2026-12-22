"""Scope-bound private uploads and authenticated downloads."""
from io import BytesIO
import re
import unicodedata
import secrets

from flask import Blueprint, abort, current_app, jsonify, request, send_file, url_for
from flask_login import current_user, login_required
from itsdangerous import BadData, URLSafeTimedSerializer
from werkzeug.utils import secure_filename

from app.authz import check_project_access, is_org_member
from app.extensions import db, limiter
from app.models import Discussion, Document, FileAttachment, PrivateAttachment, Project, Task

files_bp = Blueprint("files", __name__)
TOTAL_BYTES = 64 * 1024 * 1024
MAX_BYTES = 5 * 1024 * 1024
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
        if parent is None or not check_project_access(parent):
            abort(403)
    return scope


def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="attachment-registration-v2")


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
        return jsonify(error="Choose a non-empty file up to 5 MB."), 400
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
    receipt = _serializer().dumps(dict(user=current_user.id, scope=scope, token=secrets.token_hex(24),
                                       filename=name, size=size, mime=mime))
    response = jsonify(receipt=receipt)
    response.headers["Cache-Control"] = "no-store"
    return response


@files_bp.post("/api/files/register")
@login_required
@limiter.limit("30 per minute")
def register_file():
    receipt = request.headers.get("X-Upload-Receipt")
    if not receipt:
        # Reject old public registrations, retaining their authorization checks.
        data = request.get_json(silent=True)
        if isinstance(data, dict):
            _scope(data)
        abort(400)
    if len(receipt) > 4096:
        abort(400)
    try:
        grant = _serializer().loads(receipt, max_age=900)
    except BadData:
        abort(403)
    if grant["user"] != current_user.id:
        abort(403)
    scope = _scope(grant["scope"])
    if request.content_length != grant["size"] or request.mimetype != grant["mime"]:
        return jsonify(error="Upload size or type changed"), 400
    payload = request.get_data(cache=False)
    if len(payload) != grant["size"]:
        abort(400)

    # Serialize the shared free-tier quota and receipt check across PostgreSQL workers.
    if db.session.get_bind().dialect.name == "postgresql":
        db.session.execute(db.text("SELECT pg_advisory_xact_lock(42731605)"))
    token = grant["token"]
    if db.session.get(PrivateAttachment, token):
        return jsonify(error="Already registered"), 409
    used = db.session.query(db.func.sum(FileAttachment.file_size)).join(PrivateAttachment).scalar()
    if (used or 0) + len(payload) > TOTAL_BYTES:
        return jsonify(error="Private attachment storage is full"), 507
    link = url_for("files.download", token=token)
    attachment = FileAttachment(filename=grant["filename"], file_url=link,
                                file_size=len(payload), mime_type=grant["mime"],
                                uploaded_by=current_user.id, **scope)
    db.session.add(attachment)
    db.session.flush()
    db.session.add(PrivateAttachment(token=token, attachment_id=attachment.id, payload=payload))
    db.session.commit()
    return jsonify(success=True, file_id=attachment.id, filename=attachment.filename,
                   file_url=link, mime_type=attachment.mime_type)


@files_bp.get("/api/files/<token>")
@login_required
@limiter.limit("60 per minute")
def download(token):
    if not re.fullmatch("[0-9a-f]{48}", token):
        abort(404)
    attachment = (FileAttachment.query.join(PrivateAttachment)
                  .filter(PrivateAttachment.token == token).first_or_404())
    _scope({key: getattr(attachment, key) for key in SCOPES})
    payload = db.session.get(PrivateAttachment, token).payload
    response = send_file(BytesIO(payload), mimetype="application/octet-stream",
                         as_attachment=True, download_name=attachment.filename, conditional=False)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response
