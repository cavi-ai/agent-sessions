"""Sign in to a profile's host, inventory its starting context and measure its first turn."""

import json
import math
import os
import re
import signal
import subprocess
import time
from pathlib import Path

from . import hooks, partners, paths, profiles, templates

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    import tomli as tomllib

PROBE_PROMPT = 'Reply with the single word OK. Do not use tools.'
PROBE_HOSTS = ('claude', 'codex', 'agy')
AUTH = {
    'claude': (['claude', 'auth', 'status'], ['claude', 'auth', 'login']),
    'codex': (['codex', 'login', 'status'], ['codex', 'login']),
    'agy': (['agy', 'login', '--status'], ['agy', 'login']),
    'opencode': (['opencode', 'auth', 'list'], ['opencode', 'auth', 'login']),
    'pi': (['pi', 'auth', 'check', '--json', '--no-refresh', '--provider'],
           ['pi', 'auth', 'login']),
}
CREDENTIAL_ENV = re.compile(
    r'(?:^|_)(?:API_?KEY|ACCESS_KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIALS?)(?:_|$)', re.I)
STATUS_TIMEOUT = 60


def estimate(size):
    """About four bytes of English text or code per token."""
    return math.ceil(size / 4)


def resolve(target):
    """A saved profile id, or a template applied to its baseline directory."""
    if re.fullmatch(r'[a-f0-9]{64}', target):
        return profiles.load(paths.data_dir(), target)
    try:
        templates.get(target)
    except templates.TemplateError:
        raise ValueError(f'{target!r} is neither a profile id nor a template; see '
                         'agent-sessions template list') from None
    root = paths.private_dir(paths.data_dir() / 'baselines' / target)
    if not (root / '.git').exists():
        # Codex exec runs only inside a repository; an empty one adds no instructions.
        subprocess.run(['git', 'init', '-q', str(root)], check=True, capture_output=True,
                       timeout=paths.GIT_TIMEOUT)
    profile = templates.apply(target, root, force=True)
    paths.write_json(paths.data_dir() / 'profiles' / (profile['id'] + '.json'), profile)
    return profile


def _environment(profile, marker=None):
    return partners.launch_environment(profile, marker)


def _auth_command(profile, provider, index):
    host = profile['host']
    if provider is not None and host != 'pi':
        raise profiles.ProfileError('--provider applies to pi profiles')
    command = list(AUTH[host][index])
    if host == 'pi':
        if not provider:
            raise profiles.ProfileError('pi sign-in needs --provider NAME')
        command.append(provider)
    return command


def auth_status(profile, provider=None):
    """The host's own sign-in check, run in the profile directory and launch environment."""
    command = _auth_command(profile, provider, 0)
    result = {'command': command, 'logged_in': False, 'detail': ''}
    try:
        done = subprocess.run(command, cwd=profile['cwd'], env=_environment(profile),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=STATUS_TIMEOUT, check=False)
    except FileNotFoundError:
        result['detail'] = f'{command[0]} is not installed or not on PATH'
        return result
    except subprocess.TimeoutExpired:
        result.update(logged_in=None, detail=f'sign-in check timed out after {STATUS_TIMEOUT}s')
        return result
    text = (done.stdout.strip() or done.stderr.strip())
    result['exit_code'] = done.returncode
    result['logged_in'] = done.returncode == 0
    if profile['host'] in ('claude', 'pi'):
        try:
            state = json.loads(done.stdout)
        except ValueError:
            state = {}
        if not isinstance(state, dict):
            state = {}
        if profile['host'] == 'claude':
            result['logged_in'] = state.get('loggedIn') is True
            text = f"auth method {state.get('authMethod', 'unknown')}"
        else:
            result['logged_in'] = state.get('status') == 'ready'
            text = f"{state.get('status', 'unknown')}" + (
                f" ({state['reason']})" if state.get('reason') else '')
    elif profile['host'] == 'opencode' and done.returncode == 0:
        # The listing names stored credentials; only a turn proves the pinned provider answers.
        result['logged_in'] = None
    result['detail'] = '\n'.join(text.splitlines()[:12])[:1000]
    return result


