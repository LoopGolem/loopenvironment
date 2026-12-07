# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import tomllib
import unittest
from unittest.mock import patch

from loopbridge.mcp import MCP_VERSION, RpcError
from loopbridge.protocol import Fault
from tools.codex_application_operator import MissionMCP, collect, ingress, profile, terminal
from tools.workspace_planner import PlanningContext, PlanningStopped

SESSION = {'session': 'desktop'}
INVOKE = dict(name='element_invoke', arguments=dict(**SESSION, lease='id', generation=1, epoch='epoch',
                                                     ref='live', action='page.save'))


class Bridge:
    def __init__(self):
        self.calls = []
        self.effect = {'status': 'confirmed', 'operation': 'operation'}
        self.scopes = {'desktop.control': ['app:editor'], 'desktop.observe': ['app:editor']}

    def call(self, method, **params):
        self.calls.append(method)
        if method == 'discover':
            return {'sessions': ['desktop']}
        if method == 'session.access':
            return {'scopes': self.scopes}
        if method == 'session.features':
            return {'semanticSummary': True}
        if method == 'element.invoke':
            if isinstance(self.effect, Exception):
                raise self.effect
            return self.effect
        return {}


class CodexOperator(unittest.TestCase):
    def setup_gate(self, *, limit=8, check=lambda: None):
        rpc = Bridge()
        context = PlanningContext(monotonic() + 5, Event())
        gate = MissionMCP(rpc, {'element_invoke', 'element_summary', 'sessions_list', 'windows_list'},
                          context, limit, check)
        return rpc, gate

    def test_mcp_profile_reuses_tools_and_forwards_scoped_discovery(self):
        rpc, gate = self.setup_gate()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            settings = tomllib.loads((profile(root, gate.allowed) / 'config.toml').read_text())
            self.assertFalse(settings['features']['shell_tool'])
            self.assertFalse(settings['features']['apps'])
            self.assertEqual(set(settings['mcp_servers']['loopbridge']['enabled_tools']), gate.allowed)
            self.assertEqual(settings['mcp_servers']['loopbridge']['default_tools_approval_mode'], 'approve')
            path = root / 'mcp.sock'
            with ingress(path, gate, gate.context), socket.socket(socket.AF_UNIX) as peer:
                peer.connect(str(path))
                with peer.makefile('rwb') as stream:
                    def send(method, params, request=1):
                        row = dict(jsonrpc='2.0', method=method, params=params)
                        if request is not None:
                            row['id'] = request
                        stream.write(json.dumps(row).encode() + b'\n')
                        stream.flush()
                        if request is not None:
                            return json.loads(stream.readline())['result']

                    send('initialize', dict(protocolVersion=MCP_VERSION, capabilities={}, clientInfo={}))
                    send('notifications/initialized', {}, request=None)
                    self.assertEqual({row['name'] for row in send('tools/list', {})['tools']}, gate.allowed)
                    self.assertEqual(send('tools/call', dict(name='sessions_list'))['structuredContent'],
                                     {'sessions': ['desktop']})
        self.assertEqual(gate.evidence()['reads'], 1)
        self.assertIn('discover', rpc.calls)

    def test_uncertainty_latches_and_prevents_another_mutation(self):
        for effect in (dict(status='unknown', operation='operation'), EOFError()):
            with self.subTest(effect=effect):
                rpc, gate = self.setup_gate()
                rpc.effect = effect
                gate.call_tool(INVOKE)
                with self.assertRaisesRegex(RpcError, 'previous_mutation_uncertain'):
                    gate.call_tool(INVOKE)
                self.assertEqual(rpc.calls, ['element.invoke'])

    def test_revision_and_attempt_limit_are_checked_before_dispatch(self):
        def revoked():
            raise PlanningStopped('cancelled', 'accepted_revision_unavailable')

        rpc, gate = self.setup_gate(limit=2, check=revoked)
        with self.assertRaisesRegex(RpcError, 'unknown_tool'):
            gate.call_tool(dict(name='workspace_write'))
        with self.assertRaisesRegex(RpcError, 'accepted_revision_unavailable'):
            gate.call_tool(INVOKE)
        with self.assertRaisesRegex(RpcError, 'operator_call_limit'):
            gate.call_tool(dict(name='sessions_list'))
        self.assertEqual(rpc.calls, [])
        self.assertEqual(gate.evidence()['tool_attempts'], 2)
        self.assertTrue(gate.evidence()['call_limit_reached'])

    def test_stale_observation_is_measured_without_recording_arguments(self):
        rpc, gate = self.setup_gate()
        rpc.effect = Fault(-32002, 'stale_reference')
        gate.call_tool(INVOKE)
        gate.call_tool(dict(name='windows_list', arguments=dict(**SESSION, app='editor')))
        rpc.effect = {'status': 'confirmed', 'operation': 'saved'}
        gate.call_tool(INVOKE)
        evidence = gate.evidence()
        self.assertEqual((evidence['stale_references'], evidence['refreshes']), (1, 1))
        self.assertEqual(evidence['tool_calls'][-1]['operation_id'], 'saved')
        self.assertNotIn('arguments', json.dumps(evidence))

    def test_lease_maintenance_checks_revision_and_clamps_deadline(self):
        rpc, gate = self.setup_gate()
        gate.context = PlanningContext(500, Event())
        gate.lease_deadline = 225
        gate.lease = dict(id='lease', epoch='epoch', generation=3, expires=160)
        seen = []
        gate.before_mutation = lambda: seen.append('checked')

        def renew(method, **args):
            seen.append((method, args))
            return gate.lease | {'expires': 225}

        with patch('tools.codex_application_operator.monotonic', return_value=150), \
                patch('tools.workspace_planner.monotonic', return_value=150), \
                patch.object(rpc, 'call', side_effect=renew):
            gate.maintain()
            self.assertEqual(seen[0], 'checked')
            self.assertEqual(seen[1][0], 'renew')
            self.assertEqual(seen[1][1]['ttl'], 75)
            self.assertEqual(gate.evidence()['lease_renewals'], 1)
            gate.lease = dict(id='lease', epoch='epoch', generation=3, expires=160)

            def revoked():
                raise PlanningStopped('cancelled', 'accepted_revision_unavailable')

            gate.before_mutation = revoked
            gate.maintain()
            self.assertIsNone(gate.lease)
            self.assertEqual(len(seen), 2)

    def test_terminal_parser_keeps_only_structured_assessment_and_usage(self):
        events = [
            dict(type='turn.started'),
            dict(type='item.completed', item=dict(type='agent_message', text='{"outcome":"completed"}')),
            dict(type='turn.completed', usage=dict(input_tokens=8, extra='private')),
        ]
        buffers = dict(stdout=bytearray('\n'.join(map(json.dumps, events)).encode()),
                       stderr=bytearray(b'boundary_checked\nprivate path'))
        report, details = terminal(buffers, 0, None)
        self.assertEqual(report.outcome, 'completed')
        self.assertEqual(details['usage'], {'input_tokens': 8})
        self.assertNotIn('private', str(details))
        stopped, _ = terminal(buffers, -9, 'operator_cancelled')
        self.assertEqual(stopped.outcome, 'cancelled')

    def test_process_output_budget_terminates_worker(self):
        context = PlanningContext(monotonic() + 5, Event())
        buffers, _, reason = collect([sys.executable, '-c', "print('x'*65536)"], '', context, 16384)
        self.assertEqual(reason, 'operator_output_limit')
        self.assertLessEqual(sum(map(len, buffers.values())), 16384)
