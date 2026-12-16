"""Fixed-window counters shared by Gunicorn workers on one Render instance."""
from contextlib import closing, contextmanager
import hashlib
from pathlib import Path
import sqlite3
import time

from limits.storage import Storage


class WorkerStorage(Storage):
    STORAGE_SCHEME = "worker-sqlite"
    base_exceptions = sqlite3.Error

    def __init__(self, uri, **options):
        super().__init__(uri, **options)
        self.path = Path(uri.removeprefix("worker-sqlite://"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS counters "
                         "(key TEXT PRIMARY KEY, hits INTEGER NOT NULL, expiry REAL NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS expiry_idx ON counters(expiry)")

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=3)) as conn, conn:
            yield conn

    @staticmethod
    def _key(key):
        return hashlib.sha256(key.encode()).hexdigest()

    def incr(self, key, expiry, amount=1):
        now = time.time()
        key = self._key(key)
        with self.connection() as conn:
            conn.execute("DELETE FROM counters WHERE expiry <= ?", (now,))
            conn.execute("INSERT INTO counters VALUES (?, ?, ?) ON CONFLICT(key) "
                         "DO UPDATE SET hits = hits + excluded.hits", (key, amount, now + expiry))
            return conn.execute("SELECT hits FROM counters WHERE key=?", (key,)).fetchone()[0]

    def _read(self, key):
        now = time.time()
        with self.connection() as conn:
            return conn.execute("SELECT hits, expiry FROM counters WHERE key=? AND expiry>?",
                                (self._key(key), now)).fetchone() or (0, now)

    def get(self, key):
        return self._read(key)[0]

    def get_expiry(self, key):
        return self._read(key)[1]

    def clear(self, key):
        with self.connection() as conn:
            conn.execute("DELETE FROM counters WHERE key=?", (self._key(key),))

    def reset(self):
        with self.connection() as conn:
            return conn.execute("DELETE FROM counters").rowcount

    def check(self):
        try:
            with self.connection() as conn:
                conn.execute("SELECT 1 FROM counters LIMIT 1")
            return True
        except sqlite3.Error:
            return False
