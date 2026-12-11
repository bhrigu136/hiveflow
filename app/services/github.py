"""GitHub repository tracing for projects.

The feature stores repository metadata only: commits, branches, pull requests,
and contributor identity hints. Source code contents are intentionally out of
scope.
"""
import hashlib
import hmac
import json
import re
from datetime import datetime, timezone

import requests
from flask import current_app

from app.extensions import db
from app.models import (GitCommit, GitContributorMap, GitPullRequest,
                        GitSyncEvent, OrgMember, ProjectRepository)


_HTTPS_RE = re.compile(r"^https://github\.com/([^/\s]+)/([^/\s#?]+?)(?:\.git)?/?$")
_SSH_RE = re.compile(r"^git@github\.com:([^/\s]+)/([^/\s#?]+?)(?:\.git)?$")


def parse_repo_url(raw_url):
    value = (raw_url or '').strip()
    if not value:
        raise ValueError('Repository URL is required.')
    match = _HTTPS_RE.match(value) or _SSH_RE.match(value)
    if not match:
        raise ValueError('Use a GitHub repository URL like https://github.com/owner/repo.')
    owner, repo = match.group(1), match.group(2)
    return {
        'owner': owner,
        'repo': repo,
        'url': f'https://github.com/{owner}/{repo}',
    }


