# SPDX-License-Identifier: Apache-2.0
"""Disposable Calculator and Text Editor mission with independent readback."""
import argparse
from hashlib import sha256
import json
import re
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

from experiments.registry_rpc import VERSION as REGISTRY
from loopbridge.identity import Identities
from loopbridge.private_session import Instance
from loopbridge.protocol import DeadlineChannel, Fault, VERSION
from loopbridge.task_contract import Binding, OperatorReport, artifact_line_criterion, record
from tools.application_model import RelayDecision, SYSTEM
from tools.application_operator import SessionTools, run_operator
from tools import codex_application_operator as codex
from tools.loopbridge_desktop_demo import SESSION, grant, writable
from tools.semantic_task_demo import confirmed, read_text, text_entries
from tools.workspace_model import ChatPlanner
from tools.workspace_planner import PlanningContext, PlanningStopped
from tools.workspace_task import Client, accept_objective, objective_binding
from tools.workspace_task_demo import fixture, sandbox_rpc

OBJECTIVE = ('Open Calculator and calculate 27 + 38. Then open Text Editor, write a short report with '
             'the equation on its own line in the format A + B = RESULT, and save it in report.txt.')
REAL_OBJECTIVE = ('Open Calculator, calculate 27 + 38, then open Text Editor and create a short report '
                  'containing the equation and result. Save the report in report.txt.')
ARTIFACT = 'report.txt'
EXPECTED_LINE = '27 + 38 = 65'
TOOLS = frozenset(('apps_list', 'windows_list', 'element_summary', 'element_actions', 'element_get_text',
                   'app_launch', 'app_open_document', 'element_invoke', 'element_set_text',
                   'workspace_list', 'workspace_read'))
CODEX_TOOLS = TOOLS | codex.CONTROL | {'sessions_list', 'session_features', 'operation_status',
                                     'element_find', 'element_inspect'}


class SyntheticDecision:
    """Scripted regression fixture driven by the preceding live tool results."""
    keys = ('2', '7', '+', '3', '8', '=')

    def decide(self, objective, tools, history, context):
        def call(tool, **arguments):
            return dict(tool=tool, arguments=arguments)

        def stop(outcome, reason):
            return {'assessment': dict(outcome=outcome, reason=reason)}

        if not history:
            return call('apps_list')
        previous = history[-1]
        tool, result = previous['tool'], previous['result']
        if result.get('status') == 'refused':
            return stop('failed', result.get('reason', 'fixture_refusal'))
        clicks = sum(row['tool'] == 'element_invoke' and row['arguments']['action'] == 'click'
                     for row in history)
        display = next((row['result']['text'] for row in history if row['tool'] == 'element_get_text'), None)
        app = 'editor' if display is not None else 'calculator'
        if tool == 'apps_list':
            available = {item['app'] for item in result['applications'] if item['launch_supported']}
            return call('app_launch', app=app) if {'calculator', 'editor'} <= available else stop(
                'clarification_required', 'required_application_unavailable')
        if tool == 'element_actions':
            if 'page.save' in result['actions']:
                return call('element_invoke', ref=previous['arguments']['ref'], action='page.save')
            return stop('failed', 'editor_save_action_unavailable')
        if tool == 'element_get_text':
            return call('app_open_document', app=app, document=ARTIFACT) if display == '65' else stop(
                'failed', 'calculator_display_mismatch')
        if tool == 'workspace_read':
            return stop('completed', 'report_read_back') if EXPECTED_LINE in result['text'].splitlines() else stop(
                'failed', 'report_readback_mismatch')
        if tool == 'element_invoke' and previous['arguments']['action'] == 'page.save':
            return call('workspace_read', path=ARTIFACT)
        if tool == 'windows_list':
            windows = [item for item in result['windows'] if item['ref']]
            if len(windows) != 1:
                return stop('failed', 'no_unique_semantic_window')
            query = self.keys[clicks] if app == 'calculator' and clicks < len(self.keys) else 'text'
            if any(row['tool'] == 'element_set_text' for row in history):
                query = 'frame'
            return call('element_summary', ref=windows[0]['ref'], query=query, offset=0)
        if tool == 'element_summary':
            rows = result['elements']
            if app == 'calculator' and clicks < len(self.keys):
                for row in rows:
                    if row['name'] == self.keys[clicks] and 'click' in row['native_actions']:
                        return call('element_invoke', ref=row['ref'], action='click')
            elif app == 'calculator':
                for row in rows:
                    if row['role'] == 'text' and 'Text' in row['interfaces']:
                        return call('element_get_text', ref=row['ref'])
            elif previous['arguments']['query'] == 'frame':
                for row in rows:
                    if row['role'] == 'frame':
                        if 'page.save' in row['native_actions']:
                            return call('element_invoke', ref=row['ref'], action='page.save')
                        return call('element_actions', ref=row['ref'])
            else:
                for row in rows:
                    if 'EditableText' in row['interfaces'] and 'multi_line' in row['state']:
                        return call('element_set_text', ref=row['ref'], text='Calculator report\n' + EXPECTED_LINE)
            if result['next'] is not None:
                return call('element_summary', **(previous['arguments'] | {'offset': result['next']}))
            return stop('failed', 'semantic_control_missing')
        return call('windows_list', app=app)



