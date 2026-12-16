"""Check document behavior through real requests on the migrated schema."""
import pytest
from flask_migrate import upgrade

from app.extensions import db
from app.models import Document, DocumentRevision
from tests.factories import make_org, make_user


def signed_in(app, username, expected_id):
    client = app.test_client()
    response = client.post("/auth/login", data={
        "email": f"{username}@example.com", "password": "Passw0rd",
    })
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert session.get('_user_id') == str(expected_id)
    return client


@pytest.mark.integration
def test_migrated_document_search_and_history(migration_app):
    with migration_app.app_context():
        upgrade()
        owner = make_user("writer")
        owner_id = owner.id
        outsider_id = make_user("outsider").id
        ids = []
        for name in ("Alpha", "Beta"):
            org = make_org(name, owner)
            doc = Document(org_id=org.id, created_by=owner.id, title="Draft", content="First")
            db.session.add(doc)
            db.session.flush()
            ids.append(doc.id)
        db.session.commit()
        postgres = db.engine.dialect.name == "postgresql"

    writer = signed_in(migration_app, "writer", owner_id)
    for doc_id in ids:
        result = writer.post(f"/api/docs/{doc_id}/autosave", json={
            "title": "Release notes", "content": "The **runners** finished.",
        })
        assert result.status_code == 200
        assert result.get_json()["ok"]

    assert writer.get("/docs").status_code == 200
    assert writer.get("/orgs/alpha/docs").status_code == 200
    path = f"/orgs/alpha/docs/{ids[0]}"
    assert b"<strong>runners</strong>" in writer.get(path).data
    assert b"The **runners** finished." in writer.get(path + "/edit").data
    assert writer.get(f"/orgs/alpha/docs/{ids[1]}").status_code == 404

    # Singular matches plural through PostgreSQL stemming. SQLite uses a substring.
    term = "runner" if postgres else "runners"
    url = f"/orgs/alpha/docs/search?q={term}"
    results = writer.get(url).get_json()["results"]
    assert [item["id"] for item in results] == ids[:1]
    if postgres:
        assert writer.get("/orgs/alpha/docs/search?q=finished+runners").get_json()["results"]

    outsider = signed_in(migration_app, "outsider", outsider_id)
    assert outsider.get(url).status_code == 404
    assert outsider.post(f"/api/docs/{ids[0]}/autosave", json={"title": "Other"}).status_code == 404
    with migration_app.app_context():
        previous = DocumentRevision.query.filter_by(document_id=ids[0]).one()
        assert (previous.title, previous.content) == ("Draft", "First")
        assert db.session.get(Document, ids[0]).title == "Release notes"
