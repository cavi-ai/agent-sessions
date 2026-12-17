# CLI reference

```text
agent-sessions [--minutes N] [--json] COMMAND
```

Global options precede the command. `--minutes` changes the discovery window
(default 30); `--json` selects machine-readable output where available. Profile
and partner operations already print structured results.

For exact positional arguments and options, use `agent-sessions COMMAND --help`.

## Discovery

| Command | Purpose |
| --- | --- |
| `list [--host HOST] [--match TEXT]` | List recent sessions, newest first |
| `list --reviews` | Include Codex approval-review threads |
| `who [PATH] [--host HOST] [--match TEXT]` | Show sessions in a repository, including linked worktrees. PATH defaults to `.` |

`--host` selects `codex`, `claude`, `agy`, `antigravity`, `opencode` or `pi`. `--match` is a
case-insensitive literal search over IDs, titles, branches and checkout paths.
The display includes full IDs. `SAME WORKTREE` means the same checkout. Overlapping paths compare uncommitted
files and recorded edits; they do not establish file ownership or a live process.

```sh
agent-sessions --json --minutes 120 who /path/to/project
```

## Messaging

| Command | Purpose |
| --- | --- |
| `send TO 'text' [--session ID]` | Queue a message for a discovered session ID or existing directory |
| `inbox [--session ID]` | Receive messages for a session |
| `inbox --keep [--session ID]` | Preview without marking received |
| `claim MESSAGE_ID ['reply'] [--session ID]` | Reserve a message; reply defaults to `ready` |
| `status MESSAGE_ID` | Report pending, received or claimed state and its receivers or holder |

A session ID prefix must be unambiguous and at least six characters. Receiving
is not claiming. Replies reference their original message and need no claim.
See [Messaging and claims](../guides/messaging.md).

## Hook configuration

| Command | Purpose |
| --- | --- |
| `configure codex` | Merge this installation's handlers into Codex settings |
| `configure claude` | Merge this installation's handlers into Claude settings |
| `configure agy` | Merge Agent Sessions handlers into the named Antigravity hook group (`antigravity` alias accepted) |
| `configure opencode` | Write the Agent Sessions plugin to the OpenCode global plugins directory |
| `configure pi` | Write the Agent Sessions extension to the pi global extensions directory |
| `configure all` | Install, preview, check, or remove hooks across all five supported hosts |
| `configure HOST --check` | Report whether Agent Sessions hooks are registered without modifying files (exits 1 if missing or disabled) |
| `configure HOST --dry-run` | Print the merged settings without writing |
| `configure HOST --remove` | Remove this installation’s matching handlers while preserving other entries |
| `hook [--host codex\|claude\|agy\|antigravity\|opencode\|pi]` | Read one native hook payload as JSON on stdin |

`hook` is a host entry point. It uses `session_id` (`thread_id` or `conversationId`),
`cwd` (or `workspacePaths`) and `hook_event_name` (`hookEventName`); native
transcript and subagent fields help route delivery. Configured commands supply
the host explicitly. Profile mismatches fail closed: Codex and Claude exit 2,
while Antigravity emits a structured deny/terminate payload on exit 0. Ordinary
message-hook errors report a diagnostic and return 0.

See [Hook setup](../guides/hooks.md).

## Partners

| Command | Purpose |
| --- | --- |
| `partner claude PATH 'brief'` | Queue an invitation for a later Claude session |
| `partner agy PATH 'brief'` | Queue an invitation for a later Antigravity session (`antigravity` alias accepted) |
| `partner opencode PATH 'brief'` | Queue an invitation for a later OpenCode session |
| `partner pi PATH 'brief'` | Queue an invitation for a later pi session |
| `partner codex PATH 'brief' --project-id ID` | Save a native app creation request |
| `partner HOST PATH 'brief' --profile PROFILE_ID` | Prepare a guarded profile launch |
| `partner connect PAIR_ID [SESSION_ID] [--host-id local]` | Connect a discovered native endpoint; session defaults to the caller |
| `partner attach SESSION_ID [--profile PROFILE_ID]` | Record an existing worker |
| `partner show PAIR_ID` | Inspect a saved pair and its request or launch state |
| `partner resume PAIR_ID [--dry-run] [--print PROMPT] [--headless] [--output-format FMT]` | Resume the connected partner with its pinned profile (`--print`/`--headless` for `agy`, `codex` and `claude`; `--output-format` for `agy`) |
| `partner run PAIR_ID [--prompt-file FILE] [--timeout SECONDS] [--no-mcp] [--local-provider] [--complete] [--archive] [--metrics]` | Own one Codex turn with direct profile and capability checks. Optionally complete and archive it |
| `partner complete PAIR_ID [--session ID] [--stop]` | Complete a connected assignment. `--stop` targets a confirmed done Claude background job |

