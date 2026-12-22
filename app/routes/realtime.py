"""Authorize Pusher subscriptions against current organization membership."""
import re

from flask import Blueprint, abort, jsonify, request
from flask_login import login_required

from app.authz import check_project_access, is_org_member
from app.extensions import db, get_pusher, limiter
from app.models import Meeting, Project

realtime_bp = Blueprint("realtime", __name__)


@realtime_bp.post("/api/realtime/auth")
@login_required
@limiter.limit("120 per minute")
def authorize_channel():
    channel = request.form.get("channel_name", "")
    socket = request.form.get("socket_id", "")
    match = re.fullmatch(r"private-(project|meeting)-([1-9][0-9]{0,9})", channel)
    if not match or not re.fullmatch(r"[0-9]{1,32}\.[0-9]{1,32}", socket):
        abort(400)
    model = Project if match[1] == "project" else Meeting
    target = db.session.get(model, int(match[2]))
    if target is None or not is_org_member(target.org_id):
        abort(403)
    if model is Project and not check_project_access(target):
        abort(403)
    pusher = get_pusher()
    if not pusher:
        abort(503)
    return jsonify(pusher.authenticate(channel=channel, socket_id=socket))