def can_manage_repository(project, user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if project.created_by == user.id:
        return True
    membership = OrgMember.query.filter_by(org_id=project.org_id, user_id=user.id).first()
    return membership is not None and membership.role == 'Admin'


def connect_repository(project, repo_url, user_id, installation_id=None):
    parsed = parse_repo_url(repo_url)
    repo = project.repository
    if repo is None:
        repo = ProjectRepository(project_id=project.id, created_by=user_id)
        db.session.add(repo)
    else:
        if (
            repo.github_owner != parsed['owner'] or repo.github_repo != parsed['repo']
        ):
            clear_repository_data(repo, include_events=True)
            repo.default_branch = None
            repo.last_synced_at = None

    repo.provider = 'github'
    repo.github_owner = parsed['owner']
    repo.github_repo = parsed['repo']
    repo.repo_url = parsed['url']
    repo.installation_id = installation_id or repo.installation_id
    repo.sync_status = 'connected'
    repo.sync_error = None
    _record_event(repo, 'connect', 'ok', f'Connected {repo.full_name()}')
    return repo


def clear_repository_data(repo, include_events=False):
    """Remove synced metadata for a repo record before it points elsewhere."""
    if repo is None or repo.id is None:
        return
    clear_repository_snapshot(repo)
    repo.contributor_maps.delete(synchronize_session=False)
    if include_events:
        repo.sync_events.delete(synchronize_session=False)


def clear_repository_snapshot(repo):
    """Remove fetched commit/PR data while preserving contributor mappings."""
    if repo is None or repo.id is None:
        return
    repo.commits.delete(synchronize_session=False)
    repo.pull_requests.delete(synchronize_session=False)


def disconnect_repository(repo):
    clear_repository_data(repo, include_events=True)
    db.session.delete(repo)


def verify_webhook_signature(secret, payload, signature):
    if not secret:
        return False
    if not signature or not signature.startswith('sha256='):
        return False
    digest = hmac.new(secret.encode('utf-8'), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f'sha256={digest}', signature)


def process_webhook(event_name, payload):
    repo_payload = payload.get('repository') or {}
    full_name = repo_payload.get('full_name') or ''
    if '/' not in full_name:
        return None

    owner, name = full_name.split('/', 1)
    query = ProjectRepository.query.filter_by(github_owner=owner, github_repo=name)
    installation = payload.get('installation') or {}
    if installation.get('id'):
        scoped = query.filter_by(installation_id=str(installation['id'])).first()
        repo = scoped or query.first()
    else:
        repo = query.first()
    if repo is None:
        return None

    if repo_payload.get('default_branch'):
        repo.default_branch = repo_payload['default_branch']

    if event_name == 'push':
        branch = _branch_from_ref(payload.get('ref'))
        for item in payload.get('commits') or []:
            upsert_commit(repo, _commit_from_push(item, branch))
        repo.sync_status = 'connected'
        repo.sync_error = None
        repo.last_synced_at = _now()
        _record_event(repo, 'webhook:push', 'ok', f'Processed push on {branch or "unknown"}')
        return repo

    if event_name == 'pull_request':
        pr = payload.get('pull_request') or {}
        if pr:
            upsert_pull_request(repo, _pr_from_payload(pr))
            repo.sync_status = 'connected'
            repo.sync_error = None
            repo.last_synced_at = _now()
            _record_event(repo, 'webhook:pull_request', 'ok',
                          f'Processed PR #{pr.get("number")}')
        return repo

    _record_event(repo, f'webhook:{event_name}', 'ignored', 'No local handler for event.')
    return repo


def sync_repository(repo):
    """Best-effort manual sync from GitHub's metadata API.

    Public repositories work without credentials. Private repositories should be
    accessed with a GitHub App installation token supplied through the runtime
    environment by the production integration layer.
    """
    token = current_app.config.get('GITHUB_APP_INSTALLATION_TOKEN')
    headers = {
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    if token:
        headers['Authorization'] = f'Bearer {token}'

    base = f'https://api.github.com/repos/{repo.github_owner}/{repo.github_repo}'
    try:
        meta = _github_get(base, headers)
        default_branch = meta.get('default_branch') or repo.default_branch

        branches = _github_get(f'{base}/branches', headers, params={'per_page': 20})
        commit_data = []
        for branch in branches[:10]:
            branch_name = branch.get('name')
            commits = _github_get(f'{base}/commits', headers,
                                  params={'sha': branch_name, 'per_page': 20})
            for item in commits:
                commit_data.append(_commit_from_api(item, branch_name))

        pulls = _github_get(f'{base}/pulls', headers,
                            params={'state': 'all', 'per_page': 30})
        pull_request_data = [_pr_from_payload(item) for item in pulls]

        clear_repository_snapshot(repo)
        repo.default_branch = default_branch
        for item in commit_data:
            upsert_commit(repo, item)
        for item in pull_request_data:
            upsert_pull_request(repo, item)
        repo.sync_status = 'connected'
        repo.sync_error = None
        repo.last_synced_at = _now()
        _record_event(repo, 'manual_sync', 'ok', 'Manual GitHub sync completed.')
    except Exception as exc:
        repo.sync_status = 'failed'
        repo.sync_error = str(exc)
        _record_event(repo, 'manual_sync', 'failed', str(exc))
        raise


def repository_status(repo):
    if repo is None:
        return {'connected': False, 'status': 'disconnected'}
    latest = repo.commits.order_by(GitCommit.committed_at.desc().nullslast()).first()
    open_prs = repo.pull_requests.filter_by(state='open').count()
    merged_prs = repo.pull_requests.filter(GitPullRequest.merged_at.isnot(None)).count()
    branches = [r[0] for r in db.session.query(GitCommit.branch)
                .filter(GitCommit.repository_id == repo.id, GitCommit.branch.isnot(None))
                .distinct().order_by(GitCommit.branch.asc()).all()]
    return {
        'connected': True,
        'status': repo.sync_status,
        'error': repo.sync_error,
        'repo': repo.full_name(),
        'url': repo.repo_url,
        'default_branch': repo.default_branch,
        'last_synced_at': _iso(repo.last_synced_at),
        'latest_commit': _commit_dict(latest) if latest else None,
        'branch_count': len(branches),
        'branches': branches,
        'open_prs': open_prs,
        'merged_prs': merged_prs,
    }


def graph_data(repo):
    if repo is None:
        return {'commits': [], 'branches': []}
    commits = (repo.commits.order_by(GitCommit.committed_at.desc().nullslast(),
                                     GitCommit.id.desc()).limit(120).all())
    branches = sorted({c.branch for c in commits if c.branch})
    return {
        'branches': branches,
        'commits': [_commit_dict(c) for c in commits],
    }


def contributors(repo):
    if repo is None:
        return []
    rows = db.session.query(
        GitCommit.author_login,
        GitCommit.author_email,
        GitCommit.author_name,
        db.func.count(GitCommit.id),
        db.func.max(GitCommit.committed_at),
    ).filter(GitCommit.repository_id == repo.id).group_by(
        GitCommit.author_login, GitCommit.author_email, GitCommit.author_name
    ).all()

    maps = GitContributorMap.query.filter_by(repository_id=repo.id).all()
    by_login = {m.github_login.lower(): m for m in maps if m.github_login}
    by_email = {m.github_email.lower(): m for m in maps if m.github_email}
    data = []
    for login, email, name, count, latest in rows:
        mapped = None
        if login:
            mapped = by_login.get(login.lower())
        if mapped is None and email:
            mapped = by_email.get(email.lower())
        data.append({
            'github_login': login,
            'github_email': email,
            'name': name or login or email or 'Unknown',
            'commit_count': int(count or 0),
            'latest_commit_at': _iso(latest),
            'mapped_user': {
                'id': mapped.user.id,
                'name': mapped.user.name or mapped.user.username,
                'username': mapped.user.username,
            } if mapped else None,
        })
    data.sort(key=lambda item: item['commit_count'], reverse=True)
    return data


def map_contributor(repo, github_login, github_email, user_id, actor_id):
    if not github_login and not github_email:
        raise ValueError('Choose a GitHub login or email to map.')

    mapping = None
    if github_login:
        mapping = GitContributorMap.query.filter_by(
            repository_id=repo.id, github_login=github_login
        ).first()
    if mapping is None and github_email:
        mapping = GitContributorMap.query.filter_by(
            repository_id=repo.id, github_email=github_email
        ).first()
    if mapping is None:
        mapping = GitContributorMap(repository_id=repo.id, created_by=actor_id)
        db.session.add(mapping)
    mapping.github_login = github_login or None
    mapping.github_email = github_email or None
    mapping.user_id = user_id
    _record_event(repo, 'contributor_map', 'ok', 'Contributor mapping updated.')
    return mapping


def upsert_commit(repo, data):
    commit = GitCommit.query.filter_by(
        repository_id=repo.id, sha=data['sha'], branch=data.get('branch')
    ).first()
    if commit is None:
        commit = GitCommit(repository_id=repo.id, sha=data['sha'],
                           branch=data.get('branch'))
        db.session.add(commit)
    commit.message = data.get('message')
    commit.author_name = data.get('author_name')
    commit.author_email = data.get('author_email')
    commit.author_login = data.get('author_login')
    commit.committed_at = data.get('committed_at')
    commit.parent_shas = json.dumps(data.get('parents') or [])
    commit.html_url = data.get('html_url')
    return commit


def upsert_pull_request(repo, data):
    pr = GitPullRequest.query.filter_by(repository_id=repo.id,
                                        number=data['number']).first()
    if pr is None:
        pr = GitPullRequest(repository_id=repo.id, number=data['number'])
        db.session.add(pr)
    pr.title = data.get('title') or f'PR #{data["number"]}'
    pr.state = data.get('state') or 'open'
    pr.author_login = data.get('author_login')
    pr.head_branch = data.get('head_branch')
    pr.base_branch = data.get('base_branch')
    pr.html_url = data.get('html_url')
    pr.opened_at = data.get('opened_at')
    pr.merged_at = data.get('merged_at')
    pr.updated_at = data.get('updated_at')
    return pr


def _github_get(url, headers, params=None):
    response = requests.get(url, headers=headers, params=params, timeout=12)
    if response.status_code >= 400:
        raise RuntimeError(f'GitHub API returned {response.status_code}')
    return response.json()


def _commit_from_push(item, branch):
    author = item.get('author') or {}
    return {
        'sha': item['id'],
        'branch': branch,
        'message': item.get('message'),
        'author_name': author.get('name'),
        'author_email': author.get('email'),
        'author_login': (item.get('author') or {}).get('username'),
        'committed_at': _parse_dt(item.get('timestamp')),
        'parents': item.get('parents') or [],
        'html_url': item.get('url'),
    }


def _commit_from_api(item, branch):
    commit = item.get('commit') or {}
    author = commit.get('author') or {}
    user = item.get('author') or {}
    return {
        'sha': item['sha'],
        'branch': branch,
        'message': commit.get('message'),
        'author_name': author.get('name'),
        'author_email': author.get('email'),
        'author_login': user.get('login'),
        'committed_at': _parse_dt(author.get('date')),
        'parents': [p.get('sha') for p in item.get('parents') or [] if p.get('sha')],
        'html_url': item.get('html_url'),
    }


def _pr_from_payload(item):
    return {
        'number': item['number'],
        'title': item.get('title'),
        'state': item.get('state'),
        'author_login': (item.get('user') or {}).get('login'),
        'head_branch': (item.get('head') or {}).get('ref'),
        'base_branch': (item.get('base') or {}).get('ref'),
        'html_url': item.get('html_url'),
        'opened_at': _parse_dt(item.get('created_at')),
        'merged_at': _parse_dt(item.get('merged_at')),
        'updated_at': _parse_dt(item.get('updated_at')),
    }


def _commit_dict(commit):
    return {
        'sha': commit.sha,
        'short_sha': commit.sha[:7],
        'branch': commit.branch,
        'message': commit.message,
        'author_name': commit.author_name,
        'author_email': commit.author_email,
        'author_login': commit.author_login,
        'committed_at': _iso(commit.committed_at),
        'parents': commit.parent_list(),
        'html_url': commit.html_url,
    }


def _record_event(repo, event_type, status, message=None):
    if repo is None:
        return None
    event = GitSyncEvent(repository=repo, event_type=event_type,
                         status=status, message=message)
    db.session.add(event)
    return event


def _branch_from_ref(ref):
    if ref and ref.startswith('refs/heads/'):
        return ref[len('refs/heads/'):]
    return ref


def _parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None


def _iso(value):
    if not value:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _now():
    return datetime.now(timezone.utc)
