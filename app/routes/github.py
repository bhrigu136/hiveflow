from flask import (Blueprint, abort, current_app, flash, jsonify, redirect,
                   render_template, request, url_for, g)
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from app.authz import by_project, json_403, require_org_member
from app.extensions import csrf, db
from app.models import GitCommit, GitPullRequest, GitSyncEvent, OrgMember
from app.services.github import (can_manage_repository, connect_repository,
                                 contributors, disconnect_repository,
                                 graph_data, map_contributor, process_webhook,
                                 repository_status, sync_repository,
                                 verify_webhook_signature)

github_bp = Blueprint('github', __name__)


@github_bp.route('/projects/<int:project_id>/github')
@login_required
@require_org_member(by_project(), json_403())
def project_github(project_id):
    project = g.authz_obj
    repo = project.repository
    org_members = OrgMember.query.filter_by(org_id=project.org_id).all()
    recent_commits = []
    recent_prs = []
    sync_events = []
    if repo:
        recent_commits = repo.commits.order_by(
            GitCommit.committed_at.desc().nullslast(), GitCommit.id.desc()
        ).limit(12).all()
        recent_prs = repo.pull_requests.order_by(
            GitPullRequest.updated_at.desc().nullslast(), GitPullRequest.id.desc()
        ).limit(8).all()
        sync_events = repo.sync_events.order_by(GitSyncEvent.created_at.desc()).limit(8).all()

    return render_template(
        'projects/github.html',
        project=project,
        org=project.organization,
        repo=repo,
        status=repository_status(repo),
        contributors=contributors(repo),
        org_members=org_members,
        can_manage=can_manage_repository(project, current_user),
        recent_commits=recent_commits,
        recent_prs=recent_prs,
        sync_events=sync_events,
    )


@github_bp.route('/projects/<int:project_id>/github/connect', methods=['POST'])
@login_required
@require_org_member(by_project(), json_403())
def connect(project_id):
    project = g.authz_obj
    if not can_manage_repository(project, current_user):
        abort(403)
    try:
        repo = connect_repository(
            project,
            request.form.get('repo_url'),
            current_user.id,
            installation_id=request.form.get('installation_id') or None,
        )
        db.session.flush()
        if current_app.config.get('GITHUB_AUTO_SYNC_ON_CONNECT', True):
            try:
                sync_repository(repo)
                flash('GitHub repository connected and synced.', 'success')
            except Exception as exc:
                flash(f'GitHub repository connected, but sync failed: {exc}', 'warning')
        else:
            flash('GitHub repository connected.', 'success')
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), 'danger')
    except IntegrityError:
        db.session.rollback()
        flash('That repository mapping conflicts with an existing record.', 'danger')
    return redirect(url_for('github.project_github', project_id=project.id))


@github_bp.route('/projects/<int:project_id>/github/disconnect', methods=['POST'])
@login_required
@require_org_member(by_project(), json_403())
def disconnect(project_id):
    project = g.authz_obj
    if not can_manage_repository(project, current_user):
        abort(403)
    if project.repository:
        disconnect_repository(project.repository)
        db.session.commit()
        flash('GitHub repository disconnected.', 'success')
    return redirect(url_for('github.project_github', project_id=project.id))


@github_bp.route('/projects/<int:project_id>/github/sync', methods=['POST'])
@login_required
@require_org_member(by_project(), json_403())
def sync(project_id):
    project = g.authz_obj
    if not can_manage_repository(project, current_user):
        abort(403)
    if not project.repository:
        flash('Connect a repository before syncing.', 'warning')
        return redirect(url_for('github.project_github', project_id=project.id))
    try:
        sync_repository(project.repository)
        db.session.commit()
        flash('GitHub metadata synced.', 'success')
    except Exception as exc:
        db.session.commit()
        flash(f'GitHub sync failed: {exc}', 'danger')
    return redirect(url_for('github.project_github', project_id=project.id))


@github_bp.route('/projects/<int:project_id>/github/contributors/map', methods=['POST'])
@login_required
@require_org_member(by_project(), json_403())
def map_project_contributor(project_id):
    project = g.authz_obj
    if not can_manage_repository(project, current_user):
        abort(403)
    repo = project.repository
    if not repo:
        flash('Connect a repository before mapping contributors.', 'warning')
        return redirect(url_for('github.project_github', project_id=project.id))

    user_id = request.form.get('user_id', type=int)
    membership = OrgMember.query.filter_by(org_id=project.org_id, user_id=user_id).first()
    if not membership:
        flash('Choose a member of this project team.', 'danger')
        return redirect(url_for('github.project_github', project_id=project.id))

    try:
        map_contributor(
            repo,
            (request.form.get('github_login') or '').strip() or None,
            (request.form.get('github_email') or '').strip() or None,
            user_id,
            current_user.id,
        )
        db.session.commit()
        flash('Contributor mapped to team member.', 'success')
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), 'danger')
    except IntegrityError:
        db.session.rollback()
        flash('This GitHub identity is already mapped.', 'danger')
    return redirect(url_for('github.project_github', project_id=project.id))


@github_bp.route('/api/projects/<int:project_id>/github/status')
@login_required
@require_org_member(by_project(), json_403())
def api_status(project_id):
    return jsonify(repository_status(g.authz_obj.repository))


@github_bp.route('/api/projects/<int:project_id>/github/graph')
@login_required
@require_org_member(by_project(), json_403())
def api_graph(project_id):
    return jsonify(graph_data(g.authz_obj.repository))


@github_bp.route('/api/projects/<int:project_id>/github/contributors')
@login_required
@require_org_member(by_project(), json_403())
def api_contributors(project_id):
    return jsonify({'contributors': contributors(g.authz_obj.repository)})


@github_bp.route('/webhooks/github', methods=['POST'])
@csrf.exempt
def github_webhook():
    secret = current_app.config.get('GITHUB_WEBHOOK_SECRET')
    payload = request.get_data()
    signature = request.headers.get('X-Hub-Signature-256')
    if not verify_webhook_signature(secret, payload, signature):
        return jsonify({'error': 'invalid signature'}), 401

    event_name = request.headers.get('X-GitHub-Event', '')
    data = request.get_json(silent=True) or {}
    repo = process_webhook(event_name, data)
    if repo is None:
        db.session.rollback()
        return jsonify({'ok': True, 'ignored': True})
    db.session.commit()
    return jsonify({'ok': True, 'repository_id': repo.id})
