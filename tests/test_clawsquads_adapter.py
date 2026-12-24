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

from agent_sessions import clawsquads_adapter, profiles, templates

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
                if host == "agy":
                    mcp = Path(tmp) / ".agents/mcp_config.json"
                    mcp.parent.mkdir()
                    native = json.dumps({"mcpServers": {
                        key: {"command": "fixture", "enabledTools": tools}
                        for key, tools in SAMPLE_CANONICAL["servers"].items()
                    }})
                    mcp.write_text(native, encoding="utf-8")
                imported = clawsquads_adapter.import_canonical_profile(
                    SAMPLE_CANONICAL, host, tmp, name="scene-editor"
                )
                self.assertEqual(imported["host"], host)
                self.assertEqual(profiles.validate(imported)["id"], imported["id"])
                self.assertEqual(profiles.argv(imported)[0], host)
                if host == "agy":
                    self.assertEqual(mcp.read_text(encoding="utf-8"), native)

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

    def test_import_preflights_all_destinations_and_preserves_existing_files(self):
        settings = self.worktree / ".claude/settings.local.json"
        mcp = self.worktree / ".mcp.json"
        mcp.mkdir()
        with self.assertRaises(profiles.ProfileError):
            clawsquads_adapter.import_canonical_profile(SAMPLE_CANONICAL, "claude", self.worktree)
        self.assertFalse(settings.exists())

        target = self.worktree / "existing"
        target.mkdir()
        existing = target / ".mcp.json"
        existing.write_text('{"mcpServers":{"other":{}}}')
        with self.assertRaises(profiles.ProfileError):
            clawsquads_adapter.import_canonical_profile(SAMPLE_CANONICAL, "claude", target)
        self.assertEqual(existing.read_text(), '{"mcpServers":{"other":{}}}')
        self.assertFalse((target / ".claude/settings.local.json").exists())

    def test_import_never_follows_file_or_directory_symlinks(self):
        for link in (".claude", ".claude/settings.local.json"):
            with self.subTest(link=link), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                original = root / "original/settings.local.json"
                original.parent.mkdir()
                original.write_text("keep")
                path = root / link
                path.parent.mkdir(exist_ok=True)
                path.symlink_to(original.parent if link == ".claude" else original)
                with self.assertRaises(profiles.ProfileError):
                    clawsquads_adapter.import_canonical_profile(SAMPLE_CANONICAL, "claude", root)
                self.assertEqual(original.read_text(), "keep")
                self.assertFalse((root / ".mcp.json").exists())

    def test_agy_rejects_unresolved_or_mismatched_servers_before_writing(self):
        canonical = {**SAMPLE_CANONICAL, "servers": {"fixture": ["inspect"]}}
        for entry in (None, {"tools": ["inspect"]}, {"url": "https://example.org", "tools": ["edit"]}):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as tmp:
                mcp = Path(tmp) / ".agents/mcp_config.json"
                if entry:
                    mcp.parent.mkdir()
                    mcp.write_text(json.dumps({"mcpServers": {"fixture": entry}}))
                with self.assertRaisesRegex(profiles.ProfileError, "MCP"):
                    clawsquads_adapter.import_canonical_profile(canonical, "agy", tmp)
                self.assertFalse((mcp.parent / "settings.json").exists())
                self.assertEqual(mcp.exists(), entry is not None)

    def test_agy_without_servers_launches_through_cli(self):
        source = self.worktree / "profile.json"
        source.write_text(json.dumps({**SAMPLE_CANONICAL, "servers": {}}))
        imported = json.loads(self.run_tool(
            "profile", "import-canonical", str(source), "agy", str(self.worktree), "--save"
        ))
        launch = json.loads(self.run_tool("profile", "launch", imported["id"], "--dry-run"))
        self.assertEqual(launch["argv"][:2], ["agy", "--settings"])

    def test_import_checks_native_launch_before_saving(self):
        canonical = {"version": 1, "id": "reader", "brief": "x" * 65536}
        with self.assertRaisesRegex(profiles.ProfileError, "64 KiB"):
            clawsquads_adapter.import_canonical_profile(canonical, "codex", self.worktree)

    def test_codex_exports_native_instructions_and_tool_allowlists(self):
        persona = "Inspect the report. " * 30 + "Keep the original."
        template = dict(name="reader", host="codex", model="fixture", effort="", persona=persona)
        relative, _, text = templates.native_files(template, self.worktree)[0]
        config = self.worktree / relative
        config.parent.mkdir()
        config.write_text(text + '[mcp_servers."fixture.with.dots"]\ncommand = "fixture"\n'
                          'enabled_tools = ["inspect"]\n[mcp_servers.empty]\nenabled_tools = []\n')
        profile = profiles.capture("codex", self.worktree, "reader")
        exported = clawsquads_adapter.export_canonical_profile(profile)
        self.assertEqual(exported.get("brief"), persona)
        self.assertEqual(exported.get("servers"), {"fixture.with.dots": ["inspect"], "empty": []})

    def test_codex_launch_preserves_quoted_keys_tools_and_unicode(self):
        brief = 'Inspect "draft" 🎬\nKeep the source.'
        servers = {"fixture.with.dots": ["inspect"], 'quoted"key': []}
        canonical = {**SAMPLE_CANONICAL, "brief": brief, "servers": servers}
        profile = clawsquads_adapter.import_canonical_profile(canonical, "codex", self.worktree)
        argv = profiles.argv(profile)
        overrides = profiles.tomllib.loads("\n".join(argv[2::2]))
        self.assertEqual(overrides["developer_instructions"], brief)
        self.assertEqual(overrides["mcp_servers"], {
            name: {"enabled_tools": tools} for name, tools in servers.items()
        })
        self.assertEqual(clawsquads_adapter.export_canonical_profile(profile)["servers"], servers)
        again = clawsquads_adapter.import_canonical_profile(canonical, "codex", self.worktree)
        self.assertEqual(again, profile)

    def test_export_rechecks_pinned_bytes_after_validation(self):
        for host, changed in (("codex", 'model = "other"\n'), ("claude", '{"model":"other"}')):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp:
                profile = clawsquads_adapter.import_canonical_profile(SAMPLE_CANONICAL, host, tmp)
                validated = profiles.validate(profile)
                (Path(tmp) / profiles.REQUIRED[host][0]).write_text(changed)
                with self.assertRaisesRegex(profiles.ProfileError, "changed"):
                    clawsquads_adapter._extract_from_files(validated)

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
