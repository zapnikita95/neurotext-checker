"""Offline smoke tests for the public entry points."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from neurotext_checker.engine import analyze_text

TEXT = "Стоит отметить, что это уникальное решение."


class PublicEngineTests(unittest.TestCase):
    def test_analysis_returns_exact_spans(self):
        report = analyze_text(TEXT).as_dict()
        self.assertGreater(report["risk_percent"], 0)
        self.assertTrue(report["findings"])
        for finding in report["findings"]:
            self.assertLess(finding["start"], finding["end"])


try:
    from starlette.testclient import TestClient
    from neurotext_checker.cloud import create_app
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "Install requirements-cloud.txt for REST tests")
class PublicApiTests(unittest.TestCase):
    def test_own_token_and_local_analysis(self):
        token = "test-only-public-token-not-a-secret"
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"NEUROTEXT_API_TOKEN": token}):
                app = create_app(batch_db_path=Path(directory) / "jobs.sqlite3")
                with TestClient(app) as client:
                    self.assertEqual(client.get("/health").status_code, 200)
                    body = {"text": TEXT, "kind": "article"}
                    self.assertEqual(client.post("/api/analyze", json=body).status_code, 401)
                    headers = {"Authorization": f"Bearer {token}"}
                    response = client.post("/api/analyze", json=body, headers=headers)
                    self.assertEqual(response.status_code, 200)
                    self.assertGreater(response.json()["risk_percent"], 0)
                    response = client.post("/api/suggest",
                                           json={"text": TEXT, "allow_external": False},
                                           headers=headers)
                    self.assertEqual(response.status_code, 200)
                    self.assertFalse(response.json()["external_request_sent"])


if __name__ == "__main__":
    unittest.main()