def login(profile, provider=None):
    """Run the host's interactive sign-in in the profile directory, then check it."""
    command = _auth_command(profile, provider, 1)
    try:
        code = subprocess.run(command, cwd=profile['cwd'], env=_environment(profile),
                              check=False).returncode
    except FileNotFoundError:
        raise profiles.ProfileError(f'{command[0]} is not installed or not on PATH') from None
    return {'command': command, 'exit_code': code, 'status': auth_status(profile, provider)}


def _pinned_text(profile, relative):
    if not any(record['path'] == relative for record in profile['files']):
        return None
    return profiles._read_pinned(profile, relative).decode('utf-8', errors='replace')


def _pinned_json(profile, relative):
    text = _pinned_text(profile, relative)
    try:
        value = json.loads(text) if text is not None else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _file(path, scope):
    try:
        if not path.is_file():
            return None
        size = path.stat().st_size
    except OSError:
        return None
    return {'path': str(path), 'scope': scope, 'bytes': size, 'estimated_tokens': estimate(size)}


def _instruction_files(host, cwd):
    """Instruction files on disk that the host's documented lookup reads at start."""
    root = Path(cwd)
    found = []
    if host == 'claude':
        for directory in map(Path, paths.ancestors(str(root))):
            for name in ('CLAUDE.md', 'CLAUDE.local.md', '.claude/CLAUDE.md'):
                found.append(_file(directory / name, 'profile' if directory == root else 'parent'))
        found.append(_file(paths.claude_home() / 'CLAUDE.md', 'user'))
    elif host == 'codex':
        top = Path(paths.git_state(str(root)).get('root') or root)
        chain = [root, *(p for p in root.parents if paths.inside(str(p), str(top)))]
        for directory in reversed(chain):
            entry = (_file(directory / 'AGENTS.override.md', 'profile' if directory == root
                           else 'parent')
                     or _file(directory / 'AGENTS.md', 'profile' if directory == root else 'parent'))
            found.append(entry)
        home = paths.codex_home()
        found.append(_file(home / 'AGENTS.override.md', 'user') or _file(home / 'AGENTS.md', 'user'))
    elif host in ('opencode', 'pi'):
        top = Path(paths.git_state(str(root)).get('root') or root) if host == 'opencode' else None
        for directory in map(Path, paths.ancestors(str(root))):
            if top is not None and not paths.inside(str(directory), str(top)):
                break
            for name in ('AGENTS.md', 'CLAUDE.md'):
                found.append(_file(directory / name, 'profile' if directory == root else 'parent'))
        user = (paths.opencode_config_dir() if host == 'opencode' else paths.pi_agent_dir())
        found.append(_file(user / 'AGENTS.md', 'user'))
    entries = [entry for entry in found if entry]
    # A worker under the home directory reaches the user file again through its parents.
    user_files = {paths.resolved(e['path']) for e in entries if e['scope'] == 'user'}
    return [e for e in entries if e['scope'] == 'user' or paths.resolved(e['path']) not in user_files]


def _codex_user_servers():
    try:
        with (paths.codex_home() / 'config.toml').open('rb') as stream:
            servers = tomllib.load(stream).get('mcp_servers', {})
    except (OSError, ValueError):
        return []
    return sorted(servers) if isinstance(servers, dict) else []


