from app.output_safety import local_path
from flask import Blueprint, redirect, request
from flask_login import login_required, current_user
from app.models import Notification
from app.extensions import db

notifications_bp = Blueprint('notifications', __name__, url_prefix='/notifications')

@notifications_bp.route('/read/<int:notification_id>', methods=['POST'])
@login_required
def mark_read(notification_id):
    # POST-only: accepting GET would allow CSRF via <img src="..."> embeds.
    notif = Notification.query.filter_by(id=notification_id, user_id=current_user.id).first()
    if notif:
        notif.is_read = True
        db.session.commit()
        if local_path(notif.link):
            return redirect(notif.link)

    next_url = local_path(request.args.get('next'))
    return redirect(next_url or '/')

@notifications_bp.route('/read-all', methods=['POST'])
@login_required
def mark_all_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    return redirect(local_path(request.referrer) or '/')
