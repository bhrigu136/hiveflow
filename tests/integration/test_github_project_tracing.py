import hashlib
import hmac

import pytest

from app.extensions import db
from app.models import (GitCommit, GitContributorMap, GitPullRequest,
                        GitSyncEvent, Project, ProjectRepository)
from app.services.github import sync_repository
from tests.factories import login, two_org_world


@pytest.fixture
def world(app):
    with app.app_context():
        return two_org_world()


def _connect(client, project_id, repo_url="https://github.com/acme/hiveflow"):
    return client.post(f"/projects/{project_id}/github/connect",
                       data={"repo_url": repo_url}, follow_redirects=False)


def _signed(secret, body):
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.mark.integration
class TestGitHubProjectTracingAccess:
    def test_member_can_view_github_page(self, make_client, world):
        c = login(make_client(), "member_a")
        assert c.get(f"/projects/{world['project_a']}/github").status_code == 200

    def test_outsider_cannot_view_github_status(self, make_client, world):
        c = login(make_client(), "outsider")
        r = c.get(f"/api/projects/{world['project_a']}/github/status")
        assert r.status_code == 403

    def test_project_creator_can_connect_repository(self, app, make_client, world):
        c = login(make_client(), "admin_a")
        r = _connect(c, world["project_a"])
        assert r.status_code == 302
        with app.app_context():
            project = db.session.get(Project, world["project_a"])
            assert project.repository.full_name() == "acme/hiveflow"

    def test_connected_repository_page_renders(self, make_client, world):
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])
        r = c.get(f"/projects/{world['project_a']}/github")
        assert r.status_code == 200
        assert "acme/hiveflow" in r.get_data(as_text=True)

    def test_plain_member_cannot_connect_repository(self, app, make_client, world):
        c = login(make_client(), "member_a")
        r = _connect(c, world["project_a"])
        assert r.status_code == 403
        with app.app_context():
            assert db.session.get(Project, world["project_a"]).repository is None

    def test_creator_can_connect_repository_on_create(self, app, make_client, world):
        c = login(make_client(), "member_a")
        r = c.post("/projects/org-a/create", data={
            "name": "Repo Project",
            "description": "",
            "repo_url": "https://github.com/acme/new-repo",
        }, follow_redirects=False)
        assert r.status_code == 302
        with app.app_context():
            project = Project.query.filter_by(name="Repo Project").first()
            assert project.repository.full_name() == "acme/new-repo"

    def test_connect_auto_syncs_when_enabled(self, app, make_client, world, monkeypatch):
        app.config["GITHUB_AUTO_SYNC_ON_CONNECT"] = True
        synced = []

        def fake_sync(repo):
            synced.append(repo.full_name())
            repo.default_branch = "main"

        monkeypatch.setattr("app.routes.github.sync_repository", fake_sync)
        c = login(make_client(), "admin_a")
        r = _connect(c, world["project_a"])
        assert r.status_code == 302
        assert synced == ["acme/hiveflow"]
        with app.app_context():
            assert db.session.get(Project, world["project_a"]).repository.default_branch == "main"

    def test_changing_repository_clears_previous_synced_data(self, app, make_client, world):
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])
        with app.app_context():
            repo = db.session.get(Project, world["project_a"]).repository
            db.session.add(GitCommit(repository_id=repo.id, sha="abc", branch="main",
                                     author_login="olddev"))
            db.session.add(GitPullRequest(repository_id=repo.id, number=1, title="Old PR",
                                          state="open"))
            db.session.add(GitContributorMap(repository_id=repo.id, github_login="olddev",
                                             user_id=world["admin_a"],
                                             created_by=world["admin_a"]))
            db.session.commit()

        r = _connect(c, world["project_a"], "https://github.com/acme/new-repo")
        assert r.status_code == 302
        with app.app_context():
            repo = db.session.get(Project, world["project_a"]).repository
            assert repo.full_name() == "acme/new-repo"
            assert GitCommit.query.filter_by(repository_id=repo.id).count() == 0
            assert GitPullRequest.query.filter_by(repository_id=repo.id).count() == 0
            assert GitContributorMap.query.filter_by(repository_id=repo.id).count() == 0

    def test_disconnect_removes_repo_with_child_rows(self, app, make_client, world):
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])
        with app.app_context():
            repo = db.session.get(Project, world["project_a"]).repository
            db.session.add(GitCommit(repository_id=repo.id, sha="abc", branch="main",
                                     author_login="olddev"))
            db.session.add(GitPullRequest(repository_id=repo.id, number=1, title="Old PR",
                                          state="open"))
            db.session.add(GitContributorMap(repository_id=repo.id, github_login="olddev",
                                             user_id=world["admin_a"],
                                             created_by=world["admin_a"]))
            db.session.add(GitSyncEvent(repository_id=repo.id, event_type="manual_sync",
                                        status="ok"))
            db.session.commit()

        r = c.post(f"/projects/{world['project_a']}/github/disconnect",
                   follow_redirects=False)
        assert r.status_code == 302
        with app.app_context():
            assert ProjectRepository.query.count() == 0
            assert GitCommit.query.count() == 0
            assert GitPullRequest.query.count() == 0
            assert GitContributorMap.query.count() == 0
            assert GitSyncEvent.query.count() == 0

    def test_manual_sync_replaces_commit_and_pr_snapshot(self, app, make_client, world,
                                                         monkeypatch):
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])

        def fake_github_get(url, headers, params=None):
            if url.endswith("/repos/acme/hiveflow"):
                return {"default_branch": "main"}
            if url.endswith("/branches"):
                return [{"name": "main"}]
            if url.endswith("/commits"):
                return [{
                    "sha": "2222222222222222222222222222222222222222",
                    "html_url": "https://github.com/acme/hiveflow/commit/2222222",
                    "parents": [],
                    "author": {"login": "newdev"},
                    "commit": {
                        "message": "Fresh commit",
                        "author": {
                            "name": "New Dev",
                            "email": "new@example.com",
                            "date": "2026-07-24T12:00:00Z",
                        },
                    },
                }]
            if url.endswith("/pulls"):
                return [{
                    "number": 2,
                    "title": "Fresh PR",
                    "state": "open",
                    "html_url": "https://github.com/acme/hiveflow/pull/2",
                    "created_at": "2026-07-24T12:00:00Z",
                    "updated_at": "2026-07-24T12:30:00Z",
                    "merged_at": None,
                    "user": {"login": "newdev"},
                    "head": {"ref": "feature/new"},
                    "base": {"ref": "main"},
                }]
            raise AssertionError(f"Unexpected GitHub URL {url}")

        monkeypatch.setattr("app.services.github._github_get", fake_github_get)
        with app.app_context():
            repo = db.session.get(Project, world["project_a"]).repository
            db.session.add(GitCommit(repository_id=repo.id, sha="old", branch="main",
                                     author_login="olddev"))
            db.session.add(GitPullRequest(repository_id=repo.id, number=1, title="Old PR",
                                          state="open"))
            db.session.add(GitContributorMap(repository_id=repo.id, github_login="olddev",
                                             user_id=world["admin_a"],
                                             created_by=world["admin_a"]))
            db.session.commit()

            sync_repository(repo)
            db.session.commit()

            commits = GitCommit.query.filter_by(repository_id=repo.id).all()
            prs = GitPullRequest.query.filter_by(repository_id=repo.id).all()
            maps = GitContributorMap.query.filter_by(repository_id=repo.id).all()
            assert [c.sha for c in commits] == ["2222222222222222222222222222222222222222"]
            assert [pr.number for pr in prs] == [2]
            assert [m.github_login for m in maps] == ["olddev"]


