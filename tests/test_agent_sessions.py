import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
TOOL_CMD = [sys.executable, "-m", "agent_sessions"]
GIT = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
       "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main"]


def git(*args, cwd):
    subprocess.run([*GIT, *args], cwd=cwd, check=True, capture_output=True)


class Machine(unittest.TestCase):
    """A scratch Codex home, Claude home and repository with one linked worktree."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git("init", cwd=self.repo)
        (self.repo / "a.txt").write_text("one\n")
        git("add", "a.txt", cwd=self.repo)
        git("commit", "-m", "start", cwd=self.repo)
        self.worktree = self.root / "worktree"
        git("worktree", "add", "-b", "feat/other", str(self.worktree), cwd=self.repo)
        (self.repo / "a.txt").write_text("two\n")
        self.codex = self.root / "codex"
        self.claude = self.root / "claude"
        self.agy = self.root / "agy"
        self.agy_config = self.root / "agy-config"
        self.data = self.root / "data"
        self.opencode = self.root / "xdg-data" / "opencode"
        self.opencode_config = self.root / "opencode-config"
        self.pi_agent = self.root / "pi-agent"
        self.env = {**os.environ, "CODEX_HOME": str(self.codex),
                    "CLAUDE_CONFIG_DIR": str(self.claude),
                    "AGY_HOME": str(self.agy),
                    "AGY_CONFIG_DIR": str(self.agy_config),
                    "XDG_DATA_HOME": str(self.opencode.parent),
                    "OPENCODE_CONFIG_DIR": str(self.opencode_config),
                    "PI_CODING_AGENT_DIR": str(self.pi_agent),
                    "AGENT_SESSIONS_DATA": str(self.data),
                    "PYTHONPATH": str(SRC) + os.pathsep + os.environ.get("PYTHONPATH", "")}
        for var in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_PID",
                    "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_AGENT",
                    "ANTIGRAVITY_APP_DATA_DIR", "OPENCODE_SESSION_ID", "OPENCODE_DB",
                    "PI_SESSION_ID", "PI_SESSION_FILE", "PI_CODING_AGENT_SESSION_DIR"):
            self.env.pop(var, None)
        self.now = time.time()
        self.rows = []
        self.codex.mkdir()
        db = sqlite3.connect(self.codex / "state_5.sqlite")
        db.execute("create table threads (id text primary key, rollout_path text, created_at int,"
                   " updated_at int, updated_at_ms int, source text, cwd text, title text,"
                   " name text, archived int, agent_nickname text)")
        self.thread("codex-main-0001", self.repo, "Edit the main checkout", "vscode",
                    ["task_complete", "task_started"], edited=[self.repo / "a.txt"])
        self.thread("codex-sub-0002", self.worktree, "", json.dumps(
            {"subagent": {"thread_spawn": {"parent_thread_id": "codex-main-0001"}}}),
            ["task_started", "task_complete"], nickname="Helper")
        self.thread("codex-review-0003", self.repo, "Guardian review",
                    json.dumps({"subagent": {"other": "guardian"}}), [])
        self.thread("codex-old-0004", self.repo, "Last week", "vscode", [], age=7 * 86400)
        self.thread("codex-gone-0005", self.repo, "Archived", "vscode", [], archived=1)
        for row in self.rows:
            db.execute("insert into threads values (?,?,?,?,?,?,?,?,?,?,?)", row)
        db.commit()
        db.close()
        project = self.claude / "projects" / "-repo"
        project.mkdir(parents=True)
        (project / "claude-0006.jsonl").write_text("\n".join(json.dumps(r) for r in [
            {"type": "user", "cwd": str(self.worktree), "message": {"content": "hi"}},
            {"type": "last-prompt", "lastPrompt": "Review the worktree"},
            {"type": "assistant", "cwd": str(self.worktree), "message": {"content": [
                {"type": "tool_use", "name": "Edit", "input": {"file_path": str(self.worktree / "a.txt")}}]}},
        ]) + "\n")

    def thread(self, thread_id, cwd, title, source, turns, edited=(), nickname=None, age=0,
               archived=0):
        rollout = self.codex / f"{thread_id}.jsonl"
        records = [{"type": "event_msg", "payload": {"type": turn}} for turn in turns]
        records += [{"type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "FileChange", "changes": {str(path): {"type": "update"}}}}} for path in edited]
        rollout.write_text("".join(json.dumps(r) + "\n" for r in records))
        updated = self.now - age
        self.rows.append((thread_id, str(rollout), int(updated), int(updated), int(updated * 1000),
                          source, str(cwd), title, None, archived, nickname))

    def run_tool(self, *args, stdin=None, env=None):
        result = subprocess.run([*TOOL_CMD, *args], input=stdin, text=True,
                                capture_output=True, env=env or self.env, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout


class ListTests(Machine):
    def test_discovery_filters_and_full_ids_with_exact_id_precedence(self):
        first = 'same-prefix-12345'
        second = first + '-extra'
        self.thread(first, self.repo, 'Needle worker', 'vscode', [])
        self.thread(second, self.worktree, 'Second worker', 'vscode', [])
        outside = self.root / 'outside'
        outside.mkdir()
        git('init', cwd=outside)
        self.thread('other-needle-0001', outside, 'Needle outside', 'vscode', [])
        connection = sqlite3.connect(self.codex / 'state_5.sqlite')
        try:
            connection.executemany('insert into threads values (?,?,?,?,?,?,?,?,?,?,?)', self.rows[-3:])
            connection.commit()
        finally:
            connection.close()
        output = self.run_tool('list', '--host', 'codex')
        self.assertIn(first, output)
        self.assertIn(second, output)
        selected = json.loads(self.run_tool('--json', 'list', '--host', 'codex', '--match', 'nEeDlE'))
        self.assertEqual({row['id'] for row in selected}, {first, 'other-needle-0001'})
        same_repo = json.loads(self.run_tool('--json', 'who', str(self.repo), '--match', 'needle'))
        self.assertEqual([row['id'] for row in same_repo['sessions']], [first])
        branch = json.loads(self.run_tool('--json', 'who', str(self.repo), '--host', 'codex', '--match', 'FEAT/OTHER'))
        self.assertIn(second, [row['id'] for row in branch['sessions']])
        self.assertIn(second, self.run_tool('who', str(self.repo), '--host', 'codex', '--match', 'FEAT/OTHER'))
        sent = json.loads(self.run_tool('--json', 'send', first, 'hello', '--session', 'codex-main-0001'))
        self.assertEqual(sent['to'], [first])
        inbox = json.loads(self.run_tool('--json', 'inbox', '--session', first))
        self.assertEqual(inbox[0]['text'], 'hello')
        ambiguous = subprocess.run([*TOOL_CMD, 'send', 'same-prefix-1', 'hello',
                                    '--session', 'codex-main-0001'], env=self.env,
                                   capture_output=True, text=True, timeout=30, check=False)
        self.assertNotEqual(ambiguous.returncode, 0)
        self.assertIn('matches 2 sessions', ambiguous.stderr)

    def test_host_filter_only_scans_selected_backend(self):
        from unittest.mock import patch

        import agent_sessions
        with patch('agent_sessions.hosts.codex_sessions') as codex, \
                patch('agent_sessions.hosts.claude_sessions') as claude, \
                patch('agent_sessions.hosts.agy_sessions', return_value=[]) as agy, \
                patch('agent_sessions.hosts.opencode_sessions') as opencode, \
                patch('agent_sessions.partners.all_pairs', return_value=[]):
            self.assertEqual(agent_sessions.sessions(host='agy'), [])
        self.assertEqual(codex.call_count, 0)
        self.assertEqual(claude.call_count, 0)
        self.assertEqual(agy.call_count, 1)
        self.assertEqual(opencode.call_count, 0)

    def test_empty_filtered_discovery_uses_matching_language(self):
        self.assertEqual(self.run_tool('list', '--match', 'no-such-session').strip(),
                         'No matching recent sessions.')
        result = self.run_tool('who', str(self.repo), '--host', 'agy')
        self.assertIn('No matching recent sessions.', result)
        self.assertNotIn('No other active session works', result)
        payload = json.loads(self.run_tool('--json', 'list', '--match', 'no-such-session'))
        self.assertEqual(payload, [])

    def test_cli_version_reports_release_version(self):
        self.assertEqual(self.run_tool('--version').strip(), 'agent-sessions 0.6.0')

    def test_complete_retains_pair_and_hides_only_closed_worker(self):
        pair = json.loads(self.run_tool('partner', 'attach', 'codex-sub-0002',
                                        '--session', 'codex-main-0001'))
        completed = json.loads(self.run_tool('partner', 'complete', pair['id'],
                                             '--session', 'codex-main-0001'))
        self.assertEqual(completed['status'], 'completed')
        self.assertEqual(completed['completion']['native_state'], 'retained')
        self.assertEqual(json.loads(self.run_tool('partner', 'complete', pair['id'])), completed)
        self.assertEqual(json.loads(self.run_tool('partner', 'show', pair['id'])), completed)
        listed = json.loads(self.run_tool('--json', 'list'))
        self.assertNotIn('codex-sub-0002', [row['id'] for row in listed])
        listed = json.loads(self.run_tool('--json', 'list', '--include-completed'))
        self.assertIn('codex-sub-0002', [row['id'] for row in listed])
        reopened = subprocess.run([*TOOL_CMD, 'partner', 'connect', pair['id'],
                                   'codex-sub-0002', '--session', 'codex-main-0001'],
                                  env=self.env, capture_output=True, text=True, timeout=30, check=False)
        self.assertNotEqual(reopened.returncode, 0)
        fresh = json.loads(self.run_tool('partner', 'attach', 'codex-main-0001',
                                         '--session', 'codex-sub-0002'))
        self.assertNotEqual(fresh['id'], pair['id'])
        self.assertIn('codex-sub-0002', [row['id'] for row in json.loads(self.run_tool('--json', 'list'))])

    def test_complete_refuses_a_pair_held_by_another_run(self):
        from unittest.mock import patch

        import agent_sessions
        pair = json.loads(self.run_tool('partner', 'attach', 'codex-sub-0002',
                                        '--session', 'codex-main-0001'))
        path = self.data / 'pairs' / (pair['id'] + '.json')
        before = path.read_bytes()
        with patch.dict(os.environ, self.env, clear=True), agent_sessions.locked(path):
            result = subprocess.run([*TOOL_CMD, 'partner', 'complete', pair['id']],
                                    env=self.env, capture_output=True, text=True, timeout=5, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_claude_stop_requires_exact_done_background_job(self):
        from unittest.mock import patch

        import agent_sessions
        session_id = '11111111-2222-4333-8444-555555555555'
        pair = {'id': 'a' * 32, 'status': 'connected',
                'caller': {'id': 'codex-main-0001', 'host': 'codex', 'cwd': str(self.repo)},
                'partner': {'id': session_id, 'host': 'claude', 'cwd': str(self.worktree)}}
        agent_path = self.data / 'pairs' / (pair['id'] + '.json')
        agent_path.parent.mkdir(parents=True)
        agent_path.write_text(json.dumps(pair))
        row = {'kind': 'background', 'sessionId': session_id, 'id': 'a1b2c3d4',
               'cwd': str(self.worktree), 'state': 'done'}
        other = {'id': 'b' * 32, 'status': 'connected',
                 'caller': {'id': session_id, 'host': 'claude', 'cwd': str(self.worktree)},
                 'partner': {'id': 'codex-main-0001', 'host': 'codex', 'cwd': str(self.repo)}}
        other_path = agent_path.parent / (other['id'] + '.json')
        other_path.write_text(json.dumps(other))
        with patch.dict(os.environ, self.env, clear=True), patch('agent_sessions.partners.subprocess.run') as invoke:
            with self.assertRaisesRegex(ValueError, 'another open pair'):
                agent_sessions.complete_partner(pair['id'], stop=True)
            self.assertEqual(invoke.call_count, 0)
        other_path.unlink()
        with patch.dict(os.environ, self.env, clear=True):
            for invalid in ([dict(row, state='blocked')], [row, dict(row)], [dict(row, kind='interactive')]):
                with self.subTest(invalid=invalid), patch('agent_sessions.partners.subprocess.run',
                        return_value=subprocess.CompletedProcess([], 0, json.dumps(invalid), '')) as invoke:
                    with self.assertRaises(ValueError):
                        agent_sessions.complete_partner(pair['id'], stop=True)
                    self.assertEqual(invoke.call_count, 1)
                    self.assertEqual(json.loads(agent_path.read_text())['status'], 'connected')
            responses = [subprocess.CompletedProcess([], 0, json.dumps([row]), ''),
                         subprocess.CompletedProcess([], 0, '', '')]
            with patch('agent_sessions.partners.subprocess.run', side_effect=responses) as invoke:
                result = agent_sessions.complete_partner(pair['id'], stop=True)
            self.assertEqual(invoke.call_args_list[1].args[0], ['claude', 'stop', 'a1b2c3d4'])
            self.assertEqual(result['completion']['native_state'], 'stopped')

    def test_complete_refuses_pending_and_unsuccessful_managed_run(self):
        pair = json.loads(self.run_tool('partner', 'attach', 'codex-sub-0002',
                                        '--session', 'codex-main-0001'))
        path = self.data / 'pairs' / (pair['id'] + '.json')
        for last_run in ({'status': 'unknown', 'turn_submitted': True}, {'status': 'failed'},
                         {'status': 'attention', 'turn_submitted': False}):
            pair['last_run'] = last_run
            path.write_text(json.dumps(pair))
            result = subprocess.run([*TOOL_CMD, 'partner', 'complete', pair['id']],
                                    env=self.env, capture_output=True, text=True, timeout=30, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(path.read_text())['status'], 'connected')

    def test_lists_active_sessions_with_their_worktree_and_turn_state(self):
        found = {s["id"]: s for s in json.loads(self.run_tool("--json", "list"))}
        self.assertEqual(set(found), {"codex-main-0001", "codex-sub-0002", "claude-0006"})
        main, sub, claude = found["codex-main-0001"], found["codex-sub-0002"], found["claude-0006"]
        self.assertEqual((main["status"], main["git"]["root"], main["git"]["linked"],
                          main["git"]["branch"], main["git"]["dirty"]),
                         ("running", str(self.repo), False, "main", ["a.txt"]))
        self.assertEqual((sub["status"], sub["title"], sub["parent"], sub["git"]["root"],
                          sub["git"]["linked"], sub["git"]["branch"]),
                         ("idle", "Helper", "codex-main-0001", str(self.worktree), True, "feat/other"))
        self.assertEqual((claude["host"], claude["title"], claude["edited"]),
                         ("claude", "Review the worktree", [str(self.worktree / "a.txt")]))

    def test_reviews_appear_only_when_asked(self):
        found = {s["id"] for s in json.loads(self.run_tool("--json", "list", "--reviews"))}
        self.assertIn("codex-review-0003", found)


class WhoTests(Machine):
    def test_names_sessions_in_the_same_repository_and_the_files_they_change(self):
        result = json.loads(self.run_tool("--json", "who", str(self.repo)))
        peers = {s["id"]: (s["same_worktree"], s["overlap"]) for s in result["sessions"]}
        self.assertEqual(peers, {"codex-main-0001": (True, ["a.txt"]),
                                 "codex-sub-0002": (False, []),
                                 "claude-0006": (False, ["a.txt"])})


class PartnerTests(Machine):
    def test_claude_invitation_is_not_consumed_by_codex_in_the_same_directory(self):
        pair = json.loads(self.run_tool("partner", "claude", str(self.worktree), "Claude only",
                                       "--session", "codex-main-0001"))
        payload = json.dumps({"session_id": "codex-sub-0002", "cwd": str(self.worktree),
                              "hook_event_name": "PostToolUse"})
        self.assertEqual(self.run_tool("hook", "--host", "codex", stdin=payload), "")
        self.assertEqual(json.loads(self.run_tool("--json", "inbox", "--session",
                                                 "codex-sub-0002")), [])
        started = json.dumps({"session_id": "new-claude-0009", "cwd": str(self.worktree),
                              "hook_event_name": "SessionStart", "source": "startup"})
        context = json.loads(self.run_tool("hook", "--host", "claude", stdin=started))[
            "hookSpecificOutput"]["additionalContext"]
        self.assertIn(pair["id"], context)

    def test_bad_pair_metadata_does_not_hide_other_sessions_or_messages(self):
        pair = json.loads(self.run_tool("partner", "claude", str(self.worktree), "Invitation",
                                       "--session", "codex-main-0001"))
        self.run_tool("send", "claude-0006", "ordinary message", "--session", "codex-main-0001")
        (self.data / "pairs" / f"{pair['id']}.json").unlink()
        (self.data / "pairs" / ("a" * 32 + ".json")).write_text("broken json")
        sessions = json.loads(self.run_tool("--json", "list"))
        self.assertEqual({s["id"] for s in sessions},
                         {"codex-main-0001", "codex-sub-0002", "claude-0006"})
        messages = json.loads(self.run_tool("--json", "inbox", "--session", "claude-0006"))
        self.assertEqual([m["text"] for m in messages], ["ordinary message"])

    def test_codex_creation_request_connects_to_a_discovered_session(self):
        caller = {**self.env, "CLAUDE_CODE_SESSION_ID": "claude-0006"}
        pair = json.loads(self.run_tool("--json", "partner", "codex", str(self.repo),
                                       "Check a.txt", "--project-id", "project-001", env=caller))
        self.assertEqual(pair["status"], "needs_creation")
        request = pair["request"]
        self.assertEqual(request["tool"], "mcp__codex_app__create_thread")
        self.assertEqual(request["arguments"]["target"], {
            "type": "project", "projectId": "project-001", "environment": {"type": "local"}})
        self.assertIn("Check a.txt", request["arguments"]["prompt"])
        self.assertIn(pair["id"], request["arguments"]["prompt"])
        self.assertIsNone(pair["partner"]["id"])
        self.assertEqual(json.loads(self.run_tool("partner", "show", pair["id"])), pair)
        connected = json.loads(self.run_tool("--json", "partner", "connect", pair["id"],
                                            "codex-main-0001", "--host-id", "local", env=caller))
        self.assertEqual(connected["status"], "connected")
        self.assertEqual(connected["partner"]["id"], "codex-main-0001")
        self.assertEqual(json.loads(self.run_tool("--json", "partner", "connect", pair["id"],
                                                 "codex-main-0001", env=caller)), connected)
        sessions = {s["id"]: s for s in json.loads(self.run_tool("--json", "list"))}
        self.assertEqual(sessions["claude-0006"]["partners"][0]["id"], "codex-main-0001")
        self.assertEqual(sessions["codex-main-0001"]["partners"][0]["id"], "claude-0006")
        self.assertIn("partner claude", self.run_tool("list"))

    def test_claude_brief_waits_for_a_future_session_and_records_its_identity(self):
        target = self.root / "new-project"
        target.mkdir()
        caller = {**self.env, "CODEX_THREAD_ID": "codex-main-0001"}
        pair = json.loads(self.run_tool("--json", "partner", "claude", str(target),
                                       "Review the parser", env=caller))
        self.assertEqual(pair["status"], "waiting")
        self.assertNotIn("request", pair)
        project = self.claude / "projects" / "new-project"
        project.mkdir()
        (project / "future-claude-0007.jsonl").write_text(json.dumps({
            "type": "user", "cwd": str(target), "message": {"content": "hello"}}) + "\n")
        recipient = {**self.env, "CLAUDE_CODE_SESSION_ID": "future-claude-0007"}
        payload = json.dumps({"session_id": "future-claude-0007", "cwd": str(target),
                              "hook_event_name": "SessionStart"})
        received = json.loads(self.run_tool("hook", "--host", "claude", stdin=payload,
                                            env=recipient))
        context = received["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Review the parser", context)
        self.assertIn(pair["id"], context)
        self.assertIn("partner connect", context)
        connected = json.loads(self.run_tool("--json", "partner", "connect", pair["id"],
                                            "future-claude-0007", env=recipient))
        self.assertEqual(connected["status"], "connected")
        sessions = {s["id"]: s for s in json.loads(self.run_tool("--json", "list"))}
        self.assertEqual(sessions["codex-main-0001"]["partners"][0]["id"], "future-claude-0007")
        self.assertEqual(sessions["future-claude-0007"]["partners"][0]["id"], "codex-main-0001")
        later = json.dumps({"session_id": "later-claude-0008", "cwd": str(target),
                            "hook_event_name": "PostToolUse"})
        self.assertEqual(self.run_tool("hook", stdin=later), "")

    def test_parent_can_add_returned_host_after_the_partner_connects_itself(self):
        caller = {**self.env, "CLAUDE_CODE_SESSION_ID": "claude-0006"}
        peer = {**self.env, "CODEX_THREAD_ID": "codex-main-0001"}
        pair = json.loads(self.run_tool("partner", "codex", str(self.repo), "Review",
                                       "--project-id", "project-001", env=caller))
        self.run_tool("partner", "connect", pair["id"], env=peer)
        connected = json.loads(self.run_tool("partner", "connect", pair["id"], "codex-main-0001",
                                            "--host-id", "local", env=caller))
        self.assertEqual(connected["partner"]["host_id"], "local")

    def test_connection_rejects_unknown_sessions_wrong_hosts_and_wrong_directories(self):
        pair = json.loads(self.run_tool("--json", "partner", "codex", str(self.repo), "Review",
                                       "--project-id", "project-001", "--session", "claude-0006"))
        for peer in ("not-a-real-session", "claude-0006", "codex-sub-0002"):
            with self.subTest(peer=peer):
                result = subprocess.run([*TOOL_CMD, "partner", "connect",
                                         pair["id"], peer, "--session", "claude-0006"],
                                        env=self.env, text=True, capture_output=True,
                                        check=False, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                saved = json.loads((self.data / "pairs" / f"{pair['id']}.json").read_text())
                self.assertEqual(saved["status"], "needs_creation")

    def test_pending_pairs_appear_in_list_without_an_invented_recipient(self):
        pair = json.loads(self.run_tool("--json", "partner", "claude", str(self.worktree),
                                       "Review", "--session", "codex-main-0001"))
        self.assertIsNone(pair["partner"]["id"])
        sessions = {s["id"]: s for s in json.loads(self.run_tool("--json", "list"))}
        pending = sessions["codex-main-0001"]["partners"][0]
        self.assertEqual((pending["status"], pending["host"], pending["id"]),
                         ("waiting", "claude", None))
        for path in (self.data / "pairs").iterdir():
            self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_queue_failure_preserves_the_invitation_without_claiming_delivery(self):
        self.data.mkdir()
        (self.data / "queue").write_text("not a directory")
        result = subprocess.run([*TOOL_CMD, "partner", "claude",
                                 str(self.worktree), "Preserve this brief", "--session",
                                 "codex-main-0001"], env=self.env, text=True,
                                capture_output=True, check=False, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        records = list((self.data / "pairs").glob("*.json"))
        self.assertEqual(len(records), 1)
        saved = json.loads(records[0].read_text())
        self.assertEqual(saved["status"], "needs_delivery")
        self.assertIn("Preserve this brief", saved["invitation"])


class MessageTests(Machine):
    def test_codex_and_claude_can_reply_using_their_native_session_identity(self):
        codex = {**self.env, "CODEX_THREAD_ID": "codex-main-0001"}
        claude = {**self.env, "CLAUDE_CODE_SESSION_ID": "claude-0006"}
        sent = json.loads(self.run_tool("--json", "send", "claude-0006", "Please check a.txt",
                                        env=codex))
        self.assertEqual(sent["message"]["from_id"], "codex-main-0001")
        received = json.loads(self.run_tool("--json", "inbox", env=claude))
        self.assertEqual([m["text"] for m in received], ["Please check a.txt"])
        self.run_tool("send", received[0]["from_id"], "Checked a.txt", env=claude)
        payload = json.dumps({"thread_id": "codex-main-0001", "cwd": str(self.repo),
                              "hook_event_name": "PostToolUse"})
        reply = json.loads(self.run_tool("hook", stdin=payload, env=codex))
        self.assertIn("Checked a.txt", reply["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.run_tool("hook", stdin=payload, env=codex), "")
        self.assertEqual(json.loads(self.run_tool("--json", "inbox", env=codex)), [])
        self.assertIn("(this session)", self.run_tool("list", env=codex))

    def test_delivery_does_not_repeat_after_more_than_500_messages(self):
        inbox = self.data / "inbox" / "codex-main-0001.jsonl"
        inbox.parent.mkdir(parents=True)
        inbox.write_text("".join(json.dumps({"id": str(i), "text": "hello", "from": "peer",
                                            "at": "2026-01-01T00:00:00Z"}) + "\n"
                                 for i in range(502)))
        self.assertEqual(len(json.loads(self.run_tool("--json", "inbox", "--session",
                                                     "codex-main-0001"))), 502)
        self.assertEqual(json.loads(self.run_tool("--json", "inbox", "--session",
                                                 "codex-main-0001")), [])

    def test_invalid_session_ids_cannot_escape_the_data_directory(self):
        result = subprocess.run([*TOOL_CMD, "inbox", "--session", "../../escape"],
                                env=self.env, capture_output=True, text=True, timeout=30, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid session id", result.stderr)

    def test_message_storage_is_private(self):
        self.run_tool("send", "codex-main-0001", "private message")
        self.run_tool("inbox", "--session", "codex-main-0001")
        for path in self.data.rglob("*"):
            with self.subTest(path=path.relative_to(self.data)):
                self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.assertEqual(self.data.stat().st_mode & 0o077, 0)

    def test_bad_message_file_does_not_hide_other_messages(self):
        self.run_tool("send", "codex-main-0001", "first")
        queue = self.data / "queue" / "s-codex-main-0001" / "new"
        (queue / "0-broken.json").write_text("broken json")
        self.run_tool("send", "codex-main-0001", "second")
        messages = json.loads(self.run_tool("--json", "inbox", "--session", "codex-main-0001"))
        self.assertEqual([m["text"] for m in messages], ["first", "second"])

    def test_corrupt_delivery_state_is_reported_without_replaying_messages(self):
        self.run_tool("send", "codex-main-0001", "already delivered")
        self.run_tool("inbox", "--session", "codex-main-0001")
        state = self.data / "state" / "codex-main-0001.json"
        state.parent.mkdir(exist_ok=True)
        state.write_text("broken json")
        result = subprocess.run([*TOOL_CMD, "inbox", "--session", "codex-main-0001"],
                                env=self.env, capture_output=True, text=True, timeout=30, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("delivery state", result.stderr)
        self.assertEqual(state.read_text(), "broken json")

    def test_concurrent_readers_consume_a_message_only_once(self):
        self.run_tool("send", "codex-main-0001", "one delivery")
        command = [*TOOL_CMD, "--json", "inbox", "--session", "codex-main-0001"]
        processes = [subprocess.Popen(command, env=self.env, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) for _ in range(2)]
        messages = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=30)
            self.assertEqual(process.returncode, 0, stderr)
            messages.extend(json.loads(stdout))
        self.assertEqual([m["text"] for m in messages], ["one delivery"])

    def test_unsupported_hook_events_do_not_consume_messages(self):
        self.run_tool("send", "codex-main-0001", "keep until supported hook")
        for event in ("Stop", "PreToolUse"):
            self.assertEqual(self.run_tool("hook", stdin=json.dumps({
                "session_id": "codex-main-0001", "cwd": str(self.repo),
                "hook_event_name": event})), "")
        messages = json.loads(self.run_tool("--json", "inbox", "--session", "codex-main-0001"))
        self.assertEqual([m["text"] for m in messages], ["keep until supported hook"])

    def test_a_message_reaches_each_session_in_a_path_once_through_its_hook(self):
        sent = json.loads(self.run_tool("--json", "send", str(self.worktree), "Use your own worktree",
                                        "--session", "codex-main-0001"))
        self.assertEqual(sorted(sent["to"]), ["claude-0006", "codex-sub-0002"])
        payload = json.dumps({"session_id": "codex-sub-0002", "cwd": str(self.worktree),
                              "hook_event_name": "UserPromptSubmit"})
        first = json.loads(self.run_tool("hook", stdin=payload))["hookSpecificOutput"]
        self.assertEqual(first["hookEventName"], "UserPromptSubmit")
        self.assertIn("Use your own worktree", first["additionalContext"])
        self.assertIn("claude claude-0006", first["additionalContext"])
        self.assertNotIn("codex-main-0001 running", first["additionalContext"])
        self.assertEqual(self.run_tool("hook", stdin=payload), "")
        unread = json.loads(self.run_tool("--json", "inbox", "--session", "claude-0006"))
        self.assertEqual([m["text"] for m in unread], ["Use your own worktree"])
        self.assertEqual(json.loads(self.run_tool("--json", "inbox", "--session", "claude-0006")), [])

    def test_a_path_message_waits_for_a_session_that_starts_there_later(self):
        empty = self.root / "empty"
        empty.mkdir()
        sent = json.loads(self.run_tool("--json", "send", str(empty), "Set up your end",
                                        "--session", "claude-0006"))
        self.assertEqual(sent["to"], [])

        def hook(session, cwd):
            out = self.run_tool("hook", stdin=json.dumps(
                {"session_id": session, "cwd": str(cwd), "hook_event_name": "PostToolUse"}))
            return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

        self.assertIn("Set up your end", hook("new-partner-0007", empty / "src"))
        self.assertEqual(hook("new-partner-0007", empty / "src"), "")
        self.assertEqual(hook("elsewhere-0008", self.repo), "")
        self.assertEqual(hook("claude-0006", empty), "")

    def test_a_hook_without_a_session_or_with_bad_input_stays_silent(self):
        self.assertEqual(self.run_tool("hook", stdin="{}"), "")
        self.assertEqual(self.run_tool("hook", stdin="not json"), "")


class ClaudeHostTests(Machine):
    def test_a_subagent_hook_leaves_messages_for_the_main_thread(self):
        self.run_tool("send", "claude-0006", "for the main thread", "--session", "codex-main-0001")
        payload = {"session_id": "claude-0006", "cwd": str(self.worktree),
                   "hook_event_name": "PostToolUse"}
        subagent = json.dumps({**payload, "agent_id": "a1b2c3", "agent_type": "general-purpose"})
        self.assertEqual(self.run_tool("hook", "--host", "claude", stdin=subagent), "")
        main = json.loads(self.run_tool("hook", "--host", "claude", stdin=json.dumps(payload)))
        self.assertIn("for the main thread", main["hookSpecificOutput"]["additionalContext"])

    def test_claude_started_from_a_codex_shell_reads_its_own_inbox(self):
        self.run_tool("send", "claude-0006", "for claude", "--session", "codex-main-0001")
        self.run_tool("send", "codex-main-0001", "for codex", "--session", "claude-0006")
        nested = {**self.env, "CODEX_THREAD_ID": "codex-main-0001",
                  "CLAUDE_CODE_SESSION_ID": "claude-0006", "CLAUDE_PID": str(os.getpid())}
        received = json.loads(self.run_tool("--json", "inbox", env=nested))
        self.assertEqual([m["text"] for m in received], ["for claude"])
        codex = json.loads(self.run_tool("--json", "inbox", "--keep", "--session",
                                         "codex-main-0001"))
        self.assertEqual([m["text"] for m in codex], ["for codex"])

    def test_claude_invitation_skips_sessions_that_were_already_running(self):
        pair = json.loads(self.run_tool("partner", "claude", str(self.worktree), "New sessions only",
                                       "--session", "codex-main-0001"))
        running = {"session_id": "claude-0006", "cwd": str(self.worktree)}
        for event in ({"hook_event_name": "PostToolUse"},
                      {"hook_event_name": "SessionStart", "source": "resume"}):
            with self.subTest(event=event):
                self.assertNotIn("New sessions only", self.run_tool(
                    "hook", "--host", "claude", stdin=json.dumps({**running, **event})))
        self.assertEqual(json.loads(self.run_tool("--json", "inbox", "--session", "claude-0006")),
                         [])
        started = json.dumps({"session_id": "new-claude-0009", "cwd": str(self.worktree),
                              "hook_event_name": "SessionStart", "source": "startup"})
        context = json.loads(self.run_tool("hook", "--host", "claude", stdin=started))[
            "hookSpecificOutput"]["additionalContext"]
        self.assertIn("New sessions only", context)
        self.assertIn(pair["id"], context)


class ClaimTests(Machine):
    def test_upgrade_preserves_mixed_case_path_messages_and_receipts(self):
        workspace = self.root / "MountPoint" / "CaseRepo"
        workspace.mkdir(parents=True)
        old_path = self.root / "mountpoint" / "caserepo"
        if not old_path.is_dir():
            self.skipTest("case-sensitive filesystem")
        workspace.rmdir()
        old_hash = hashlib.sha256(str(old_path).encode()).hexdigest()[:16]
        old_queue = self.data / "queue" / ("p-" + old_hash) / "new"
        old_queue.mkdir(parents=True)
        legacy = self.data / "paths"
        legacy.mkdir()
        message = {
            "id": "before-upgrade", "path": str(old_path), "from": "peer",
            "from_id": "codex-main-0001",
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "text": "queued before the upgrade",
        }
        (old_queue / "before-upgrade.json").write_text(json.dumps(message))
        (legacy / (old_hash + ".jsonl")).write_text(json.dumps({
            **message, "id": "legacy-path", "text": "queued in the legacy inbox",
        }) + "\n")
        receipt = self.data / "receipts" / "before-upgrade" / "already-saw-it"
        receipt.parent.mkdir(parents=True)
        receipt.touch()

        def inbox(session_id, directory=workspace):
            output = subprocess.run(
                [*TOOL_CMD, "--json", "inbox", "--session", session_id], cwd=directory,
                env=self.env, capture_output=True, text=True, timeout=30, check=True,
            )
            return [item["id"] for item in json.loads(output.stdout)]

        self.assertEqual(inbox("unrelated-session", self.repo), [])
        self.assertTrue((old_queue / "before-upgrade.json").is_file())
        workspace.mkdir()
        self.assertEqual(inbox("already-saw-it"), ["legacy-path"])
        self.assertCountEqual(inbox("new-recipient"), ["before-upgrade", "legacy-path"])
        claimed = subprocess.run(
            [*TOOL_CMD, "--json", "claim", "before-upgrade", "--session", "new-recipient"],
            cwd=workspace, env=self.env, capture_output=True, text=True, timeout=30,
            check=False,
        )
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        self.assertEqual(json.loads(claimed.stdout)["claimed"]["claimed_by"], "new-recipient")
        self.assertEqual(inbox("later-recipient"), ["legacy-path"])

    def test_legacy_migration_waits_for_delivery_state_repair_without_replay(self):
        for kind in ("inbox", "paths"):
            with self.subTest(kind=kind):
                data = self.root / ("migration-" + kind)
                folder = data / kind
                folder.mkdir(parents=True)
                state = data / "state" / "claude-0006.json"
                state.parent.mkdir()
                original = json.dumps({"delivered": ["old-seen"], "warned": []})
                state.write_text("broken json")
                name = ("claude-0006" if kind == "inbox" else
                        hashlib.sha256(str(self.worktree).encode()).hexdigest()[:16])
                legacy = folder / (name + ".jsonl")
                routing = ({"to": "claude-0006"} if kind == "inbox" else
                           {"path": str(self.worktree)})
                sent = datetime.now(timezone.utc).isoformat(timespec="seconds")
                messages = [{"id": mid, "text": mid, "from": "peer", "from_id": "peer-0010",
                             "at": sent, **routing}
                            for mid in ("old-seen", "still-pending")]
                legacy.write_text("".join(json.dumps(m) + "\n" for m in messages))
                env = {**self.env, "AGENT_SESSIONS_DATA": str(data)}
                result = subprocess.run([*TOOL_CMD, "--json", "inbox",
                                         "--session", "claude-0006"], env=env, text=True,
                                        capture_output=True, check=False, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertTrue(legacy.exists(), "failed migration must preserve the legacy inbox")
                self.assertFalse((data / "queue").exists(), "validate state before publishing")
                state.write_text(original)
                received = json.loads(self.run_tool("--json", "inbox", "--session", "claude-0006",
                                                    env=env))
                self.assertEqual([m["id"] for m in received], ["still-pending"])

    def path_message(self, text):
        sent = json.loads(self.run_tool("--json", "send", str(self.worktree), text,
                                        "--session", "codex-main-0001"))
        return sent["message"]["id"]

    def hook(self, session, event="PostToolUse", host="codex"):
        out = self.run_tool("hook", "--host", host, stdin=json.dumps(
            {"session_id": session, "cwd": str(self.worktree), "hook_event_name": event}))
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def claim(self, message_id, session, *text):
        return subprocess.run([*TOOL_CMD, "--json", "claim", message_id, *text,
                               "--session", session], env=self.env, text=True,
                              capture_output=True, timeout=30, check=False)

    def test_claiming_a_path_message_removes_it_and_tells_the_sender_ready(self):
        message = self.path_message("Take the parser task")
        self.assertIn(message, self.hook("claude-0006"))
        claimed = self.claim(message, "claude-0006")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        self.assertEqual(self.hook("later-session-0010"), "")
        replies = json.loads(self.run_tool("--json", "inbox", "--session", "codex-main-0001"))
        self.assertEqual([(m["text"], m["re"], m["from_id"]) for m in replies],
                         [("ready", message, "claude-0006")])

    def test_only_one_session_can_claim_a_message(self):
        message = self.path_message("One owner only")
        self.hook("claude-0006")
        self.hook("codex-sub-0002")
        first = self.claim(message, "codex-sub-0002", "ready, taking it")
        second = self.claim(message, "claude-0006")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("already claimed by codex-sub-0002", second.stderr)
        replies = json.loads(self.run_tool("--json", "inbox", "--session", "codex-main-0001"))
        self.assertEqual([m["text"] for m in replies], ["ready, taking it"])

    def test_status_shows_who_received_and_who_claimed_a_message(self):
        message = self.path_message("Who has it")
        self.assertEqual(json.loads(self.run_tool("--json", "status", message))["state"],
                         "pending")
        self.hook("claude-0006")
        self.hook("codex-sub-0002")
        received = json.loads(self.run_tool("--json", "status", message))
        self.assertEqual((received["state"], received["received_by"]),
                         ("received", ["claude-0006", "codex-sub-0002"]))
        self.claim(message, "claude-0006")
        claimed = json.loads(self.run_tool("--json", "status", message))
        self.assertEqual((claimed["state"], claimed["claimed_by"]), ("claimed", "claude-0006"))

    def test_partner_connect_claims_the_invitation_and_reports_ready(self):
        pair = json.loads(self.run_tool("partner", "claude", str(self.worktree), "Partner brief",
                                       "--session", "codex-main-0001"))
        self.assertIn("Partner brief", self.hook("claude-0006", "SessionStart", "claude"))
        recipient = {**self.env, "CLAUDE_CODE_SESSION_ID": "claude-0006"}
        self.run_tool("partner", "connect", pair["id"], env=recipient)
        self.assertNotIn("Partner brief", self.hook("new-claude-0011", "SessionStart", "claude"))
        replies = json.loads(self.run_tool("--json", "inbox", "--session", "codex-main-0001"))
        self.assertEqual([(m["from_id"], m["text"].split(":")[0]) for m in replies],
                         [("claude-0006", "ready")])

    def backdate(self, message_id, hours):
        for path in (self.data / "queue").glob(f"p-*/new/{message_id}.json"):
            message = json.loads(path.read_text())
            sent = datetime.now(timezone.utc) - timedelta(hours=hours)
            path.write_text(json.dumps({**message, "at": sent.isoformat(timespec="seconds")}))

    def test_an_unclaimed_directory_message_expires_instead_of_reaching_new_sessions(self):
        message = self.path_message("Stale brief")
        self.assertIn(message, self.hook("claude-0006"))
        self.backdate(message, 25)
        self.assertEqual(self.hook("later-session-0010"), "")
        status = json.loads(self.run_tool("--json", "status", message))
        self.assertEqual(status["state"], "expired")
        claimed = self.claim(message, "claude-0006")
        self.assertNotEqual(claimed.returncode, 0)
        self.assertIn("expired", claimed.stderr)
        self.assertEqual(list((self.data / "queue").glob(f"p-*/new/{message}.json")), [])

    def test_an_expired_invitation_stops_reaching_new_sessions_and_the_pair_still_connects(self):
        pair = json.loads(self.run_tool("partner", "claude", str(self.worktree), "Partner brief",
                                       "--session", "codex-main-0001"))
        invitation = next((self.data / "queue").glob("p-*/new/*.json")).stem
        self.backdate(invitation, 25)
        self.assertNotIn("Partner brief", self.hook("new-claude-0011", "SessionStart", "claude"))
        recipient = {**self.env, "CLAUDE_CODE_SESSION_ID": "claude-0006"}
        connected = json.loads(self.run_tool("partner", "connect", pair["id"], env=recipient))
        self.assertEqual((connected["status"], connected["partner"]["id"]),
                         ("connected", "claude-0006"))


class HookSetupTests(Machine):
    def test_check_rejects_native_tool_hooks_with_narrow_matchers(self):
        for host, path in (
            ("codex", self.codex / "hooks.json"),
            ("claude", self.claude / "settings.json"),
        ):
            with self.subTest(host=host):
                self.run_tool("configure", host)
                config = json.loads(path.read_text())
                for event in ("PreToolUse", "PostToolUse"):
                    config["hooks"][event][0]["matcher"] = "Bash"
                path.write_text(json.dumps(config))
                result = subprocess.run(
                    [*TOOL_CMD, "--json", "configure", host, "--check"], env=self.env,
                    capture_output=True, text=True, timeout=30, check=False,
                )
                self.assertEqual(result.returncode, 1, result.stdout)
                status = json.loads(result.stdout)
                self.assertEqual(status["missing"], ["PreToolUse", "PostToolUse"])

                config["hooks"]["PreToolUse"][0]["matcher"] = "*"
                config["hooks"]["PostToolUse"][0]["matcher"] = ""
                path.write_text(json.dumps(config))
                restored = json.loads(self.run_tool("--json", "configure", host, "--check"))
                self.assertTrue(restored["installed"])

    def test_codex_check_distinguishes_registration_from_trust(self):
        self.run_tool("configure", "codex")
        result = json.loads(self.run_tool("--json", "configure", "codex", "--check"))
        self.assertTrue(result["installed"])
        self.assertEqual(result["trust"], "unchecked")
        output = self.run_tool("configure", "codex", "--check")
        self.assertIn("codex: registered", output)
        self.assertIn("/hooks", output)

    def test_configuration_preserves_settings_and_runs_both_hook_commands(self):
        settings = self.claude / "settings.json"
        original = {"permissions": {"allow": []}, "hooks": {"PostToolUse": [
            {"matcher": "Edit", "hooks": [{"type": "command", "command": "true"}]}]}}
        settings.write_text(json.dumps(original))
        for host, path, session in (("codex", self.codex / "hooks.json", "codex-main-0001"),
                                    ("claude", settings, "claude-0006")):
            with self.subTest(host=host):
                preview = json.loads(self.run_tool("configure", host, "--dry-run"))
                self.assertIn("SessionStart", preview["hooks"])
                if host == "codex":
                    self.assertFalse(path.exists())
                else:
                    self.assertEqual(json.loads(path.read_text()), original)
                self.run_tool("configure", host)
                first = path.read_bytes()
                self.run_tool("configure", host)
                self.assertEqual(path.read_bytes(), first)
                config = json.loads(first)
                command = config["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
                self.run_tool("send", session, "configured delivery")
                payload = json.dumps({"session_id": session, "cwd": str(self.worktree),
                                      "hook_event_name": "UserPromptSubmit"})
                delivered = subprocess.run(command, shell=True, input=payload, env=self.env,
                                           text=True, capture_output=True, timeout=30, check=False)
                self.assertEqual(delivered.returncode, 0, delivered.stderr)
                self.assertIn("configured delivery", json.loads(delivered.stdout)[
                    "hookSpecificOutput"]["additionalContext"])
                self.run_tool("configure", host, "--remove")
                remaining = json.loads(path.read_text())
                self.assertEqual(remaining, original if host == "claude" else {"hooks": {}})

    def test_invalid_configuration_is_not_overwritten(self):
        path = self.codex / "hooks.json"
        for content in ("bad json", '[]', '{"hooks": {"PostToolUse": null}}'):
            with self.subTest(content=content):
                path.write_text(content)
                result = subprocess.run([*TOOL_CMD, "configure", "codex"],
                                        env=self.env, capture_output=True, text=True, timeout=30,
                                        check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(path.read_text(), content)


class AgyHostTests(Machine):
    def _write_agy_db(self, rows):
        self.agy.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.agy / "conversation_summaries.db")
        db.execute(
            "create table conversation_summaries ("
            "conversation_id text primary key, title text, preview text, "
            "last_modified_time text, workspace_uris text, status text, "
            "parent_conversation_id text, agent_name text, not_fully_idle int, killed int)"
        )
        for row in rows:
            db.execute(
                "insert into conversation_summaries values (?,?,?,?,?,?,?,?,?,?)",
                row,
            )
        db.commit()
        db.close()

    def test_agy_alias_filter_and_direct_cross_host_queue(self):
        self._write_agy_db([
            ('agy-remote-0001', 'Research note', '', str(self.now),
             json.dumps([self.repo.as_uri()]), 'CASCADE_RUN_STATUS_IDLE', '', '', 0, 0),
        ])
        rows = json.loads(self.run_tool('--json', 'who', str(self.repo), '--host', 'antigravity',
                                        '--match', 'RESEARCH'))['sessions']
        self.assertEqual([row['id'] for row in rows], ['agy-remote-0001'])
        result = json.loads(self.run_tool('--json', 'send', 'agy-remote-0001', 'check this',
                                          '--session', 'codex-main-0001'))
        self.assertEqual(result['to'], ['agy-remote-0001'])
        received = json.loads(self.run_tool('--json', 'inbox', '--session', 'agy-remote-0001'))
        self.assertEqual(received[0]['text'], 'check this')
        reply = json.loads(self.run_tool('--json', 'claim', received[0]['id'], 'received',
                                         '--session', 'agy-remote-0001'))
        self.assertEqual(reply['reply']['to'], 'codex-main-0001')
        inbox = json.loads(self.run_tool('--json', 'inbox', '--session', 'codex-main-0001'))
        self.assertEqual(inbox[0]['text'], 'received')
        claude = json.loads(self.run_tool('--json', 'send', 'claude-0006', 'review',
                                          '--session', 'agy-remote-0001'))
        self.assertEqual(claude['to'], ['claude-0006'])
        claude_inbox = json.loads(self.run_tool('--json', 'inbox', '--session', 'claude-0006'))
        self.assertEqual(claude_inbox[0]['text'], 'review')

    def test_exact_id_shared_by_hosts_is_ambiguous(self):
        self._write_agy_db([
            ('codex-main-0001', 'Other host', '', str(self.now),
             json.dumps([self.repo.as_uri()]), 'CASCADE_RUN_STATUS_IDLE', '', '', 0, 0),
        ])
        result = subprocess.run([*TOOL_CMD, 'send', 'codex-main-0001', 'hello',
                                 '--session', 'claude-0006'], env=self.env, capture_output=True,
                                text=True, timeout=30, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('matches 2 sessions', result.stderr)

    def test_agy_databases_support_uri_special_characters(self):
        self.agy = self.root / 'agy # percent%'
        self.env['AGY_HOME'] = str(self.agy)
        self._write_agy_db([
            ('agy-special-0001', 'Special', '', str(self.now),
             json.dumps([self.repo.as_uri()]), 'CASCADE_RUN_STATUS_IDLE', '', '', 0, 0),
        ])
        directory = self.agy / 'conversations'
        directory.mkdir()
        connection = sqlite3.connect(directory / 'agy-special-0001.db')
        try:
            connection.execute('create table steps (step_type int, step_payload blob)')
            payload = b'replace_file_content' + json.dumps({'TargetFile': str(self.repo / 'a.txt')}).encode()
            connection.execute('insert into steps values (?, ?)', (132, payload))
            connection.commit()
        finally:
            connection.close()
        rows = {row['id']: row for row in json.loads(self.run_tool('--json', 'list'))}
        self.assertEqual(rows['agy-special-0001']['edited'], [str(self.repo / 'a.txt')])

    def test_agy_hooks_preserve_unowned_handlers_across_installations(self):
        from unittest.mock import patch

        import agent_sessions
        self.agy_config.mkdir(parents=True)
        path = self.agy_config / 'hooks.json'
        original = {'agent-sessions': {'extra': {'custom': True},
            'SessionStart': [{'type': 'command', 'command': 'other-start'}],
            'PreToolUse': [{'matcher': 'Read', 'hooks': [{'type': 'command', 'command': 'other-tool'}]}]}}
        path.write_text(json.dumps(original))
        old_py = str(self.root / 'old-venv' / 'python3')
        new_py = str(self.root / 'new-venv' / 'python3')
        with patch.dict(os.environ, self.env, clear=True):
            with patch('agent_sessions.hooks.sys.executable', old_py):
                agent_sessions.configure_hooks('agy')
            with patch('agent_sessions.hooks.sys.executable', new_py):
                agent_sessions.configure_hooks('agy')
                installed = json.loads(path.read_text())
                agent_sessions.configure_hooks('agy')
                self.assertEqual(json.loads(path.read_text()), installed)
            with patch('agent_sessions.hooks.sys.executable', old_py):
                agent_sessions.configure_hooks('agy', remove=True)
                self.assertEqual(json.loads(path.read_text()), installed)
            with patch('agent_sessions.hooks.sys.executable', new_py):
                agent_sessions.configure_hooks('agy', remove=True)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_discovers_agy_sessions_and_edited_files(self):
        now_iso = time.strftime("%Y-%m-%d %H:%M:%S+00:00", time.gmtime(self.now))
        old_iso = time.strftime("%Y-%m-%d %H:%M:%S+00:00", time.gmtime(self.now - 7 * 86400))
        self._write_agy_db([
            ("agy-main-0001", "Audit repo", "preview", now_iso,
             json.dumps([f"file://{self.repo}"]), "CASCADE_RUN_STATUS_RUNNING",
             "", "auditor", 0, 0),
            ("agy-sub-0002", "", "Subagent task", str(self.now),
             json.dumps([f"file://{self.worktree}"]), "CASCADE_RUN_STATUS_IDLE",
             "agy-main-0001", "worker", 0, 0),
            ("agy-killed-0003", "Dead", "", now_iso,
             json.dumps([f"file://{self.repo}"]), "CASCADE_RUN_STATUS_IDLE",
             "", "", 0, 1),
            ("agy-old-0004", "Old", "", old_iso,
             json.dumps([f"file://{self.repo}"]), "CASCADE_RUN_STATUS_IDLE",
             "", "", 0, 0),
        ])
        tdir = self.agy / "brain" / "agy-main-0001" / ".system_generated" / "logs"
        tdir.mkdir(parents=True)
        (tdir / "transcript.jsonl").write_text(json.dumps({
            "tool_calls": [
                {"name": "write_to_file", "args": {"TargetFile": str(self.repo / "a.txt")}}
            ]
        }) + "\n")
        conv_dir = self.agy / "conversations"
        conv_dir.mkdir(parents=True)
        cdb = sqlite3.connect(conv_dir / "agy-sub-0002.db")
        cdb.execute("create table steps (idx int primary key, step_type int, step_payload blob)")
        payload = (b'\x08\x84\x01replace_file_content'
                   + json.dumps({"TargetFile": str(self.worktree / "a.txt")}).encode())
        cdb.execute("insert into steps values (1, 132, ?)", (payload,))
        cdb.commit()
        cdb.close()

        found = {s["id"]: s for s in json.loads(self.run_tool("--json", "list"))}
        self.assertIn("agy-main-0001", found)
        self.assertIn("agy-sub-0002", found)
        self.assertNotIn("agy-killed-0003", found)
        self.assertNotIn("agy-old-0004", found)
        main = found["agy-main-0001"]
        sub = found["agy-sub-0002"]
        self.assertEqual((main["host"], main["status"], main["title"], main["edited"]),
                         ("agy", "running", "Audit repo", [str(self.repo / "a.txt")]))
        self.assertEqual((sub["host"], sub["status"], sub["parent"], sub["role"], sub["edited"]),
                         ("agy", "idle", "agy-main-0001", "subagent",
                          [str(self.worktree / "a.txt")]))
        peers = {s["id"]: s["overlap"]
                 for s in json.loads(self.run_tool("--json", "who", str(self.repo)))["sessions"]}
        self.assertEqual(peers["agy-main-0001"], ["a.txt"])
        self.assertEqual(peers["agy-sub-0002"], ["a.txt"])

    def test_configure_agy_hooks_preserves_other_groups_and_removes_cleanly(self):
        self.agy_config.mkdir(parents=True)
        hooks_file = self.agy_config / "hooks.json"
        existing = {
            "secure-agent": {
                "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "true"}]}]
            }
        }
        hooks_file.write_text(json.dumps(existing))
        preview = json.loads(self.run_tool("configure", "antigravity", "--dry-run"))
        self.assertIn("secure-agent", preview)
        self.assertIn("agent-sessions", preview)
        self.assertEqual(json.loads(hooks_file.read_text()), existing)

        self.run_tool("configure", "agy")
        installed = json.loads(hooks_file.read_text())
        self.assertEqual(installed["secure-agent"], existing["secure-agent"])
        group = installed["agent-sessions"]
        self.assertIsInstance(group["SessionStart"], list)
        self.assertEqual(group["SessionStart"][0]["type"], "command")
        self.assertEqual(group["PreInvocation"][0]["type"], "command")
        self.assertEqual(group["PreToolUse"][0]["matcher"], "*")
        self.assertEqual(group["PostToolUse"][0]["matcher"], "*")

        self.run_tool("configure", "agy", "--remove")
        self.assertEqual(json.loads(hooks_file.read_text()), existing)

    def test_agy_hook_events_and_message_delivery(self):
        self._write_agy_db([
            ("agy-worker-0001", "Worker", "", str(self.now),
             json.dumps([f"file://{self.worktree}"]), "CASCADE_RUN_STATUS_IDLE",
             "", "", 0, 0),
        ])
        self.run_tool("send", "agy-worker-0001", "check security", "--session", "codex-main-0001")
        pre_tool = json.loads(self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({
                "conversationId": "agy-worker-0001",
                "hookEventName": "PreToolUse",
                "workspacePaths": [str(self.worktree)],
            }),
        ))
        self.assertEqual(pre_tool, {"decision": "allow"})
        post_tool = json.loads(self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({
                "conversationId": "agy-worker-0001",
                "hookEventName": "PostToolUse",
                "workspacePaths": [str(self.worktree)],
            }),
        ))
        self.assertEqual(post_tool, {})
        subagent = json.loads(self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({
                "conversationId": "agy-worker-0001",
                "hookEventName": "PreInvocation",
                "workspacePaths": [str(self.worktree)],
                "agent_id": "sub-1",
            }),
        ))
        self.assertEqual(subagent, {})
        delivered = json.loads(self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({
                "conversationId": "agy-worker-0001",
                "hookEventName": "PreInvocation",
                "workspacePaths": [str(self.worktree)],
            }),
        ))
        msg = delivered["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("check security", msg)
        empty = json.loads(self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({
                "conversationId": "agy-worker-0001",
                "hookEventName": "PreInvocation",
                "workspacePaths": [str(self.worktree)],
            }),
        ))
        self.assertEqual(empty, {})

    def test_agy_partner_invitation_and_connect(self):
        pair = json.loads(self.run_tool("partner", "antigravity", str(self.worktree),
                                        "Audit worktree", "--session", "codex-main-0001"))
        self.assertEqual(pair["partner"]["host"], "agy")
        self.assertEqual(pair["status"], "waiting")
        self._write_agy_db([
            ("agy-new-0009", "Partner", "", str(self.now),
             json.dumps([f"file://{self.worktree}"]), "CASCADE_RUN_STATUS_IDLE",
             "", "", 0, 0),
        ])
        started = json.loads(self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({
                "conversationId": "agy-new-0009",
                "hookEventName": "SessionStart",
                "workspacePaths": [str(self.worktree)],
            }),
        ))
        self.assertIn(pair["id"], started["injectSteps"][0]["systemMessage"]["systemMessage"])
        agy_env = {**self.env, "ANTIGRAVITY_CONVERSATION_ID": "agy-new-0009"}
        connected = json.loads(self.run_tool("partner", "connect", pair["id"], env=agy_env))
        self.assertEqual(connected["status"], "connected")
        self.assertEqual(connected["partner"]["id"], "agy-new-0009")

    def test_agy_environment_session_id_resolution(self):
        self._write_agy_db([
            ("agy-env-0010", "Env test", "", str(self.now),
             json.dumps([f"file://{self.worktree}"]), "CASCADE_RUN_STATUS_IDLE",
             "", "", 0, 0),
        ])
        self.run_tool("send", "agy-env-0010", "hello agy", "--session", "codex-main-0001")
        # Hermetic fake ps exercising _nearer_host's base == 'agy' branch regardless of parent shell
        fake_bin = self.root / "fake-ps-agy"
        fake_bin.mkdir()
        fake_ps = fake_bin / "ps"
        fake_ps.write_text("#!/bin/sh\necho '1 agy'\n")
        fake_ps.chmod(0o755)
        env = {**self.env, "PATH": str(fake_bin) + os.pathsep + os.environ.get("PATH", ""),
               "CODEX_THREAD_ID": "codex-main-0001",
               "ANTIGRAVITY_CONVERSATION_ID": "agy-env-0010"}
        inbox = json.loads(self.run_tool("--json", "inbox", "--keep", env=env))
        self.assertEqual([m["text"] for m in inbox], ["hello agy"])

        # Fallback to ANTIGRAVITY_AGENT=1 when ps reports no known host ancestor
        fake_ps.write_text("#!/bin/sh\necho '1 zsh'\n")
        env_fallback = {**env, "ANTIGRAVITY_AGENT": "1"}
        inbox2 = json.loads(self.run_tool("--json", "inbox", env=env_fallback))
        self.assertEqual([m["text"] for m in inbox2], ["hello agy"])

    def test_agy_skips_invalid_conversation_ids_from_db(self):
        self._write_agy_db([
            ("../escape", "Bad row", "", str(self.now),
             json.dumps([f"file://{self.worktree}"]), "CASCADE_RUN_STATUS_IDLE",
             "", "", 0, 0),
            ("agy-good-0011", "Good row", "", str(self.now),
             json.dumps([f"file://{self.worktree}"]), "CASCADE_RUN_STATUS_IDLE",
             "", "", 0, 0),
        ])
        listed = json.loads(self.run_tool("--json", "list"))
        ids = [s["id"] for s in listed]
        self.assertIn("agy-good-0011", ids)
        self.assertNotIn("../escape", ids)

    def test_agy_hook_malformed_json_with_env_fails_closed_exit_zero(self):
        env = {**self.env, "ANTIGRAVITY_CONVERSATION_ID": "agy-badjson-0001",
               "AGENT_SESSIONS_PROFILE_ID": "prof-test-0001"}
        proc = subprocess.run([*TOOL_CMD, "hook"], input="{not-json",
                              env=env, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0)
        body = json.loads(proc.stdout)
        self.assertEqual(body["terminationBehavior"], "terminate")
        self.assertIn("agent-sessions hook:", proc.stderr)

    def test_agy_pre_tool_use_without_session_id_returns_allow(self):
        out = json.loads(self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({"hookEventName": "PreToolUse"}),
        ))
        self.assertEqual(out, {"decision": "allow"})

    def test_agy_discovers_session_with_empty_workspace_uris_via_hook_state_and_connects(self):
        (self.worktree / ".agents").mkdir(exist_ok=True)
        (self.worktree / ".agents/settings.json").write_text("{}\n")
        (self.worktree / ".agents/mcp_config.json").write_text('{"mcpServers": {}}\n')
        profile = json.loads(self.run_tool(
            "profile", "create", "agy", str(self.worktree), "worker"
        ))
        pair = json.loads(self.run_tool(
            "partner", "agy", str(self.worktree), "Work brief",
            "--profile", profile["id"], "--session", "codex-main-0001",
        ))
        # Antigravity CLI often leaves workspace_uris empty on prompt-interactive launches.
        self._write_agy_db([
            ("agy-empty-uri-1", "Register Partner Session", "", str(self.now),
             "", "CASCADE_RUN_STATUS_IDLE", "", "", 0, 0),
            ("agy-unprofiled-empty-2", "Unprofiled Session", "", str(self.now),
             "", "CASCADE_RUN_STATUS_IDLE", "", "", 0, 0),
        ])
        self.assertEqual(json.loads(self.run_tool("--json", "list", "--host", "agy")), [])

        # Profiled SessionStart hook with file:// workspace URI binds and records cwd.
        start_env = {**self.env, "AGENT_SESSIONS_PROFILE_ID": profile["id"]}
        self.run_tool(
            "hook", "--host", "agy", env=start_env,
            stdin=json.dumps({
                "conversationId": "agy-empty-uri-1",
                "hookEventName": "SessionStart",
                "workspacePaths": [self.worktree.as_uri()],
            }),
        )
        # Unprofiled SessionStart hook records cwd in state.
        self.run_tool(
            "hook", "--host", "agy",
            stdin=json.dumps({
                "conversationId": "agy-unprofiled-empty-2",
                "hookEventName": "SessionStart",
                "workspacePaths": [str(self.repo)],
            }),
        )
        for workspace_fields in ({}, {"cwd": "relative"}, {"workspacePaths": ["relative"]}):
            with self.subTest(workspace_fields=workspace_fields):
                subprocess.run(
                    [*TOOL_CMD, "hook", "--host", "agy"], cwd=self.worktree, env=self.env,
                    input=json.dumps({
                        "conversationId": "agy-unprofiled-empty-2",
                        "hookEventName": "PostToolUse",
                        **workspace_fields,
                    }),
                    capture_output=True, text=True, timeout=30, check=True,
                )
                state = self.data / "state" / "agy-unprofiled-empty-2.json"
                self.assertEqual(json.loads(state.read_text())["cwd"], str(self.repo))

        found = {s["id"]: s for s in json.loads(self.run_tool("--json", "list", "--host", "agy"))}
        self.assertEqual(set(found), {"agy-empty-uri-1", "agy-unprofiled-empty-2"})
        self.assertEqual(found["agy-empty-uri-1"]["cwd"], str(self.worktree))
        self.assertEqual(found["agy-unprofiled-empty-2"]["cwd"], str(self.repo))

        connected = json.loads(self.run_tool(
            "partner", "connect", pair["id"],
            env={**self.env, "ANTIGRAVITY_CONVERSATION_ID": "agy-empty-uri-1"},
        ))
        self.assertEqual(connected["status"], "connected")
        self.assertEqual(connected["partner"]["id"], "agy-empty-uri-1")


class OpenCodeHostTests(Machine):
    """OpenCode 2.x keeps sessions in session_v2 and transcripts in session_message."""

    def opencode_db(self, sessions, messages=(), path=None):
        path = path if path is not None else self.opencode / "opencode.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        db.execute("create table if not exists session_v2 (id text primary key, project_id text "
                   "not null, parent_id text, slug text not null, directory text not null, "
                   "title text, version text not null, time_created integer not null, "
                   "time_updated integer not null, time_archived integer, time_busy integer, "
                   "time_idle integer)")
        db.execute("create table if not exists session_message (id text primary key, session_id "
                   "text not null, type text not null, seq integer not null, time_created "
                   "integer not null, time_updated integer not null, data text not null)")
        for row in sessions:
            values = {"parent": None, "title": None, "created": self.now, "updated": self.now,
                      "archived": None, "busy": None, "idle": None, **row}
            db.execute("insert into session_v2 values (?,?,?,?,?,?,?,?,?,?,?,?)", (
                values["id"], "project", values["parent"], "slug", str(values["cwd"]),
                values["title"], "2.3.2", int(values["created"] * 1000),
                int(values["updated"] * 1000), values["archived"], values["busy"], values["idle"]))
        for seq, (session_id, tools) in enumerate(messages):
            data = {"content": [{"type": "tool", "name": name,
                                 "state": {"status": "completed", "input": arguments}}
                                for name, arguments in tools]}
            db.execute("insert into session_message values (?,?,?,?,?,?,?)", (
                f"msg_{seq}", session_id, "assistant", seq, seq, seq, json.dumps(data)))
        db.commit()
        db.close()

    def opencode_hook(self, session_id, event="UserPromptSubmit", env=None):
        output = self.run_tool("hook", "--host", "opencode", env=env, stdin=json.dumps(
            {"session_id": session_id, "hook_event_name": event}))
        if not output.strip():
            return ""
        return json.loads(output)["hookSpecificOutput"]["additionalContext"]

    def test_discovers_opencode_sessions_status_and_edited_files(self):
        self.opencode_db([
            {"id": "ses_main0001", "cwd": self.repo, "title": "Fix the parser\nmore",
             "busy": 20, "idle": 10},
            {"id": "ses_child0002", "cwd": self.worktree, "parent": "ses_main0001",
             "busy": 10, "idle": 20},
            {"id": "ses_archived0003", "cwd": self.repo, "archived": 1},
            {"id": "ses_old0004", "cwd": self.repo, "updated": self.now - 7 * 86400},
        ], [
            ("ses_main0001", [("edit", {"path": str(self.repo / "a.txt")})]),
            ("ses_main0001", [("write", {"filePath": "b.txt", "content": "x"}),
                              ("read", {"path": str(self.repo / "c.txt")})]),
            ("ses_main0001", [("patch", {"patchText": "*** Begin Patch\n*** Update File: "
                                                      f"{self.repo / 'a.txt'}\n@@\n"}),]),
            ("ses_child0002", [("edit", {"path": str(self.worktree / "a.txt")})]),
        ])
        found = {s["id"]: s for s in json.loads(self.run_tool("--json", "list", "--host",
                                                              "opencode"))}
        self.assertEqual(set(found), {"ses_main0001", "ses_child0002"})
        main, child = found["ses_main0001"], found["ses_child0002"]
        self.assertEqual((main["host"], main["status"], main["title"], main["edited"]),
                         ("opencode", "running", "Fix the parser",
                          [str(self.repo / "b.txt"), str(self.repo / "a.txt")]))
        self.assertEqual((child["status"], child["parent"], child["role"], child["edited"]),
                         ("idle", "ses_main0001", "subagent", [str(self.worktree / "a.txt")]))
        peers = {s["id"]: s["overlap"]
                 for s in json.loads(self.run_tool("--json", "who", str(self.repo)))["sessions"]}
        self.assertEqual(peers["ses_main0001"], ["a.txt"])

    def test_opencode_edit_history_combines_ordered_parts_with_inline_content(self):
        session_id = "ses_mixed0001"
        self.opencode_db([{"id": session_id, "cwd": self.repo}], [
            (session_id, [("write", {"path": "earlier.txt"})]),
            (session_id, [("edit", {"path": "inline.txt"})]),
            (session_id, []),
            (session_id, [("write", {"path": "later.txt"})]),
        ])
        with closing(sqlite3.connect(self.opencode / "opencode.db")) as db, db:
            db.execute("create table session_part (message_id text not null, session_id text "
                       "not null, ordinal integer not null, type text not null, call_id text, "
                       "time_created integer not null, time_updated integer not null, "
                       "data text not null, primary key (message_id, ordinal))")
            for message, ordinal, name, path in [
                ("msg_1", 3, "edit", "second.txt"),
                ("msg_1", 1, "edit", "first.txt"),
                ("msg_1", 2, "read", "ignore.txt"),
                ("msg_2", 0, "write", "normalized.txt"),
            ]:
                data = {"type": "tool", "name": name, "state": {
                    "status": "completed", "input": {"path": path}}}
                db.execute("insert into session_part values (?,?,?,?,?,?,?,?)", (
                    message, session_id, ordinal, "tool", None, 0, 0, json.dumps(data)))
            db.execute("update session_message set data = '{}' where id = 'msg_2'")
        found = json.loads(self.run_tool("--json", "list", "--host", "opencode"))
        self.assertEqual(found[0]["edited"], [str(self.repo / name) for name in (
            "earlier.txt", "first.txt", "second.txt", "inline.txt", "normalized.txt", "later.txt")])

    def test_opencode_patch_move_destination_counts_for_overlap(self):
        patch_text = ("*** Begin Patch\n*** Update File: old.txt\n*** Move to: a.txt\n"
                      "@@\n-old\n+new\n*** End Patch\n")
        self.opencode_db([{"id": "ses_move0001", "cwd": self.repo}], [
            ("ses_move0001", [("patch", {"patchText": patch_text})]),
        ])
        peers = {s["id"]: s for s in
                 json.loads(self.run_tool("--json", "who", str(self.repo)))["sessions"]}
        self.assertEqual(peers["ses_move0001"]["edited"],
                         [str(self.repo / "old.txt"), str(self.repo / "a.txt")])
        self.assertEqual(peers["ses_move0001"]["overlap"], ["a.txt"])

    def test_opencode_custom_database_is_used_for_discovery_and_hook_metadata(self):
        self.opencode_db([{"id": "ses_default0001", "cwd": self.repo}])
        parent, child = "ses_custom0001", "ses_custom0002"
        self.opencode_db([
            {"id": parent, "cwd": self.worktree, "created": self.now - 60},
            {"id": child, "cwd": self.worktree, "parent": parent},
        ], path=self.opencode / "custom" / "sessions.db")
        for override in ("custom/sessions.db", str(self.opencode / "custom" / "sessions.db")):
            with self.subTest(override=override):
                found = json.loads(self.run_tool("--json", "list", "--host", "opencode",
                                                env={**self.env, "OPENCODE_DB": override}))
                self.assertEqual({s["id"] for s in found}, {parent, child})
        env = {**self.env, "OPENCODE_DB": "custom/sessions.db"}
        self.run_tool("send", child, "leave for the child inbox", "--session", "codex-main-0001",
                      env=env)
        self.assertEqual(self.opencode_hook(child, env=env), "")
        self.assertIn("leave for the child inbox",
                      self.opencode_hook(child, env=self.env))
        found = self.run_tool("--json", "list", "--host", "opencode",
                              env={**self.env, "OPENCODE_DB": ":memory:"})
        self.assertEqual(json.loads(found), [])

    def test_opencode_hook_delivers_messages_once_and_skips_child_sessions(self):
        self.opencode_db([
            {"id": "ses_worker0001", "cwd": self.worktree, "created": self.now - 60},
            {"id": "ses_child0002", "cwd": self.worktree, "parent": "ses_worker0001"},
        ])
        self.run_tool("send", "ses_worker0001", "check security", "--session", "codex-main-0001")
        self.assertEqual(self.opencode_hook("ses_child0002"), "")
        self.assertEqual(self.opencode_hook("ses_worker0001", "PreToolUse"), "")
        delivered = self.opencode_hook("ses_worker0001")
        self.assertIn("check security", delivered)
        self.assertIn("claude-0006", delivered)
        self.assertNotIn("check security", self.opencode_hook("ses_worker0001", "PostToolUse"))

    def test_opencode_partner_invitation_reaches_a_new_session_and_connects(self):
        self.opencode_db([{"id": "ses_before0001", "cwd": self.worktree,
                           "created": self.now - 3600}])
        pair = json.loads(self.run_tool("partner", "opencode", str(self.worktree),
                                        "Audit worktree", "--session", "codex-main-0001"))
        self.assertEqual((pair["partner"]["host"], pair["status"]), ("opencode", "waiting"))
        self.opencode_db([{"id": "ses_after0002", "cwd": self.worktree,
                           "created": time.time() + 1}])
        self.assertNotIn(pair["id"], self.opencode_hook("ses_before0001"))
        self.assertIn(pair["id"], self.opencode_hook("ses_after0002"))
        connected = json.loads(self.run_tool("partner", "connect", pair["id"], env={
            **self.env, "OPENCODE_SESSION_ID": "ses_after0002"}))
        self.assertEqual((connected["status"], connected["partner"]["id"]),
                         ("connected", "ses_after0002"))

    def test_opencode_partner_preserves_variant_on_resume(self):
        variants = {"quiet": {"reasoningEffort": "none", "thinkingBudget": 0},
                    "deep": {"reasoningEffort": "high"}}
        config = {"default_agent": "editor", "provider": {
            "example": {"models": {"coder": {"variants": variants}}}}}
        (self.worktree / "opencode.json").write_text(json.dumps(config))
        profile = json.loads(self.run_tool("profile", "create", "opencode",
                                           str(self.worktree), "editor"))
        caller = "codex-main-0001"
        pair = json.loads(self.run_tool("partner", "opencode", str(self.worktree),
                                       "Review files", "--profile", profile["id"],
                                       "--model", "example/coder", "--variant", "quiet",
                                       "--session", caller))
        preview = json.loads(self.run_tool("profile", "launch", profile["id"],
                                           "--pair", pair["id"], "--dry-run"))
        self.assertEqual(preview["selection"]["thinkingBudget"], 0)
        self.assertEqual(preview["selection"]["reasoningEffort"], "none")
        session = "ses_review0001"
        self.opencode_db([{"id": session, "cwd": self.worktree, "created": time.time() + 1}])
        self.opencode_hook(session, env={**self.env, **preview["environment"]})
        self.run_tool("partner", "connect", pair["id"], session, "--session", caller)
        resume = json.loads(self.run_tool("partner", "resume", pair["id"], "--session", caller,
                                          "--print", "Continue", "--dry-run"))
        self.assertEqual(resume["selection"], preview["selection"])
        self.assertEqual(resume["argv"], preview["argv"][:-2] + ["--session", session,
                                                                 "--", "Continue"])
        self.assertIn("--variant", resume["argv"])
        self.assertEqual(resume["argv"][resume["argv"].index("--variant") + 1], "quiet")

    def test_opencode_environment_session_id_wins_inside_another_host(self):
        self.opencode_db([{"id": "ses_env0001", "cwd": self.worktree}])
        self.run_tool("send", "ses_env0001", "hello opencode", "--session", "codex-main-0001")
        fake_bin = self.root / "fake-ps-opencode"
        fake_bin.mkdir()
        (fake_bin / "ps").write_text("#!/bin/sh\necho '1 opencode'\n")
        (fake_bin / "ps").chmod(0o755)
        env = {**self.env, "PATH": str(fake_bin) + os.pathsep + os.environ.get("PATH", ""),
               "CODEX_THREAD_ID": "codex-main-0001", "OPENCODE_SESSION_ID": "ses_env0001"}
        inbox = json.loads(self.run_tool("--json", "inbox", env=env))
        self.assertEqual([m["text"] for m in inbox], ["hello opencode"])

    def test_configure_opencode_writes_reviewable_plugin_and_removes_only_its_own(self):
        plugin = self.opencode_config / "plugins" / "agent-sessions.ts"
        preview = json.loads(self.run_tool("configure", "opencode", "--dry-run"))
        self.assertEqual(preview["plugin"], str(plugin.resolve()))
        self.assertEqual(preview["command"][-3:], ["hook", "--host", "opencode"])
        self.assertIn(json.dumps(preview["command"]), preview["source"])
        self.assertFalse(self.opencode_config.exists())
        self.assertIn("opencode reload", self.run_tool("configure", "opencode"))
        self.assertEqual(plugin.read_text(), preview["source"])
        self.run_tool("configure", "opencode")
        self.assertEqual(sorted(p.name for p in plugin.parent.glob("*.ts")), ["agent-sessions.ts"])
        self.run_tool("configure", "opencode", "--remove")
        self.assertFalse(plugin.exists())
        plugin.write_text("export default {}\n")
        refused = subprocess.run([*TOOL_CMD, "configure", "opencode"],
                                 env=self.env, capture_output=True, text=True, timeout=30,
                                 check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("refusing to replace", refused.stderr)
        self.assertEqual(plugin.read_text(), "export default {}\n")


class PiHostTests(Machine):
    """pi keeps one JSONL file per session: a header line, then tree entries."""

    def pi_session(self, session_id, cwd, records=(), created=None, age=0):
        created = self.now - 60 if created is None else created
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(created)) + ".000Z"
        folder = self.pi_agent / "sessions" / ("--" + str(cwd).strip("/").replace("/", "-") + "--")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{stamp.replace(':', '-').replace('.', '-')}_{session_id}.jsonl"
        header = {"type": "session", "version": 3, "id": session_id, "timestamp": stamp,
                  "cwd": str(cwd)}
        path.write_text("".join(json.dumps(r) + "\n" for r in [header, *records]))
        os.utime(path, (self.now - age, self.now - age))
        return path

    @staticmethod
    def message(role, content, **extra):
        return {"type": "message", "id": "e1", "parentId": None,
                "timestamp": "2026-12-01T00:00:00.000Z",
                "message": {"role": role, "content": content, **extra}}

    def tool_calls(self, *calls, stop="toolUse"):
        return self.message("assistant", [
            {"type": "toolCall", "id": f"call_{n}", "name": name, "arguments": arguments}
            for n, (name, arguments) in enumerate(calls)], stopReason=stop)

    def pi_hook(self, session_id, cwd, event="UserPromptSubmit", env=None, **extra):
        output = self.run_tool("hook", "--host", "pi", env=env, stdin=json.dumps(
            {"session_id": session_id, "cwd": str(cwd), "hook_event_name": event, **extra}))
        if not output.strip():
            return ""
        return json.loads(output)["hookSpecificOutput"]["additionalContext"]

    def test_discovers_pi_sessions_title_status_and_edited_files(self):
        self.pi_session("pi-main-0001", self.repo, [
            self.message("user", [{"type": "text", "text": "Fix the parser\nmore"}]),
            {"type": "session_info", "id": "e2", "parentId": "e1", "name": "Parser fix"},
            self.tool_calls(("write", {"path": str(self.repo / "b.txt"), "content": "x"}),
                            ("read", {"path": str(self.repo / "c.txt")})),
            self.message("toolResult", [{"type": "text", "text": "ok"}]),
            self.tool_calls(("edit", {"path": "a.txt", "edits": []})),
        ])
        self.pi_session("pi-worker-0002", self.worktree, [
            self.message("user", "Review the worktree"),
            self.message("assistant", [{"type": "text", "text": "done"}], stopReason="stop"),
        ])
        self.pi_session("pi-old-0003", self.repo, age=7 * 86400)
        broken = self.pi_session("pi-broken-0004", self.repo)
        broken.write_text(json.dumps({"type": "message", "id": "pi-broken-0004"}) + "\n")
        found = {s["id"]: s for s in json.loads(self.run_tool("--json", "list", "--host", "pi"))}
        self.assertEqual(set(found), {"pi-main-0001", "pi-worker-0002"})
        main, worker = found["pi-main-0001"], found["pi-worker-0002"]
        self.assertEqual((main["host"], main["status"], main["title"], main["edited"]),
                         ("pi", "running", "Parser fix",
                          [str(self.repo / "b.txt"), str(self.repo / "a.txt")]))
        self.assertEqual((worker["status"], worker["title"], worker["edited"]),
                         ("idle", "Review the worktree", []))
        peers = {s["id"]: s["overlap"]
                 for s in json.loads(self.run_tool("--json", "who", str(self.repo)))["sessions"]}
        self.assertEqual(peers["pi-main-0001"], ["a.txt"])
        moved = self.root / "pi-sessions-elsewhere"
        moved.mkdir()
        found = self.run_tool("--json", "list", "--host", "pi",
                              env={**self.env, "PI_CODING_AGENT_SESSION_DIR": str(moved)})
        self.assertEqual(json.loads(found), [])

    def test_pi_hook_delivers_messages_once_with_peer_context(self):
        self.pi_session("pi-worker-0001", self.worktree)
        self.run_tool("send", "pi-worker-0001", "check security", "--session", "codex-main-0001")
        self.assertEqual(self.pi_hook("pi-worker-0001", self.worktree, "PreToolUse"), "")
        delivered = self.pi_hook("pi-worker-0001", self.worktree)
        self.assertIn("check security", delivered)
        self.assertIn("claude-0006", delivered)
        self.assertNotIn("check security",
                         self.pi_hook("pi-worker-0001", self.worktree, "PostToolUse"))

    def test_pi_partner_invitation_reaches_only_a_newer_session_and_connects(self):
        self.pi_session("pi-before-0001", self.worktree, created=self.now - 3600)
        pair = json.loads(self.run_tool("partner", "pi", str(self.worktree), "Audit worktree",
                                        "--session", "codex-main-0001"))
        self.assertEqual((pair["partner"]["host"], pair["status"]), ("pi", "waiting"))
        self.assertNotIn(pair["id"], self.pi_hook("pi-before-0001", self.worktree))
        # pi writes a new session file after the first reply, so SessionStart records the start.
        self.assertIn(pair["id"], self.pi_hook("pi-after-0002", self.worktree, "SessionStart",
                                               source="startup"))
        self.pi_session("pi-after-0002", self.worktree, created=time.time())
        connected = json.loads(self.run_tool("partner", "connect", pair["id"], env={
            **self.env, "PI_SESSION_ID": "pi-after-0002"}))
        self.assertEqual((connected["status"], connected["partner"]["id"]),
                         ("connected", "pi-after-0002"))

    def test_pi_environment_session_id_wins_inside_another_host(self):
        self.pi_session("pi-env-0001", self.worktree)
        self.run_tool("send", "pi-env-0001", "hello pi", "--session", "codex-main-0001")
        fake_bin = self.root / "fake-ps-pi"
        fake_bin.mkdir()
        (fake_bin / "ps").write_text("#!/bin/sh\necho '1 pi'\n")
        (fake_bin / "ps").chmod(0o755)
        env = {**self.env, "PATH": str(fake_bin) + os.pathsep + os.environ.get("PATH", ""),
               "CODEX_THREAD_ID": "codex-main-0001", "PI_SESSION_ID": "pi-env-0001"}
        inbox = json.loads(self.run_tool("--json", "inbox", env=env))
        self.assertEqual([m["text"] for m in inbox], ["hello pi"])

    def test_configure_pi_writes_extension_checks_it_and_removes_only_its_own(self):
        extension = self.pi_agent / "extensions" / "agent-sessions.ts"
        preview = json.loads(self.run_tool("configure", "pi", "--dry-run"))
        self.assertEqual(preview["extension"], str(extension.resolve()))
        self.assertEqual(preview["command"][-3:], ["hook", "--host", "pi"])
        self.assertIn(json.dumps(preview["command"]), preview["source"])
        self.assertFalse(self.pi_agent.exists())
        self.assertIn("/reload", self.run_tool("configure", "pi"))
        self.assertEqual(extension.read_text(), preview["source"])
        status = json.loads(self.run_tool("--json", "configure", "pi", "--check"))
        self.assertEqual((status["installed"], status["missing"]), (True, []))
        self.assertEqual(sorted(status["events"]),
                         ["PostToolUse", "PreToolUse", "SessionStart", "UserPromptSubmit"])
        self.run_tool("configure", "pi", "--remove")
        self.assertFalse(extension.exists())
        extension.write_text("export default function () {}\n")
        refused = subprocess.run([*TOOL_CMD, "configure", "pi"], env=self.env,
                                 capture_output=True, text=True, timeout=30, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("refusing to replace", refused.stderr)
        self.assertEqual(extension.read_text(), "export default function () {}\n")


class HardeningRegressionTests(Machine):
    def test_claude_whitespace_prompt_and_non_dict_jsonl_records_do_not_crash(self):
        project = self.claude / "projects" / "-whitespace"
        project.mkdir(parents=True)
        (project / "claude-ws-0001.jsonl").write_text("\n".join([
            "null",
            "[]",
            json.dumps({"type": "user", "cwd": str(self.worktree), "message": {"content": "hi"}}),
            json.dumps({"type": "last-prompt", "lastPrompt": "   \n  "}),
            json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Edit", "input": "not-a-dict"}]}}),
        ]) + "\n")
        found = {s["id"]: s for s in json.loads(self.run_tool("--json", "list", "--host", "claude"))}
        self.assertEqual(found["claude-ws-0001"]["title"], "")

    def test_codex_database_supports_uri_special_characters(self):
        special = self.root / "codex # percent%"
        special.mkdir()
        rollout = special / "codex-special-0001.jsonl"
        rollout.write_text("123\n" + json.dumps({"payload": "bad"}) + "\n")
        db = sqlite3.connect(special / "state_1.sqlite")
        try:
            db.execute("create table threads (id text primary key, rollout_path text, "
                       "updated_at int, source text, cwd text, archived int)")
            db.execute("insert into threads values (?,?,?,?,?,?)",
                       ("codex-special-0001", str(rollout), int(self.now), "cli", str(self.repo), 0))
            db.commit()
        finally:
            db.close()
        env = {**self.env, "CODEX_HOME": str(special)}
        found = json.loads(self.run_tool("--json", "list", "--host", "codex", env=env))
        self.assertEqual([s["id"] for s in found], ["codex-special-0001"])

    def test_claim_replies_to_long_session_ids_over_64_chars(self):
        long_sender = "session-" + ("a" * 80)
        sent = json.loads(self.run_tool("--json", "send", "claude-0006", "long id task",
                                        "--session", long_sender))
        claimed = json.loads(self.run_tool("--json", "claim", sent["message"]["id"], "done",
                                           "--session", "claude-0006"))
        self.assertIsNotNone(claimed["reply"])
        self.assertEqual(claimed["reply"]["to"], long_sender)
        replies = json.loads(self.run_tool("--json", "inbox", "--session", long_sender))
        self.assertEqual([m["text"] for m in replies], ["done"])

    def test_send_to_session_id_matching_dir_name_does_not_claim_path_delivery(self):
        clash = self.root / "claude-0006"
        clash.mkdir()
        out = subprocess.run([*TOOL_CMD, "send", "claude-0006", "direct only",
                              "--session", "codex-main-0001"], cwd=self.root, env=self.env,
                             capture_output=True, text=True, timeout=30, check=True).stdout
        self.assertNotIn("any session that starts under", out)

    def test_agy_discovers_both_cli_and_ide_default_homes(self):
        fake_home = self.root / "fake-home"
        for subdir, cid, title in (
            (".gemini/antigravity-cli", "agy-cli-0001", "CLI task"),
            (".gemini/antigravity", "agy-app-0002", "App task"),
            (".gemini/antigravity-ide", "agy-ide-0003", "IDE task"),
        ):
            target = fake_home / subdir
            target.mkdir(parents=True)
            with closing(sqlite3.connect(target / "conversation_summaries.db")) as db:
                db.execute(
                    "create table conversation_summaries ("
                    "conversation_id text primary key, title text, preview text, "
                    "last_modified_time text, workspace_uris text, status text, "
                    "parent_conversation_id text, agent_name text, not_fully_idle int, killed int)"
                )
                db.execute(
                    "insert into conversation_summaries values (?,?,?,?,?,?,?,?,?,?)",
                    (cid, title, "", str(self.now), json.dumps([self.repo.as_uri()]),
                     "CASCADE_RUN_STATUS_IDLE", "", "", 0, 0),
                )
                db.commit()
        env = {k: v for k, v in self.env.items() if k not in ("AGY_HOME", "ANTIGRAVITY_APP_DATA_DIR")}
        env["HOME"] = str(fake_home)
        found = {s["id"]: s for s in json.loads(self.run_tool("--json", "list", "--host", "agy", env=env))}
        self.assertEqual(set(found), {"agy-cli-0001", "agy-app-0002", "agy-ide-0003"})

    def test_configure_check_and_all_hosts(self):
        before = subprocess.run(
            [*TOOL_CMD, "--json", "configure", "all", "--check"],
            env=self.env, capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(before.returncode, 1)
        items = json.loads(before.stdout)
        self.assertEqual([item["host"] for item in items],
                         ["codex", "claude", "agy", "opencode", "pi"])
        self.assertTrue(all(not item["installed"] for item in items))

        self.run_tool("configure", "all")
        after = json.loads(self.run_tool("--json", "configure", "all", "--check"))
        self.assertTrue(all(item["installed"] for item in after))

        # Disabling the agy hook group or Claude's disableAllHooks must report not installed.
        agy_hooks = self.agy_config / "hooks.json"
        agy_cfg = json.loads(agy_hooks.read_text())
        agy_cfg["agent-sessions"]["enabled"] = False
        agy_hooks.write_text(json.dumps(agy_cfg))
        agy_disabled = subprocess.run(
            [*TOOL_CMD, "--json", "configure", "agy", "--check"],
            env=self.env, capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(agy_disabled.returncode, 1)
        self.assertIn("disabled", json.loads(agy_disabled.stdout)["error"])

        claude_settings = self.claude / "settings.json"
        claude_cfg = json.loads(claude_settings.read_text())
        claude_cfg["disableAllHooks"] = True
        claude_settings.write_text(json.dumps(claude_cfg))
        claude_disabled = subprocess.run(
            [*TOOL_CMD, "--json", "configure", "claude", "--check"],
            env=self.env, capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(claude_disabled.returncode, 1)
        self.assertIn("disableAllHooks", json.loads(claude_disabled.stdout)["error"])

        self.run_tool("configure", "all", "--remove")
        removed = subprocess.run(
            [*TOOL_CMD, "--json", "configure", "all", "--check"],
            env=self.env, capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(removed.returncode, 1)

    def test_case_insensitive_path_queue_who_and_partner_connect(self):
        case_repo = self.root / "CaseRepo"
        case_repo.mkdir()
        lower_repo = self.root / "caserepo"
        if not lower_repo.exists():
            self.skipTest("case-sensitive filesystem")
        git("init", cwd=case_repo)
        (case_repo / "file.txt").write_text("hello\n")
        git("add", "file.txt", cwd=case_repo)
        git("commit", "-m", "init", cwd=case_repo)

        project = self.claude / "projects" / "-caserepo"
        project.mkdir(parents=True)
        (project / "claude-case-0001.jsonl").write_text(json.dumps({
            "type": "user", "cwd": str(case_repo), "message": {"content": "hi"},
        }) + "\n")

        # Path message sent to lowercase path must be delivered when hook reports canonical case.
        self.run_tool("send", str(lower_repo), "case message", "--session", "codex-main-0001")
        delivered = json.loads(self.run_tool(
            "hook", "--host", "claude",
            stdin=json.dumps({
                "session_id": "claude-case-0001",
                "cwd": str(case_repo),
                "hook_event_name": "PostToolUse",
            }),
        ))
        context = delivered["hookSpecificOutput"]["additionalContext"]
        self.assertIn("case message", context)
        self.assertIn(sys.executable, context)

        # who with lowercase path must find session in CaseRepo.
        who_res = json.loads(self.run_tool("--json", "who", str(lower_repo)))
        self.assertEqual([s["id"] for s in who_res["sessions"]], ["claude-case-0001"])

        # Partner created with lowercase path must connect to session discovered in CaseRepo.
        pair = json.loads(self.run_tool(
            "partner", "claude", str(lower_repo), "Case brief",
            "--session", "codex-main-0001",
        ))
        self.assertEqual(pair["partner"]["cwd"], str(case_repo))
        connected = json.loads(self.run_tool(
            "partner", "connect", pair["id"],
            env={**self.env, "CLAUDE_CODE_SESSION_ID": "claude-case-0001"},
        ))
        self.assertEqual(connected["status"], "connected")

    def test_inbox_uses_environment_host_for_invitations_when_session_not_in_found(self):
        self.thread("claude-unflushed-0001", self.repo, "Same ID in Codex", "vscode", [])
        with closing(sqlite3.connect(self.codex / "state_5.sqlite")) as db:
            db.execute("insert into threads values (?,?,?,?,?,?,?,?,?,?,?)", self.rows[-1])
            db.commit()
        pair = json.loads(self.run_tool(
            "partner", "claude", str(self.worktree), "Brand new session brief",
            "--session", "codex-main-0001",
        ))
        # Record session start via hook without creating a Claude project JSONL yet.
        self.run_tool(
            "hook", "--host", "claude",
            stdin=json.dumps({
                "session_id": "claude-unflushed-0001",
                "cwd": str(self.repo),
                "hook_event_name": "SessionStart",
                "source": "startup",
            }),
        )
        env = {**self.env, "CLAUDE_CODE_SESSION_ID": "claude-unflushed-0001"}
        proc = subprocess.run(
            [*TOOL_CMD, "--json", "inbox"],
            cwd=str(self.worktree), env=env, capture_output=True, text=True, timeout=30, check=True,
        )
        messages = json.loads(proc.stdout)
        self.assertTrue(any(m.get("pair_id") == pair["id"] for m in messages))

    def test_inbox_uses_the_discovered_workspace_for_the_environment_host(self):
        self.thread("claude-0006", self.repo, "Newer Codex session with the same ID",
                    "vscode", [], age=-10)
        with closing(sqlite3.connect(self.codex / "state_5.sqlite")) as db:
            db.execute("insert into threads values (?,?,?,?,?,?,?,?,?,?,?)", self.rows[-1])
            db.commit()
        self.run_tool("send", str(self.repo), "For the Codex checkout")
        self.run_tool("send", str(self.worktree), "For the Claude checkout")
        output = subprocess.run(
            [*TOOL_CMD, "--json", "inbox"], cwd=self.repo,
            env={**self.env, "CLAUDE_CODE_SESSION_ID": "claude-0006"},
            capture_output=True, text=True, timeout=30, check=True,
        )
        self.assertEqual([item["text"] for item in json.loads(output.stdout)],
                         ["For the Claude checkout"])


if __name__ == "__main__":
    unittest.main()
