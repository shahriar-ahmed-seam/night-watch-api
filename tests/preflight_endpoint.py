"""Check the exact staging URL before submitting it to the grader."""

import argparse
import json
import math
import socket
import ssl
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from load_endpoint import request, verify_burst
from night_zero import fixture_path, replay
from test_http import event


def validate_url(value, allow_loopback_http):
    parts = urlsplit(value)
    if not parts.hostname or parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError("Use the grader's base URL without credentials, a query or a fragment")
    if parts.port == 0:
        raise ValueError("Use a valid HTTPS port")
    if parts.scheme == "https":
        return parts
    if (allow_loopback_http and parts.scheme == "http"
        and parts.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        return parts
    raise ValueError("The grader requires HTTPS. Plain HTTP is available for explicit loopback testing.")


def certificate_expiration(parts):
    context = ssl.create_default_context()
    with socket.create_connection((parts.hostname, parts.port or 443), timeout=8) as raw:
        with context.wrap_socket(raw, server_hostname=parts.hostname) as secured:
            expiration = secured.getpeercert()["notAfter"]
    return datetime.fromtimestamp(ssl.cert_time_to_seconds(expiration), tz=timezone.utc)


def require_reply(base_url, payload, expected_status, expected):
    status, body, elapsed = request(base_url, payload, timeout=90 if payload is None else 8)
    if (status, body) != (expected_status, expected):
        raise AssertionError(f"Expected HTTP {expected_status} with {expected}, got HTTP {status} with {body}")
    return round(elapsed * 1000)


def preflight(args, parts):
    base_url = args.base_url.rstrip("/")
    report = {"base_url": base_url, "checked_at_utc": datetime.now(timezone.utc).isoformat()}
    step = "fixture"
    try:
        if not args.fixture.is_file():
            raise FileNotFoundError(f"Private Night 0 fixture missing: {args.fixture}")

        step = "tls"
        if parts.scheme == "https":
            expiration = certificate_expiration(parts)
            report["tls_expires_at_utc"] = expiration.isoformat()
            if args.tls_valid_through and expiration <= args.tls_valid_through:
                raise AssertionError("The current TLS certificate expires before the requested cutoff")
        else:
            report["tls_expires_at_utc"] = None

        step = "health"
        report["health_ms"] = require_reply(base_url, None, 200, {"status": "ok"})
        step = "public_error_codes"
        malformed_ms = require_reply(base_url, [], 400, {"error": "MALFORMED_JSON"})
        unknown = event(f"preflight-unknown-{uuid4().hex}", 2, "SESSION_END")
        unknown_ms = require_reply(base_url, unknown, 400, {"error": "UNKNOWN_SESSION"})
        report["error_responses_ms"] = {"malformed_json": malformed_ms, "unknown_session": unknown_ms}
        if max(malformed_ms, unknown_ms) > args.budget * 1000:
            raise AssertionError(f"Error responses exceeded the {args.budget:g}s staging budget")

        step = "night_zero"
        report["night_zero"] = replay(
            args.fixture, lambda payload: request(base_url, payload),
            session_id=f"preflight-night-zero-{uuid4().hex}", verify_duplicate=True,
        )
        if report["night_zero"]["worst_ms"] > args.budget * 1000:
            raise AssertionError(f"Night 0 exceeded the {args.budget:g}s staging budget")

        step = "concurrent_burst"
        report["burst"] = verify_burst(base_url, args.sessions, args.budget)
    except (AssertionError, HTTPException, KeyError, OSError, RuntimeError, ValueError) as exc:
        report.update(status="failed", stage=step, error=str(exc))
    else:
        report["status"] = "passed"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    parser.add_argument("--fixture", type=Path, default=fixture_path())
    parser.add_argument("--sessions", type=int, choices=range(2, 9), default=5)
    parser.add_argument("--budget", type=float, default=6, help="Maximum POST latency in seconds")
    parser.add_argument("--tls-valid-through", type=datetime.fromisoformat)
    parser.add_argument("--allow-loopback-http", action="store_true", help="Exercise a local service without TLS")
    parser.add_argument("--report", type=Path, help="Path to save the JSON results")
    args = parser.parse_args()
    if args.tls_valid_through is not None and args.tls_valid_through.utcoffset() is None:
        parser.error("--tls-valid-through needs an explicit timezone offset")
    if not math.isfinite(args.budget) or not 0 < args.budget <= 8:
        parser.error("--budget must be above zero and at most 8 seconds")
    try:
        parts = validate_url(args.base_url, args.allow_loopback_http)
    except ValueError as exc:
        parser.error(str(exc))
    if parts.scheme != "https" and args.tls_valid_through:
        parser.error("--tls-valid-through requires HTTPS")
    report = preflight(args, parts)
    rendered = json.dumps(report, indent=2)
    if args.report:
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
