import asyncio
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .events import encode
from .ledger import Ledger, Reply

try:
    import fcntl
except ImportError:  # Windows development machines.
    fcntl = None
    import msvcrt


def lock_exclusive(handle):
    """Fail fast if another process already serves this database."""
    if fcntl is not None:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)


class Journal:
    def __init__(self, path: Path):
        self.path = path
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="journal")
        self.connection = None
        self.lock_file = None
        try:
            self.boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except OSError:
            self.boot_id = ""

    def schedule(self, fn, *args):
        return asyncio.get_running_loop().run_in_executor(self.executor, fn, *args)

    async def run(self, fn, *args):
        return await self.schedule(fn, *args)

    def open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_file = self.path.with_suffix(self.path.suffix + ".lock").open("a")
        lock_exclusive(self.lock_file)
        self.connection = sqlite3.connect(self.path)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA temp_store=MEMORY")
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, next_seq TEXT NOT NULL, ledger TEXT NOT NULL,
                ended INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS replies (
                session_id TEXT NOT NULL, seq TEXT NOT NULL, payload TEXT NOT NULL,
                status INTEGER NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY (session_id, seq)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS pending (
                session_id TEXT NOT NULL, seq TEXT NOT NULL, payload TEXT NOT NULL,
                boot_id TEXT NOT NULL, arrival_monotonic REAL NOT NULL, arrival_utc REAL NOT NULL,
                PRIMARY KEY (session_id, seq)
            ) WITHOUT ROWID;
        """)
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS replies_recovery_order ON replies(session_id, length(seq), seq)"
        )
        self.migrate_completion_flag()
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS active_sessions ON sessions(id) WHERE ended = 0"
        )
        sessions = [
            (session_id, int(next_seq), Ledger(**json.loads(ledger)), self.history(session_id), bool(ended))
            for session_id, next_seq, ledger, ended in self.connection.execute("""
                SELECT id, next_seq, ledger, ended FROM sessions WHERE ended = 0
                UNION ALL
                SELECT s.id, s.next_seq, s.ledger, s.ended
                FROM (SELECT DISTINCT session_id FROM pending) AS p
                JOIN sessions AS s ON s.id = p.session_id
                WHERE s.ended = 1
            """)
        ]
        pending = []
        monotonic_offset = time.monotonic() - time.time()
        for session_id, payload, boot_id, monotonic, utc in self.connection.execute(
            "SELECT session_id, payload, boot_id, arrival_monotonic, arrival_utc FROM pending"
        ):
            arrival = monotonic if self.boot_id and self.boot_id == boot_id else utc + monotonic_offset
            pending.append((session_id, payload, arrival))
        return sessions, pending

    def migrate_completion_flag(self):
        if any(row[1] == "ended" for row in self.connection.execute("PRAGMA table_info(sessions)")):
            return
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            self.connection.execute("ALTER TABLE sessions ADD COLUMN ended INTEGER NOT NULL DEFAULT 0")
            self.connection.execute("""
                UPDATE sessions SET ended = 1
                WHERE (
                    SELECT json_extract(payload, '$.type') FROM replies
                    WHERE session_id = sessions.id ORDER BY length(seq) DESC, seq DESC LIMIT 1
                ) = 'SESSION_END'
            """)

    def history(self, session_id):
        rows = self.connection.execute(
            "SELECT payload FROM replies WHERE session_id = ? ORDER BY length(seq), seq", (session_id,)
        )
        return [json.loads(payload) for (payload,) in rows]

    def admit(self, session_id, seq, payload, monotonic, utc):
        with self.connection:
            self.connection.execute(
                "INSERT INTO pending VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, str(seq), payload, self.boot_id, monotonic, utc),
            )

    def lookup(self, session_id, seq):
        row = self.connection.execute(
            "SELECT payload, status, body FROM replies WHERE session_id = ? AND seq = ?",
            (session_id, str(seq)),
        ).fetchone()
        if row is None:
            return None
        payload, status, body = row
        return payload, Reply(status, json.loads(body))

    def lookup_ended(self, session_id, seq, source=None, recipient=None):
        row = self.connection.execute(
            "SELECT next_seq, ledger FROM sessions WHERE id = ? AND ended = 1", (session_id,)
        ).fetchone()
        if row is None:
            return None
        next_seq, ledger = row
        balances = json.loads(ledger)["balances"] if source is not None else {}
        accounts_valid = (
            (source is None or source in balances) and (recipient is None or recipient in balances)
        )
        return int(next_seq), accounts_valid, self.lookup(session_id, seq)

    def commit(self, session_id, seq, payload, ledger, reply, ended):
        # A cursor jump and its first applied event are one durable transaction.
        with self.connection:
            self.connection.execute(
                "INSERT INTO replies VALUES (?, ?, ?, ?, ?)",
                (session_id, str(seq), payload, reply.status, encode(reply.body)),
            )
            self.connection.execute("""
                INSERT INTO sessions (id, next_seq, ledger, ended) VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    next_seq=excluded.next_seq, ledger=excluded.ledger, ended=excluded.ended
            """, (session_id, str(seq + 1), encode(vars(ledger)), ended))
            self.connection.execute(
                "DELETE FROM pending WHERE session_id = ? AND seq = ?", (session_id, str(seq))
            )

    def drop_pending(self, session_id):
        with self.connection:
            self.connection.execute("DELETE FROM pending WHERE session_id = ?", (session_id,))

    def close(self):
        if self.connection is not None:
            self.connection.close()
        if self.lock_file is not None:
            self.lock_file.close()
