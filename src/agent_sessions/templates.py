"""Role templates: a host, model, effort and persona rendered into pinned native configuration."""

import json
import os
import re
import tempfile
from pathlib import Path

from . import paths as _paths
from . import profiles as _profiles

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    import tomli as tomllib

STOCK = Path(__file__).with_name('templates.toml')
HOSTS = ('claude', 'codex', 'agy')
EFFORTS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')
FIELDS = ('description', 'host', 'model', 'effort', 'tools', 'persona')
LIMITS = {'description': 500, 'host': 16, 'model': 200, 'effort': 16, 'tools': 64,
          'persona': 16384}
NAME_RE = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,63}')
TOOL_RE = re.compile(r'[A-Za-z][A-Za-z0-9_.:-]{0,99}')
CONTROL_RE = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')
EMPTY_MCP = '{\n  "mcpServers": {}\n}\n'


class TemplateError(ValueError):
    """A template is unknown, malformed or would replace a file without --force."""


def user_path():
    return _paths.data_dir() / 'templates.toml'


def _read(path):
    try:
        with path.open('rb') as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise TemplateError(f'cannot read {path}: {exc}') from exc
    if set(data) - {'templates'} or not isinstance(data.get('templates', {}), dict):
        raise TemplateError(f'{path} may only contain [templates.NAME] tables')
    return data.get('templates', {})


def _check(name, fields):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise TemplateError('template names start with a letter and use up to 64 letters, '
                            'digits, _ or -')
    if not isinstance(fields, dict) or set(fields) - set(FIELDS):
        raise TemplateError(f'template {name}: fields are {", ".join(FIELDS)}')
    for key, value in fields.items():
        if key == 'tools':
            if (not isinstance(value, list) or len(value) > LIMITS[key]
                    or any(not isinstance(t, str) or not TOOL_RE.fullmatch(t) for t in value)):
                raise TemplateError(f'template {name}: tools must be a list of at most '
                                    f'{LIMITS[key]} tool names')
            continue
        if (not isinstance(value, str) or len(value) > LIMITS[key]
                or CONTROL_RE.search(value)):
            raise TemplateError(f'template {name}: {key} must be text of at most '
                                f'{LIMITS[key]} characters')
    return fields


def _complete(name, fields):
    host = _profiles.normalize_host(fields.get('host', ''))
    if host not in HOSTS:
        raise TemplateError(f'template {name}: host must be one of {", ".join(HOSTS)}')
    model = fields.get('model', '').strip()
    if not model:
        raise TemplateError(f'template {name}: model is required')
    effort = fields.get('effort', '').strip()
    if effort and effort not in EFFORTS:
        raise TemplateError(f'template {name}: effort must be one of {", ".join(EFFORTS)}')
    return {'name': name, 'description': fields.get('description', ''), 'host': host,
            'model': model, 'effort': effort, 'tools': list(fields.get('tools', [])),
            'persona': fields.get('persona', '')}


def load_all():
    stock, user = _read(STOCK), _read(user_path())
    merged = {}
    for name in sorted(set(stock) | set(user)):
        fields = {**_check(name, stock.get(name, {})), **_check(name, user.get(name, {}))}
        merged[name] = _complete(name, fields)
        merged[name]['source'] = ('stock' if name not in user
                                  else 'user' if name not in stock else 'override')
    return merged


def get(name):
    found = load_all().get(name)
    if found is None:
        raise TemplateError(f'unknown template {name!r}; see agent-sessions template list')
    return found


def _dump(entries):
    lines = ['# agent-sessions template overrides; fields here replace the stock values.', '']
    for name in sorted(entries):
        lines.append(f'[templates.{name}]')
        lines += [f'{key} = {json.dumps(entries[name][key], ensure_ascii=False)}'
                  for key in FIELDS if key in entries[name]]
        lines.append('')
    text = '\n'.join(lines)
    if tomllib.loads(text).get('templates', {}) != entries:
        raise TemplateError('template overrides could not be written as TOML')
    return text


