"""Exercise the CLI with synthetic host records and an isolated temporary queue."""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SESSIONS = {"codex": "demo-codex-0001", "claude": "demo-claude-0002"}
HOST_MARKERS = ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID",
                "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_AGENT", "OPENCODE_SESSION_ID",
                "PI_SESSION_ID", "PI_SESSION_FILE", "AGENT_SESSIONS_PROFILE_ID")
HOST_ROOTS = ("AGY_HOME", "ANTIGRAVITY_APP_DATA_DIR", "AGY_CONFIG_DIR", "XDG_DATA_HOME",
              "XDG_CONFIG_HOME", "OPENCODE_DB", "OPENCODE_CONFIG_DIR", "PI_CODING_AGENT_DIR",
              "PI_CODING_AGENT_SESSION_DIR")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def fixture(root):
    project = root / "project"
    project.mkdir()
    codex = root / "codex"
    codex.mkdir()
    rollout = codex / "rollout.jsonl"
    rollout.write_text("", encoding="utf-8")
    with sqlite3.connect(codex / "state_5.sqlite") as database:
        database.execute("create table threads (id text, rollout_path text, updated_at int, "
                         "cwd text, title text, source text, archived int)")
        database.execute("insert into threads values (?, ?, ?, ?, ?, ?, 0)",
                         (SESSIONS["codex"], str(rollout), int(time.time()), str(project),
                          "Parser implementation", "cli"))
    claude = root / "claude"
    transcripts = claude / "projects" / "demo"
    transcripts.mkdir(parents=True)
    records = [{"type": "user", "cwd": str(project), "message": {"content": "Review the parser"}},
               {"type": "last-prompt", "lastPrompt": "Parser review"}]
    (transcripts / f"{SESSIONS['claude']}.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    home = root / "home"
    home.mkdir()
    environment = {**os.environ, "HOME": str(home), "CODEX_HOME": str(codex),
                   "CLAUDE_CONFIG_DIR": str(claude), "AGENT_SESSIONS_DATA": str(root / "messages")}
    for key in (*HOST_MARKERS, *HOST_ROOTS):
        environment.pop(key, None)
    return project, environment


def exchange(run, sender, recipient, brief, acknowledgment):
    sender_id, recipient_id = SESSIONS[sender], SESSIONS[recipient]
    sent = run("send", recipient_id, brief, "--session", sender_id)["message"]
    message_id = sent["id"]
    require(run("status", message_id)["state"] == "pending", "new message is not pending")
    received = run("inbox", "--session", recipient_id)
    require(any(item["id"] == message_id and item["text"] == brief and
                item["from_id"] == sender_id for item in received), "recipient did not receive the brief")
    require(run("status", message_id)["state"] == "received", "receipt did not retain the message")
    claimed = run("claim", message_id, acknowledgment, "--session", recipient_id)
    require(claimed["claimed"]["claimed_by"] == recipient_id, "wrong claimant")
    status = run("status", message_id)
    require(status["state"] == "claimed" and status["claimed_by"] == recipient_id,
            "claim status does not match the recipient")
    replies = run("inbox", "--session", sender_id)
    replied = any(item.get("re") == message_id and item["text"] == acknowledgment and
                  item["from_id"] == recipient_id for item in replies)
    require(replied, "sender did not receive the claim acknowledgment")
    return {"from": sender, "to": recipient, "state": status["state"], "reply_received": replied}


def demonstrate(cli=None):
    command = [str(Path(cli).resolve())] if cli else [sys.executable, "-m", "agent_sessions"]
    with tempfile.TemporaryDirectory(prefix="agent-sessions-example-") as folder:
        project, environment = fixture(Path(folder))
        if not cli:
            environment["PYTHONPATH"] = os.pathsep.join(
                filter(None, [str(ROOT / "src"), environment.get("PYTHONPATH")]))

        def run(*arguments):
            result = subprocess.run([*command, "--json", *arguments], cwd=project, env=environment,
                                    capture_output=True, text=True, timeout=30, check=False)
            require(result.returncode == 0, result.stderr.strip() or "CLI command failed")
            return json.loads(result.stdout)

        found = run("list")
        require({item["id"] for item in found} == set(SESSIONS.values()),
                "discovery did not find both fixtures")
        exchanges = [
            exchange(run, "codex", "claude", "Review the parser before editing", "ready, reviewing the parser"),
            exchange(run, "claude", "codex", "Review the parser notes", "ready, checking the notes"),
        ]
        empty = all(not run("inbox", "--session", session) for session in SESSIONS.values())
        require(empty, "a message was replayed or left unread")
        return {"synthetic": True, "hosts": sorted(item["host"] for item in found),
                "exchanges": exchanges, "inboxes_empty": empty}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", help="path to an installed agent-sessions command to exercise")
    parser.add_argument("--json", action="store_true", help="print the checked results as JSON")
    arguments = parser.parse_args()
    try:
        report = demonstrate(arguments.cli)
    except (OSError, RuntimeError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(f"two-way example: {error}", file=sys.stderr)
        return 1
    if arguments.json:
        print(json.dumps(report, indent=2))
    else:
        print("Synthetic session records; no native hosts are started.")
        labels = {"codex": "Codex", "claude": "Claude Code"}
        for item in report["exchanges"]:
            print(f"{labels[item['from']]} -> {labels[item['to']]}: received, claimed, reply received")
        print("Both inboxes are empty. Temporary data removed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