def check_revision(rpc, oid, binding, context):
    rpc.timeout = context.remaining()
    current = rpc.call('objective.status', objective_id=oid)
    if current['state'] != 'accepted' or objective_binding(current, oid) != binding:
        raise PlanningStopped('cancelled', 'accepted_revision_unavailable')


def codex_round(root, session, endpoint, oid, registry_token, desktop_token, login,
                *, seconds, max_steps, output_bytes):
    context = PlanningContext(monotonic() + seconds, Event())
    registry = Client(endpoint, registry_token)
    objective = accept_objective(registry, oid, context)
    if objective['state'] != 'accepted':
        raise Fault(-32001, 'objective_unavailable')
    binding = objective_binding(objective, oid)
    with registry.connect(REGISTRY, context.remaining()) as watch, Client(
            session.endpoint, desktop_token).connect(VERSION, context.remaining()) as rpc:
        server = codex.MissionMCP(rpc, CODEX_TOOLS, context, max_steps,
                                  lambda: check_revision(watch, oid, binding, context))
        outcome = codex.run(root, *login, objective['text'], server, output_bytes=output_bytes)
    return dict(result=outcome, binding=binding)

def inside():
    with socket.socket(fileno=0) as stream:
        channel = DeadlineChannel(stream)
        init = channel.receive(5)
        context = PlanningContext(monotonic() + init['seconds'], Event())
        registry = Client('/bridge/workspace-effect.sock', init['registry_credential'])
        desktop = Client('/bridge/control.sock', init['desktop_credential'])
        objective = accept_objective(registry, init['objective_id'], context)
        if objective['state'] != 'accepted':
            raise Fault(-32001, 'objective_unavailable')
        binding = objective_binding(objective, init['objective_id'])
        with registry.connect(REGISTRY, context.remaining()) as watch, desktop.connect(
                VERSION, context.remaining()) as rpc:
            tools = SessionTools(rpc, SESSION['session'], context, allowed=TOOLS,
                                 before_mutation=lambda: check_revision(watch, init['objective_id'], binding, context))
            provider = RelayDecision(channel) if init['provider'] == 'model' else SyntheticDecision()
            outcome = run_operator(objective['text'], tools, provider, context, max_steps=init['max_steps'])
        stream.settimeout(5)
        channel.send(dict(result=outcome, binding=binding))


def isolated(session, endpoint, oid, registry_token, desktop_token, planner, objective, *, seconds, max_steps):
    command = sandbox_rpc(session.endpoint, endpoint) + ['-m', 'tools.application_mission_demo', '--inside']
    parent, child = socket.socketpair()
    with parent, child, subprocess.Popen(command, stdin=child, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, env={'PATH': '/usr/bin'}) as process:
        child.close()
        channel = DeadlineChannel(parent)
        context = PlanningContext(monotonic() + seconds + 5, Event())
        try:
            parent.settimeout(5)
            channel.send(dict(objective_id=oid, registry_credential=registry_token,
                              desktop_credential=desktop_token, provider='model' if planner else 'synthetic',
                              seconds=seconds, max_steps=max_steps))
            for _ in range(max_steps + 1):
                request = channel.receive(context.remaining())
                if request.keys() == {'result', 'binding'}:
                    if process.wait(timeout=5) != 0:
                        raise ValueError('operator_exit_failed')
                    return request
                if (planner is None or request.keys() != {'objective', 'tools', 'observations'}
                        or request['objective'] != objective or type(request['tools']) is not dict
                        or not request['tools'].keys() <= TOOLS or type(request['observations']) is not list):
                    raise ValueError('unexpected_operator_request')
                try:
                    response = {'candidate': planner.complete(SYSTEM, request, context)}
                except PlanningStopped as error:
                    response = dict(outcome=error.outcome, reason=error.reason)
                parent.settimeout(5)
                channel.send(response)
            raise ValueError('relay_step_limit')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def provision(session, credentials, *, seconds=175):
    grants = []
    with Client(session.endpoint, credentials['owner']).connect(VERSION, 12) as rpc:
        seed = writable(rpc)
        confirmed(rpc, 'workspace.write', **seed, path=ARTIFACT, text='')
        rpc.call('release', **seed)
        for actor in ('delegate', 'observer'):
            ttl = seconds if actor == 'delegate' else 180
            scope = [grant(rpc, actor, 'session.discover', ttl=ttl),
                     grant(rpc, actor, 'workspace.read', 'workspace', ttl=ttl)]
            if actor == 'delegate':
                grants.extend(scope)
            for app in ('calculator', 'editor'):
                ident = grant(rpc, actor, 'desktop.observe', 'app:' + app, ttl=ttl)
                if actor == 'delegate':
                    grants.append(ident)
        for app in ('calculator', 'editor'):
            for capability in ('app.launch', 'desktop.control'):
                grants.append(grant(rpc, 'delegate', capability, 'app:' + app, ttl=seconds))
        grants.append(grant(rpc, 'delegate', 'workspace.write', 'workspace', ttl=seconds))
    return dict(issuer='owner', principal='delegate', grant_ids=grants,
                approval='automatic', supervision='autonomous', grant_seconds=seconds)


