# SPDX-License-Identifier: Apache-2.0
"""Run scoped objectives in a disposable desktop with independent readback."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import re
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, time

from experiments.objective_registry import RegistryError, _validate_text
from experiments.registry_rpc import MAX_TEXT_BYTES, VERSION as REGISTRY
from loopbridge.catalog import STANDARD_APPS
from loopbridge.identity import Identities
from loopbridge.mission_runtime import MAX_MISSION_SECONDS, MissionRuntime
from loopbridge.private_session import Instance
from loopbridge.protocol import DeadlineChannel, Fault, VERSION
from loopbridge.task_contract import (Binding, OperatorReport, artifact_line_criterion, digest_criterion,
                                      record, valid_digest)
from loopbridge.workspace import Workspace
from tools.application_model import RelayDecision, SYSTEM
from tools.application_operator import SEMANTIC_TOOLS, SessionTools, run_operator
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
FOLLOWUPS = {
    'browser': ('Use the packaged offline Firefox record catalogue to find the Harbor records in the North '
                'region. Save a short report with each record ID, name and count in harbor-report.txt.',
                'browser', 'harbor-report.txt',
                {'web_open', 'web_discover', 'web_navigate', 'web_activate', 'web_set_text', 'web_select',
                 'workspace_write', 'workspace_read', 'workspace_list', 'windows_list'}),
    'files': ('Use Nautilus to open the drafts directory in the enrolled workspace and select report.txt. '
              'Check that the intended document is selected.',
              'files', 'drafts/report.txt',
              {'app_open_directory', 'windows_list', 'workspace_list', 'element_summary',
               'element_get_selection', 'element_select'}),
}
EXPECTED_LINE = '27 + 38 = 65'
TOOLS = frozenset(('apps_list', 'windows_list', 'element_summary', 'element_actions', 'element_get_text',
                   'app_launch', 'app_open_document', 'element_invoke', 'element_set_text',
                   'workspace_list', 'workspace_read'))
CODEX_TOOLS = TOOLS | codex.CONTROL | {'sessions_list', 'session_features', 'operation_status',
                                     'element_find', 'element_inspect'}
CUSTOM_TOOLS = SEMANTIC_TOOLS | {'session_access', 'session_features', 'sessions_list', 'operation_status'}


@dataclass(frozen=True)
class ApplicationObjective:
    text: str
    apps: tuple[str, ...]
    artifact: str | None = None
    expected_digest: str | None = None
    workspace_write: bool = False

    def __post_init__(self):
        try:
            _validate_text(self.text, MAX_TEXT_BYTES, multiline=True)
        except RegistryError:
            raise ValueError('invalid_objective_text') from None
        if not self.apps or not set(self.apps) <= STANDARD_APPS or len(set(self.apps)) != len(self.apps):
            raise ValueError('invalid_application_scope')
        if self.artifact is not None:
            Workspace.components(self.artifact)
            if len(self.artifact) > 128:
                raise ValueError('invalid_workspace_path')
        if self.expected_digest is not None and (self.artifact is None or not valid_digest(self.expected_digest)):
            raise ValueError('invalid_artifact_criterion')

    def tools(self):
        return CUSTOM_TOOLS | ({'workspace_write'} if self.workspace_write else set())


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



def check_revision(rpc, binding, context):
    rpc.timeout = min(5, context.remaining())
    try:
        current = rpc.call('objective.execution', objective_id=binding['objective_id'],
                           executor_id=binding['executor_id'], expected_revision=binding['accepted_revision'])
        if current['state'] == 'accepted' and objective_binding(current, current['id']) == binding:
            return
    except (Fault, EOFError, OSError, AssertionError):
        pass
    raise PlanningStopped('cancelled', 'accepted_revision_unavailable')


def codex_round(root, session, endpoint, oid, registry_token, desktop_token, login,
                *, seconds, max_steps, output_bytes, tools=CODEX_TOOLS,
                delegation_deadline, operation_timeout, provider_idle):
    context = PlanningContext(monotonic() + seconds, Event())
    registry = Client(endpoint, registry_token)
    acceptance = PlanningContext(min(context.deadline, monotonic() + 10), context.cancelled)
    objective = accept_objective(registry, oid, acceptance)
    if objective['state'] != 'accepted':
        raise Fault(-32001, 'objective_unavailable')
    binding = objective_binding(objective, oid)
    objective_deadline = monotonic() + max(0, objective['expires_unix_ms'] / 1000 - time())
    lease_deadline = min(delegation_deadline, objective_deadline)

    def before_mutation():
        if monotonic() >= lease_deadline:
            raise PlanningStopped('expired', 'mutation_authority_expired')
        # Registry transport is short-lived and stays independent of the desktop lease connection.
        try:
            with registry.connect(REGISTRY, min(5, context.remaining())) as watch:
                check_revision(watch, binding, context)
        except (Fault, EOFError, OSError, AssertionError):
            raise PlanningStopped('cancelled', 'accepted_revision_unavailable') from None

    before_mutation()
    with Client(session.endpoint, desktop_token).connect(VERSION, min(5, context.remaining())) as rpc:
        server = codex.MissionMCP(rpc, tools, context, max_steps, before_mutation,
                                  operation_timeout=operation_timeout, lease_deadline=lease_deadline)
        outcome = codex.run(root, *login, objective['text'], server, output_bytes=output_bytes,
                            provider_idle=provider_idle)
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
            check_revision(watch, binding, context)
            tools = SessionTools(rpc, SESSION['session'], context, allowed=frozenset(init['tools']),
                                 before_mutation=lambda: check_revision(watch, binding, context))
            provider = RelayDecision(channel) if init['provider'] == 'model' else SyntheticDecision()
            outcome = run_operator(objective['text'], tools, provider, context, max_steps=init['max_steps'])
        stream.settimeout(5)
        channel.send(dict(result=outcome, binding=binding))


def isolated(session, endpoint, oid, registry_token, desktop_token, planner, objective, *, seconds, max_steps,
             tools=TOOLS):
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
                              seconds=seconds, max_steps=max_steps, tools=sorted(tools)))
            for _ in range(max_steps + 1):
                request = channel.receive(context.remaining())
                if request.keys() == {'result', 'binding'}:
                    if process.wait(timeout=5) != 0:
                        raise ValueError('operator_exit_failed')
                    return request
                if (planner is None or request.keys() != {'objective', 'tools', 'observations'}
                        or request['objective'] != objective or type(request['tools']) is not dict
                        or not request['tools'].keys() <= tools or type(request['observations']) is not list):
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


def provision(session, credentials, *, seconds, observer_seconds, apps, artifact, workspace_write):
    grants = []
    with Client(session.endpoint, credentials['owner']).connect(VERSION, 12) as rpc:
        if artifact is not None:
            seed = writable(rpc)
            parts = Workspace.components(artifact)
            for end in range(1, len(parts)):
                confirmed(rpc, 'workspace.mkdir', **seed, path='/'.join(parts[:end]))
            confirmed(rpc, 'workspace.write', **seed, path=artifact, text='')
            rpc.call('release', **seed)
        for actor in ('delegate', 'observer'):
            ttl = seconds if actor == 'delegate' else observer_seconds
            scope = [grant(rpc, actor, 'session.discover', ttl=ttl),
                     grant(rpc, actor, 'workspace.read', 'workspace', ttl=ttl)]
            if actor == 'delegate':
                grants.extend(scope)
            for app in apps:
                ident = grant(rpc, actor, 'desktop.observe', 'app:' + app, ttl=ttl)
                if actor == 'delegate':
                    grants.append(ident)
        for app in apps:
            for capability in ('app.launch', 'desktop.control'):
                grants.append(grant(rpc, 'delegate', capability, 'app:' + app, ttl=seconds))
        if workspace_write:
            grants.append(grant(rpc, 'delegate', 'workspace.write', 'workspace', ttl=seconds))
    return dict(issuer='owner', principal='delegate', grant_ids=grants,
                apps=list(apps), workspace_write=workspace_write,
                approval='automatic', supervision='autonomous', grant_seconds=seconds)


def independent_observation(session, credential):
    with Client(session.endpoint, credential).connect(VERSION, 12) as rpc:
        artifact = rpc.call('workspace.read', **SESSION, path=ARTIFACT)['text']
        try:
            texts = [read_text(rpc, entry) for entry in text_entries(rpc, 'calculator')]
        except (Fault, ValueError):
            texts = []
    return artifact, texts


def observe_artifact(session, credential, artifact):
    if artifact is not None:
        try:
            with Client(session.endpoint, credential).connect(VERSION, 12) as rpc:
                return rpc.call('workspace.read', **SESSION, path=artifact)['text']
        except (Fault, EOFError, OSError, AssertionError):
            pass
    return None


def persisted_artifact(session, artifact, observed):
    if artifact is None or observed is None or session.phase != 'stopped':
        return None
    try:
        workspace = Workspace(session.workspace)
        try:
            persisted = workspace.read(artifact)
        finally:
            workspace.close()
    except (OSError, ValueError):
        return None
    if persisted != observed:
        return None
    content = persisted.encode()
    return dict(subject=artifact, sha256=sha256(content).hexdigest(), size=len(content),
                verifier='independent_workspace_read_and_disk_after_session_stop')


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


def observe_followup(session, credential, mission, artifact):
    from tools.application_compat_demo import call, nautilus_table, page

    with Client(session.endpoint, credential).connect(VERSION, 12) as rpc:
        observed = rpc.call('workspace.read', **SESSION, path=artifact)['text']
        reader = SessionTools(rpc, SESSION['session'], PlanningContext(monotonic() + 12, Event()))
        reader.catalogue()
        try:
            if mission == 'files':
                selection = call(reader, 'element_get_selection', ref=nautilus_table(reader))
                items = call(reader, 'workspace_list', directory='drafts', offset=0)['entries']
                return observed, dict(indices=selection['indices'], items=items)
            results = page(reader)
            tables = [table['rows'] for table in results['tables'] if table['name'] == 'Search results']
            return observed, dict(rows=tables[0] if len(tables) == 1 and results['page'] == 'results' else [])
        except (Fault, RuntimeError, ValueError):
            return observed, {}


def followup_effects(mission, observed, state, persisted, artifact, confirmed, outcome):
    definite = {row['tool'] for row in outcome['tool_calls'] if row.get('operation_id') in confirmed}
    if mission == 'files':
        selected = state.get('indices') == [0] and state.get('items') == [dict(name='report.txt', kind='file')]
        passed = selected and {'app_open_directory', 'element_select'} <= definite
        return ([dict(subject=artifact, selected_index=0, verifier='independent_atspi_selection')]
                if selected else []), passed
    expected = {'R-101': ('Harbor sensor', 12), 'R-104': ('Harbor gateway', 9)}
    rows = state.get('rows', [])
    verified = {(row[0], row[1], row[2], str(row[3])) for row in rows} == {
        (ident, name, 'north', str(count)) for ident, (name, count) in expected.items()}
    report_matches = all(
        any(ident in line.upper() and name.lower() in line.lower() and re.search(rf'\b{count}\b', line)
            for line in observed.splitlines())
        for ident, (name, count) in expected.items())
    effects = [dict(subject='offline.results', record_ids=sorted(expected), verifier='independent_dom_observer')] if verified else []
    if observed.encode() == persisted and report_matches:
        effects.append(dict(subject=artifact, sha256=sha256(persisted).hexdigest(), size=len(persisted),
                            verifier='independent_workspace_read_and_disk_after_session_stop'))
    return effects, len(effects) == 2 and {'web_activate', 'workspace_write'} <= definite


def demonstrate(planner=None, *, login=None, seconds=120, max_steps=48, output_bytes=1048576, mission='calculator',
                runtime=None, delegation_seconds=None, provider_idle=60, custom=None):
    with TemporaryDirectory(prefix='lbmission-', dir='/tmp') as directory:
        root = Path(directory)
        registry_root = root / 'registry'
        registry_root.mkdir(mode=0o700)
        identities = Identities()
        credentials = identities.provision()
        objective = REAL_OBJECTIVE if login or planner else OBJECTIVE
        apps, artifact, tools = ('calculator', 'editor'), ARTIFACT, CODEX_TOOLS if login else TOOLS
        workspace_write = True
        if custom is not None:
            if not login and not planner:
                raise ValueError('custom_objective_requires_decision_provider')
            mission = 'custom'
            objective, apps, artifact = custom.text, custom.apps, custom.artifact
            tools, workspace_write = custom.tools(), custom.workspace_write
            if login:
                tools |= codex.CONTROL
        elif mission in FOLLOWUPS:
            objective, app, artifact, palette = FOLLOWUPS[mission]
            apps = (app,)
            tools = palette | codex.CONTROL | {'apps_list', 'sessions_list', 'session_features'}
            workspace_write = mission != 'files'
        session = Instance(root, identities.manifest(), mission_runtime=runtime)
        grant_seconds = delegation_seconds if delegation_seconds is not None else seconds
        registry_ttl = seconds + 60 if runtime else 180
        observer_seconds = seconds + 45 if runtime else 180
        timings = dict(seconds=seconds, decision_limit=max_steps)
        if runtime:
            timings.update(delegation_seconds=grant_seconds, operation_seconds=runtime.operation_seconds,
                           capability_seconds=runtime.capability_seconds, model_idle_seconds=provider_idle)
        try:
            with fixture(registry_root, objective, delegated=False,
                         objective_ttl=min(MAX_MISSION_SECONDS if runtime else 180, seconds + 10),
                         registry_ttl=registry_ttl) as (
                    endpoint, token, _, _, oid, policy, _):
                granting = monotonic()
                delegation = provision(session, credentials, seconds=grant_seconds, observer_seconds=observer_seconds,
                                       apps=apps, artifact=artifact, workspace_write=workspace_write)
                started = monotonic()
                if login:
                    reply = codex_round(root, session, endpoint, oid, token, credentials['delegate'], login,
                                       seconds=seconds, max_steps=max_steps, output_bytes=output_bytes, tools=tools,
                                       delegation_deadline=granting + grant_seconds,
                                       operation_timeout=max((runtime.operation_seconds,
                                                              *runtime.capability_seconds.values())) if runtime else 32,
                                       provider_idle=provider_idle)
                else:
                    reply = isolated(session, endpoint, oid, token, credentials['delegate'], planner, objective,
                                     seconds=seconds, max_steps=max_steps, tools=tools)
                timings['elapsed_seconds'] = round(monotonic() - started, 3)
                with Client(endpoint, token).connect(REGISTRY, 5) as rpc:
                    accepted = rpc.call('objective.status', objective_id=oid)
                if (accepted['state'] != 'accepted' or accepted['issuer_id'] != policy.objective_issuer
                        or reply['binding'] != objective_binding(accepted, oid)):
                    raise ValueError('operator_binding_mismatch')
                if custom is not None:
                    observed = observe_artifact(session, credentials['observer'], artifact)
                elif mission in FOLLOWUPS:
                    observed, state = observe_followup(session, credentials['observer'], mission, artifact)
                else:
                    observed, displays = independent_observation(session, credentials['observer'])
                outcome = reply['result']
                confirmed_ids = receipt_evidence(session, credentials['owner'], outcome)
        finally:
            session.stop()

        report = OperatorReport.parse(outcome['assessment'])
        binding = Binding(**reply['binding'], environment_id=session.id,
                          executor_principal=policy.executor_principal)
        effects, criteria = [], []
        if custom is not None:
            artifact_evidence = persisted_artifact(session, artifact, observed)
            if artifact_evidence is not None:
                effects.append(artifact_evidence)
            if custom.expected_digest is not None:
                criteria.append(digest_criterion(artifact, custom.expected_digest, origin='owner',
                                                 principal=policy.objective_issuer, evidence=artifact_evidence))
            passed = (bool(criteria) and all(row['status'] == 'satisfied' for row in criteria)
                      and report.outcome == 'completed' and (not login or outcome['codex']['boundary_checked']))
        elif mission in FOLLOWUPS:
            effects, passed = followup_effects(mission, observed, state, (session.workspace / artifact).read_bytes(),
                                              artifact, confirmed_ids, outcome)
            passed = passed and report.outcome == 'completed' and outcome['codex']['boundary_checked']
        else:
            if displays.count('65') == 1 and not any(value and value != '65' for value in displays):
                effects.append(dict(subject='calculator.display', value='65', verifier='independent_atspi_observer',
                                    observer='observer', environment_id=session.id))
            persisted = (session.workspace / artifact).read_bytes()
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
        operator_receipts = outcome['tool_calls'] if login else outcome['operation_receipts']
        receipts_verified = all(row.get('operation_id') in confirmed_ids for row in operator_receipts
                                if row.get('kind', 'mutation') == 'mutation' and row['state'] == 'confirmed')
        passed = passed and session.phase == 'stopped' and receipts_verified and not outcome.get('receipts_omitted')
        contract = record(binding, delegation=delegation, execution=session.phase, effects=effects,
                          criteria=criteria, report=report,
                          evidence=[dict(kind='desktop_session', id=session.id),
                                    dict(kind='registry_objective', id=oid, revision=accepted['revision'],
                                         accepted_via='confined_operator_binding' if login else 'reference_operator'),
                                    dict(kind='confirmed_bridge_operations', ids=confirmed_ids)])
        result = dict(classification='LOCAL FUNCTIONAL GO' if passed else 'PARTIAL', mission=mission,
                      provider='codex_cli' if login else 'chat_completions' if planner else 'synthetic_scripted',
                      model=login[1] if login else planner.model if planner else None,
                      intervention_during_execution=False, limits=timings, contract=contract, operator=outcome)
        if custom is None:
            result['objective'] = objective
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=('synthetic', 'model', 'codex'), default='synthetic')
    parser.add_argument('--auth-file', type=Path, help='Dedicated Codex operator auth.json, outside the worktree')
    parser.add_argument('--mission', choices=('calculator', 'browser', 'files'))
    parser.add_argument('--objective-file', type=Path, help='UTF-8 objective supplied by the disposable owner')
    parser.add_argument('--app', action='append', choices=sorted(STANDARD_APPS), help='Grant a custom mission this app')
    parser.add_argument('--artifact', help='Seed and independently read this relative UTF-8 workspace path')
    parser.add_argument('--expected-sha256', help='Optional owner criterion for the enrolled artifact')
    parser.add_argument('--workspace-write', action='store_true', help='Authorize writes inside the custom workspace')
    parser.add_argument('--model', help='Explicit Codex model enabled for the dedicated sign-in')
    parser.add_argument('--probe', action='store_true', help='Check isolated Codex configuration without login or egress')
    parser.add_argument('--seconds', type=int, metavar='10..86400',
                        help='Mission clock. Default 3600 for Codex and 120 for reference providers')
    parser.add_argument('--delegation-seconds', type=int, help='Codex mission operator grant lifetime')
    parser.add_argument('--operation-seconds', type=int, metavar='1..120')
    parser.add_argument('--capability-timeout', action='append', default=[], metavar='CAPABILITY=SECONDS')
    parser.add_argument('--model-idle-seconds', type=int, choices=range(10, 601), metavar='10..600')
    parser.add_argument('--max-steps', type=int, choices=range(1, 401), metavar='1..400')
    parser.add_argument('--decision-seconds', type=int, default=55, choices=range(1, 91), metavar='1..90')
    parser.add_argument('--response-tokens', type=int, default=1024, choices=range(128, 4097), metavar='128..4096')
    parser.add_argument('--response-bytes', type=int, default=24576, choices=range(4096, 65537), metavar='4096..65536')
    parser.add_argument('--output-bytes', type=int, default=1048576, metavar='65536..4194304', help='Total retained Codex output budget')
    parser.add_argument('--inside', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.mission in FOLLOWUPS and args.provider != 'codex':
        parser.error('browser and files missions require --provider codex')
    if args.objective_file is not None:
        if args.mission or args.provider == 'synthetic' or not args.app or args.probe:
            parser.error('--objective-file requires an explicit model provider and --app')
    elif args.app or args.artifact is not None or args.expected_sha256 is not None or args.workspace_write:
        parser.error('custom scope options require --objective-file')
    default_seconds = 3600 if args.provider == 'codex' else 120
    seconds = args.seconds if args.seconds is not None else default_seconds
    if not 10 <= seconds <= (MAX_MISSION_SECONDS if args.provider == 'codex' else 170):
        parser.error('--seconds outside the selected provider policy')
    max_steps = args.max_steps if args.max_steps is not None else (100 if args.provider == 'codex' else 48)
    if args.provider != 'codex' and max_steps > 100:
        parser.error('reference providers support up to 100 steps')
    if args.provider != 'codex' and (args.operation_seconds is not None or args.capability_timeout
                                     or args.model_idle_seconds is not None):
        parser.error('operation and model idle policy options require Codex')
    if args.delegation_seconds is not None and (args.provider != 'codex' or not 1 <= args.delegation_seconds <= seconds):
        parser.error('--delegation-seconds requires Codex and must be within the mission duration')
    if not 65536 <= args.output_bytes <= 4194304:
        parser.error('--output-bytes outside 65536..4194304')
    if args.inside:
        inside()
        return 0
    try:
        planner, login, runtime, custom = None, None, None, None
        if args.probe:
            with TemporaryDirectory(prefix='lbprobe-', dir='/tmp') as directory:
                report = codex.probe(Path(directory), PlanningContext(monotonic() + 20, Event()), CODEX_TOOLS)
        else:
            if args.objective_file is not None:
                with args.objective_file.open('rb') as objective_file:
                    content = objective_file.read(MAX_TEXT_BYTES + 1)
                custom = ApplicationObjective(content.decode('utf-8'), tuple(args.app), args.artifact,
                                              args.expected_sha256, args.workspace_write)
            if args.provider == 'codex':
                auth = codex.check_auth(args.auth_file)
                if not args.model or not re.fullmatch(r'[a-zA-Z0-9._-]{1,80}', args.model):
                    raise PlanningStopped('failed', 'explicit_codex_model_required')
                login = (auth, args.model)
                overrides = {}
                for value in args.capability_timeout:
                    capability, sep, raw_seconds = value.partition('=')
                    if not sep or capability in overrides:
                        raise ValueError('invalid_capability_timeout')
                    overrides[capability] = int(raw_seconds)
                runtime = MissionRuntime(seconds, 60 if args.operation_seconds is None else args.operation_seconds, overrides)
            elif args.provider == 'model':
                planner = ChatPlanner.from_environment(decision_seconds=args.decision_seconds,
                                                       response_bytes=args.response_bytes,
                                                       response_tokens=args.response_tokens)
            report = demonstrate(planner, login=login, seconds=seconds, max_steps=max_steps,
                                 output_bytes=args.output_bytes, mission=args.mission or 'calculator', runtime=runtime,
                                 delegation_seconds=args.delegation_seconds, provider_idle=args.model_idle_seconds or 60,
                                 custom=custom)
    except PlanningStopped as error:
        report = dict(classification='NOT RUN', provider=args.provider, reason=error.reason)
    except (AssertionError, EOFError, Fault, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report = dict(classification='BLOCKED', reason=error.message if isinstance(error, Fault)
                      else str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__)
    print(json.dumps(report, indent=2))
    return int(report['classification'] not in ('LOCAL FUNCTIONAL GO', 'PROFILE CHECK PASSED'))


if __name__ == '__main__':
    raise SystemExit(main())
