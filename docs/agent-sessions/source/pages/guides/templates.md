# Role templates

A role template names a host, a model, a reasoning effort and a persona. Applying
it writes the matching native configuration into a worker directory and pins it
as a [worker profile](profiles.md). The persona becomes the worker's standing
system prompt, so each assignment carries only the task.

## Stock templates

| Template | Host | Model | Effort | Role |
| --- | --- | --- | --- | --- |
| `planner` | Claude Code | `opus` | `xhigh` | Plans a change before any code is written (read-only) |
| `advisor` | Claude Code | `fable` | `xhigh` | Reviews a plan, design or decision and recommends (read-only) |
| `coder` | Antigravity | `gemini-4-neon` | `high` | Implements a change, opens the pull request and starts its review |
| `reviewer` | Codex | `gpt-6.2-sol` | `xhigh` | Reviews a pull request, pushes bug fixes and comments `reviewed` |

```sh
agent-sessions template list
agent-sessions template show reviewer
```

`show` prints every field, including the persona text.

## Apply a template

```sh
agent-sessions template apply planner /path/to/worker
agent-sessions profile launch PROFILE_ID --print 'Plan the export command'
```

`apply` prints the pinned profile, the same record `profile create` returns. Use
its `id` with `profile launch`, `partner HOST PATH BRIEF --profile` or
`partner resume`. Applying the same template to the same directory again returns
the same profile ID.

| Host | Files written | Persona delivery |
| --- | --- | --- |
| Claude Code | `model` and `effortLevel` in `.claude/settings.local.json`; `.mcp.json` when missing; `.claude/persona.md` | `--append-system-prompt-file .claude/persona.md` |
| Codex | `.codex/config.toml` with `model`, `model_reasoning_effort` and `developer_instructions` | `-c developer_instructions=...` |
| Antigravity | `model` in `.agents/settings.json`; `.agents/mcp_config.json` when missing; `.agents/agents/NAME.md` | `--agent NAME`, the custom agent's body |

Existing keys in `.claude/settings.local.json` and `.agents/settings.json` are kept.
An existing `.mcp.json` or `.agents/mcp_config.json` is left as it is, so pin the
MCP servers a role needs there before applying. `.codex/config.toml`, the Claude
persona file and the Antigravity agent file belong to the template: when one
exists with different content, `apply` stops and names it. Pass `--force` to
replace those files.

An Antigravity custom agent receives only the tools its frontmatter lists, so
the template writes its `tools` there; the stock `coder` lists the file, search
and `run_command` tools. Grant MCP servers through `mcpServers` in the agent file
and `.agents/mcp_config.json`. Headless Antigravity runs use Auto
mode, so allow `command(agent-sessions)` under `permissions.allow` in the
worker's `.agents/settings.json` before the coder starts the reviewer.

Antigravity selects effort through the model ID, so the template writes
`MODEL-EFFORT`, such as `gemini-4-neon-high`. Leave `effort` empty to write the
model string as given. Codex's `developer_instructions` take the place of any
`developer_instructions` in the user's Codex configuration for that launch.

Each worker directory holds one template per host: `planner` and `advisor` both
write `.claude/settings.local.json`, so give them separate directories. A
`coder` and a `reviewer` can share a checkout because they use different hosts.

## Check and measure a role

```sh
agent-sessions profile doctor
agent-sessions profile test reviewer coder
```

Both commands accept template names and apply each template to its own baseline
directory, `$AGENT_SESSIONS_DATA/baselines/NAME`. `profile doctor` lists each
role's starting context and what it inherits from outside the template, without a
model call; `profile test` checks sign-in and runs one headless turn per role,
reporting its reply and token usage. See
[Sign in, test and measure a profile](profiles.md#sign-in-test-and-measure-a-profile).

## Change a template

```sh
agent-sessions template set coder --model gemini-4-neon --effort xhigh
agent-sessions template set reviewer --persona-file ./reviewer.md
agent-sessions template set tester --host codex --model gpt-6.2-sol --persona 'Run the tests.'
agent-sessions template reset coder
```

`set` writes `$AGENT_SESSIONS_DATA/templates.toml`. Its fields replace the stock
values field by field; a new name defines a new template, which needs at least
`host` and `model`. An empty value, such as `--effort ''`, removes that override.
`reset` deletes a template's override and returns the stock values. The stock
file ships with the package and does not change.

| Field | Values |
| --- | --- |
| `host` | `claude`, `codex`, `agy` (`antigravity` accepted) |
| `model` | The host's model name or alias, up to 200 characters |
| `effort` | `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, or empty |
| `tools` | Antigravity custom agent tools, comma-separated on the command line; other hosts use their native settings |
| `description` | Up to 500 characters |
| `persona` | System prompt text, up to 16,384 characters |

Templates already applied keep their pinned files. Apply again after a change;
the new files produce a new profile ID.

## Run a role headless

`profile launch PROFILE_ID --print 'PROMPT'` runs one non-interactive turn:
`codex exec` for Codex, `claude -p` for Claude Code and `agy --print` for
Antigravity. Output goes to the terminal, which lets one worker start another.
The stock `coder` persona uses this to hand its pull request to the `reviewer`:

```sh
agent-sessions template apply reviewer "$PWD"
agent-sessions profile launch PROFILE_ID --print 'Review pull request URL'
```

The reviewer analyzes the pull request read-only, fixes bugs it can demonstrate
on the pull request branch, then comments `reviewed` to mark the pull request
ready to merge.
