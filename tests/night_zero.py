"""Replay the private organizer fixture without adding it to the repository."""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reference_nights import check_response


DEFAULT_FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "BYTECITY_AIHackathon_RUET_CSEFEST_2K27"
    / "Night_Watch_Night_0.json"
)


def fixture_path():
    return Path(os.environ.get("NIGHT_WATCH_FIXTURE", DEFAULT_FIXTURE))


def replay(path, send, *, session_id=None, after_update=None, verify_duplicate=False):
    night = json.loads(path.read_text(encoding="utf-8"))
    deliveries = night["deliveries"]
    by_sequence = {entry["event"]["seq"]: entry for entry in deliveries}
    elapsed = []
    first_money = None

    def payload(delivery):
        original = delivery["event"]
        return original if session_id is None else {**original, "session_id": session_id}

    def check(delivery, response):
        nonlocal first_money
        status, body, seconds = response
        expected = delivery["body"].copy()
        expected.pop("explanation", None)
        check_response(
            night["night"], delivery["event"], status, body, expected,
            expected_status=delivery["status"],
        )
        elapsed.append(seconds)
        if first_money is None and "balance_after" in expected:
            first_money = payload(delivery), status, body

    completed_waves = set()
    for delivery in deliveries:
        if delivery["wave"] == "ooo":
            block = delivery["block"]
            if block in completed_waves:
                continue
            order = night["waves"][block]["order"]
            with ThreadPoolExecutor(max_workers=len(order)) as pool:
                calls = []
                for seq in order:
                    entry = by_sequence[seq]
                    calls.append((entry, pool.submit(send, payload(entry))))
                    time.sleep(0.02)
                for entry, call in calls:
                    check(entry, call.result())
            completed_waves.add(block)
            continue
        check(delivery, send(payload(delivery)))
        if after_update and delivery["event"]["type"] == "RULES_UPDATE":
            after_update()

    duplicate_matches = None
    if verify_duplicate:
        if first_money is None:
            raise AssertionError("Night 0 fixture contains no money response to replay")
        original, status, body = first_money
        duplicate_status, duplicate_body, seconds = send(original)
        elapsed.append(seconds)
        duplicate_matches = (duplicate_status, duplicate_body) == (status, body)
        if not duplicate_matches:
            raise AssertionError(f"Night 0 archived duplicate at seq {original['seq']} changed the response")

    return {
        "deliveries": len(deliveries),
        "archive_duplicate_matches": duplicate_matches,
        "worst_ms": round(max(elapsed) * 1000),
    }
