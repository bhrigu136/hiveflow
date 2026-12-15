from contextlib import closing
import sqlite3

import pytest

from scripts.backup_sqlite import snapshot


def test_snapshot_restore_and_overwrite_protection(tmp_path):
    source = tmp_path / "live.db"
    backup = tmp_path / "backup.db"
    restored = tmp_path / "restored.db"
    with closing(sqlite3.connect(source)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE task (title TEXT)")
        conn.execute("INSERT INTO task VALUES ('before')")
        conn.commit()
        snapshot(source, backup)
        conn.execute("UPDATE task SET title='after'")
        conn.commit()
        with pytest.raises(FileExistsError):
            snapshot(source, backup)
        snapshot(backup, restored)
        with closing(sqlite3.connect(restored)) as copy:
            assert copy.execute("SELECT title FROM task").fetchone() == ("before",)
        assert conn.execute("SELECT title FROM task").fetchone() == ("after",)
