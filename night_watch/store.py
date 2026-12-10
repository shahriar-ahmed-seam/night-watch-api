import asyncio
import json
import sqlite3
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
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
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, next_seq TEXT NOT NULL, ledger TEXT NOT NULL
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
        events = defaultdict(list)
        for session_id, payload in self.connection.execute(
            "SELECT session_id, payload FROM replies ORDER BY session_id, length(seq), seq"
        ):
            events[session_id].append(json.loads(payload))
        sessions = [
            (session_id, int(next_seq), Ledger(**json.loads(ledger)), events[session_id])
            for session_id, next_seq, ledger in self.connection.execute(
                "SELECT id, next_seq, ledger FROM sessions"
            )
        ]
        pending = []
        monotonic_offset = time.monotonic() - time.time()
        for session_id, payload, boot_id, monotonic, utc in self.connection.execute(
            "SELECT session_id, payload, boot_id, arrival_monotonic, arrival_utc FROM pending"
        ):
            arrival = monotonic if self.boot_id and self.boot_id == boot_id else utc + monotonic_offset
            pending.append((session_id, payload, arrival))
        return sessions, pending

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

    def commit(self, session_id, seq, payload, ledger, reply):
        # A cursor jump and its first applied event are one durable transaction.
        with self.connection:
            self.connection.execute(
                "INSERT INTO replies VALUES (?, ?, ?, ?, ?)",
                (session_id, str(seq), payload, reply.status, encode(reply.body)),
            )
            self.connection.execute("""
                INSERT INTO sessions VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET next_seq=excluded.next_seq, ledger=excluded.ledger
            """, (session_id, str(seq + 1), encode(asdict(ledger))))
            self.connection.execute(
                "DELETE FROM pending WHERE session_id = ? AND seq = ?", (session_id, str(seq))
            )

    def close(self):
        if self.connection is not None:
            self.connection.close()
        if self.lock_file is not None:
            self.lock_file.close()
