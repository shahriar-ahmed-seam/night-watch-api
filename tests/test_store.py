import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from night_watch.store import Journal


class JournalMigrationTests(unittest.TestCase):
    def test_upgrade_retains_closed_replies_and_loads_only_active_history(self):
        with tempfile.TemporaryDirectory() as directory:
            location = Path(directory) / "legacy.sqlite3"
            ledger = json.dumps({
                "balances": {"A-1": 100}, "capacity": 1, "gap_ms": 1500,
                "default": {"decision": "APPROVE", "reason": "NONE"},
            })
            with sqlite3.connect(location) as previous:
                previous.executescript("""
                    CREATE TABLE sessions (
                        id TEXT PRIMARY KEY, next_seq TEXT NOT NULL, ledger TEXT NOT NULL
                    );
                    CREATE TABLE replies (
                        session_id TEXT NOT NULL, seq TEXT NOT NULL, payload TEXT NOT NULL,
                        status INTEGER NOT NULL, body TEXT NOT NULL,
                        PRIMARY KEY (session_id, seq)
                    ) WITHOUT ROWID;
                """)
                previous.executemany("INSERT INTO sessions VALUES (?, ?, ?)", [
                    ("closed", "11", ledger), ("active", "11", ledger),
                ])
                previous.executemany("INSERT INTO replies VALUES (?, ?, ?, ?, ?)", [
                    (session, str(seq), json.dumps({"type": kind, "seq": seq}), 200, '{"decision":"ACK"}')
                    for session, seq, kind in [
                        ("closed", 2, "LOGIN"), ("closed", 10, "SESSION_END"),
                        ("active", 2, "LOGIN"), ("active", 10, "LOGIN"),
                    ]
                ])
            previous.close()
            journal = Journal(location)
            try:
                sessions, pending = journal.open()
                self.assertEqual(len(sessions), 1)
                session_id, next_seq, _, history, ended = sessions[0]
                self.assertEqual((session_id, next_seq, ended), ("active", 11, False))
                self.assertEqual([item["seq"] for item in history], [2, 10])
                self.assertEqual(pending, [])
                next_seq, accounts_valid, saved = journal.lookup_ended("closed", 10, "A-1")
                self.assertEqual((next_seq, accounts_valid, saved[1].status), (11, True, 200))
                self.assertEqual(saved[1].body["decision"], "ACK")
            finally:
                journal.close()
                journal.executor.shutdown()
