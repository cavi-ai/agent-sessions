import json
import subprocess
import sys
import unittest
from pathlib import Path


class ExampleTests(unittest.TestCase):
    def test_two_way_example_uses_both_hosts_and_finishes_both_claims(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "two_way.py"
        result = subprocess.run([sys.executable, str(example), "--json"],
                                capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["synthetic"])
        self.assertEqual(report["hosts"], ["claude", "codex"])
        self.assertEqual([(item["from"], item["to"]) for item in report["exchanges"]],
                         [("codex", "claude"), ("claude", "codex")])
        for item in report["exchanges"]:
            self.assertEqual(item["state"], "claimed")
            self.assertTrue(item["reply_received"])
        self.assertTrue(report["inboxes_empty"])


if __name__ == "__main__":
    unittest.main()
