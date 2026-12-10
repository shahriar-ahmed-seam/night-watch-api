import json
import os
import random
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from night_watch.backup import backup

from night_zero import fixture_path, replay
from reference_nights import ReferenceLedger, check_response, generated_night


CUSTOMER = {
    "id": "C-1", "segment": "GENERAL", "age_band": "26-35", "account_age_days": 10,
    "last_active_days": 0, "avg_monthly_out": 100, "home_geo": "Dhaka",
}


def event(session, seq, kind, **fields):
    timestamp = f"2026-12-10T22:00:{seq:02d}+06:00"
    return {
        "session_id": session, "seq": seq, "type": kind, "ts": timestamp,
        "received_at": timestamp, **fields,
    }


def start(session, gap_ms=1500, decision="APPROVE"):
    return event(session, 1, "SESSION_START", config={
        "night_start": "2026-12-10T22:00:00+06:00",
        "night_end": "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": 1,
        "gap_timeout_ms": gap_ms,
        "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 100}],
        "rules": {"version": "R-1", "default": {"decision": decision, "reason": "NONE"}, "rules": []},
    })


def bill(session, seq, amount=70):
    return event(session, seq, "BILL_PAY", customer=CUSTOMER, account_id="A-1",
                 amount=amount, biller_category="ELECTRICITY")