def _native(profile):
    """Model, effort, standing prompt and MCP servers from the pinned files."""
    host, root = profile['host'], Path(profile['cwd'])
    model = effort = prompt = None
    pinned, inherited = [], []
    if host == 'claude':
        settings = _pinned_json(profile, '.claude/settings.local.json')
        model, effort = settings.get('model'), settings.get('effortLevel')
        pinned = sorted(_pinned_json(profile, '.mcp.json').get('mcpServers') or {})
        if any(record['path'] == profiles.CLAUDE_PERSONA for record in profile['files']):
            prompt = _file(root / profiles.CLAUDE_PERSONA, 'profile')
    elif host == 'codex':
        config = profiles.pinned_codex_config(profile)
        model, effort = config.get('model'), config.get('model_reasoning_effort')
        text = config.get('developer_instructions')
        if isinstance(text, str) and text:
            size = len(text.encode())
            prompt = {'path': '.codex/config.toml developer_instructions', 'scope': 'profile',
                      'bytes': size, 'estimated_tokens': estimate(size)}
        if 'mcp_servers' in config:
            pinned = sorted(config['mcp_servers'])
        else:
            inherited = _codex_user_servers()
    elif host == 'agy':
        model = _pinned_json(profile, '.agents/settings.json').get('model')
        pinned = sorted(_pinned_json(profile, '.agents/mcp_config.json').get('mcpServers') or {})
        agents = profiles._agent_files([record['path'] for record in profile['files']])
        if agents:
            prompt = _file(root / agents[0][0], 'profile')
    elif host == 'opencode':
        config = _pinned_json(profile, 'opencode.json')
        model = config.get('model')
        pinned = sorted(config.get('mcp') or {})
    return {'model': model if isinstance(model, str) else None,
            'effort': effort if isinstance(effort, str) else None,
            'system_prompt': prompt, 'mcp': {'pinned': pinned, 'inherited': inherited,
                                             'strict': host == 'claude'}}


def _required_env(profile):
    if profile['host'] != 'codex':
        return set()
    config = profiles.pinned_codex_config(profile)
    provider = (config.get('model_providers') or {}).get(config.get('model_provider')) or {}
    key = provider.get('env_key') if isinstance(provider, dict) else None
    return {key} if isinstance(key, str) else set()


def inventory(profile):
    """Free, static view of what a launch of this profile starts with."""
    profiles.argv(profile)
    native = _native(profile)
    instructions = _instruction_files(profile['host'], profile['cwd'])
    hook = hooks.hook_status(profile['host'])
    stripped = sorted(var for var in paths.FOREIGN_SESSION_ENVS if os.environ.get(var))
    required = _required_env(profile)
    credentials = sorted(name for name in _environment(profile)
                         if CREDENTIAL_ENV.search(name) and name not in required)
    findings = []
    for entry in instructions:
        if entry['scope'] != 'profile':
            findings.append(f"{entry['scope']} instructions {paths.home(entry['path'])} add about "
                            f"{entry['estimated_tokens']:,} tokens to this worker")
    if native['mcp']['inherited']:
        findings.append('the profile pins no mcp_servers, so Codex also starts the user config '
                        'servers: ' + ', '.join(native['mcp']['inherited']))
    if credentials:
        findings.append('the worker inherits credential variables: ' + ', '.join(credentials))
    if not hook['installed']:
        findings.append(f"{profile['host']} hooks are not registered; run agent-sessions "
                        f"configure {profile['host']}")
    files = [native['system_prompt'], *instructions]
    return {
        'profile': profile['id'], 'name': profile['name'], 'host': profile['host'],
        'cwd': profile['cwd'], 'model': native['model'], 'effort': native['effort'],
        'system_prompt': native['system_prompt'], 'instructions': instructions,
        'mcp': native['mcp'], 'hooks': {'registered': hook['installed'], 'path': hook['path']},
        'environment': {'removed': stripped, 'credentials': credentials,
                        'required': sorted(required)},
        'estimated_tokens': sum(entry['estimated_tokens'] for entry in files if entry),
        'findings': findings,
    }


def _ints(source, *keys):
    return [source.get(key) if type(source.get(key)) is int else 0 for key in keys]


def _numeric(source):
    return {k: v for k, v in source.items() if type(v) in (int, float)}


def _hook_context(event):
    raw = event.get('stdout') or event.get('output') or ''
    try:
        value = json.loads(raw)
        return len(value['hookSpecificOutput']['additionalContext'].encode())
    except (ValueError, KeyError, TypeError, AttributeError):
        return 0


