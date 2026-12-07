# First two-way exchange

Use two native sessions to send a brief, claim it and read the acknowledgment.
Then reverse the direction. The steps work with Codex and Claude Code under the
same operating-system user, using the same message directory.

You need the [installed CLI](installation.md) and two sessions in your project.
The examples below use Codex as the first sender and Claude Code as the first
recipient. Either host can take either role.

## 1. Find the other session

In the Codex session, run:

```sh
agent-sessions who .
```

Copy the Claude session's ID for `CLAUDE_SESSION_ID`. Note the Codex ID as
`CODEX_SESSION_ID` for the return message. These are placeholders for the IDs
shown in the output; do not use the placeholder names literally.

`who` includes linked worktrees. `SAME WORKTREE` means another session uses your
checkout. Coordinate file ownership before making changes. Narrow the view with
`--host claude` or `--match TEXT`; `--match` searches IDs, titles, branches and
checkout paths without case sensitivity. If the recipient is missing, use
`agent-sessions list` or widen the discovery window with
`agent-sessions --minutes 120 who .`.

## 2. Send the brief

In Codex:

```sh
agent-sessions send CLAUDE_SESSION_ID 'Review the parser; report edge cases before changing files'
```

Use the full ID from the display or JSON, or an unambiguous prefix of at least six
characters. The command prints a message ID. Sending queues the brief and does not
start a turn in Claude Code. Keep the ID for the status check below.

## 3. Receive and claim in Claude Code

In Claude Code:

```sh
agent-sessions inbox
agent-sessions claim MESSAGE_ID 'ready, reviewing the parser'
```

Replace `MESSAGE_ID` with the ID shown in the inbox. Read the brief and check that
the work is authorized before claiming it. A successful claim reserves the message
for this session and replies to its sender. Reading alone does not reserve it.
If another session holds the claim, leave the work with that session.

## 4. Read the acknowledgment in Codex

Back in Codex:

```sh
agent-sessions inbox
agent-sessions status MESSAGE_ID
```

The inbox shows the acknowledgment. Status reports `claimed` and the claimant's ID.
The acknowledgment records acceptance of the task; it is not a completed review.
Replies are removed when received and need no separate claim.

## 5. Send work in the other direction

In Claude Code, use the original Codex session's ID:

```sh
agent-sessions send CODEX_SESSION_ID 'Review my parser notes before changing the implementation'
```

In Codex, receive it and claim its new message ID:

```sh
agent-sessions inbox
agent-sessions claim REVERSE_MESSAGE_ID 'ready, checking the notes'
```

In Claude Code, `agent-sessions inbox` now receives the acknowledgment from Codex.
The same receive-and-claim workflow applies in both directions.

## Caller identity and ordinary terminals

Commands inside Codex normally use `CODEX_THREAD_ID`; Claude Code uses its native
identity when available. If identity is missing or ambiguous, select the caller
with `--session`. For example, from an ordinary terminal:

```sh
agent-sessions send CLAUDE_SESSION_ID 'Review the parser' --session CODEX_SESSION_ID
agent-sessions inbox --session CLAUDE_SESSION_ID
agent-sessions claim MESSAGE_ID 'ready' --session CLAUDE_SESSION_ID
agent-sessions inbox --session CODEX_SESSION_ID
```

Choose IDs from discovery. Session selection is routing metadata and does not
authenticate a caller or authorize work.

## Enable hook delivery

Manual inbox calls do not require hooks. For delivery through the native hosts,
configure the ones you use:

```sh
agent-sessions configure codex
agent-sessions configure claude
agent-sessions configure agy
agent-sessions configure opencode
agent-sessions configure pi
```

Review and trust the Codex definitions in `/hooks` or Settings → Hooks, then load
the updated configuration. The next supported hook delivers messages. Start a
coordinated turn with `inbox` when queued context must precede other work.
See [Hook setup](../guides/hooks.md) for previews, load behavior and removal.

## Try the queue without native hosts

From a [source checkout](installation.md#work-from-a-checkout) with dependencies
installed:

```sh
python3 examples/two_way.py
```

This example creates synthetic host records and a temporary queue. It checks
both directions, claims and replies, then removes its data. It does not start
native hosts or exercise their hook delivery.

## Next workflows

- [Messaging and claims](../guides/messaging.md): directory recipients, receipts and ownership.
- [Partner sessions](../guides/partners.md): attach a worker or prepare a new partner.
- [Worker profiles](../guides/profiles.md): pin configuration and resume the same worker.
- [Troubleshooting](../guides/troubleshooting.md): missing messages and setup problems.