Creation, connection, attachment and resume accept `--session ID` to identify the
caller explicitly. `partner resume` requires a connected, profiled partner.
Ordinary native chat resume remains the host's operation.

See [Partner sessions](../guides/partners.md).

## Profiles

| Command | Purpose |
| --- | --- |
| `profile create HOST PATH NAME [--file RELATIVE_PATH]` | Pin required native files and any extra relative files |
| `profile show PROFILE_ID` | Validate and inspect a saved profile |
| `profile launch PROFILE_ID [--pair PAIR_ID] [--dry-run] [--print PROMPT] [--headless] [--output-format FMT]` | Start a native host through the guarded launcher (`--print`/`--headless` for `agy`, `codex` and `claude`, excluding `--pair`; `--output-format` for `agy`) |
| `profile launch PROFILE_ID --resume SESSION_ID [--dry-run] [--print PROMPT] [--headless] [--output-format FMT]` | Resume a bound native session |
| `profile login TARGET [--status] [--provider NAME]` | Run the host's native sign-in for a profile, or check it with `--status` (`--provider` for pi) |
| `profile doctor [TARGET ...] [--probe] [--timeout SECONDS]` | Show each profile's starting context, inherited context and estimated size without a model call; `--probe` adds one headless turn with host-reported tools and usage |
| `profile test TARGET ... [--prompt TEXT] [--timeout SECONDS] [--provider NAME]` | Check sign-in and measure one headless turn per profile (`agy`, `codex` and `claude`) |

`TARGET` is a saved profile ID or a template name; a template runs from
`$AGENT_SESSIONS_DATA/baselines/NAME`. `profile doctor` without targets checks every
template. Use the global `--json` option for one record per target.

Repeat `--file` to pin multiple extra files. A real launch replaces the CLI process
with the native host. A dry run prints its command, working directory and profile
marker without starting it.

See [Worker profiles](../guides/profiles.md) for required files, credential handling
and the limits of profile checks.

## Templates

| Command | Purpose |
| --- | --- |
| `template list` | Show stock and user templates (`--json` for records) |
| `template show NAME` | Print one template, including its persona |
| `template set NAME [--host HOST] [--model MODEL] [--effort EFFORT] [--description TEXT] [--tools LIST] [--persona TEXT \| --persona-file FILE]` | Override fields in the user config; an empty value removes that override |
| `template reset NAME` | Remove the user override |
| `template apply NAME PATH [--force]` | Write the template's native files into PATH and pin them as a profile |

See [Role templates](../guides/templates.md).

`agent-sessions protocol` reports supported managed receipt contracts without starting a host.

## Resource control

`agent-sessions resource` returns compact JSON without scanning host transcripts
or receiving peer messages. Its subcommands are `protocol`, `request RESOURCE KEY
[--seconds N]`, `status TICKET`, `wait TICKET [--seconds N]`, `start TICKET --lease
TOKEN --fence N`, `cancel TICKET`, `finish TICKET --lease TOKEN --fence N --outcome
completed|failed|unresolved [--evidence SHA256]`, and `events [--after CURSOR]`.
`resource --session OWNER` retains a supervised recovery's logical identity.

The API is for resident resource adapters; separate short-lived shell invocations
are not a native lifecycle supervisor. Admission binds the parent PID and kernel
birth identity. Wait deadlines are 0.001–3600 seconds; the queue holds at most 256
pending tickets. A running operation is never expired to free its resource.
See [queued resources](../guides/resources.md) for lifecycle and recovery rules.

`request` accepts `--resumable`, `--payload-sha256 SHA256` and `--estimate-seconds N`;
its queue deadline can be up to 86400 seconds. `wait --keep` preserves a queued
ticket when its wait window ends. `events --lifecycle` includes deduplicated start
signals as well as terminal events. Status includes UTC timestamps, jobs/sessions
ahead, estimated wait, its basis and a next-check interval; unknown ETA is explicit.
