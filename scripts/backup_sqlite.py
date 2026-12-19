"""Create a verified SQLite snapshot without opening the source for writes."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3


def snapshot(source: Path, destination: Path):
    uri = source.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as original:
        if not original.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            raise ValueError("No tables found. Check the source database path.")
        # Exclusive creation prevents replacing an existing snapshot or the source.
        destination.touch(mode=0o600, exist_ok=False)
        try:
            with closing(sqlite3.connect(destination)) as backup:
                original.backup(backup)
                if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Snapshot failed SQLite integrity check")
                if backup.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Snapshot contains broken foreign key references")
        except BaseException:
            destination.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    snapshot(args.source, args.destination)
    print(f"Verified SQLite snapshot at {args.destination}")
