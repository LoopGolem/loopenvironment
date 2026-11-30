# SPDX-License-Identifier: Apache-2.0
"""Disposable Calculator and Text Editor mission with independent readback."""
import argparse
from hashlib import sha256
import json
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
from tools.loopbridge_desktop_demo import SESSION, grant, writable
from tools.semantic_task_demo import confirmed, read_text, text_entries
from tools.workspace_model import ChatPlanner
from tools.workspace_planner import PlanningContext, PlanningStopped
from tools.workspace_task import Client, accept_objective, objective_binding
from tools.workspace_task_demo import fixture, sandbox_rpc

OBJECTIVE = ('Open Calculator and calculate 27 + 38. Then open Text Editor, write a short report with '
             'the equation on its own line in the format A + B = RESULT, and save it in report.txt.')
ARTIFACT = 'report.txt'
EXPECTED_LINE = '27 + 38 = 65'
TOOLS = frozenset(('apps_list', 'windows_list', 'element_summary', 'element_actions', 'element_get_text',
                   'app_launch', 'app_open_document', 'element_invoke', 'element_set_text',
                   'workspace_list', 'workspace_read'))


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


def inside():
    with socket.socket(fileno=0) as stream:
        channel = DeadlineChannel(stream)
        init = channel.receive(5)
        context = PlanningContext(monotonic() + 120, Event())
        registry = Client('/bridge/workspace-effect.sock', init['registry_credential'])
        desktop = Client('/bridge/control.sock', init['desktop_credential'])
        objective = accept_objective(registry, init['objective_id'], context)
        if objective['state'] != 'accepted':
            raise Fault(-32001, 'objective_unavailable')
        binding = objective_binding(objective, init['objective_id'])
        with registry.connect(REGISTRY, context.remaining()) as watch, desktop.connect(
                VERSION, context.remaining()) as rpc:
            def still_accepted():
                watch.timeout = context.remaining()
                current = watch.call('objective.status', objective_id=init['objective_id'])
                if current['state'] != 'accepted' or objective_binding(current, init['objective_id']) != binding:
                    raise PlanningStopped('cancelled', 'accepted_revision_unavailable')

            tools = SessionTools(rpc, SESSION['session'], context, allowed=TOOLS, before_mutation=still_accepted)
            provider = RelayDecision(channel) if init['provider'] == 'model' else SyntheticDecision()
            outcome = run_operator(objective['text'], tools, provider, context)
        stream.settimeout(5)
        channel.send(dict(result=outcome, binding=binding))


