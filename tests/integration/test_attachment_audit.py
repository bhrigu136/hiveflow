import json

from flask_migrate import upgrade

from app import attachment_audit
from app.extensions import db
from app.models import FileAttachment, PrivateAttachment
from tests.factories import make_user


def test_attachment_audit(migration_app, monkeypatch):
    monkeypatch.setattr(attachment_audit, "TOTAL_BYTES", 10)
    token = "a" * 48

    def audit(exit_code, status):
        result = migration_app.test_cli_runner().invoke(args=["attachment-audit"])
        assert result.exit_code == exit_code, result.exception
        assert token not in result.output and "secret" not in result.output
        report = json.loads(result.output)
        assert report["status"] == status
        return report

    with migration_app.app_context():
        upgrade()
        assert audit(0, "ok")["remaining_bytes"] == 10
        user = make_user("owner")
        file = FileAttachment(filename="secret.txt", file_url="https://example.org/secret",
                              file_size=8, uploaded_by=user.id)
        db.session.add(file)
        db.session.commit()
        assert audit(1, "warning")["legacy_files"] == 1
        file.file_url = "/api/files/" + token
        db.session.commit()
        assert audit(2, "critical")["missing_payloads"] == 1
        blob = PrivateAttachment(token=token, attachment_id=file.id, payload=b"secret12")
        db.session.add(blob)
        db.session.commit()
        assert audit(1, "warning")["used_bytes"] == 8
        file.file_size = 7
        db.session.commit()
        assert audit(2, "critical")["invalid_records"] == 1
        file.file_size = 8
        file.file_url = "/api/files/wrong"
        db.session.commit()
        assert audit(2, "critical")["invalid_records"] == 1
        file.file_url = "/api/files/" + token
        file.file_size = 10
        blob.payload = b"secret1234"
        db.session.commit()
        assert audit(2, "critical")["remaining_bytes"] == 0
        assert db.session.get(PrivateAttachment, token).payload == b"secret1234"