def parse_claude(events):
    """claude -p --output-format stream-json --verbose: init inventory and the result usage."""
    init = next((e for e in events if e.get('type') == 'system' and e.get('subtype') == 'init'), {})
    result = next((e for e in reversed(events) if e.get('type') == 'result'), None)
    servers = [{key: server.get(key) for key in ('name', 'status', 'source')}
               for server in init.get('mcp_servers') or [] if isinstance(server, dict)]
    plugins = [{key: plugin.get(key) for key in ('name', 'source')}
               for plugin in init.get('plugins') or [] if isinstance(plugin, dict)]
    parsed = {'model': init.get('model'), 'context': {
        'tools': list(init.get('tools') or []), 'mcp_servers': servers,
        'skills': list(init.get('skills') or []), 'plugins': plugins,
        'agents': list(init.get('agents') or []),
        'slash_commands': len(init.get('slash_commands') or []),
        'output_style': init.get('output_style'), 'memory_paths': init.get('memory_paths') or {},
        'hook_context_bytes': sum(_hook_context(e) for e in events
                                  if e.get('type') == 'system'
                                  and e.get('subtype') == 'hook_response'),
    }}
    if result is None:
        return parsed
    usage = result.get('usage') or {}
    fresh, written, read, output = _ints(usage, 'input_tokens', 'cache_creation_input_tokens',
                                         'cache_read_input_tokens', 'output_tokens')
    parsed.update(
        reply=None if result.get('is_error') else result.get('result'),
        error=result.get('result') if result.get('is_error') else None,
        num_turns=result.get('num_turns'), cost_usd=result.get('total_cost_usd'),
        usage={'input_tokens': fresh + written + read, 'cached_input_tokens': read,
               'cache_write_tokens': written, 'output_tokens': output},
        native_usage=_numeric(usage))
    return parsed


def parse_codex(events):
    """codex exec --json: the final agent message and turn.completed usage."""
    parsed = {'warnings': []}
    for event in events:
        kind = event.get('type')
        item = event.get('item') if isinstance(event.get('item'), dict) else {}
        if kind == 'item.completed' and item.get('type') == 'agent_message':
            parsed['reply'] = item.get('text')
        elif kind == 'item.completed' and item.get('type') == 'error':
            parsed['warnings'].append(item.get('message'))
        elif kind == 'turn.failed':
            parsed['error'] = (event.get('error') or {}).get('message') or 'turn failed'
        elif kind == 'error':
            parsed['error'] = event.get('message') or 'error'
        elif kind == 'turn.completed':
            usage = event.get('usage') or {}
            prompt, read, written, output, reasoning = _ints(
                usage, 'input_tokens', 'cached_input_tokens', 'cache_write_input_tokens',
                'output_tokens', 'reasoning_output_tokens')
            parsed['usage'] = {'input_tokens': prompt, 'cached_input_tokens': read,
                               'cache_write_tokens': written, 'output_tokens': output,
                               'reasoning_tokens': reasoning}
            parsed['native_usage'] = _numeric(usage)
    return parsed


def parse_agy(events):
    """agy --output-format stream-json: init tools and the result usage."""
    init = next((e.get('init') for e in events if e.get('event') == 'init'), None) or {}
    result = next((e.get('result') for e in reversed(events) if e.get('event') == 'result'), None)
    parsed = {'context': {'tools': list(init.get('tools') or []),
                          'permission_mode': init.get('permission_mode')}}
    if not isinstance(result, dict):
        return parsed
    usage = result.get('usage') or {}
    prompt, read, output, thinking = _ints(usage, 'input_tokens', 'cache_read_tokens',
                                           'output_tokens', 'thinking_tokens')
    success = result.get('status') == 'SUCCESS'
    parsed.update(reply=(result.get('response') or '').strip() if success else None,
                  error=None if success else f"status {result.get('status')}",
                  num_turns=result.get('num_turns'),
                  usage={'input_tokens': prompt, 'cached_input_tokens': read,
                         'cache_write_tokens': 0, 'output_tokens': output,
                         'reasoning_tokens': thinking},
                  native_usage=_numeric(usage))
    return parsed


