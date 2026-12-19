from dataclasses import replace
from hashlib import sha256

import pytest
from flask_migrate import upgrade

from app.extensions import db
from app.legacy_attachments import Copy, import_copies, legacy_count
from app.models import DiscussionComment, FileAttachment, PrivateAttachment
from tests.factories import login, two_org_world


def test_import_round_trip(migration_app):
    with migration_app.app_context():
        upgrade()
        ids = two_org_world()
        items = []
        for i in range(2):
            url = f"https://example.invalid/storage/v1/object/public/files/picture {i}.png"
            data = f"fixture {i}".encode()
            row = FileAttachment(filename="picture.png", file_url=url, file_size=len(data),
                                 project_id=ids["project_a"], uploaded_by=ids["admin_a"],
                                 discussion_id=ids["discussion_a"])
            db.session.add(row)
            db.session.flush()
            items.append(Copy(row.id, row.project_id, row.discussion_id, row.uploaded_by,
                              url, sha256(data).hexdigest(), data))
            db.session.add(DiscussionComment(content=f"See ![photo]({url})",
                                             discussion_id=row.discussion_id, created_by=row.uploaded_by))
        db.session.commit()
        assert import_copies(items) == (2, 0)
        for changes in (dict(digest="invalid"), dict(uploader_id=ids["outsider"]),
                        dict(project_id=ids["project_a"] + 1), dict(source="untrusted")):
            with pytest.raises(ValueError):
                import_copies([items[0], replace(items[1], **changes)], apply=True)
            assert legacy_count() == 2
            assert PrivateAttachment.query.count() == 0
            assert items[0].source in DiscussionComment.query.order_by(DiscussionComment.id).first().content
            db.session.remove()
        assert import_copies(items, apply=True) == (2, 0)
        assert import_copies(items, apply=True) == (0, 2)
        assert legacy_count() == 0
        link = db.session.get(FileAttachment, items[0].attachment_id).file_url
        assert DiscussionComment.query.filter_by(content=f"See [photo]({link})").count() == 1
    member = login(migration_app.test_client(), "member_a")
    outsider = login(migration_app.test_client(), "outsider")
    assert member.get(link).data == items[0].payload
    assert outsider.get(link).status_code == 403