def independent_observation(session, credential):
    with Client(session.endpoint, credential).connect(VERSION, 12) as rpc:
        artifact = rpc.call('workspace.read', **SESSION, path=ARTIFACT)['text']
        try:
            texts = [read_text(rpc, entry) for entry in text_entries(rpc, 'calculator')]
        except (Fault, ValueError):
            texts = []
    return artifact, texts


def receipt_evidence(session, owner, outcome):
    receipts = outcome.get('operation_receipts', outcome.get('tool_calls', []))
    confirmed_ids = []
    with Client(session.endpoint, owner).connect(VERSION, 10) as rpc:
        for row in receipts:
            if row['state'] == 'confirmed' and 'operation_id' in row:
                try:
                    state = rpc.call('operation.status', **SESSION, operation=row['operation_id'])
                except Fault as error:
                    if error.message != 'operation_unavailable':
                        raise
                    continue
                if state['status'] == 'confirmed':
                    confirmed_ids.append(row['operation_id'])
    return confirmed_ids


def demonstrate(planner=None, *, login=None, seconds=120, max_steps=48, output_bytes=1048576):
    with TemporaryDirectory(prefix='lbmission-', dir='/tmp') as directory:
        root = Path(directory)
        registry_root = root / 'registry'
        registry_root.mkdir(mode=0o700)
        identities = Identities()
        credentials = identities.provision()
        objective = REAL_OBJECTIVE if login or planner else OBJECTIVE
        session = Instance(root, identities.manifest())
        timings = dict(seconds=seconds, decision_limit=max_steps)
        try:
            with fixture(registry_root, objective, delegated=False, objective_ttl=min(180, seconds + 10)) as (
                    endpoint, token, _, _, oid, policy, _):
                delegation = provision(session, credentials, seconds=seconds)
                started = monotonic()
                if login:
                    reply = codex_round(root, session, endpoint, oid, token, credentials['delegate'], login,
                                       seconds=seconds, max_steps=max_steps, output_bytes=output_bytes)
                else:
                    reply = isolated(session, endpoint, oid, token, credentials['delegate'], planner, objective,
                                     seconds=seconds, max_steps=max_steps)
                timings['elapsed_seconds'] = round(monotonic() - started, 3)
                with Client(endpoint, token).connect(REGISTRY, 5) as rpc:
                    accepted = rpc.call('objective.status', objective_id=oid)
                if (accepted['state'] != 'accepted' or accepted['issuer_id'] != policy.objective_issuer
                        or reply['binding'] != objective_binding(accepted, oid)):
                    raise ValueError('operator_binding_mismatch')
                observed, displays = independent_observation(session, credentials['observer'])
                outcome = reply['result']
                confirmed_ids = receipt_evidence(session, credentials['owner'], outcome)
        finally:
            session.stop()

        report = OperatorReport.parse(outcome['assessment'])
        binding = Binding(**reply['binding'], environment_id=session.id,
                          executor_principal=policy.executor_principal)
        effects, criteria = [], []
        if displays.count('65') == 1 and not any(value and value != '65' for value in displays):
            effects.append(dict(subject='calculator.display', value='65', verifier='independent_atspi_observer',
                                observer='observer', environment_id=session.id))
        persisted = (session.workspace / ARTIFACT).read_bytes()
        evidence = None
        equation_matched = False
        if observed.encode() == persisted and session.phase == 'stopped':
            equation_matched = bool(re.search(r'(?<![\w.])27\s*\+\s*38\s*=\s*65(?!\w|\.\d)', observed))
            evidence = dict(subject=ARTIFACT, sha256=sha256(persisted).hexdigest(), size=len(persisted),
                            verifier='independent_workspace_read_and_disk_after_session_stop',
                            observer='observer', environment_id=session.id, equation_verified=equation_matched)
            effects.append(evidence)
        if objective == OBJECTIVE:
            criteria.append(artifact_line_criterion(ARTIFACT, EXPECTED_LINE, principal=policy.objective_issuer,
                                                    evidence=evidence, text=observed))
        codex_evidence = True
        if login:
            actions = {row.get('action') for row in outcome['tool_calls'] if row.get('operation_id') in confirmed_ids}
            codex_evidence = outcome['codex']['boundary_checked'] and {'click', 'page.save'} <= actions
        passed = (report.outcome == 'completed' and len(effects) == 2 and equation_matched and
                  bool(confirmed_ids) and codex_evidence and
                  all(criterion['status'] == 'satisfied' for criterion in criteria))
        contract = record(binding, delegation=delegation, execution='stopped', effects=effects,
                          criteria=criteria, report=report,
                          evidence=[dict(kind='desktop_session', id=session.id),
                                    dict(kind='registry_objective', id=oid, revision=accepted['revision'],
                                         accepted_via='confined_operator_binding' if login else 'reference_operator'),
                                    dict(kind='confirmed_bridge_operations', ids=confirmed_ids)])
        return dict(classification='LOCAL FUNCTIONAL GO' if passed else 'PARTIAL',
                    provider='codex_cli' if login else 'chat_completions' if planner else 'synthetic_scripted',
                    model=login[1] if login else planner.model if planner else None,
                    intervention_during_execution=False, limits=timings, objective=objective,
                    contract=contract, operator=outcome)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=('synthetic', 'model', 'codex'), default='synthetic')
    parser.add_argument('--auth-file', type=Path, help='Dedicated Codex operator auth.json, outside the worktree')
    parser.add_argument('--model', help='Explicit Codex model enabled for the dedicated sign-in')
    parser.add_argument('--probe', action='store_true', help='Check isolated Codex configuration without login or egress')
    parser.add_argument('--seconds', type=int, default=120, choices=range(10, 171), metavar='10..170')
    parser.add_argument('--max-steps', type=int, default=48, choices=range(1, 101), metavar='1..100')
    parser.add_argument('--decision-seconds', type=int, default=55, choices=range(1, 91), metavar='1..90')
    parser.add_argument('--response-tokens', type=int, default=1024, choices=range(128, 4097), metavar='128..4096')
    parser.add_argument('--response-bytes', type=int, default=24576, choices=range(4096, 65537), metavar='4096..65536')
    parser.add_argument('--output-bytes', type=int, default=1048576, metavar='65536..4194304', help='Total retained Codex output budget')
    parser.add_argument('--inside', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 65536 <= args.output_bytes <= 4194304:
        parser.error('--output-bytes outside 65536..4194304')
    if args.inside:
        inside()
        return 0
    try:
        planner, login = None, None
        if args.probe:
            with TemporaryDirectory(prefix='lbprobe-', dir='/tmp') as directory:
                report = codex.probe(Path(directory), PlanningContext(monotonic() + 20, Event()), CODEX_TOOLS)
        else:
            if args.provider == 'codex':
                auth = codex.check_auth(args.auth_file)
                if not args.model or not re.fullmatch(r'[a-zA-Z0-9._-]{1,80}', args.model):
                    raise PlanningStopped('failed', 'explicit_codex_model_required')
                login = (auth, args.model)
            elif args.provider == 'model':
                planner = ChatPlanner.from_environment(decision_seconds=args.decision_seconds,
                                                       response_bytes=args.response_bytes,
                                                       response_tokens=args.response_tokens)
            report = demonstrate(planner, login=login, seconds=args.seconds, max_steps=args.max_steps,
                                 output_bytes=args.output_bytes)
    except PlanningStopped as error:
        report = dict(classification='NOT RUN', provider=args.provider, reason=error.reason)
    except (AssertionError, EOFError, Fault, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report = dict(classification='BLOCKED', reason=error.message if isinstance(error, Fault)
                      else str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__)
    print(json.dumps(report, indent=2))
    return int(report['classification'] not in ('LOCAL FUNCTIONAL GO', 'PROFILE CHECK PASSED'))


if __name__ == '__main__':
    raise SystemExit(main())
