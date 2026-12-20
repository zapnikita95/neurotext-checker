from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def test_json_and_gate(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "neurotext_checker", "tests/fixtures/slop.txt", "--format", "json", "--fail-above", "35"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 2)
        payload = json.loads(result.stdout)
        self.assertGreaterEqual(payload[0]["risk_percent"], 35)

    def test_html_report(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "neurotext_checker", "tests/fixtures/mixed.txt", "--format", "html"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("<mark", result.stdout)


if __name__ == "__main__":
    unittest.main()
