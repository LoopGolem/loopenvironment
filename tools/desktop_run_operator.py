# SPDX-License-Identifier: Apache-2.0
"""Activate an owner-delegated run with a separately enrolled operator adapter."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep, time

from loopbridge.__main__ import read_private
from loopbridge.protocol import Fault
from loopbridge.service import Journal, directory_lock, private_directory
from tools.desktop_run import DesktopRunClient
from tools.workspace_planner import PlanningContext, PlanningStopped

TERMINAL = {'completed', 'cancelled', 'revoked', 'expired', 'interrupted', 'reconciliation_required'}
ACTIVE = {'running', 'stepping'}


def accept_offer(operator, executor_id):
    offers = operator.call('objective.list_offers', executor_id=executor_id, limit=1)['items']
    if not offers:
        return
    offer = offers[0]
    request = sha256(f"accept:{executor_id}:{offer['id']}:{offer['revision']}".encode()).hexdigest()[:32]
    operator.call('objective.respond', objective_id=offer['id'], expected_revision=offer['revision'],
                  request_id=request, decision='accept')


def submit_assessment(client, intent):
    try:
        client.call('run.report', **intent)
        return 'reported'
    except Fault as error:
        if error.message not in ('stale_revision', 'invalid_run_state', 'run_expired', 'objective_expired'):
            raise
        return error.message
    except (OSError, EOFError, AssertionError):
        return 'report_transport_interrupted'


def activate(operator, monitor, run, profile, state, adapter, seconds):
    objective = operator.call('objective.status', objective_id=run['objective_id'])
    if (objective['state'] != 'accepted' or objective['id'] != run['objective_id']
            or objective['revision'] != run['accepted_revision'] or objective['executor_id'] != profile['executor_id']):
        raise RuntimeError('active_objective_binding_mismatch')
    remaining = min(seconds, run['expires_unix'] - time(), objective['expires_unix_ms'] / 1000 - time())
    if remaining <= 0:
        return None
    claim = state / f"{profile['id']}-{run['id']}-{run['generation']}.turn"
    report_path = claim.with_suffix('.report')
    if report_path.exists():
        intent = json.loads(read_private(report_path))
        return dict(run_id=run['id'], generation=run['generation'], report=submit_assessment(monitor, intent))
    if claim.exists():
        return dict(run_id=run['id'], generation=run['generation'], stopped='generation_already_claimed')
    # This local durable claim prevents restarting an ambiguous model turn in the same generation.
    Journal(state).write(claim, run['id'])
    context = PlanningContext(monotonic() + remaining, Event())
    done = Event()
    stop_reason = None

    def watch():
        nonlocal stop_reason
        while not done.wait(.2):
            try:
                current = monitor.call('run.status', run_id=run['id'])
                if current['state'] not in ACTIVE or current['generation'] != run['generation']:
                    stop_reason = 'generation_changed'
                    context.cancelled.set()
                    return
            except (Fault, OSError, EOFError, AssertionError):
                stop_reason = 'operator_monitor_unavailable'
                context.cancelled.set()
                return

    watcher = Thread(target=watch, daemon=True)
    watcher.start()
    print(json.dumps(dict(event='operator_active', run_id=run['id'], generation=run['generation'])), flush=True)
    try:
        if run['calls'] >= profile['call_limit']:
            outcome = dict(assessment=dict(outcome='limit_reached', reason='run_call_limit'))
        else:
            with TemporaryDirectory(prefix='lb-ext-op-', dir='/tmp') as root:
                outcome = adapter(Path(root), operator, run, objective['text'], profile, context)
    except PlanningStopped as stopped:
        outcome = dict(assessment=dict(outcome='limit_reached' if stopped.outcome == 'expired' else stopped.outcome,
                                       reason=stopped.reason))
    finally:
        done.set()
        watcher.join()
    assessment = outcome['assessment']
    # Prepare the exact reporting request before transport. Revision ordering and pending checks
    # belong to the broker. A provider deadline can still yield a report within the run lifetime.
    report = None
    if run['state'] == 'running' and assessment['outcome'] not in ('uncertain', 'cancelled'):
        intent = dict(run_id=run['id'], expected_revision=run['revision'],
                      request_id=token_hex(16), assessment=assessment)
        Journal(state).write(report_path, json.dumps(intent))
        report = submit_assessment(monitor, intent)
    return dict(run_id=run['id'], generation=run['generation'], operator=outcome, stopped=stop_reason, report=report)


def serve(operator, monitor, profile, state, adapter, seconds, wait_seconds, run_id=None):
    deadline = monotonic() + wait_seconds
    generation = None
    with directory_lock(state):
        while monotonic() < deadline:
            if run_id is None:
                current = monitor.call('run.current')['run']
                if current is None:
                    accept_offer(operator, profile['executor_id'])
                else:
                    run_id = current['id']
            if run_id is not None:
                current = monitor.call('run.status', run_id=run_id)
                if current['state'] in TERMINAL and current['pending'] is None:
                    print(json.dumps(dict(event='operator_finished', run_id=run_id, state=current['state'])), flush=True)
                    return 0
                if current['state'] in ACTIVE and current['generation'] != generation:
                    generation = current['generation']
                    result = activate(operator, monitor, current, profile, state, adapter, seconds)
                    if result is not None:
                        print(json.dumps(dict(event='operator_turn', **result)), flush=True)
                        if result.get('report') == 'report_transport_interrupted':
                            generation = None
                            sleep(1)
            sleep(.2)
    return 1


def deterministic_turn(root, operator, run, objective, profile, context):
    prefix = 'Write exactly this text to the enrolled artifact: '
    artifact = profile['artifact']
    if artifact is None and len(profile.get('artifact_manifest', ())) == 1:
        artifact, = profile['artifact_manifest']
    if not objective.startswith(prefix) or not artifact:
        return dict(assessment=dict(outcome='clarification_required', reason='deterministic_objective_unsupported'))
    started = monotonic()
    operator.tool(run, 'workspace_list', directory='', offset=0)
    # Give the supervisor a deterministic observation boundary during an active turn.
    if context.cancelled.wait(min(12, context.remaining())):
        context.remaining()
    content = objective[len(prefix):]
    context.remaining()
    result = operator.tool(run, 'workspace_write', path=artifact, text=content)
    status = result.get('status')
    if status == 'confirmed' and run['state'] == 'stepping':
        outcome = 'completed'
    elif status == 'confirmed':
        observed = operator.tool(run, 'workspace_read', path=artifact)['text']
        outcome = 'completed' if observed == content else 'failed'
    else:
        outcome = 'failed' if status == 'refused' else 'uncertain'
    return dict(assessment=dict(outcome=outcome), elapsed_seconds=round(monotonic() - started, 3),
                mutation_status=status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', type=Path, required=True)
    parser.add_argument('--credential-file', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--run-id')
    parser.add_argument('--adapter', choices=('codex', 'deterministic'), required=True)
    parser.add_argument('--auth-file', type=Path)
    parser.add_argument('--model')
    parser.add_argument('--effort', choices=('low', 'medium', 'high'), default='low')
    parser.add_argument('--seconds', type=int, default=165)
    parser.add_argument('--wait-seconds', type=int, default=600)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600 or not 1 <= args.wait_seconds <= 86400:
        parser.error('invalid time limit')
    if args.adapter == 'codex':
        from tools.codex_application_operator import check_auth
        from tools.desktop_run_codex import run_turn

        if not args.auth_file or not args.model:
            parser.error('Codex requires --auth-file and --model')
        login = check_auth(args.auth_file)

        def adapter(root, operator, run, objective, profile, context):
            return run_turn(root, login, args.model, operator, run, objective, profile, context, effort=args.effort)
    else:
        adapter = deterministic_turn
    credential = read_private(args.credential_file).strip()
    operator = DesktopRunClient(args.endpoint, credential, timeout=125)
    monitor = DesktopRunClient(args.endpoint, credential, timeout=8)
    profile, = monitor.call('run.discover')['profiles']
    runtime = profile['runtime']
    monitor.timeout = max(runtime['operation_seconds'], *runtime['capability_seconds'].values(), 1) + 2
    try:
        return serve(operator, monitor, profile, private_directory(args.state), adapter,
                     args.seconds, args.wait_seconds, args.run_id)
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