PARSERS = {'claude': parse_claude, 'codex': parse_codex, 'agy': parse_agy}


def events_from(text):
    events = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def probe_argv(profile, prompt=PROBE_PROMPT):
    """The profile's headless launch with machine-readable output and no saved session."""
    host = profile['host']
    if host not in PROBE_HOSTS:
        raise profiles.ProfileError('profile test runs claude, codex and agy profiles')
    command = profiles.argv(profile, prompt=prompt, headless=True,
                            output_format='stream-json' if host == 'agy' else None)
    if host == 'claude':
        command[2:2] = ['--output-format', 'stream-json', '--verbose', '--no-session-persistence']
    elif host == 'codex':
        command[2:2] = ['--json', '--ephemeral']
    return command


def probe(profile, prompt=PROBE_PROMPT, timeout=300):
    """One headless turn through the profile launch; reports reply, usage and host inventory."""
    command = probe_argv(profile, prompt)
    return _run_probe(profile, command, timeout)


def _run_probe(profile, command, timeout):
    if not math.isfinite(timeout) or timeout <= 0:
        raise profiles.ProfileError('probe timeout must be a finite positive number')
    env = _environment(profile, {'AGENT_SESSIONS_PROFILE_ID': profile['id']})
    result = {'ok': False}
    started = time.monotonic()
    try:
        process = subprocess.Popen(command, cwd=profile['cwd'], env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True)
    except FileNotFoundError:
        result['error'] = f'{command[0]} is not installed or not on PATH'
        return result
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.stdout.close()
        process.stderr.close()
        process.wait(timeout=5)
        return {**result, 'seconds': round(time.monotonic() - started, 2),
                'exit_code': process.returncode, 'error': f'no result within {timeout:g}s'}
    result['seconds'] = round(time.monotonic() - started, 2)
    result['exit_code'] = process.returncode
    parsed = PARSERS[profile['host']](events_from(out))
    result.update(parsed)
    result['ok'] = (process.returncode == 0 and not result.get('error')
                    and bool((result.get('reply') or '').strip()))
    if not result['ok'] and not result.get('error'):
        tail = [line for line in (err or out).strip().splitlines() if line.strip()][-3:]
        result['error'] = '\n'.join(tail)[:1000] or f'exit {process.returncode} without a result'
    return result


def test(profile, prompt=PROBE_PROMPT, timeout=300, provider=None):
    probe_argv(profile, prompt)
    auth = auth_status(profile, provider) if profile['host'] != 'pi' or provider else None
    return {'profile': profile['id'], 'name': profile['name'], 'host': profile['host'],
            'cwd': profile['cwd'], 'auth': auth, 'probe': probe(profile, prompt, timeout)}


def probe_findings(profile, measured):
    context = measured.get('context') or {}
    pinned = set(_native(profile)['mcp']['pinned'])
    findings = []
    extra = [s['name'] for s in context.get('mcp_servers') or [] if s.get('name') not in pinned]
    if extra:
        findings.append('the host started MCP servers the profile does not pin: '
                        + ', '.join(extra))
    if context.get('plugins'):
        findings.append(f"the host loaded {len(context['plugins'])} plugins: "
                        + ', '.join(p['name'] or '?' for p in context['plugins']))
    if context.get('skills'):
        findings.append(f"the host lists {len(context['skills'])} skills in the starting context")
    if context.get('output_style') not in (None, 'default'):
        findings.append(f"the user output style {context['output_style']!r} applies")
    for kind, location in (context.get('memory_paths') or {}).items():
        findings.append(f'{kind} memory loads from {paths.home(location)}')
    return findings


def _count(value):
    return f'{value:,}' if isinstance(value, int) else '-'


