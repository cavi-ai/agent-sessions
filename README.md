# Agent Sessions

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Local coordination for Codex and Claude Code. Find the sessions working in your
repository, send a task to a peer, and claim it before starting work. Either host
can send, receive and reply inside its native conversation.

Use it when one session implements a change and another reviews it, when several
workers share a checkout, or when a worker needs to resume with the same native
configuration.

**Alpha.** Requires macOS or Linux. Discovery reads recent host records; a listed
session is not necessarily a running process.

## What it does

| Workflow | Capability |
| --- | --- |
| Find peers | List recent sessions, their branches and checkouts, and overlapping edited files. |
| Exchange work | Send to one session or leave a brief for sessions under a directory. |
| Claim a task | Reserve a message for one worker and return an acknowledgment to its sender. |
| Keep partners | Attach existing sessions or prepare new partners; keep several relationships per caller. |
| Resume workers | Pin native configuration files and check them during profile launch and resume. |

Messages use a local filesystem queue. Sending waits for the recipient's next
supported hook or explicit `inbox` call; it does not start or interrupt a turn.

## Install

Requires Python 3.9+, Git and [uv](https://docs.astral.sh/uv/). Install Codex,
Claude Code, or both separately.

```sh
uv tool install git+https://github.com/cavi-ai/agent-sessions.git
agent-sessions --help
```

For a virtual environment or source checkout, see
[Installation](docs/agent-sessions/source/pages/introduction/installation.md).
To receive messages through native hooks, configure the hosts you use:

```sh
agent-sessions configure codex
agent-sessions configure claude
```

Codex requires review and trust in `/hooks` or Settings → Hooks. Load the updated
configuration before relying on delivery. Use `--dry-run` to preview changes;
[Hook setup](docs/agent-sessions/source/pages/guides/hooks.md) covers installation
and removal. Manual `inbox` calls work without hooks.

## First exchange

Run these commands inside your native sessions. Both hosts must run as the same
operating-system user and use the same message directory.

**1. Find a recipient and send a brief.** In either session, inspect your repository
and replace `RECIPIENT_ID` with the other session's ID:

```sh
agent-sessions who .
agent-sessions send RECIPIENT_ID 'Review the parser; report edge cases before changing files'
```

**2. Receive and claim.** In the other session, read the queue. Replace `MESSAGE_ID`
with the message ID shown by `inbox`:

```sh
agent-sessions inbox
agent-sessions claim MESSAGE_ID 'ready, reviewing the parser'
```

**3. Read the acknowledgment.** Back in the sending session:

```sh
agent-sessions inbox
agent-sessions status MESSAGE_ID
```

The status identifies the claimant. Reading alone does not reserve a task; only
one session can claim it. The recipient can send its own brief back using the
original sender's ID. The [two-way quickstart](docs/agent-sessions/source/pages/introduction/quickstart.md)
walks through both directions and explicit session selection.

To try the CLI without native hosts, run the
[isolated two-way example](examples/README.md). It uses synthetic session records
and a temporary queue, checks both claims and replies, and removes its data on exit.

## Partners and worker profiles

[Partners](docs/agent-sessions/source/pages/guides/partners.md) retain connections
between native sessions. Attach an existing worker with `partner attach SESSION_ID`,
or prepare a new partner through the host-specific creation workflow.

[Profiles](docs/agent-sessions/source/pages/guides/profiles.md) pin configuration
files and provide guarded launch and resume commands. They check the supplied
files and launch context; they do not attest the host's tool catalog.

For agent-led coordination, provide [SKILL.md](SKILL.md). It describes the CLI
workflow and the native Codex tools used to create and follow up with a partner.

## Documentation

- **Start:** [Overview](docs/agent-sessions/source/pages/introduction/overview.md), [Installation](docs/agent-sessions/source/pages/introduction/installation.md), [Quickstart](docs/agent-sessions/source/pages/introduction/quickstart.md)
- **Coordinate:** [Messaging and claims](docs/agent-sessions/source/pages/guides/messaging.md), [Hooks](docs/agent-sessions/source/pages/guides/hooks.md), [Partners](docs/agent-sessions/source/pages/guides/partners.md), [Profiles](docs/agent-sessions/source/pages/guides/profiles.md)
- **Reference:** [Commands](docs/agent-sessions/source/pages/reference/cli.md), [Configuration and storage](docs/agent-sessions/source/pages/reference/configuration.md)
- **Operate:** [Troubleshooting](docs/agent-sessions/source/pages/guides/troubleshooting.md), [Security model](docs/agent-sessions/source/pages/security/model.md), [Version and support](docs/agent-sessions/source/pages/release/version-and-support.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, checks and documentation
builds. Use synthetic host records and messages in examples and bug reports.

## Security

Messages and profiles operate within one trusted operating-system account. Stored
messages are plaintext, and peer messages do not authorize work or account access.
Host hooks may pass message contents to their models. See the
[security model](docs/agent-sessions/source/pages/security/model.md); report
vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
