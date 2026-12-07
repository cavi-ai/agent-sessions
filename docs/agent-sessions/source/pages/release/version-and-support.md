# Version and support

This documentation covers Agent Sessions {{PRODUCT_VERSION}}.
The package version is declared in `pyproject.toml`. Source checkout pages may describe unreleased features. Use the matching release
artifact for a tagged release. The earlier `v0.3.0` tag does not include
OpenCode host support or the `src/agent_sessions` package layout. Releases
before `v0.5.0` do not include pi host support. Releases before `v0.5.1` keep
unclaimed directory messages and partner invitations until they are claimed.

## Requirements and compatibility

| Component | Support |
| --- | --- |
| Python | 3.9 or newer; 3.9 and 3.10 install `tomli` for TOML parsing |
| Operating system | macOS or Linux; POSIX file locking is required |
| Git | Installed and available on `PATH` for repository inspection |
| Codex and Claude Code | Installed separately. Discovery depends on their local record formats |
| Antigravity (`agy`) | Installed separately; discovers both CLI (`~/.gemini/antigravity-cli`) and IDE (`~/.gemini/antigravity`) record formats |
| OpenCode | Installed separately; discovers `opencode.db` sessions and installs a TypeScript plugin hook |
| pi | Installed separately; discovers JSONL session files and installs a global TypeScript extension |
| Codex app partner creation | Requires saved local projects and the native app tools |
| Worker profiles | Require supplied native configuration plus loaded, trusted hooks |

Missing hosts do not prevent using the other hosts. Discovery shows recent records
and cannot establish process liveness. Database, transcript and hook interfaces
can change with native host updates.

## Verification scope

The automated suite uses temporary Git repositories, queues and synthetic native
host records. It checks routing, claims, migration, launch arguments and profile
guards. Those tests do not prove that a user's host has loaded or trusted its hooks,
or that a profile describes the host's full tool catalog.

Verify setup with the [quickstart](../introduction/quickstart.md) and inspect the
native hook definitions before relying on automatic delivery or bound profiles.

## Getting help

For a bug report, include the CLI command, relevant host and Python versions, and
a minimal reproduction with synthetic data. Remove session titles, personal paths,
message contents and account information that are not needed to explain the issue.

Use [issues](https://github.com/cavi-ai/agent-sessions/issues) for ordinary
bugs. Report vulnerabilities privately through the
[security policy](https://github.com/cavi-ai/agent-sessions/src/branch/main/SECURITY.md).

## License

MIT. See [LICENSE](https://github.com/cavi-ai/agent-sessions/src/branch/main/LICENSE).
