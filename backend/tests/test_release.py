import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.core.config import Settings


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release", ROOT / ".github" / "scripts" / "release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
SHA = "a" * 40


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "RELEASE_SHA": SHA, "GITHUB_REPOSITORY": "fixture/travel", "GH_TOKEN": "synthetic",
            "GITHUB_REF": "refs/heads/main",
        }))

    def test_ci_requires_same_sha_and_successful_attempt(self):
        run = {"head_sha": SHA, "event": "push", "head_branch": "main", "id": 42,
               "run_attempt": 3, "status": "completed", "conclusion": "success"}
        jobs = [{"name": name, "status": "completed", "conclusion": "success", "head_sha": SHA}
                for name in sorted(release.CHECKS)]
        with patch.object(release, "api", side_effect=[{"workflow_runs": [run]}, {"jobs": jobs}]) as api:
            release.verify_ci()
            self.assertIn("/attempts/3/jobs", api.call_args.args[0])
        for conclusion in ("failure", "cancelled", "skipped", None):
            with self.subTest(conclusion=conclusion), patch.object(
                release, "api", side_effect=[{"workflow_runs": [run]}, {"jobs": [jobs[0] | {"conclusion": conclusion}, *jobs[1:]]}],
            ):
                with self.assertRaises(release.ReleaseError):
                    release.verify_ci()
        for candidate in (run | {"conclusion": "failure"}, run | {"head_sha": "b" * 40}, run | {"event": "pull_request"}):
            with self.subTest(candidate=candidate), patch.object(
                release, "api", return_value={"workflow_runs": [candidate]},
            ) as api:
                with self.assertRaises(release.ReleaseError):
                    release.verify_ci()
                api.assert_called_once()

    def test_render_checks_exact_commit_before_requesting_readiness(self):
        origin = "https://fixture.onrender.com"
        service = (release.RENDER + "/services/srv-example", origin, "synthetic")
        with patch.dict(os.environ, {"RENDER_ORIGIN": origin}), patch.object(
            release, "render_service", return_value=service,
        ), patch.object(release, "api", side_effect=[
            {"id": "dep-example"}, {"status": "live", "commit": {"id": "b" * 40}},
        ]) as api, patch.object(release, "request") as request:
            with self.assertRaises(release.ReleaseError):
                release.deploy_backend()
            self.assertEqual(api.call_args_list[0].args[2], {"commitId": SHA})
            request.assert_not_called()

    def test_frontend_rewrite_stays_before_spa_fallback(self):
        with patch.object(release, "Path", side_effect=lambda path: ROOT / path):
            config = json.loads(release.render_frontend_config("https://fixture.onrender.com"))
        self.assertEqual(config["git"], {"deploymentEnabled": False})
        self.assertEqual(config["rewrites"], [
            {"source": "/api/:path*", "destination": "https://fixture.onrender.com/api/:path*"},
            {"source": "/(.*)", "destination": "/index.html"},
        ])

    def test_cloud_database_requires_endpoint_type_and_verified_tls(self):
        direct = "postgresql+psycopg://fixture:synthetic@ep-fixture.us-east-2.aws.neon.tech/travel"
        pooled = direct.replace("ep-fixture.", "ep-fixture-pooler.")
        tls = "?sslmode=verify-full&sslrootcert=system&channel_binding=require"
        for mode, url in (("neon_direct", direct), ("neon_pooled", pooled)):
            with self.subTest(mode=mode):
                self.assertIsNotNone(Settings(_env_file=None, database_connection_mode=mode, database_url=url + tls))
                for invalid in (url, url + tls.replace("verify-full", "require"),
                                url + tls + "&host=elsewhere.example.com",
                                url.replace(".neon.tech", ".example.com") + tls):
                    with self.assertRaises(ValidationError):
                        Settings(_env_file=None, database_connection_mode=mode, database_url=invalid)
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, database_connection_mode="neon_direct", database_url=pooled + tls)