def isolated(session, endpoint, oid, registry_token, desktop_token, planner):
    command = sandbox_rpc(session.endpoint, endpoint) + ['-m', 'tools.application_mission_demo', '--inside']
    parent, child = socket.socketpair()
    with parent, child, subprocess.Popen(command, stdin=child, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, env={'PATH': '/usr/bin'}) as process:
        child.close()
        channel = DeadlineChannel(parent)
        context = PlanningContext(monotonic() + 125, Event())
        try:
            parent.settimeout(5)
            channel.send(dict(objective_id=oid, registry_credential=registry_token,
                              desktop_credential=desktop_token, provider='model' if planner else 'synthetic'))
            for _ in range(49):
                request = channel.receive(context.remaining())
                if request.keys() == {'result', 'binding'}:
                    if process.wait(timeout=5) != 0:
                        raise ValueError('operator_exit_failed')
                    return request
                if (planner is None or request.keys() != {'objective', 'tools', 'observations'}
                        or request['objective'] != OBJECTIVE or type(request['tools']) is not dict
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


def provision(session, credentials):
    grants = []
    with Client(session.endpoint, credentials['owner']).connect(VERSION, 12) as rpc:
        seed = writable(rpc)
        confirmed(rpc, 'workspace.write', **seed, path=ARTIFACT, text='')
        rpc.call('release', **seed)
        for actor in ('delegate', 'observer'):
            scope = [grant(rpc, actor, 'session.discover'),
                     grant(rpc, actor, 'workspace.read', 'workspace')]
            if actor == 'delegate':
                grants.extend(scope)
            for app in ('calculator', 'editor'):
                ident = grant(rpc, actor, 'desktop.observe', 'app:' + app)
                if actor == 'delegate':
                    grants.append(ident)
        for app in ('calculator', 'editor'):
            for capability in ('app.launch', 'desktop.control'):
                grants.append(grant(rpc, 'delegate', capability, 'app:' + app))
        grants.append(grant(rpc, 'delegate', 'workspace.write', 'workspace'))
    return dict(issuer='owner', principal='delegate', grant_ids=grants,
                approval='automatic', supervision='autonomous')


def independent_observation(session, credential):
    with Client(session.endpoint, credential).connect(VERSION, 12) as rpc:
        artifact = rpc.call('workspace.read', **SESSION, path=ARTIFACT)['text']
        try:
            texts = [read_text(rpc, entry) for entry in text_entries(rpc, 'calculator')]
        except (Fault, ValueError):
            texts = []
    return artifact, texts


def demonstrate(planner=None):
    with TemporaryDirectory(prefix='lbmission-', dir='/tmp') as directory:
        root = Path(directory)
        registry_root = root / 'registry'
        registry_root.mkdir(mode=0o700)
        identities = Identities()
        credentials = identities.provision()
        with fixture(registry_root, OBJECTIVE, delegated=False) as (endpoint, token, _, _, oid, policy, _):
            session = Instance(root, identities.manifest())
            try:
                delegation = provision(session, credentials)
                reply = isolated(session, endpoint, oid, token, credentials['delegate'], planner)
                with Client(endpoint, token).connect(REGISTRY, 5) as rpc:
                    accepted = rpc.call('objective.status', objective_id=oid)
                if (accepted['state'] != 'accepted' or accepted['issuer_id'] != policy.objective_issuer
                        or reply['binding'] != objective_binding(accepted, oid)):
                    raise ValueError('operator_binding_mismatch')
                observed, displays = independent_observation(session, credentials['observer'])
            finally:
                session.stop()

            outcome = reply['result']
            report = OperatorReport.parse(outcome['assessment'])
            binding = Binding(**reply['binding'], environment_id=session.id,
                              executor_principal=policy.executor_principal)
            effects = []
            if displays.count('65') == 1 and not any(value and value != '65' for value in displays):
                effects.append(dict(subject='calculator.display', value='65', verifier='independent_atspi_observer',
                                    observer='observer', environment_id=session.id))
            persisted = (session.workspace / ARTIFACT).read_bytes()
            evidence = None
            if observed.encode() == persisted and session.phase == 'stopped':
                evidence = dict(subject=ARTIFACT, sha256=sha256(persisted).hexdigest(), size=len(persisted),
                                verifier='independent_workspace_read_and_disk_after_session_stop',
                                observer='observer', environment_id=session.id)
                effects.append(evidence)
            criterion = artifact_line_criterion(ARTIFACT, EXPECTED_LINE, principal=policy.objective_issuer,
                                                evidence=evidence, text=observed)
            passed = (report.outcome == 'completed' and len(effects) == 2
                      and criterion['status'] == 'satisfied')
            contract = record(binding, delegation=delegation, execution='stopped', effects=effects,
                              criteria=[criterion], report=report,
                              evidence=[dict(kind='desktop_session', id=session.id),
                                        dict(kind='registry_objective', id=oid, revision=accepted['revision'])])
            return dict(classification='LOCAL FUNCTIONAL GO' if passed else 'PARTIAL',
                        provider='chat_completions' if planner else 'synthetic_scripted',
                        objective=OBJECTIVE, contract=contract, operator=outcome)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=('synthetic', 'model'), default='synthetic')
    parser.add_argument('--inside', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inside:
        inside()
        return 0
    try:
        planner = ChatPlanner.from_environment() if args.provider == 'model' else None
        report = demonstrate(planner)
    except PlanningStopped as error:
        report = dict(classification='NOT RUN', provider='chat_completions', reason=error.reason)
    except (AssertionError, EOFError, Fault, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report = dict(classification='BLOCKED', reason=error.message if isinstance(error, Fault)
                      else str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__)
    print(json.dumps(report, indent=2))
    return int(report['classification'] != 'LOCAL FUNCTIONAL GO')


if __name__ == '__main__':
    raise SystemExit(main())