@pytest.mark.integration
class TestGitHubWebhook:
    def test_invalid_signature_rejected(self, client):
        r = client.post("/webhooks/github", data=b"{}",
                        headers={"X-Hub-Signature-256": "sha256=nope"})
        assert r.status_code == 401

    def test_push_webhook_upserts_commits(self, app, make_client, world):
        app.config["GITHUB_WEBHOOK_SECRET"] = "secret"
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])

        body = b"""{
          "ref":"refs/heads/main",
          "repository":{"full_name":"acme/hiveflow","default_branch":"main"},
          "commits":[{
            "id":"1111111111111111111111111111111111111111",
            "message":"Initial GitHub trace",
            "timestamp":"2026-07-24T10:00:00Z",
            "url":"https://github.com/acme/hiveflow/commit/1111111",
            "author":{"name":"Dev One","email":"dev@example.com","username":"devone"},
            "parents":[]
          }]
        }"""
        r = c.post("/webhooks/github", data=body, content_type="application/json",
                   headers={
                       "X-GitHub-Event": "push",
                       "X-Hub-Signature-256": _signed("secret", body),
                   })
        assert r.status_code == 200
        with app.app_context():
            assert GitCommit.query.count() == 1
            commit = GitCommit.query.first()
            assert commit.branch == "main"
            assert commit.author_email == "dev@example.com"

    def test_pull_request_webhook_upserts_pr(self, app, make_client, world):
        app.config["GITHUB_WEBHOOK_SECRET"] = "secret"
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])

        body = b"""{
          "repository":{"full_name":"acme/hiveflow","default_branch":"main"},
          "pull_request":{
            "number":7,
            "title":"Add repo dashboard",
            "state":"open",
            "html_url":"https://github.com/acme/hiveflow/pull/7",
            "created_at":"2026-07-24T10:00:00Z",
            "updated_at":"2026-07-24T11:00:00Z",
            "merged_at":null,
            "user":{"login":"devone"},
            "head":{"ref":"feature/github"},
            "base":{"ref":"main"}
          }
        }"""
        r = c.post("/webhooks/github", data=body, content_type="application/json",
                   headers={
                       "X-GitHub-Event": "pull_request",
                       "X-Hub-Signature-256": _signed("secret", body),
                   })
        assert r.status_code == 200
        with app.app_context():
            pr = GitPullRequest.query.first()
            assert pr.number == 7
            assert pr.head_branch == "feature/github"


@pytest.mark.integration
class TestGitHubContributorMapping:
    def test_owner_maps_contributor_to_org_member(self, app, make_client, world):
        app.config["GITHUB_WEBHOOK_SECRET"] = "secret"
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])

        with app.app_context():
            repo = db.session.get(Project, world["project_a"]).repository
            db.session.add(GitCommit(repository_id=repo.id, sha="abc", branch="main",
                                     author_login="devone",
                                     author_email="dev@example.com"))
            db.session.commit()

        r = c.post(f"/projects/{world['project_a']}/github/contributors/map", data={
            "github_login": "devone",
            "github_email": "dev@example.com",
            "user_id": str(world["member_a"]),
        }, follow_redirects=False)
        assert r.status_code == 302
        with app.app_context():
            mapping = GitContributorMap.query.first()
            assert mapping.user_id == world["member_a"]

    def test_cannot_map_to_user_outside_org(self, app, make_client, world):
        c = login(make_client(), "admin_a")
        _connect(c, world["project_a"])
        r = c.post(f"/projects/{world['project_a']}/github/contributors/map", data={
            "github_login": "outsider",
            "user_id": str(world["outsider"]),
        }, follow_redirects=False)
        assert r.status_code == 302
        with app.app_context():
            assert GitContributorMap.query.count() == 0
