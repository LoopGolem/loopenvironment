# SPDX-License-Identifier: Apache-2.0
"""Disposable same-UID task fixture with a namespace-confined executor."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_hex, token_urlsafe
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, time

from experiments.registry_operational import POLICY_FILE, PolicyPin
from experiments.registry_rpc import VERSION as REGISTRY
from experiments.workspace_document import FINAL, enroll_workspace, resource_path, stage_name
from experiments.workspace_effect_lab import VERSION as WORKSPACE, initialize_workspace_database, serve_workspace
from experiments.workspace_tasks import VERSION, Delegation, OwnerCriterion, catalogue
from loopbridge.task_contract import valid_digest
from loopbridge.protocol import DeadlineChannel, Fault
from tools.workspace_planner import PlanningContext, PlanningStopped
from tools.workspace_task import Client

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OBJECTIVE = 'Create a document containing: LoopEnvironment autonomous execution demonstration.'


@contextmanager
def fixture(root, objective, *, approval='automatic', supervision='autonomous', delegated=True,
            delegation_window=180, wall_clock=time, expected_digest=None, objective_ttl=150, registry_ttl=180):
    owner, executor, grant_issuer, observer, supervisor = [token_hex(16) for _ in range(5)]
    environment, executor_id, resource, objective_id = [token_hex(16) for _ in range(4)]
    tokens = {actor: token_urlsafe(32) for actor in (owner, executor, grant_issuer, observer, supervisor)}
    deadline = int(wall_clock()) + registry_ttl
    raw = json.dumps(dict(
        version=1, generation=1, retired_verifiers=[],
        principals={actor: sha256(token.encode()).hexdigest() for actor, token in tokens.items()},
        grants=[dict(principal=actor, scope='registry.' + permission, executor=executor_id, expires_unix=deadline)
                for actor, permission in ((owner, 'executor.register'), (owner, 'objective.author'),
                                          (executor, 'executor.confirm'), (executor, 'objective.read'),
                                          (executor, 'objective.respond'))],
    )).encode()
    fd = os.open(root / POLICY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as policy:
        policy.write(raw)
    policy_pin = PolicyPin(1, sha256(raw).hexdigest())
    resources = {resource: enroll_workspace(root, resource)}
    database_pin = initialize_workspace_database(root, wall_clock=wall_clock)
    delegation = Delegation(environment, executor_id, executor, owner, grant_issuer, resource,
                            int(wall_clock()) + delegation_window, approval=approval, supervision=supervision,
                            supervisors=(supervisor,), observers=(observer,),
                            criterion=OwnerCriterion(objective_id, 3, expected_digest) if expected_digest else None)
    del tokens[grant_issuer]  # The broker issues grants internally using the enrolled principal ID.
    with serve_workspace(root, resources=resources, database_pin=database_pin, policy_pin=policy_pin,
                         delegation=delegation if delegated else None, wall_clock=wall_clock) as (endpoint, effects, _):
        with Client(endpoint, tokens[owner]).connect(REGISTRY, 5) as rpc:
            rpc.call('executor.register', request_id=token_hex(16), executor_id=executor_id,
                     bound_principal_id=executor, label='Reference executor')
        with Client(endpoint, tokens[executor]).connect(REGISTRY, 5) as rpc:
            rpc.call('executor.confirm', request_id=token_hex(16), executor_id=executor_id, expected_revision=1)
        with Client(endpoint, tokens[owner]).connect(REGISTRY, 5) as rpc:
            rpc.call('objective.create', request_id=token_hex(16), objective_id=objective_id,
                     executor_id=executor_id, text=objective, ttl_seconds=objective_ttl)
            rpc.call('objective.offer', request_id=token_hex(16), objective_id=objective_id, expected_revision=1)
        yield endpoint, tokens[executor], Client(endpoint, tokens[observer]), Client(endpoint, tokens[supervisor]), \
            objective_id, delegation, effects


def sandbox_rpc(endpoint, *other_endpoints):
    command = ['/usr/bin/bwrap', '--unshare-all', '--unshare-user', '--disable-userns',
               '--assert-userns-disabled', '--die-with-parent', '--new-session',
               '--clearenv', '--setenv', 'PATH', '/usr/bin', '--cap-drop', 'ALL',
               '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin',
               '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib64', '/lib64',
               '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp']
    for address in (endpoint, *other_endpoints):
        command.extend(('--ro-bind', str(address), '/bridge/' + address.name))
    for package in ('experiments', 'loopbridge', 'tools'):
        command.extend(('--ro-bind', str(ROOT / package), '/app/' + package))
    return command + ['--chdir', '/app', '--', '/usr/bin/python3', '-B']


def isolated_command(endpoint, objective_id, *, paused=False, relay=False):
    command = sandbox_rpc(endpoint) + ['-m', 'tools.workspace_task',
                                       '--socket', '/bridge/' + endpoint.name, '--credential-stdin',
                                       '--timeout', '65' if relay else '30', 'run', objective_id]
    if relay:
        command.extend(('--planner', 'relay'))
    if paused:
        command.append('--paused')
    return command


def execute_isolated(command, credential, *, planner=None, objective=None, capabilities=None):
    if planner is None:
        process = subprocess.run(command, input=credential + '\n', text=True, capture_output=True,
                                 timeout=40, env={'PATH': '/usr/bin'})
        if not process.stdout:
            return dict(version=VERSION, outcome='failed', reason='isolated_executor_unavailable')
        return json.loads(process.stdout)

    # The configured model runs outside the executor namespace. Give the
    # sandbox one private stream and keep the provider key on this side.
    parent, child = socket.socketpair()
    with parent, child, subprocess.Popen(command, stdin=child, stdout=child, stderr=subprocess.DEVNULL,
                                         env={'PATH': '/usr/bin'}) as process:
        child.close()
        try:
            parent.settimeout(5)
            parent.sendall((credential + '\n').encode())
            channel = DeadlineChannel(parent)
            offered = channel.receive(10)
            if offered == dict(objective=objective, capabilities=capabilities):
                try:
                    candidate = planner.plan(objective, tuple(capabilities),
                                             PlanningContext(monotonic() + 50, Event()))
                    reply = {'candidate': candidate}
                except PlanningStopped as error:
                    reply = dict(outcome=error.outcome, reason=error.reason)
                parent.settimeout(5)
                channel.send(reply)
                offered = channel.receive(15)
            if offered.get('version') != VERSION:
                raise ValueError('unexpected_executor_reply')
            process.wait(timeout=5)
            return offered
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def demonstrate(objective, *, paused=False, planner=None, expected_digest=None):
    with TemporaryDirectory(prefix='loop-task-', dir='/tmp') as directory:
        root = Path(directory)
        with fixture(root, objective, expected_digest=expected_digest) as (endpoint, credential, observer, _, objective_id, delegation, _):
            command = isolated_command(endpoint, objective_id, paused=paused, relay=planner is not None)
            result = execute_isolated(command, credential, planner=planner, objective=objective,
                                      capabilities=catalogue(delegation)['capabilities'])
            if result['outcome'] not in ('completed', 'awaiting_assessment'):
                return result
            with observer.connect(VERSION, 5) as rpc:
                view = rpc.call('task.status', attempt_id=result['attempt_id'])
            with observer.connect(WORKSPACE, 5) as rpc:
                audit = rpc.call('effect.audit', attempt_id=result['attempt_id'], after_revision=0)
            path = resource_path(root, delegation.resource_id)
            final = path / FINAL
            stage = path / stage_name(audit['operation_id'])
            matched = (view == result and audit['scope']['digest'] == result['digest']
                       and sha256(final.read_bytes()).hexdigest() == result['digest']
                       and final.samefile(stage))
            if not matched:
                return result | dict(outcome='uncertain', reason='fixture_verification_failed')
            return result | dict(demonstration=dict(objective_accepted=True, plan_generated=True,
                                                    independent_file_and_ledger_match=True,
                                                    events=[event['kind'] for event in audit['events']]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--objective', default=DEFAULT_OBJECTIVE)
    parser.add_argument('--paused', action='store_true')
    parser.add_argument('--expected-sha256')
    parser.add_argument('--planner', choices=('deterministic', 'llm'), default='deterministic')
    args = parser.parse_args()
    if args.expected_sha256 is not None and not valid_digest(args.expected_sha256):
        parser.error('expected a lowercase SHA-256 digest')
    try:
        planner = None
        if args.planner == 'llm':
            from tools.workspace_model import ChatPlanner
            planner = ChatPlanner.from_environment()
        result = demonstrate(args.objective, paused=args.paused, planner=planner, expected_digest=args.expected_sha256)
    except PlanningStopped as error:
        result = dict(version=VERSION, outcome=error.outcome, reason=error.reason)
    except (EOFError, Fault, OSError, ValueError, subprocess.TimeoutExpired):
        result = dict(version=VERSION, outcome='failed', reason='fixture_unavailable')
    print(json.dumps(result, indent=2))
    return int(result['outcome'] not in ('completed', 'paused', 'awaiting_assessment'))


if __name__ == '__main__':
    raise SystemExit(main())
