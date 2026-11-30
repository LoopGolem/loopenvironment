# SPDX-License-Identifier: Apache-2.0
"""Bounded, provider-neutral operator using the existing LoopBridge MCP tools."""
from contextlib import suppress
from dataclasses import asdict
import json
from typing import Protocol

from loopbridge.mcp import RpcError, Server, TOOLS
from loopbridge.protocol import Fault
from loopbridge.task_contract import OperatorReport
from tools.workspace_planner import PlanningStopped

SEMANTIC_TOOLS = frozenset((
    'apps_list', 'windows_list', 'element_summary', 'element_find', 'element_inspect', 'element_actions',
    'element_get_text', 'element_get_value', 'element_get_selection', 'workspace_list',
    'workspace_read', 'app_launch', 'app_open_document', 'app_open_directory', 'app_close',
    'element_invoke', 'element_set_text', 'element_set_value', 'element_select',
    'web_open', 'web_discover', 'web_navigate', 'web_set_text', 'web_select', 'web_activate',
))
REFRESH = frozenset(('stale_reference', 'snapshot_required', 'window_unavailable_or_ambiguous'))
AUTHORITY_STOP = frozenset(('grant_denied', 'lease_required', 'stale_lease', 'session_blocked'))


class DecisionProvider(Protocol):
    def decide(self, objective: str, tools: dict, observations: tuple, context) -> dict:
        """Choose one tool call or one structured terminal assessment."""


class SessionTools:
    """Pin session and lease locally. The provider only chooses application arguments."""
    def __init__(self, rpc, session, context, *, allowed=SEMANTIC_TOOLS, before_mutation=None):
        self.rpc, self.session, self.context = rpc, session, context
        self.server = Server(self)
        self.allowed, self.before_mutation = allowed, before_mutation
        self.lease = None
        self.available = set()

    def call(self, method, **params):
        self.rpc.timeout = self.context.remaining()
        return self.rpc.call(method, **params)

    def catalogue(self):
        listed = {entry['name']: entry for entry in self.server.list_tools(session=self.session)}
        self.available = self.allowed & listed.keys()
        return {
            name: dict(description=listed[name]['description'], arguments={
                key: spec['type'] for key, spec in listed[name]['inputSchema']['properties'].items()
                if key not in ('session', 'lease', 'epoch', 'generation')
            }) for name in sorted(self.available)
        }

    def invoke(self, name, arguments):
        if name not in self.available or not isinstance(arguments, dict):
            raise ValueError('unknown_tool')
        tool = TOOLS[name]
        args = dict(arguments, session=self.session)
        if set(arguments) & {'session', 'lease', 'epoch', 'generation'}:
            raise ValueError('operator_scope_override')
        if tool.mutation:
            trial = dict(args, lease='', epoch='', generation=0)
            if not tool.valid(trial):
                raise ValueError('invalid_tool_arguments')
            if self.before_mutation:
                self.before_mutation()
            if self.lease is None:
                remaining = self.context.remaining()
                self.rpc.timeout = remaining
                lease = self.rpc.call('acquire', session=self.session, ttl=min(180, remaining))
                self.lease = {key: lease[key] for key in ('epoch', 'generation')} | {'lease': lease['id']}
            args.update(self.lease)
        self.rpc.timeout = self.context.remaining()
        return self.server.call_tool(dict(name=name, arguments=args))['structuredContent']

    def close(self):
        if self.lease is not None and not self.server.disconnected:
            with suppress(Fault, OSError, EOFError, AssertionError):
                self.rpc.timeout = 1
                self.rpc.call('release', session=self.session, **self.lease)


def run_operator(objective, tools, provider: DecisionProvider, context, *, max_steps=48):
    """Perform at most one mediated call per decision and stop on unknown mutations."""
    if type(max_steps) is not int or not 1 <= max_steps <= 100:
        raise ValueError('invalid_step_limit')
    history, receipts = [], []
    refreshes = 0
    decisions = 0

    def finish(report):
        return dict(assessment={key: value for key, value in asdict(report).items() if value is not None},
                    operation_receipts=receipts[-48:], receipts_omitted=max(0, len(receipts) - 48),
                    steps=len(history), decisions=decisions, refreshes=refreshes,
                    mutations=sum(TOOLS[row['tool']].mutation for row in history),
                    reads=sum(not TOOLS[row['tool']].mutation for row in history))

    try:
        catalogue = tools.catalogue()
        for _ in range(max_steps):
            context.remaining()
            # Copy the JSON before sharing it with replaceable providers.
            decisions += 1
            decision = provider.decide(objective, json.loads(json.dumps(catalogue)),
                                       tuple(json.loads(json.dumps(history))), context)
            context.remaining()
            if type(decision) is not dict:
                raise ValueError('invalid_decision')
            if decision.keys() == {'assessment'}:
                return finish(OperatorReport.parse(decision['assessment']))
            if (decision.keys() != {'tool', 'arguments'} or type(decision['tool']) is not str
                    or type(decision['arguments']) is not dict or decision['tool'] not in catalogue):
                raise ValueError('invalid_decision')
            name, args = decision['tool'], decision['arguments']
            result = tools.invoke(name, args)
            status, reason = result.get('status'), result.get('reason')
            mutation = TOOLS[name].mutation
            if mutation and type(result.get('operation')) is str:
                receipts.append(dict(tool=name, operation_id=result['operation'], state=status))
            history.append(dict(tool=name, arguments=args, result=result))
            if result.get('session_blocked') is True:
                return finish(OperatorReport('uncertain', 'session_blocked_after_operation'))
            if mutation and status in ('unknown', 'unavailable'):
                return finish(OperatorReport('uncertain', 'mutation_confirmation_unavailable'))
            if status == 'unavailable':
                return finish(OperatorReport('failed', 'observation_unavailable'))
            if reason in AUTHORITY_STOP:
                return finish(OperatorReport('failed', reason))
            if reason in REFRESH:
                refreshes += 1
                history[-1]['refresh_required'] = True
        return finish(OperatorReport('limit_reached', 'step_limit'))
    except PlanningStopped as error:
        outcome = 'limit_reached' if error.outcome == 'expired' else error.outcome
        return finish(OperatorReport(outcome, error.reason))
    except (ValueError, RpcError, RecursionError):
        return finish(OperatorReport('failed', 'invalid_decision'))
    except (Fault, AssertionError, EOFError, OSError):
        return finish(OperatorReport('failed', 'bridge_authority_or_transport'))
    finally:
        tools.close()
