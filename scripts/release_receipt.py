"""Record the identity of a running Compose release and its HTTPS preflight."""

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


def read_command(*args):
    return subprocess.check_output(args, text=True).strip()


def make_receipt(base_url, commit, container, image, sqlite_version, report, report_hash):
    if report.get("status") != "passed" or report.get("base_url") != base_url:
        raise ValueError("A passing preflight for the exact submission URL is required")
    if urlsplit(base_url).scheme != "https" or not report.get("tls_expires_at_utc"):
        raise ValueError("The preflight must verify an HTTPS certificate")
    state = container["State"]
    if not state["Running"] or state.get("Health", {}).get("Status") != "healthy":
        raise ValueError("The serving container must be running and healthy")
    checked_at = datetime.fromisoformat(report["checked_at_utc"])
    started_at = datetime.fromisoformat(state["StartedAt"])
    if checked_at < started_at:
        raise ValueError("Run the preflight after the current serving container started")
    if image["Id"] != container["Image"]:
        raise ValueError("The inspected image does not match the running container")
    revision = (image["Config"].get("Labels") or {}).get("org.opencontainers.image.revision")
    if revision != commit:
        raise ValueError(f"The running image revision ({revision}) differs from Git HEAD ({commit})")
    config_hash = (container["Config"].get("Labels") or {}).get("com.docker.compose.config-hash")
    if not config_hash:
        raise ValueError("The running container does not have a Compose configuration hash")

    return {
        "base_url": base_url,
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_sha": commit,
        "image_id": image["Id"],
        "registry_digests": image.get("RepoDigests") or [],
        "compose_config_hash": config_hash,
        "container_started_at": state["StartedAt"],
        "sqlite_version": sqlite_version,
        "preflight_sha256": report_hash,
        "preflight_checked_at_utc": report["checked_at_utc"],
        "tls_expires_at_utc": report["tls_expires_at_utc"],
        "night_zero": report["night_zero"],
        "burst": report["burst"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="The exact public HTTPS URL used for the preflight")
    parser.add_argument("preflight", type=Path, help="JSON report from the external preflight")
    args = parser.parse_args()
    try:
        if read_command("git", "status", "--porcelain"):
            raise ValueError("Record the receipt from the clean checkout used to build the image")
        commit = read_command("git", "rev-parse", "HEAD")
        container_ids = read_command("docker", "compose", "ps", "-q", "night-watch").splitlines()
        if len(container_ids) != 1:
            raise ValueError("Expected exactly one Night Watch Compose container")
        container_id = container_ids[0]
        container = json.loads(read_command("docker", "container", "inspect", container_id))[0]
        image = json.loads(read_command("docker", "image", "inspect", container["Image"]))[0]
        sqlite_version = read_command("docker", "exec", container_id, "python", "-c",
                                      "import sqlite3; print(sqlite3.sqlite_version)")
        report_bytes = args.preflight.read_bytes()
        result = make_receipt(
            args.base_url.rstrip("/"), commit, container, image, sqlite_version,
            json.loads(report_bytes), hashlib.sha256(report_bytes).hexdigest(),
        )
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"Release receipt unavailable: {exc}") from exc
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
