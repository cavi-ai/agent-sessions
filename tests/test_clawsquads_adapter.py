"""Tests for the ClawSquads Canonical Profile v1 adapter."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
if str(TESTS_DIR.parent / "src") not in sys.path:
    sys.path.insert(0, str(TESTS_DIR.parent / "src"))

from test_agent_sessions import Machine

from agent_sessions import clawsquads_adapter, profiles

SAMPLE_CANONICAL = {
    "version": 1,
    "id": "scene-editor",
    "brief": "Edits storyboard scenes and syncs stems.",
    "model": "openai/gpt-5",
    "servers": {
        "timeline": ["cut", "export"],
        "assets": ["lookup"],
    },
    "hostTools": ["read", "exec"],
    "skills": ["cut-review"],
}


class ClawSquadsAdapterTests(Machine):
    def test_round_trip_across_claude_codex_and_agy(self):
        for host in ("claude", "codex", "agy"):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp:
                imported = clawsquads_adapter.import_canonical_profile(
                    SAMPLE_CANONICAL, host, tmp, name="scene-editor"
                )
                self.assertEqual(imported["host"], host)
                self.assertEqual(profiles.validate(imported)["id"], imported["id"])

                exported = clawsquads_adapter.export_canonical_profile(imported)
                self.assertEqual(exported["version"], 1)
                self.assertEqual(exported["id"], "scene-editor")
                self.assertEqual(exported["launchHost"], host)
                self.assertEqual(exported["fingerprint"], imported["id"])
                self.assertEqual(exported["model"], "openai/gpt-5")
                self.assertEqual(exported["brief"], SAMPLE_CANONICAL["brief"])
                self.assertEqual(exported["servers"], SAMPLE_CANONICAL["servers"])
                self.assertEqual(exported["skills"], ["cut-review"])
                if host in ("claude", "agy"):
                    self.assertEqual(exported["hostTools"], ["read", "exec"])

    def test_rejects_invalid_version_host_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(profiles.ProfileError):
                clawsquads_adapter.import_canonical_profile(
                    {**SAMPLE_CANONICAL, "version": 2}, "claude", tmp
                )
            with self.assertRaises(profiles.ProfileError):
                clawsquads_adapter.import_canonical_profile(
                    SAMPLE_CANONICAL, "unknown-host", tmp
                )
            with self.assertRaises(profiles.ProfileError):
                clawsquads_adapter.import_canonical_profile(
                    {**SAMPLE_CANONICAL, "id": "../escape"}, "claude", tmp
                )
            with self.assertRaises(profiles.ProfileError):
                clawsquads_adapter.import_canonical_profile(
                    SAMPLE_CANONICAL, "claude", str(Path(tmp) / ".." / "escape")
                )

    def test_cli_import_save_and_export_canonical(self):
        canonical_file = self.worktree / "canonical.json"
        canonical_file.write_text(json.dumps(SAMPLE_CANONICAL), encoding="utf-8")
        target_dir = self.worktree / "imported-claude"

        imported = json.loads(
            self.run_tool(
                "profile",
                "import-canonical",
                str(canonical_file),
                "claude",
                str(target_dir),
                "--save",
            )
        )
        self.assertEqual(imported["host"], "claude")
        loaded = profiles.load(self.data, imported["id"])
        self.assertEqual(loaded["id"], imported["id"])

        exported = json.loads(
            self.run_tool("profile", "export-canonical", imported["id"])
        )
        self.assertEqual(exported["version"], 1)
        self.assertEqual(exported["id"], "scene-editor")
        self.assertEqual(exported["fingerprint"], imported["id"])
        self.assertEqual(exported["servers"], SAMPLE_CANONICAL["servers"])


if __name__ == "__main__":
    unittest.main()
