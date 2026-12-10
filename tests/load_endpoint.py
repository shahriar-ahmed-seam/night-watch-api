"""Measure and verify a synthetic debit burst against a staging endpoint."""

import argparse
import http.client
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from test_http import bill, event, start


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())


def request(base_url, payload=None, *, timeout=8):
    if payload is None:
        req = Request(base_url + "/health")
    else:
        req = Request(base_url + "/decide", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    before = time.monotonic()
    try:
        response = OPENER.open(req, timeout=timeout)
    except HTTPError as exc:
        response = exc
    with response:
        if response.headers.get_content_type() != "application/json":
            raise RuntimeError(f"Expected application/json, got HTTP {response.code}")
        body = json.load(response)
        return response.code, body, time.monotonic() - before


def measured_percentile(values, percentile):
    return sorted(values)[math.ceil(percentile * len(values)) - 1]


def verify_burst(base_url, count, limit):
    status, health, health_seconds = request(base_url)
    if (status, health) != (200, {"status": "ok"}):
        raise RuntimeError(f"Unexpected health response: {status} {health}")
    prefix = f"staging-load-{uuid4().hex}"
    warmup = f"{prefix}-serial"
    status, body, elapsed = request(base_url, start(warmup))
    if status != 200 or body.get("decision") != "ACK":
        raise RuntimeError(f"Serial start returned {status}: {body}")
    control_timings = [elapsed]
    sequential_timings = []
    for seq in range(2, 26):
        status, body, elapsed = request(base_url, bill(warmup, seq, 1))
        if (status, body.get("decision"), body.get("balance_after")) != (200, "APPROVE", 101 - seq):
            raise RuntimeError(f"Serial debit {seq} returned {status}: {body}")
        sequential_timings.append(elapsed)
    status, body, elapsed = request(base_url, event(warmup, 26, "SESSION_END"))
    if status != 200 or body.get("decision") != "ACK":
        raise RuntimeError(f"Serial end returned {status}: {body}")
    control_timings.append(elapsed)

    sessions = [f"{prefix}-{number}" for number in range(count)]
    gap_session = sessions[0]
    skipped = 5
    expected = {}
    for session in sessions:
        status, body, elapsed = request(base_url, start(session))
        if status != 200 or body.get("decision") != "ACK":
            raise RuntimeError(f"Start {session} returned {status}: {body}")
        control_timings.append(elapsed)
        last = 32 if session == gap_session else 31
        numbers = [seq for seq in range(2, last + 1) if session != gap_session or seq != skipped]
        for position, seq in enumerate(numbers, 1):
            approved = position <= 10
            expected[session, seq] = (
                "APPROVE" if approved else "DECLINE",
                ["NONE"] if approved else ["INSUFFICIENT_FUNDS"],
                max(0, 100 - position * 10),
            )

    # Send high sequences first, interleave sessions and add a concurrent retry.
    # Pre-connect workers so high-RTT cold TLS handshakes do not skew gap timing.
    scheduled = sorted(expected, key=lambda key: (-key[1], key[0]))
    scheduled.insert(1, scheduled[0])
    parsed = urlsplit(base_url)
    base_path = parsed.path.rstrip("/")
    barrier = threading.Barrier(len(scheduled), timeout=15)

    def send_preconnected(payload):
        body_bytes = json.dumps(payload).encode()
        if parsed.scheme == "https":
            conn = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=8)
        else:
            conn = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=8)
        try:
            conn.connect()
            barrier.wait()
            before = time.monotonic()
            conn.request("POST", f"{base_path}/decide", body=body_bytes,
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            raw = resp.read()
            elapsed = time.monotonic() - before
            if 300 <= resp.status < 400:
                raise RuntimeError(f"Unexpected redirect HTTP {resp.status}")
            ctype = (resp.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ctype != "application/json":
                raise RuntimeError(f"Expected application/json, got HTTP {resp.status}")
            return resp.status, json.loads(raw), elapsed
        finally:
            conn.close()

    timings = []
    ready_timings = []
    with ThreadPoolExecutor(max_workers=len(scheduled)) as pool:
        calls = [pool.submit(send_preconnected, bill(session, seq, 10)) for session, seq in scheduled]
        for key, call in zip(scheduled, calls, strict=True):
            status, body, elapsed = call.result()
            observed = body.get("decision"), body.get("reason_codes"), body.get("balance_after")
            if status != 200 or observed != expected[key]:
                raise RuntimeError(f"{key} returned {status} {body}, expected {expected[key]}")
            timings.append(elapsed)
            if key[0] != gap_session:
                ready_timings.append(elapsed)

    status, body, elapsed = request(base_url, bill(gap_session, skipped, 10))
    if (status, body) != (409, {"error": "STALE_SEQ"}):
        raise RuntimeError(f"Late copy returned {status}: {body}")
    control_timings.append(elapsed)
    for session in sessions:
        end = 33 if session == gap_session else 32
        status, body, elapsed = request(base_url, event(session, end, "SESSION_END"))
        if status != 200 or body.get("decision") != "ACK":
            raise RuntimeError(f"End {session} returned {status}: {body}")
        control_timings.append(elapsed)
    worst = max(max(timings), max(control_timings), max(sequential_timings))
    metrics = {
        "sessions": count, "burst_requests": len(timings), "health_ms": round(health_seconds * 1000),
        "sequential_p99_ms": round(measured_percentile(sequential_timings, 0.99) * 1000),
        "p50_ms": round(measured_percentile(timings, 0.50) * 1000),
        "p99_ms": round(measured_percentile(timings, 0.99) * 1000),
        "non_gap_session_p99_ms": round(measured_percentile(ready_timings, 0.99) * 1000),
        "worst_ms": round(worst * 1000),
    }
    if worst > limit:
        raise RuntimeError(f"Worst request exceeded the {limit:g}s staging budget")
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Staging URL, including the scheme")
    parser.add_argument("--sessions", type=int, choices=range(2, 9), default=5)
    parser.add_argument("--budget", type=float, default=6, help="Maximum burst latency in seconds")
    args = parser.parse_args()
    metrics = verify_burst(args.base_url.rstrip("/"), args.sessions, args.budget)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
