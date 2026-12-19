from contextlib import closing
import sqlite3

import pytest

from scripts.backup_sqlite import snapshot


def test_snapshot_rejects_orphans_without_modifying_source(tmp_path):
    source, target = tmp_path / "original.db", tmp_path / "copy.db"
    with closing(sqlite3.connect(source)) as conn:
        conn.executescript("PRAGMA foreign_keys=OFF; CREATE TABLE parent(id INTEGER PRIMARY KEY);"
                           "CREATE TABLE child(ref INTEGER REFERENCES parent(id));"
                           "INSERT INTO child VALUES (1);")
        with pytest.raises(ValueError, match="foreign key"):
            snapshot(source, target)
        assert not target.exists()
        assert conn.execute("SELECT ref FROM child").fetchone() == (1,)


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
