"""Role templates rendered into pinned profiles, with user overrides from the CLI."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from test_agent_sessions import TOOL_CMD, Machine


class TemplateTests(Machine):
    def worker(self, name):
        directory = self.root / name
        directory.mkdir()
        return directory

    def apply(self, name, directory, *extra):
        return json.loads(self.run_tool('template', 'apply', name, str(directory), *extra))

    def launch(self, profile_id):
        return json.loads(self.run_tool('profile', 'launch', profile_id, '--dry-run',
                                        '--print', 'Do the assignment'))['argv']

    def fails(self, *args):
        result = subprocess.run([*TOOL_CMD, *args], env=self.env, text=True,
                                capture_output=True, check=False, timeout=60)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result.stderr

    def test_stock_templates_launch_with_their_model_effort_and_persona(self):
        stock = {t['name']: t for t in json.loads(self.run_tool('--json', 'template', 'list'))}
        self.assertEqual({n: (t['host'], t['model'], t['effort']) for n, t in stock.items()}, {
            'planner': ('claude', 'opus', 'xhigh'),
            'advisor': ('claude', 'fable', 'xhigh'),
            'coder': ('agy', 'gemini-4-neon', 'high'),
            'reviewer': ('codex', 'gpt-6.2-sol', 'xhigh'),
        })

        planner_dir = self.worker('planner')
        planner = self.apply('planner', planner_dir)
        self.assertEqual(self.apply('planner', planner_dir)['id'], planner['id'])
        argv = self.launch(planner['id'])
        persona = planner_dir / '.claude/persona.md'
        self.assertEqual(argv[:2], ['claude', '-p'])
        self.assertEqual(argv[argv.index('--append-system-prompt-file') + 1], str(persona))
        self.assertEqual(persona.read_text(), stock['planner']['persona'])
        self.assertEqual(json.loads((planner_dir / '.claude/settings.local.json').read_text()),
                         {'model': 'opus', 'effortLevel': 'xhigh'})

        advisor_dir = self.worker('advisor')
        self.apply('advisor', advisor_dir)
        self.assertEqual(json.loads((advisor_dir / '.claude/settings.local.json').read_text()),
                         {'model': 'fable', 'effortLevel': 'xhigh'})

        reviewer = self.apply('reviewer', self.worker('reviewer'))
        argv = self.launch(reviewer['id'])
        self.assertEqual(argv[:2], ['codex', 'exec'])
        self.assertIn('model="gpt-6.2-sol"', argv)
        self.assertIn('model_reasoning_effort="xhigh"', argv)
        instructions = next(a for a in argv if a.startswith('developer_instructions='))
        self.assertEqual(json.loads(instructions.split('=', 1)[1]), stock['reviewer']['persona'])

        coder_dir = self.worker('coder')
        coder = self.apply('coder', coder_dir)
        argv = self.launch(coder['id'])
        self.assertEqual(argv[argv.index('--agent') + 1], 'coder')
        self.assertEqual(json.loads((coder_dir / '.agents/settings.json').read_text()),
                         {'model': 'gemini-4-neon-high'})
        agent = (coder_dir / '.agents/agents/coder.md').read_text()
        self.assertTrue(agent.startswith('---\nname: coder\n'))
        self.assertIn('tools:\n' + ''.join(f'  - {t}\n' for t in stock['coder']['tools'])
                      + '---\n', agent)
        self.assertIn('run_command', stock['coder']['tools'])
        self.assertTrue(agent.endswith(stock['coder']['persona']))

    def test_user_overrides_apply_and_reset_to_stock(self):
        persona = self.root / 'persona.md'
        persona.write_text('You review only the security surface.\n')
        changed = json.loads(self.run_tool('template', 'set', 'coder', '--effort', 'xhigh',
                                           '--tools', 'view_file, run_command',
                                           '--persona-file', str(persona)))
        self.assertEqual((changed['effort'], changed['tools'], changed['source']),
                         ('xhigh', ['view_file', 'run_command'], 'override'))
        self.assertTrue((self.data / 'templates.toml').is_file())

        coder_dir = self.worker('coder')
        self.apply('coder', coder_dir)
        self.assertEqual(json.loads((coder_dir / '.agents/settings.json').read_text()),
                         {'model': 'gemini-4-neon-xhigh'})
        agent = (coder_dir / '.agents/agents/coder.md').read_text()
        self.assertIn('tools:\n  - view_file\n  - run_command\n---\n', agent)
        self.assertTrue(agent.endswith('You review only the security surface.\n'))

        before = (self.data / 'templates.toml').read_text()
        self.assertIn('effort must be one of', self.fails('template', 'set', 'coder',
                                                          '--effort', 'turbo'))
        self.assertIn('host must be one of', self.fails('template', 'set', 'tester',
                                                        '--model', 'gpt-6.2-sol'))
        self.assertEqual((self.data / 'templates.toml').read_text(), before)

        custom = json.loads(self.run_tool('template', 'set', 'tester', '--host', 'codex',
                                          '--model', 'gpt-6.2-sol', '--persona', 'Run tests.'))
        self.assertEqual((custom['host'], custom['source']), ('codex', 'user'))
        restored = json.loads(self.run_tool('template', 'reset', 'coder'))
        self.assertEqual((restored['effort'], restored['source']), ('high', 'stock'))
        self.assertIn('no user override', self.fails('template', 'reset', 'coder'))

    def test_concurrent_sets_keep_every_override(self):
        names = ('planner', 'advisor', 'coder', 'reviewer')

        def set_description(name):
            self.run_tool('template', 'set', name, '--description', f'Updated {name}')

        with ThreadPoolExecutor(max_workers=len(names)) as workers:
            list(workers.map(set_description, names))

        templates = json.loads(self.run_tool('--json', 'template', 'list'))
        self.assertEqual({item['name']: item['description'] for item in templates},
                         {name: f'Updated {name}' for name in names})

    def test_apply_keeps_existing_settings_and_replaces_owned_files_only_with_force(self):
        worker = self.worker('shared')
        (worker / '.claude').mkdir()
        (worker / '.claude/settings.local.json').write_text(
            '{"permissions": {"allow": ["Bash(git status)"]}}\n')
        servers = '{"mcpServers": {"graph": {"command": "graph-server"}}}\n'
        (worker / '.mcp.json').write_text(servers)
        self.apply('planner', worker)
        self.assertEqual(json.loads((worker / '.claude/settings.local.json').read_text()), {
            'permissions': {'allow': ['Bash(git status)']}, 'model': 'opus', 'effortLevel': 'xhigh'})
        self.assertEqual((worker / '.mcp.json').read_text(), servers)

        config = worker / '.codex/config.toml'
        config.parent.mkdir()
        config.write_text('model = "another-model"\n')
        self.assertIn('--force', self.fails('template', 'apply', 'reviewer', str(worker)))
        self.assertEqual(config.read_text(), 'model = "another-model"\n')
        self.apply('reviewer', worker, '--force')
        self.assertIn('model = "gpt-6.2-sol"', config.read_text())

    def test_apply_rejects_ambiguous_agent_before_writing_files(self):
        worker = self.worker('ambiguous')
        nested = worker / '.agents/agents/coder/agent.md'
        nested.parent.mkdir(parents=True)
        flat = nested.parent.with_suffix('.md')
        nested.write_text('Nested definition\n')
        flat.write_text('Flat definition\n')
        settings = worker / '.agents/settings.json'
        settings.write_text('{"model": "original"}\n')

        error = self.fails('template', 'apply', 'coder', str(worker), '--force')

        self.assertIn('ambiguous custom agent definition', error)
        self.assertEqual(settings.read_text(), '{"model": "original"}\n')
        self.assertEqual(nested.read_text(), 'Nested definition\n')
        self.assertEqual(flat.read_text(), 'Flat definition\n')
        self.assertFalse((worker / '.agents/mcp_config.json').exists())
