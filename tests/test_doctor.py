"""Profile sign-in commands, starting-context inventory and first-turn usage parsing."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
if str(TESTS_DIR.parent / 'src') not in sys.path:
    sys.path.insert(0, str(TESTS_DIR.parent / 'src'))

from test_agent_sessions import TOOL_CMD, Machine

from agent_sessions import doctor


class DoctorTests(Machine):
    def test_doctor_inventories_template_baselines_without_secret_values(self):
        user_config = self.root / '.claude'
        user_config.mkdir()
        (user_config / 'CLAUDE.md').write_text('u' * 400)
        (self.codex / 'config.toml').write_text('[mcp_servers.fixture]\ncommand = "fixture"\n')
        marker = 'synthetic-private-value-for-test'
        env = {**self.env, 'FIXTURE_API_KEY': marker, 'CLAUDE_CODE_SESSION_ID': 'caller-0001',
               'CLAUDE_CONFIG_DIR': str(user_config)}
        output = self.run_tool('--json', 'profile', 'doctor', 'planner', 'reviewer', env=env)
        self.assertNotIn(marker, output)
        planner, reviewer = json.loads(output)
        baseline = self.data / 'baselines' / 'planner'
        self.assertTrue((baseline / '.git').is_dir())
        persona = (baseline / '.claude/persona.md').stat().st_size
        self.assertEqual(planner['system_prompt']['bytes'], persona)
        # The baseline's parent directories reach the user file too; it is counted once.
        self.assertEqual([(e['scope'], e['bytes'], e['estimated_tokens'])
                          for e in planner['instructions']], [('user', 400, 100)])
        self.assertEqual(planner['estimated_tokens'], doctor.estimate(persona) + 100)
        self.assertEqual(planner['environment']['removed'], ['CLAUDE_CODE_SESSION_ID'])
        self.assertIn('FIXTURE_API_KEY', planner['environment']['credentials'])
        self.assertTrue(planner['mcp']['strict'])
        self.assertEqual(reviewer['mcp'], {'pinned': [], 'inherited': ['fixture'], 'strict': False})
        self.assertTrue(any('user config servers: fixture' in f for f in reviewer['findings']))
        self.assertFalse(reviewer['hooks']['registered'])
        self.assertNotIn('launch', reviewer)

    def test_test_and_login_name_unsupported_routes(self):
        worker = self.root / 'opencode-worker'
        worker.mkdir()
        (worker / 'opencode.json').write_text('{}\n')
        profile = json.loads(self.run_tool('profile', 'create', 'opencode', str(worker), 'oc'))
        tested = subprocess.run([*TOOL_CMD, 'profile', 'test', profile['id']], env=self.env,
                                capture_output=True, text=True, check=False, timeout=60)
        self.assertEqual(tested.returncode, 1)
        self.assertIn('runs claude, codex and agy profiles', tested.stdout)
        login = subprocess.run([*TOOL_CMD, 'profile', 'login', profile['id'], '--status',
                                '--provider', 'fixture'], env=self.env, capture_output=True,
                               text=True, check=False, timeout=60)
        self.assertEqual(login.returncode, 1)
        self.assertIn('--provider applies to pi profiles', login.stderr)


class UsageParsingTests(unittest.TestCase):
    def test_result_received_before_deadline_does_not_make_a_stalled_child_successful(self):
        event = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'OK'}}
        code = f'import time; print({json.dumps(event)!r}, flush=True); time.sleep(10)'
        profile = {'cwd': str(TESTS_DIR), 'host': 'codex', 'id': 'timeout-test'}
        outcome = doctor._run_probe(profile, [sys.executable, '-c', code], timeout=0.5)
        self.assertFalse(outcome['ok'])
        self.assertEqual(outcome['error'], 'no result within 0.5s')
        self.assertNotIn('argv', outcome)

    def test_first_turn_usage_counts_the_whole_prompt_for_each_host(self):
        context = json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart',
                                                     'additionalContext': 'peer list'}})
        claude = doctor.parse_claude([
            {'type': 'system', 'subtype': 'hook_response', 'stdout': context},
            {'type': 'system', 'subtype': 'init', 'model': 'fixture-model',
             'tools': ['Read', 'Bash'], 'skills': ['one'], 'output_style': 'default',
             'mcp_servers': [{'name': 'docs', 'status': 'connected', 'source': 'user'}],
             'plugins': [{'name': 'kit', 'source': 'kit@market', 'path': '/kit'}]},
            {'type': 'result', 'is_error': False, 'result': 'OK', 'num_turns': 1,
             'total_cost_usd': 0.0125,
             'usage': {'input_tokens': 3, 'cache_creation_input_tokens': 9000,
                       'cache_read_input_tokens': 12000, 'output_tokens': 4}},
        ])
        self.assertEqual(claude['usage'], {'input_tokens': 21003, 'cached_input_tokens': 12000,
                                           'cache_write_tokens': 9000, 'output_tokens': 4})
        self.assertEqual((claude['reply'], claude['cost_usd']), ('OK', 0.0125))
        self.assertEqual(claude['context']['hook_context_bytes'], len('peer list'))
        self.assertEqual(claude['context']['plugins'], [{'name': 'kit', 'source': 'kit@market'}])
        failed = doctor.parse_claude([{'type': 'result', 'is_error': True,
                                       'result': 'Failed to authenticate', 'usage': {}}])
        self.assertEqual((failed['reply'], failed['error']), (None, 'Failed to authenticate'))

        lines = ['Reading additional input from stdin...', *map(json.dumps, [
            {'type': 'thread.started', 'thread_id': 'fixture-thread'},
            {'type': 'item.completed', 'item': {'type': 'error', 'message': 'update failed'}},
            {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'OK'}},
            {'type': 'turn.completed', 'usage': {'input_tokens': 21136, 'output_tokens': 5,
                                                 'cached_input_tokens': 12928,
                                                 'cache_write_input_tokens': 0,
                                                 'reasoning_output_tokens': 0}},
        ])]
        codex = doctor.parse_codex(doctor.events_from('\n'.join(lines)))
        self.assertEqual((codex['reply'], codex['warnings']), ('OK', ['update failed']))
        self.assertEqual((codex['usage']['input_tokens'], codex['usage']['cached_input_tokens']),
                         (21136, 12928))

        agy = doctor.parse_agy([
            {'event': 'init', 'init': {'tools': ['view_file'], 'permission_mode': 'auto'}},
            {'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OK\n',
                                           'num_turns': 1,
                                           'usage': {'input_tokens': 19191, 'output_tokens': 47,
                                                     'thinking_tokens': 45,
                                                     'cache_read_tokens': 0}}},
        ])
        self.assertEqual((agy['reply'], agy['usage']['input_tokens'],
                          agy['usage']['reasoning_tokens'], agy['context']['tools']),
                         ('OK', 19191, 45, ['view_file']))


if __name__ == '__main__':
    unittest.main()
