# Configuration

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `CODEX_HOME` | `~/.codex` | Codex session database, rollouts and hook settings |
| `CLAUDE_CONFIG_DIR` | `~/.claude` | Claude transcripts and hook settings |
| `AGY_HOME` | `~/.gemini/antigravity-cli` and `~/.gemini/antigravity` (or explicit `ANTIGRAVITY_APP_DATA_DIR`) | Antigravity CLI and IDE session databases and conversation records |
| `AGY_CONFIG_DIR` | `~/.gemini/config` | Antigravity hook configuration (`hooks.json`) |
| `XDG_DATA_HOME` | `~/.local/share` | OpenCode session database (`opencode/opencode.db`) |
| `OPENCODE_DB` | `opencode.db` | OpenCode database filename relative to its data directory, an absolute path, or `:memory:` for sessions Agent Sessions cannot discover |
| `OPENCODE_CONFIG_DIR` | `$XDG_CONFIG_HOME/opencode`, default `~/.config/opencode` | OpenCode global configuration and `plugins/` directory |
| `PI_CODING_AGENT_DIR` | `~/.pi/agent` | pi configuration, `extensions/` directory and default session storage |
| `PI_CODING_AGENT_SESSION_DIR` | `$PI_CODING_AGENT_DIR/sessions` | pi session files |
| `AGENT_SESSIONS_DATA` | `~/.local/share/agent-sessions` | Queues, receipts, claims, pairs, profiles, bindings and `templates.toml` template overrides |
| `CODEX_THREAD_ID` | Supplied by Codex | Native caller identity |
| `CLAUDE_CODE_SESSION_ID` | Supplied by Claude Code | Native caller identity |
| `CLAUDE_PID` | Supplied by Claude Code | Resolve caller identity when native hosts are nested |
| `ANTIGRAVITY_CONVERSATION_ID` | Supplied by Antigravity | Native caller identity |
| `ANTIGRAVITY_AGENT` | Supplied by Antigravity | Resolve caller identity when native hosts are nested |
| `OPENCODE_SESSION_ID` | Supplied by OpenCode shell commands | Native caller identity |
| `PI_SESSION_ID` | Supplied by pi `bash` tool commands | Native caller identity |
| `AGENT_SESSIONS_PROFILE_ID` | Set by the guarded launcher | Identify the pinned launch configuration |

All configured hosts must use the same message directory. Keep it outside source control.
Use native caller variables as supplied by the host; do not manufacture an ID from
a directory. Commands that accept `--session ID` allow an explicit selection.
The profile marker is launcher metadata, not an account credential.

## Discovery sources

| Source | What is read |
| --- | --- |
| Codex | `threads` in the highest-numbered `state_<n>.sqlite`, opened read-only, and the tail of each thread's rollout |
| Claude Code | `$CLAUDE_CONFIG_DIR/projects/*/<session>.jsonl`, active by modification time |
| Antigravity (`agy`) | `conversation_summaries.db` (read-only) under `$AGY_HOME`, `$ANTIGRAVITY_APP_DATA_DIR`, or default CLI (`~/.gemini/antigravity-cli`) and IDE (`~/.gemini/antigravity`) homes, plus transcripts or `step_type 132` conversation records for edited paths |
| OpenCode | `session_v2` in the OpenCode database (read-only), plus `edit`, `write` and `patch` tool calls in `session_message` and `session_part` for edited paths |
| pi | `$PI_CODING_AGENT_SESSION_DIR/*/*.jsonl`, active by modification time: the session header for ID and directory, the tail for name, latest prompt, turn state and `edit`/`write` tool calls |
| Git | Current checkout, common Git directory, branch and uncommitted paths |

Git discovery disables optional locks and filesystem-monitor hooks. Host database
and transcript formats are implementation details and may change. Activity is
inferred from records, not process liveness. Codex approval-review threads are
hidden unless requested with `list --reviews`.

## Native hook files

`configure codex` writes `$CODEX_HOME/hooks.json`. `configure claude` writes
`$CLAUDE_CONFIG_DIR/settings.json`. `configure agy` writes
`$AGY_CONFIG_DIR/hooks.json` (default `~/.gemini/config/hooks.json`) under the
`agent-sessions` group. Codex and Claude merge handlers for `SessionStart`,
`UserPromptSubmit`, `PreToolUse` and `PostToolUse`; Antigravity merges
`SessionStart`, `PreInvocation`, `PreToolUse` and `PostToolUse`, preserving
unrelated settings. `configure opencode` writes
`$OPENCODE_CONFIG_DIR/plugins/agent-sessions.ts` and `configure pi` writes
`$PI_CODING_AGENT_DIR/extensions/agent-sessions.ts`; both refuse to replace a
file they did not write.

Commands invoke the installation's Python interpreter with `-m agent_sessions` plus
the receiving host. Changing the installation path can leave obsolete handlers; see
[Hook setup](../guides/hooks.md) before moving or removing an install.

## Stored state

New message and state files use owner-only permissions. Contents are plaintext
and remain until removed by the user.

| Location under the data directory | Purpose |
| --- | --- |
| `queue/<key>/new/` | Messages waiting to be received or claimed |
| `queue/<key>/cur/` | Session messages already received and still claimable |
| `receipts/<message-id>/` | Per-session receipts for directory messages |
| `claimed/` | Claimed messages and received replies |
| `expired/` | Directory messages and invitations that went unclaimed for 24 hours |
| `pairs/` | Partner endpoints and pending creation or launch requests |
| `profiles/` | Pinned configuration identities and hashes |
| `bindings/` | Native session profile checks |
| `state/` | Session startup and peer-warning state; legacy delivery history |

Queue keys route messages to a session or directory. Use `inbox`, `claim` and
`status` instead of moving message files manually. A directory message remains
available to later sessions until claimed or until it expires 24 hours after it
was sent.

Earlier JSONL inboxes migrate on first receipt. Migration preserves legacy delivery
records and stops before publishing messages if a state file is unreadable. Do not
delete delivery or profile metadata while retaining work that depends on it.

See [Troubleshooting](../guides/troubleshooting.md) and the
[security model](../security/model.md).