class HttpIntegration(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "test.sqlite3"
        self.opener = build_opener(ProxyHandler({}))
        self.launch()

    def launch(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "night_watch.app:app",
             "--port", str(port), "--log-level", "warning"],
            env={**os.environ, "NIGHT_WATCH_DB": str(self.database)},
        )
        self.addCleanup(self.stop, self.process)
        for _ in range(100):
            self.assertIsNone(self.process.poll())
            try:
                if self.request() == (200, {"status": "ok"}):
                    return
            except URLError:
                time.sleep(0.03)
        self.fail("Service never became ready")

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=8)

    def request(self, payload=None):
        if payload is None:
            request = Request(self.url + "/health")
        else:
            raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            request = Request(self.url + "/decide", data=raw,
                              headers={"Content-Type": "application/json"})
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.code, json.load(response)

    def assert_approved(self, result, balance):
        status, reply = result
        self.assertEqual(status, 200)
        self.assertEqual(reply["decision"], "APPROVE")
        self.assertEqual(reply["balance_after"], balance)

    def wait_for_admission(self, session, seq):
        with sqlite3.connect(self.database) as database:
            for _ in range(200):
                row = database.execute(
                    "SELECT arrival_monotonic FROM pending WHERE session_id = ? AND seq = ?",
                    (session, str(seq)),
                ).fetchone()
                if row:
                    return row[0]
                time.sleep(0.005)
        self.fail("Event was not durably admitted")

    def test_debit_retry_and_restart(self):
        self.assertEqual(self.request(start("debit"))[0], 200)
        payment = bill("debit", 2)
        original = self.request(payment)
        self.assert_approved(original, 30)
        self.assertEqual(self.request({**payment, "extra": True}), original)
        self.assertEqual(self.request({**payment, "received_at": "2026-12-10T22:00:59+06:00"}), original)
        self.assertEqual(self.request({**payment, "ts": "2026-12-10T22:00:03+06:00", "received_at": "2026-12-10T22:00:59+06:00"}),
                         (409, {"error": "PAYLOAD_MISMATCH"}))
        self.assertEqual(self.request(bill("debit", 2, 71)), (409, {"error": "PAYLOAD_MISMATCH"}))
        status, declined = self.request(bill("debit", 3))
        self.assertEqual((status, declined["reason_codes"], declined["balance_after"]),
                         (200, ["INSUFFICIENT_FUNDS"], 30))
        self.process.kill()
        self.process.wait(timeout=8)
        self.launch()
        self.assertEqual(self.request(payment), original)
        self.assert_approved(self.request(bill("debit", 4, 30)), 0)

    def test_archived_session_replies_and_skips_survive_restart(self):
        self.assertEqual(self.request(start("archive", gap_ms=150))[0], 200)
        skipped = bill("archive", 2)
        paid = bill("archive", 3)
        original = self.request(paid)
        self.assert_approved(original, 30)
        end = event("archive", 4, "SESSION_END")
        self.assertEqual(self.request(end)[0], 200)
        with sqlite3.connect(self.database) as database:
            self.assertEqual(database.execute(
                "SELECT ended FROM sessions WHERE id = 'archive'"
            ).fetchone(), (1,))
        for restart in (False, True):
            if restart:
                self.stop(self.process)
                self.launch()
            self.assertEqual(self.request(paid), original)
            self.assertEqual(self.request({**paid, "received_at": "2026-12-10T22:05:00+06:00"}), original)
            self.assertEqual(self.request(skipped), (409, {"error": "STALE_SEQ"}))
            self.assertEqual(self.request(bill("archive", 3, 20)), (409, {"error": "PAYLOAD_MISMATCH"}))
            self.assertEqual(self.request(bill("archive", 5)), (400, {"error": "INVALID_FIELD"}))

    def test_buffered_event_past_session_end_is_rejected(self):
        self.assertEqual(self.request(start("past-end"))[0], 200)
        with ThreadPoolExecutor(max_workers=1) as pool:
            buffered = pool.submit(self.request, bill("past-end", 3, 30))
            self.wait_for_admission("past-end", 3)
            self.assertFalse(buffered.done())
            self.assertEqual(self.request(event("past-end", 2, "SESSION_END"))[1]["decision"], "ACK")
            self.assertEqual(buffered.result(), (400, {"error": "INVALID_FIELD"}))
        with sqlite3.connect(self.database) as database:
            self.assertEqual(
                database.execute("SELECT COUNT(*) FROM pending WHERE session_id = 'past-end'").fetchone(),
                (0,),
            )

    def test_sequence_one_error_precedence(self):
        login = event("slot-one", 1, "LOGIN", customer=CUSTOMER, geo="Dhaka",
                      device_id="D-1", success=False)
        self.assertEqual(self.request(login), (400, {"error": "UNKNOWN_SESSION"}))
        self.assertEqual(self.request(start("slot-one"))[0], 200)
        self.assertEqual(self.request(login), (409, {"error": "PAYLOAD_MISMATCH"}))
        self.assertEqual(self.request({**start("slot-one"), "seq": 2}), (400, {"error": "INVALID_FIELD"}))

    def test_invalid_text_and_missing_default_do_not_brick_session(self):
        self.assertEqual(self.request(start("\ud800")), (400, {"error": "INVALID_FIELD"}))
        setup = start("bad-default")
        setup["config"]["rules"].pop("default")
        expected = (422, {"error": "COMPILATION_FAILED"})
        self.assertEqual(self.request(setup), expected)
        self.assertEqual(self.request(setup), expected)
        self.assert_approved(self.request(bill("bad-default", 2)), 30)

    def test_online_backup_restores_balance_and_reply(self):
        self.assertEqual(self.request(start("backup"))[0], 200)
        payment = bill("backup", 2)
        original = self.request(payment)
        self.assert_approved(original, 30)
        snapshot = Path(self.directory.name) / "snapshot.sqlite3"
        backup(self.database, snapshot)
        with self.assertRaises(FileExistsError):
            backup(self.database, snapshot)
        self.assert_approved(self.request(bill("backup", 3, 30)), 0)

        self.stop(self.process)
        self.database = snapshot
        self.launch()
        self.assertEqual(self.request(payment), original)
        self.assert_approved(self.request(bill("backup", 3, 30)), 0)

    def test_out_of_order_and_duplicates(self):
        self.request(start("burst"))
        with ThreadPoolExecutor(max_workers=3) as pool:
            later = pool.submit(self.request, bill("burst", 3, 30))
            copy = pool.submit(
                self.request, {**bill("burst", 3, 30), "received_at": "2026-12-10T22:00:59+06:00"}
            )
            time.sleep(0.05)
            self.assertFalse(later.done())
            self.assert_approved(self.request(bill("burst", 2)), 30)
            self.assert_approved(later.result(), 0)
            self.assertEqual(copy.result(), later.result())

    def test_shared_gap_deadline_and_invalid_replacement(self):
        self.request(start("gap", gap_ms=150))
        self.assertEqual(self.request(b'{"bad": NaN}'), (400, {"error": "MALFORMED_JSON"}))
        self.assertEqual(self.request(bill("gap", 8, True)), (400, {"error": "INVALID_FIELD"}))
        before = time.monotonic()
        self.assert_approved(self.request(bill("gap", 8)), 30)
        self.assertLess(time.monotonic() - before, 0.8)
        self.assertEqual(self.request(bill("gap", 2)), (409, {"error": "STALE_SEQ"}))
        self.assert_approved(self.request(bill("gap", 9, 30)), 0)

    def test_restart_recovers_buffered_event_before_deadline(self):
        self.assertEqual(self.request(start("recover", gap_ms=2000))[0], 200)
        later = bill("recover", 3, 30)
        with ThreadPoolExecutor(max_workers=1) as pool:
            disconnected = pool.submit(self.request, later)
            self.wait_for_admission("recover", 3)
            self.assertFalse(disconnected.done())
            self.process.kill()
            self.process.wait(timeout=8)
            with self.assertRaises((OSError, URLError)):
                disconnected.result()
        self.launch()
        self.assertEqual(self.request(bill("recover", 3, 35)), (409, {"error": "PAYLOAD_MISMATCH"}))
        self.assert_approved(self.request(bill("recover", 2)), 30)
        self.assert_approved(self.request(later), 0)
        self.assertEqual(self.request(bill("recover", 4, 1))[1]["reason_codes"], ["INSUFFICIENT_FUNDS"])

    def test_restart_does_not_reset_expired_gap(self):
        gap_ms = 500
        self.assertEqual(self.request(start("expired", gap_ms=gap_ms))[0], 200)
        later = bill("expired", 3, 30)
        with ThreadPoolExecutor(max_workers=1) as pool:
            disconnected = pool.submit(self.request, later)
            arrival = self.wait_for_admission("expired", 3)
            self.process.kill()
            self.process.wait(timeout=8)
            with self.assertRaises((OSError, URLError)):
                disconnected.result()
        time.sleep(max(0, arrival + gap_ms / 1000 - time.monotonic()) + 0.03)
        self.launch()
        self.assertEqual(self.request(bill("expired", 2)), (409, {"error": "STALE_SEQ"}))
        self.assert_approved(self.request(later), 70)

    def test_hold_capacity_and_release(self):
        self.request(start("hold", decision="HOLD"))
        status, held = self.request(bill("hold", 2))
        self.assertEqual((status, held["decision"], held["balance_after"]), (200, "HOLD", 30))
        verdict = event("hold", 3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD")
        self.assertEqual(self.request(verdict)[1]["decision"], "ACK")
        self.assertEqual(self.request(verdict)[1]["decision"], "ACK")
        result = self.request(bill("hold", 4, 100))
        self.assert_approved(result, 0)
        self.assertEqual(result[1]["reason_codes"], ["HOLD_CAPACITY_EXCEEDED"])

    def test_rule_freezes_account_and_failed_update_keeps_rules(self):
        setup = start("freeze")
        setup["config"]["rules"]["rules"] = [{
            "id": "test-risk", "priority": 10, "enabled": True,
            "text": "If the amount is more than 40 Taka, then decline it as card testing, "
                    "freeze the account, and don't check any further rules.",
        }]
        self.assertEqual(self.request(setup)[0], 200)
        invalid_update = event("freeze", 2, "RULES_UPDATE", rules={
            "version": "invalid", "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": "bad", "priority": 10, "enabled": True, "text": "Unparseable."}],
        })
        failure = (422, {"error": "COMPILATION_FAILED"})
        self.assertEqual(self.request(invalid_update), failure)
        self.assertEqual(self.request(invalid_update), failure)
        status, reply = self.request(bill("freeze", 3, 41))
        self.assertEqual((status, reply["balance_after"], reply["matched_rules"]), (200, 100, ["test-risk"]))
        self.assertEqual(reply["actions"], [{"type": "FREEZE", "account_id": "A-1"}])
        self.assertEqual(self.request(bill("freeze", 4, 1))[1]["reason_codes"], ["ACCOUNT_FROZEN"])

    def replay_night_zero(self, restart_after_update=False):
        fixture = fixture_path()
        if (not fixture.is_file() and os.environ.get("NIGHT_0_REQUIRED") != "1"
            and "NIGHT_WATCH_FIXTURE" not in os.environ):
            self.skipTest("The organizer fixture is private and absent from this checkout")

        def send(payload):
            before = time.monotonic()
            status, body = self.request(payload)
            return status, body, time.monotonic() - before

        def restart():
            self.process.kill()
            self.process.wait(timeout=8)
            self.launch()

        replay(fixture, send, after_update=restart if restart_after_update else None, verify_duplicate=True)

    def test_official_night_zero(self):
        self.replay_night_zero()

    def test_official_night_zero_with_restart(self):
        self.replay_night_zero(restart_after_update=True)

    def test_release_preflight_preserves_official_session_id(self):
        fixture = fixture_path()
        if not fixture.exists() and os.environ.get("NIGHT_0_REQUIRED") != "1":
            self.skipTest("The private Night 0 fixture is absent")
        report_path = Path(self.directory.name) / "release-report.json"
        result = subprocess.run([
            sys.executable, str(Path(__file__).with_name("preflight_endpoint.py")), self.url,
            "--allow-loopback-http", "--sessions", "2", "--fixture", str(fixture),
            "--report", str(report_path),
        ], env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
            capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(report_path.read_text())
        self.assertEqual(report, json.loads(result.stdout))
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["night_zero"]["deliveries"], 7)
        self.assertTrue(report["night_zero"]["archive_duplicate_matches"])
        self.assertEqual(report["burst"]["burst_requests"], 61)
        original = json.loads(fixture.read_text())["deliveries"][0]["event"]["session_id"]
        with sqlite3.connect(self.database) as database:
            self.assertIsNone(database.execute("SELECT 1 FROM sessions WHERE id = ?", (original,)).fetchone())

    def test_thirty_concurrent_debits(self):
        session = "thirty-debits"
        self.assertEqual(self.request(start(session))[0], 200)
        order = list(range(2, 32))
        random.Random(918).shuffle(order)
        with ThreadPoolExecutor(max_workers=30) as pool:
            calls = {seq: pool.submit(self.request, bill(session, seq, 10)) for seq in order}
            for seq, call in sorted(calls.items()):
                status, body = call.result()
                if seq < 12:
                    self.assert_approved((status, body), 100 - 10 * (seq - 1))
                else:
                    self.assertEqual((status, body["reason_codes"], body["balance_after"]),
                                     (200, ["INSUFFICIENT_FUNDS"], 0))

    def test_concurrent_nights_against_serial_reference(self):
        first = int(os.environ.get("NIGHT_WATCH_FIRST_SEED", "0"))
        count = int(os.environ.get("NIGHT_WATCH_HTTP_NIGHTS", "24"))
        for batch in range(first, first + count, 4):
            nights = [
                generated_night(seed, allow_gap=(seed == first))
                for seed in range(batch, min(batch + 4, first + count))
            ]
            expected = {}
            for night in nights:
                oracle = ReferenceLedger(night)
                for item in night.events:
                    if item["seq"] not in night.omitted:
                        expected[night.seed, item["seq"]] = oracle.apply(item)
                seq1 = night.events[0]
                check_response(night.seed, seq1, *self.request(seq1), expected[night.seed, 1])
                money = next(
                    (item for item in night.events if "amount" in item and item["seq"] not in night.omitted),
                    None,
                )
                if money is not None:
                    self.assertEqual(self.request({**money, "amount": True}),
                                     (400, {"error": "INVALID_FIELD"}))

            with ThreadPoolExecutor(max_workers=32) as pool:
                for offset in range(1, len(nights[0].events), 6):
                    deliveries = [
                        (night.seed, item)
                        for night in nights
                        for item in night.events[offset:offset + 6]
                        if item["seq"] not in night.omitted
                    ]
                    if deliveries:
                        deliveries.append(deliveries[0])
                    random.Random(batch * 31 + offset).shuffle(deliveries)
                    schedule = [(seed, item["seq"]) for seed, item in deliveries]
                    calls = [pool.submit(self.request, item) for _, item in deliveries]
                    for (seed, item), call in zip(deliveries, calls, strict=True):
                        check_response(seed, item, *call.result(), expected[seed, item["seq"]],
                                       schedule=schedule)

            for night in nights:
                for seq in night.omitted:
                    item = night.events[seq - 1]
                    check_response(night.seed, item, *self.request(item), {"error": "STALE_SEQ"},
                                   expected_status=409)
                first_event = night.events[0]
                changed = {**first_event, "config": {**first_event["config"], "gap_timeout_ms": 1400}}
                check_response(night.seed, changed, *self.request(changed),
                               {"error": "PAYLOAD_MISMATCH"}, expected_status=409)
