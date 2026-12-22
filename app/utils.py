from app.extensions import db


def create_notification(user_id, message, link=None):
    from app.models import Notification
    notification = Notification(
        user_id=user_id,
        message=message,
        link=link
    )
    db.session.add(notification)
    # Caller is responsible for db.session.commit()


def notify_project_user(project, user_id, message, link):
    from app.authz import project_roster
    if project.restricted:
        if not project_roster(project).filter_by(user_id=user_id).first():
            return
        message = "A restricted project has an update."
    create_notification(user_id, message, link)


def notify_org_members(org_id, message, link=None, exclude_user_id=None, project=None):
    """Create a notification for every member of an org, optionally skipping one.

    Extracted from the byte-identical "notify all other org members" fan-out
    loops in the discussion routes. Queries the org's members and calls
    ``create_notification`` for each whose ``user_id`` differs from
    ``exclude_user_id`` (typically the actor). Like ``create_notification`` it
    does NOT commit — the caller controls the transaction, preserving the
    previous behaviour where the surrounding view committed once afterward.
    """
    from app.models import OrgMember
    from app.authz import project_roster
    members = (project_roster(project) if project is not None else
               OrgMember.query.filter_by(org_id=org_id)).all()
    if project is not None and project.restricted:
        message = "A restricted project has an update."
    for member in members:
        if member.user_id != exclude_user_id:
            create_notification(member.user_id, message, link)