def _write_text(path, text, private=False):
    if private:
        _paths.private_parent(path)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix='.agent-sessions-')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def update(name, changes):
    """Merge field changes into the user override; an empty value clears that override."""
    if not changes:
        raise TemplateError('nothing to set; pass at least one field option')
    path = user_path()
    with _paths.locked(path):
        user = _read(path)
        entry = dict(_check(name, user.get(name, {})))
        _check(name, {key: value for key, value in changes.items() if value != ''})
        for key, value in changes.items():
            if value == '':
                entry.pop(key, None)
            else:
                entry[key] = value
        _complete(name, {**_read(STOCK).get(name, {}), **entry})
        if entry:
            user[name] = entry
        else:
            user.pop(name, None)
        _write_text(path, _dump(user), private=True)
        return get(name)


def reset(name):
    path = user_path()
    with _paths.locked(path):
        user = _read(path)
        if name not in user:
            raise TemplateError(f'template {name!r} has no user override')
        del user[name]
        _write_text(path, _dump(user), private=True)
        stock = _read(STOCK)
        return get(name) if name in stock else {'name': name, 'removed': True}


def native_files(template, root):
    """Native files as (relative path, mode, content); modes are merge, create and own."""
    name, host, model = template['name'], template['host'], template['model']
    effort, persona = template['effort'], template['persona']
    if host == 'claude':
        settings = {'model': model, **({'effortLevel': effort} if effort else {})}
        files = [('.claude/settings.local.json', 'merge', settings),
                 ('.mcp.json', 'create', EMPTY_MCP)]
        if persona:
            files.append((_profiles.CLAUDE_PERSONA, 'own', persona))
        return files
    if host == 'codex':
        keys = {'model': model, 'model_reasoning_effort': effort,
                'developer_instructions': persona}
        text = ''.join(f'{key} = {json.dumps(value, ensure_ascii=False)}\n'
                       for key, value in keys.items() if value)
        return [('.codex/config.toml', 'own', text)]
    agent = f'.agents/agents/{name}/agent.md'
    if not (root / agent).exists():
        agent = f'.agents/agents/{name}.md'
    # A custom agent receives only the tools its frontmatter lists, run_command included.
    tools = ''.join(f'  - {tool}\n' for tool in template['tools'])
    definition = (f'---\nname: {name}\n'
                  f'description: {json.dumps(template["description"], ensure_ascii=False)}\n'
                  + (f'tools:\n{tools}' if tools else '') + f'---\n{persona}')
    # Antigravity selects reasoning effort through the model id, such as gemini-4-neon-high.
    return [('.agents/settings.json', 'merge', {'model': f'{model}-{effort}' if effort else model}),
            ('.agents/mcp_config.json', 'create', EMPTY_MCP),
            (agent, 'own', definition)]


def apply(name, directory, force=False):
    """Write a template's native files into a worker directory and pin them as a profile."""
    template = get(name)
    root = Path(_paths.resolved_strict(directory))
    if not root.is_dir():
        raise TemplateError('template directory must exist')
    planned, conflicts = [], []
    for relative, mode, content in native_files(template, root):
        path = root / relative
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise TemplateError(f'{relative} must be a regular file without symlinks')
        current = path.read_text(encoding='utf-8') if path.exists() else None
        if mode == 'merge':
            try:
                existing = json.loads(current) if current is not None else {}
            except ValueError as exc:
                raise TemplateError(f'{relative} is not valid JSON') from exc
            if not isinstance(existing, dict):
                raise TemplateError(f'{relative} must be a JSON object')
            content = json.dumps({**existing, **content}, indent=2, ensure_ascii=False) + '\n'
            if current is not None and json.loads(content) == existing:
                continue
        elif current is not None and (mode == 'create' or current == content):
            continue
        elif current is not None and not force:
            conflicts.append(relative)
            continue
        planned.append((path, content))
    if conflicts:
        raise TemplateError(f'{", ".join(conflicts)} already exist with different content; '
                            'pass --force to replace them')
    for path, content in planned:
        _write_text(path, content)
    extras = [_profiles.CLAUDE_PERSONA] if template['host'] == 'claude' and template['persona'] else []
    return _profiles.capture(template['host'], root, name, extras)