def _usage_line(measured):
    usage = measured.get('usage') or {}
    cost = measured.get('cost_usd')
    return (f"input {_count(usage.get('input_tokens'))} "
            f"(cached {_count(usage.get('cached_input_tokens'))}), "
            f"output {_count(usage.get('output_tokens'))}, "
            f"cost {f'${cost:.4f}' if isinstance(cost, (int, float)) else 'not reported'}, "
            f"{measured.get('seconds', '-')}s")


def _signed_in(status):
    return {True: 'signed in', False: 'not signed in', None: 'unknown'}[status['logged_in']]


def render_auth(target, host, status):
    lines = [f"{target} ({host}): {_signed_in(status)}"]
    lines += [f'  {line}' for line in status['detail'].splitlines() if line.strip()]
    if status['logged_in'] is False:
        lines.append(f'  sign in: agent-sessions profile login {target}')
    return '\n'.join(lines)


def render_test(target, row):
    measured = row['probe']
    label = 'OK' if measured['ok'] else 'FAIL'
    lines = [f"{target} ({row['host']}) {label}: {_usage_line(measured)}"]
    if measured.get('model'):
        lines.append(f"  model {measured['model']}")
    if measured.get('error'):
        lines.append('  error: ' + measured['error'].splitlines()[0][:300])
    if row['auth'] is not None:
        lines.append(f"  auth {_signed_in(row['auth'])}")
        if row['auth']['logged_in'] is False:
            lines.append(f'  sign in: agent-sessions profile login {target}')
    return '\n'.join(lines)


def render_doctor(target, report):
    model = '/'.join(v for v in (report['model'], report['effort']) if v) or 'host default'
    lines = [f"{target} ({report['host']}, {model}) profile {report['profile'][:12]} in "
             f"{paths.home(report['cwd'])}"]
    prompt = report['system_prompt']
    if prompt:
        shown = prompt['path']
        if paths.inside(shown, report['cwd']):
            shown = os.path.relpath(shown, report['cwd'])
        lines.append(f"  system prompt  {shown} ~{prompt['estimated_tokens']:,} tokens")
    else:
        lines.append('  system prompt  none pinned')
    for entry in report['instructions']:
        lines.append(f"  instructions   {paths.home(entry['path'])} ({entry['scope']}) "
                     f"~{entry['estimated_tokens']:,} tokens")
    mcp = report['mcp']
    lines.append('  MCP            pinned: ' + (', '.join(mcp['pinned']) or 'none')
                 + ('; strict' if mcp['strict'] else '')
                 + (f"; inherited: {', '.join(mcp['inherited'])}" if mcp['inherited'] else ''))
    lines.append('  hooks          ' + ('registered' if report['hooks']['registered']
                                        else 'not registered'))
    env = report['environment']
    lines.append('  environment    removes ' + (', '.join(env['removed']) or 'nothing')
                 + '; inherits credentials: ' + (', '.join(env['credentials']) or 'none'))
    lines.append(f"  estimate       ~{report['estimated_tokens']:,} tokens from these files, "
                 'before the host prompt and tool definitions')
    measured = report.get('probe')
    if measured:
        context = measured.get('context') or {}
        parts = [f"{len(context.get('tools') or [])} tools"] if 'tools' in context else []
        if 'mcp_servers' in context:
            parts.append(f"{len(context['mcp_servers'])} MCP servers")
        if 'skills' in context:
            parts.append(f"{len(context['skills'])} skills, {len(context['plugins'])} plugins")
        lines.append(f"  first turn     {'OK' if measured['ok'] else 'FAIL'}: {_usage_line(measured)}"
                     + (f"; {', '.join(parts)}" if parts else ''))
        if measured.get('error'):
            lines.append('  error          ' + measured['error'].splitlines()[0][:300])
    lines += [f'  warn: {finding}' for finding in report['findings']]
    return '\n'.join(lines)


def doctor(profile, probe_turn=False, timeout=300):
    report = inventory(profile)
    if probe_turn:
        measured = probe(profile, timeout=timeout)
        report['probe'] = measured
        report['findings'] += probe_findings(profile, measured)
    return report
