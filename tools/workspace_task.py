# SPDX-License-Identifier: Apache-2.0
"""Execute or observe one bounded task through authenticated LoopBridge RPC."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from getpass import GetPassWarning, getpass
import json
import os
from secrets import token_hex
import socket
import sys
from threading import Event
from time import monotonic
from typing import Protocol
import warnings

from experiments.registry_rpc import OPAQUE_ID, VERSION as REGISTRY, _matches
from experiments.workspace_document import CAPABILITY
from experiments.workspace_tasks import VERSION, content_digest
from loopbridge.protocol import Fault, RPC
from loopbridge.service_ingress import peer_identity


class PlanningStopped(Exception):
    def __init__(self, outcome, reason):
        self.outcome, self.reason = outcome, reason


@dataclass(frozen=True)
class PlanningContext:
    deadline: float
    cancelled: Event

    def remaining(self):
        if self.cancelled.is_set():
            raise PlanningStopped('cancelled', 'cancelled_before_dispatch')
        budget = self.deadline - monotonic()
        if budget <= 0:
            raise PlanningStopped('expired', 'task_deadline')
        return budget


class Planner(Protocol):
    def plan(self, objective: str, capabilities: tuple[dict, ...], context: PlanningContext) -> dict:
        """Produce a candidate JSON object. The executor validates it independently."""


class DeterministicPlanner:
    def plan(self, objective, capabilities, context):
        context.remaining()
        prefix, separator, content = objective.partition(':')
        if prefix.strip().casefold() != 'create a document containing':
            return {'outcome': 'unsupported_objective'}
        if not separator or not content.strip():
            return {'outcome': 'clarification_required'}
        document = next((item for item in capabilities if item['operation'] == CAPABILITY), None)
        if document is None:
            return {'outcome': 'unsupported_objective'}
        return dict(operation=CAPABILITY, resource_id=document['resource_id'],
                    payload={'content': content.removeprefix(' ')})


def validated_plan(candidate, capabilities):
    if type(candidate) is dict and candidate.keys() == {'outcome'}:
        outcome = candidate['outcome']
        if outcome in ('unsupported_objective', 'clarification_required'):
            raise PlanningStopped(outcome, 'planner_decision')
    if (type(candidate) is not dict or candidate.keys() != {'operation', 'resource_id', 'payload'}
            or type(candidate['operation']) is not str or not _matches(OPAQUE_ID, candidate['resource_id'])
            or type(candidate['payload']) is not dict or candidate['payload'].keys() != {'content'}):
        raise PlanningStopped('failed', 'invalid_planner_output')
    operation, resource, content = candidate['operation'], candidate['resource_id'], candidate['payload']['content']
    if operation != CAPABILITY:
        raise PlanningStopped('unsupported_objective', 'unknown_operation')
    if not any((operation, resource) == (item['operation'], item['resource_id']) for item in capabilities):
        raise PlanningStopped('authorization_denied', 'target_outside_catalogue')
    try:
        digest = content_digest(content)
    except Fault:
        raise PlanningStopped('failed', 'invalid_planner_payload') from None
    return dict(capability=operation, resource_id=resource, content=content, digest=digest)


class Client:
    def __init__(self, endpoint, credential, service=None):
        self.endpoint, self._credential, self.service = endpoint, credential, service

    @contextmanager
    def connect(self, version, timeout):
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(timeout)
            peer.connect(str(self.endpoint))
            observed = peer_identity(peer)
            if ((self.service is None and observed[1] != os.geteuid())
                    or (self.service is not None and self.service != observed)):
                raise Fault(-32001, 'unexpected_service_identity')
            rpc = RPC(peer, version, timeout=timeout)
            rpc.call('auth', credential=self._credential)
            yield rpc


def run_task(client, objective_id, planner: Planner, *, timeout=30, cancelled=None, paused=False):
    context = PlanningContext(monotonic() + timeout, cancelled if cancelled is not None else Event())
    result = dict(version=VERSION, task_id=objective_id, objective_id=objective_id)
    phase = 'objective'
    try:
        with client.connect(REGISTRY, context.remaining()) as registry:
            objective = registry.call('objective.status', objective_id=objective_id)
            if objective['state'] == 'offered':
                registry.timeout = context.remaining()
                accepted = registry.call('objective.respond', request_id=token_hex(16),
                                         objective_id=objective_id, expected_revision=objective['revision'],
                                         decision='accept')
                objective.update(accepted)
            if objective['state'] != 'accepted':
                return result | dict(outcome={'expired': 'expired', 'withdrawn': 'cancelled'}.get(
                    objective['state'], 'authorization_denied'), reason='objective_unavailable')

        binding = dict(objective_id=objective_id, executor_id=objective['executor_id'],
                       accepted_revision=objective['revision'])
        result.update(binding)
        with client.connect(VERSION, context.remaining()) as rpc:
            offered = rpc.call('task.catalogue', **binding)
        capabilities = tuple(offered['capabilities'])
        result['environment_id'] = offered['environment_id']
        # Give plugins independent copies. They cannot change the validation catalogue.
        candidate = planner.plan(objective['text'], tuple(dict(item) for item in capabilities), context)
        context.remaining()
        plan = validated_plan(candidate, capabilities)
        attempt_id, request_id = token_hex(16), token_hex(16)
        result.update(attempt_id=attempt_id, proposal_request_id=request_id,
                      **{key: plan[key] for key in ('capability', 'resource_id', 'digest')})
        with client.connect(VERSION, context.remaining()) as rpc:
            phase = 'proposal'
            rpc.timeout = context.remaining()
            receipt = rpc.call('task.propose', **binding, **plan, environment_id=offered['environment_id'],
                               attempt_id=attempt_id, request_id=request_id, ttl_seconds=60)
            phase = 'admitted'
            if not paused:
                rpc.timeout = context.remaining()
                phase = 'advancing'
                try:
                    rpc.call('effect.continue', attempt_id=attempt_id, expected_revision=receipt['revision'],
                             request_id=token_hex(16))
                except Fault as error:
                    if error.message not in ('stale_revision', 'invalid_state', 'effect_boundary_closed'):
                        raise
            rpc.timeout = context.remaining()
            return rpc.call('task.status', attempt_id=attempt_id)
    except PlanningStopped as stopped:
        if phase == 'advancing':
            return result | dict(outcome='uncertain', reason='observation_interrupted')
        if phase == 'admitted':
            return result | dict(outcome='paused', reason=stopped.reason)
        return result | dict(outcome=stopped.outcome, reason=stopped.reason)
    except Fault as error:
        outcomes = {'denied': 'authorization_denied', 'unexpected_service_identity': 'authorization_denied',
                    'operator_review_required': 'operator_review_required', 'authorization_expired': 'expired',
                    'objective_expired': 'expired', 'commit_unknown': 'uncertain',
                    'request_conflict': 'operator_review_required'}
        if phase == 'advancing':
            return result | dict(outcome='uncertain', reason='advance_or_observation_unconfirmed')
        outcome = outcomes.get(error.message, 'failed')
        reason = error.message if error.message in outcomes else 'request_failed'
        return result | dict(outcome=outcome, reason=reason)
    except (AssertionError, EOFError, OSError, KeyboardInterrupt):
        return result | dict(outcome='uncertain' if phase in ('proposal', 'admitted', 'advancing') else 'failed',
                             reason='transport_or_execution_interrupted')


def execute(args, client):
    if args.command == 'status':
        with client.connect(VERSION, args.timeout) as rpc:
            return rpc.call('task.status', attempt_id=args.identity)
    return run_task(client, args.identity, DeterministicPlanner(), timeout=args.timeout, paused=args.paused)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--socket', required=True)
    parser.add_argument('--service', nargs=3, type=int, metavar=('PID', 'UID', 'GID'))
    parser.add_argument('--timeout', type=int, default=30)
    parser.add_argument('--credential-stdin', action='store_true', help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('run')
    run.add_argument('identity', metavar='objective_id')
    run.add_argument('--paused', action='store_true')
    commands.add_parser('status').add_argument('identity', metavar='attempt_id')
    args = parser.parse_args(argv)
    if not _matches(OPAQUE_ID, args.identity) or not 1 <= args.timeout <= 120:
        parser.error('supply an opaque identity and a timeout between 1 and 120 seconds')
    service = tuple(args.service) if args.service else None
    if service and (service[0] <= 1 or any(not 0 < n < 0xffffffff for n in service)):
        parser.error('supply the expected non-root service PID, UID and GID')
    try:
        if args.credential_stdin:
            credential = sys.stdin.readline(45).removesuffix('\n')
        else:
            with warnings.catch_warnings():
                warnings.simplefilter('error', GetPassWarning)
                credential = getpass('Credential: ')
        result = execute(args, Client(args.socket, credential, service))
    except (AssertionError, EOFError, Fault, GetPassWarning, OSError, ValueError):
        result = dict(version=VERSION, outcome='failed', reason='client_request_failed')
    print(json.dumps(result, indent=2))
    return int(result['outcome'] not in ('completed', 'paused', 'in_progress'))


if __name__ == '__main__':
    raise SystemExit(main())
