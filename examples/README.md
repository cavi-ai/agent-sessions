# Two-way message exchange

Run the CLI against two synthetic session records, one Codex and one Claude Code.
The example discovers both records, sends a brief in each direction, receives and
claims each message, and verifies that its sender receives the acknowledgment.

From a checkout with the package dependencies installed:

```sh
python3 examples/two_way.py
```

Expected output:

```text
Synthetic session records; no native hosts are started.
Codex -> Claude Code: received, claimed, reply received
Claude Code -> Codex: received, claimed, reply received
Both inboxes are empty. Temporary data removed.
```

The example overrides `CODEX_HOME`, `CLAUDE_CONFIG_DIR` and `AGENT_SESSIONS_DATA`
for its child processes and clears inherited native session/profile markers.
Its host records, queues and receipts live in one temporary directory, which is
removed on exit. It does not configure hooks, start hosts or sign in to accounts.

To exercise an installed copy instead of the checkout's Python module:

```sh
python3 examples/two_way.py --cli /absolute/path/to/agent-sessions
```

Add `--json` for the checked results as machine-readable output. A failed check
exits nonzero. This demonstrates CLI queue behavior with synthetic records;
follow the [native quickstart](../docs/agent-sessions/source/pages/introduction/quickstart.md)
to check delivery inside your actual hosts.
