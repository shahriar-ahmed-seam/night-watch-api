import copy
import unittest

from scripts.check_public_tree import private_path
from scripts.release_receipt import make_receipt


class ReleaseToolTests(unittest.TestCase):
    def test_private_artifact_path_checks(self):
        flagged = [
            "BYTECITY_AIHackathon_RUET_CSEFEST_2K27/spec.pdf",
            "fixtures/Night_Watch_Night_0.json",
            "backups/copy",
            "prod/night.sqlite3-shm",
            "prod/.env.production",
            "prod/tls.key",
        ]
        for path in flagged:
            with self.subTest(path=path):
                self.assertTrue(private_path(path))
        for path in (".env.example", "tests/fixtures/grammar_handoff.json", "requirements.lock"):
            with self.subTest(path=path):
                self.assertFalse(private_path(path))

    def test_receipt_checks_live_identity_and_staleness(self):
        url = "https://night.example"
        commit = "a" * 40
        image_id = "sha256:" + "b" * 64
        container = {
            "Image": image_id,
            "Config": {"Labels": {"com.docker.compose.config-hash": "config-hash"}},
            "State": {
                "Running": True,
                "Health": {"Status": "healthy"},
                "StartedAt": "2026-12-10T13:52:00.999999999Z",
            },
        }
        image = {"Id": image_id, "Config": {"Labels": {"org.opencontainers.image.revision": commit}}}
        report = {
            "base_url": url, "status": "passed", "checked_at_utc": "2026-12-10T13:54:00+00:00",
            "tls_expires_at_utc": "2026-12-20T00:00:00+00:00",
            "night_zero": {"deliveries": 7}, "burst": {"worst_ms": 1510},
        }

        def receipt(info, check):
            return make_receipt(url, commit, container, info, "3.53.4", check, "report-hash")

        self.assertEqual(receipt(image, report)["git_sha"], commit)
        self.assertEqual(receipt(image, report)["compose_config_hash"], "config-hash")
        with self.assertRaisesRegex(ValueError, "after the current serving container started"):
            receipt(image, {**report, "checked_at_utc": "2026-12-10T13:50:00+00:00"})
        with self.assertRaisesRegex(ValueError, "exact submission URL"):
            receipt(image, {**report, "base_url": "https://other.example"})
        changed = copy.deepcopy(image)
        changed["Config"]["Labels"]["org.opencontainers.image.revision"] = "unexpected-sha"
        with self.assertRaisesRegex(ValueError, "differs from Git HEAD"):
            receipt(changed, report)
