# SPDX-License-Identifier: Apache-2.0
"""Owner-provisioned desktop runs with one Registry and submission interlock."""
from contextlib import contextmanager
from base64 import b64encode, b64decode
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from secrets import token_hex
import stat
from threading import Lock, RLock
from time import monotonic, time

from experiments.objective_registry import Permission, RegistryError
from experiments.registry_lab import RegistryLabBroker
from experiments.registry_rpc import ERROR_CODES, OPAQUE_ID, VERSION as REGISTRY, _matches
from loopbridge.adapter import Adapter
from loopbridge.authority import fail
from loopbridge.broker import Connection, Server
from loopbridge.catalog import CATALOG
from loopbridge.mcp import TOOLS, Tool, visible
from loopbridge.mission_runtime import LEASE_SECONDS, MissionRuntime
from loopbridge.protocol import Fault
from loopbridge.service import DESKTOP_SESSION, Journal, directory_lock, legacy_listener, private_directory
from loopbridge.task_contract import Binding, OperatorReport, digest_criterion, record, valid_digest
from loopbridge.workspace import MAX_SOURCE, Workspace
from loopbridge.presentation import CAPABILITY as VISUAL_CAPABILITY

VERSION = 'desktop-run/1'
MAX_RUNS = 16
MAX_CALLS = 256
MAX_CONTROLS = 32
MAX_MUTATIONS = 32
MAX_STORE_BYTES = 4 * 1024 * 1024
MAX_ARTIFACT_BYTES = 65536
MAX_MANIFEST_ARTIFACTS = 4
MAX_MANIFEST_BYTES = 131072
ARTIFACT_CHUNK_BYTES = 2048
SOURCE_PAGE_BYTES = 1024
SOURCE_TOOL = Tool('run.source_page', 'Read one UTF-8 page of an owner-enrolled source. Start at byte offset 0 and use next_offset until null.',
                   'session path offset:i')
TERMINAL = {'completed', 'cancelled', 'revoked', 'expired', 'interrupted', 'reconciliation_required'}
ACTIVE = {'running', 'stepping'}
EXECUTION_TOOLS = (
    'apps_list', 'windows_list', 'element_summary', 'element_find', 'element_get_text',
    'element_actions', 'element_get_value', 'element_get_selection', 'workspace_read', 'workspace_list',
    'app_launch', 'app_open_document', 'app_open_directory', 'element_invoke', 'element_set_text',
    'element_set_value', 'element_select', 'workspace_write', 'web_open', 'web_discover', 'web_navigate',
    'web_set_text', 'web_select', 'web_activate',
    'writer_read_text', 'writer_replace_text', 'writer_save',
)
SCHEMA = {
    'run.discover': set(),
    'run.current': set(),
    'run.admit': {'profile_id', 'objective_id', 'accepted_revision', 'request_id'},
    'run.visual.open': {'run_id', 'environment_id', 'session_id'},
    'run.visual.revoke': {'run_id'},
    'run.status': {'run_id'}, 'run.result': {'run_id'},
    'run.effects': {'run_id', 'offset'},
    'run.artifact': {'run_id', 'offset'},
    'run.artifacts': {'run_id'},
    'run.artifact.read': {'run_id', 'index', 'offset'},
    'run.tool': {'run_id', 'generation', 'request_id', 'tool', 'arguments'},
    'run.report': {'run_id', 'expected_revision', 'request_id', 'assessment'},
}
COMMANDS = {'run.start', 'run.pause', 'run.continue', 'run.step', 'run.cancel'}
SCHEMA.update({method: {'run_id', 'expected_revision', 'request_id'} for method in COMMANDS})


@dataclass(frozen=True)
class RunProfile:
    profile_id: str
    environment_id: str
    executor_id: str
    executor: str
    issuer: str
    supervisor: str
    observer: str
    operator_id: str
    apps: tuple
    expires_unix: int
    supervision: str = 'autonomous'
    approval: str = 'automatic'
    workspace_write: bool = False
    artifact: str | None = None
    expected_digest: str | None = None
    call_limit: int = 100
    artifact_delivery: bool = False
    artifact_manifest: tuple = ()
    source_manifest: dict | None = None
    visual: bool = False

    def __post_init__(self):
        ids = (self.profile_id, self.environment_id, self.executor_id, self.executor, self.issuer,
               self.supervisor, self.observer, self.operator_id)
        roles = (self.executor, self.issuer, self.supervisor, self.observer)
        if (not all(_matches(OPAQUE_ID, value) for value in ids) or len(set(roles)) != len(roles)
                or type(self.apps) not in (list, tuple) or not self.apps or not set(self.apps) <= CATALOG.keys()
                or len(set(self.apps)) != len(self.apps) or type(self.expires_unix) is not int
                or not 0 < self.expires_unix < 2**53 or self.approval not in ('automatic', 'manual')
                or self.supervision not in ('autonomous', 'supervised') or type(self.workspace_write) is not bool
                or type(self.call_limit) is not int or not 1 <= self.call_limit <= MAX_CALLS
                or type(self.artifact_delivery) is not bool or (self.artifact_delivery and self.artifact is None)):
            raise ValueError('invalid_run_profile')
        if type(self.visual) is not bool:
            raise ValueError('invalid_run_visual_policy')
        manifest = self.artifact_manifest
        if (type(manifest) not in (list, tuple) or len(manifest) > MAX_MANIFEST_ARTIFACTS
                or (manifest and (self.artifact is not None or self.artifact_delivery))):
            raise ValueError('invalid_run_artifact_manifest')
        for subject in ((self.artifact,) if self.artifact is not None else manifest):
            if type(subject) is not str or len(subject) > 128:
                raise ValueError('invalid_run_artifact')
            Workspace.components(subject)
        if len(set(manifest)) != len(manifest):
            raise ValueError('duplicate_run_artifact')
        sources = self.source_manifest
        if sources is not None and (
                type(sources) is not dict or not 1 <= len(sources) <= 8 or not manifest
                or any(type(name) is not str or len(Workspace.components(name)) != 1
                       or name in manifest or not valid_digest(digest) for name, digest in sources.items())):
            raise ValueError('invalid_source_manifest')
        if self.expected_digest is not None and (not self.artifact or not valid_digest(self.expected_digest)):
            raise ValueError('invalid_run_criterion')
        object.__setattr__(self, 'apps', tuple(self.apps))
        object.__setattr__(self, 'artifact_manifest', tuple(manifest))


class RunLedger:
    """One bounded snapshot, atomically replaced under the service authority lock."""
    def __init__(self, root, profile):
        self.journal = Journal(root)
        self.path = root / 'runs.json'
        self.failed = False
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as source:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                        or info.st_uid != os.getuid() or info.st_nlink != 1):
                    raise ValueError('unsafe_run_ledger')
                raw = source.read(MAX_STORE_BYTES + 1)
            if len(raw) > MAX_STORE_BYTES:
                raise ValueError('run_ledger_limit')
            ledger = json.loads(raw)
            if ledger['version'] != VERSION or ledger['profile'] != profile:
                raise ValueError('run_ledger_profile_mismatch')
            self.runs = ledger['runs']
            if type(self.runs) is not dict or len(self.runs) > MAX_RUNS:
                raise ValueError('invalid_run_ledger')
        except FileNotFoundError:
            self.runs = {}
        self.profile = profile
        for run in self.runs.values():
            pending = run['pending']
            if pending and pending['stage'] in ('submission_started', 'submitted'):
                run['effects'].append(self.effect(pending, 'uncertain'))
                run['state'] = 'reconciliation_required'
            else:
                if pending:
                    receipt = run['mutations'][pending['request_id']]
                    receipt[1] = dict(status='refused', reason='interrupted_before_submission')
                if run['state'] not in TERMINAL:
                    run['state'] = 'interrupted'
                elif pending is None:
                    continue
            run.update(pending=None, revision=run['revision'] + 1, generation=run['generation'] + 1)
        self.save()

    @staticmethod
    def effect(pending, state):
        return {key: pending[key] for key in ('operation', 'tool', 'request_id')} | dict(
            state=state, confirmed_after_fence=state == 'confirmed' and pending.get('fenced', False))

    def save(self):
        if self.failed:
            fail('run_storage_unavailable', -32046)
        try:
            raw = json.dumps(dict(version=VERSION, profile=self.profile, runs=self.runs), separators=(',', ':'))
            if len(raw.encode()) > MAX_STORE_BYTES:
                raise OSError('run_ledger_limit')
            self.journal.write(self.path, raw)
        except OSError:
            self.failed = True
            fail('run_storage_unavailable', -32046)


@dataclass
class ToolCall:
    run: dict
    generation: int
    external: Connection
    internal: Connection


def signature(method, params):
    raw = json.dumps([method, params], sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return sha256(raw).hexdigest()


class DesktopRunBroker(RegistryLabBroker):
    """An opt-in, single-session broker. Only Registry and run RPC enter this profile."""
    versions = wire_versions = (REGISTRY, VERSION)

    def __init__(self, identities, adapters, uid, journal, *, profile, runtime, verifiers, state, session_id,
                 workspace, create=True, wall_clock=time, clock=monotonic, presentation=None):
        self.fence_lock = RLock()
        self.profile, self.runtime, self.wall_clock = profile, runtime, wall_clock
        self.session_id, self.workspace_path = session_id, workspace
        self.tool_lock = Lock()
        self.calling = None
        self.desktop_connection = None
        self.desktop_generation = None
        self.deadlines = {}
        self.visual_grants = {}
        super().__init__(identities, adapters, uid, journal, verifiers=verifiers, database=state / 'registry.sqlite3',
                         wall_clock=wall_clock, clock=clock, create=create, authority_lock=self.fence_lock,
                         grant_clock=wall_clock, catalog=profile.apps, workspace=True, mission_runtime=runtime,
                         presentation=presentation if profile.visual else None)
        self.executor_identity = self.access.enrolled_principal(profile.executor)
        for principal in (profile.issuer, profile.supervisor, profile.observer):
            self.access.enrolled_principal(principal)
        for principal, permissions in (
                (profile.issuer, (Permission.REGISTER, Permission.AUTHOR_OBJECTIVE,
                                  Permission.READ_OBJECTIVE, Permission.READ_EXECUTOR)),
                (profile.executor, (Permission.CONFIRM, Permission.READ_OBJECTIVE, Permission.RESPOND_TO_OBJECTIVE)),
                (profile.supervisor, (Permission.MANAGE_EXECUTOR, Permission.READ_EXECUTOR))):
            for permission in permissions:
                self.access.policy.grant(principal, permission, profile.executor_id, expires_at=profile.expires_unix)
        pinned_profile = asdict(profile)
        if not profile.artifact_delivery:
            del pinned_profile['artifact_delivery']  # Retain the D.2H profile pin for existing stores.
        if not profile.artifact_manifest:
            del pinned_profile['artifact_manifest']
        if profile.source_manifest is None:
            del pinned_profile['source_manifest']
        if not profile.visual:
            del pinned_profile['visual']
        pin = signature('desktop_run_profile', [pinned_profile, asdict(runtime), verifiers])
        self.ledger = RunLedger(state, pin)
        self.session = self.sessions[DESKTOP_SESSION]
        ttl = min(runtime.mission_seconds + 60, profile.expires_unix - wall_clock())
        self.grant_deadline = self.clock() + max(0, ttl)
        if ttl > 0:
            self.scopes = {'session.discover': ['*'], 'workspace.read': ['workspace'],
                           'desktop.observe': ['app:' + app for app in profile.apps],
                           'app.launch': ['app:' + app for app in profile.apps],
                           'desktop.control': ['app:' + app for app in profile.apps]}
            if profile.workspace_write:
                self.scopes['workspace.write'] = ['workspace']
            for capability, targets in self.scopes.items():
                for target in targets:
                    self.session.delegate('owner', 'delegate', capability, target, ttl)
        else:
            self.scopes = {}
        self.tools = {name: TOOLS[name] for name in EXECUTION_TOOLS
                      if visible(TOOLS[name].method, self.scopes, {'semanticSummary': True})}
        if profile.source_manifest is not None and 'workspace.read' in self.scopes:
            self.tools['source_read_page'] = SOURCE_TOOL

    def upgrade(self, connection, method, result, channel):
        if method == 'run.visual.open':
            self.presentation.run(connection, result['stream'], channel)
            return True
        return super().upgrade(connection, method, result, channel)

    def visual_request(self, connection, method, params):
        run = self.ledger.runs.get(params['run_id'])
        if self.ledger.failed or self.presentation is None or run is None:
            fail('visual_unavailable', -32006)
        actor = connection.principal
        if method == 'run.visual.revoke':
            if actor != self.profile.supervisor:
                fail('denied')
            run['visual_revoked'] = True
            self.close_visual(run)
            self.ledger.save()
            return dict(revoked=True, run_id=run['id'])
        if (actor != self.profile.observer or params['environment_id'] != self.profile.environment_id
                or params['session_id'] != self.session_id or run['session_id'] != self.session_id):
            fail('denied')
        self.expire(run)
        if run['state'] in TERMINAL or run.get('visual_revoked') or not self.presentation.available:
            fail('visual_unavailable', -32006)
        if run['id'] not in self.visual_grants:
            fail('visual_unavailable', -32006)
        with self.session.lock:
            # Presentation's internal session principal has no mutation or lease grant.
            # Preserve the authenticated Registry identity on the external connection.
            viewer = Connection(connection.uid, id=connection.id, principal='observer')
            result = self.presentation.request(self.session, viewer, 'presentation.open',
                                               dict(privateId=self.session_id, epoch=self.session.epoch))
            return result | dict(run_id=run['id'], environment_id=self.profile.environment_id,
                                 observer_id=actor)

    def close_visual(self, run):
        grant = self.visual_grants.pop(run['id'], None)
        if grant is not None:
            with self.session.lock:
                if self.session.clock() < grant.expires:
                    self.session.revoke('owner', grant.id)
                self.presentation.revoke(self.session, grant.id)


    def handle_request(self, connection, version, method, params):
        if version == REGISTRY:
            if method in ('executor.suspend', 'executor.revoke'):
                with self.fence_lock:
                    result = super().handle_request(connection, version, method, params)
                    return result | {'desktop_fence': self.executor_fence(connection, result)}
            return super().handle_request(connection, version, method, params)
        if method == 'auth':
            return super().handle_request(connection, REGISTRY, method, params)
        if method not in SCHEMA:
            fail('method_not_found', -32601)
        self.validate(method, params)
        if method == 'run.tool':
            return self.invoke_tool(connection, params)
        with self.fence_lock:
            assessment = params.get('assessment')
            reason = assessment.get('reason') if type(assessment) is dict else None
            self.access.require(connection, content=reason)
            if method.startswith('run.visual.'):
                return self.visual_request(connection, method, params)
            return self.request(connection.principal, method, params)

    def executor_fence(self, connection, receipt):
        # The historic receipt can be retried after a subsequent transition.
        requested = self.registry_rpc.dispatch(connection, 'executor.status', {'executor_id': receipt['id']})
        if requested['revision'] != receipt['revision']:
            return dict(current=False, runs=[])
        runs, changed = [], False
        for run in self.ledger.runs.values():
            if run['state'] not in TERMINAL:
                state = 'revoked' if receipt['state'] == 'revoked' else 'paused'
                if run['state'] != state and (state == 'revoked' or run['state'] in ACTIVE):
                    self.change(run, state)
                    changed = True
            if run['state'] in ('revoked', 'paused', 'admitted'):
                runs.append(self.status(run))
        if changed:
            self.ledger.save()
        return dict(current=True, runs=runs)

    @staticmethod
    def validate(method, params):
        expected = SCHEMA[method]
        if method == 'run.admit' and params.get('supervision') == 'supervised':
            expected = expected | {'supervision'}
        if params.keys() != expected:
            fail('invalid_params', -32602)
        for key, value in params.items():
            if key == 'session_id':
                if type(value) is not str or len(value) != 16:
                    fail('invalid_params', -32602)
            elif key.endswith('_id') and not _matches(OPAQUE_ID, value):
                fail('invalid_params', -32602)
            if key in ('generation', 'accepted_revision', 'expected_revision', 'offset', 'index'):
                if type(value) is not int or not int(key not in ('offset', 'index')) <= value < 2**53:
                    fail('invalid_params', -32602)

    def live_binding(self, objective, revision):
        try:
            row = self.registry.read_execution_binding(self.executor_identity, objective, self.profile.executor_id,
                                                       revision)
        except RegistryError as error:
            code, reason = ERROR_CODES[error.code]
            fail(reason, code)
        if row.issuer != self.profile.issuer:
            fail('denied')
        return row

    def deadline(self, run):
        remaining = min(run['expires_unix'] - self.wall_clock(), self.deadlines[run['id']] - self.clock())
        if remaining <= 0:
            fail('run_expired', -32060)
        return remaining

    def discover(self):
        profile = self.profile
        tools = []
        for name, tool in self.tools.items():
            schema = tool.schema()
            arguments = {key: spec for key, spec in schema['properties'].items()
                         if key not in ('session', 'lease', 'epoch', 'generation')}
            tools.append(dict(name=name, description=tool.description, arguments=arguments, mutation=tool.mutation))
        return dict(version=VERSION, profiles=[dict(id=profile.profile_id, environment_id=profile.environment_id,
                                                     session=DESKTOP_SESSION, session_id=self.session_id,
                                                     executor_id=profile.executor_id, operator_id=profile.operator_id,
                                                     delegation=self.scopes, approval=profile.approval,
                                                     supervision=profile.supervision, runtime=asdict(self.runtime),
                                                     call_limit=profile.call_limit, artifact=profile.artifact,
                                                     artifact_delivery=profile.artifact_delivery,
                                                     tools=tools) | (dict(
                                                         artifact_manifest=profile.artifact_manifest,
                                                         artifact_byte_limit=MAX_MANIFEST_BYTES)
                                                         if profile.artifact_manifest else {}) | (dict(
                                                             source_manifest=profile.source_manifest)
                                                             if profile.source_manifest is not None else {})])

    def status(self, run):
        pending = run['pending']
        return {key: run[key] for key in ('id', 'state', 'revision', 'generation', 'expires_unix', 'session_id',
                                          'calls', 'objective_id', 'accepted_revision')} | dict(
            new_mutations_fenced=run['state'] not in ACTIVE,
            pending=None if pending is None else {key: pending.get(key) for key in ('stage', 'operation', 'tool')},
            effect_count=len(run['effects']),
            reconciliation='required' if run['state'] == 'reconciliation_required' else
            'awaiting_confirmation' if pending and pending['stage'] == 'submitted' else
            'confirmed' if any(row.get('confirmed_after_fence') for row in run['effects']) else 'none')

    def expire(self, run):
        if run['state'] not in TERMINAL:
            try:
                self.deadline(run)
            except Fault:
                self.change(run, 'expired')
                self.ledger.save()

    def change(self, run, state):
        if state in TERMINAL:
            self.close_visual(run)
        pending = run['pending']
        if state not in ACTIVE and pending is not None and pending['stage'] == 'submitted':
            pending['fenced'] = True
        run.update(state=state, revision=run['revision'] + 1, generation=run['generation'] + 1)

    def request(self, actor, method, params):
        profile = self.profile
        if self.ledger.failed:
            fail('run_storage_unavailable', -32046)
        if actor not in (profile.issuer, profile.executor, profile.supervisor, profile.observer):
            fail('denied')
        if method == 'run.discover':
            if self.wall_clock() >= profile.expires_unix:
                return dict(version=VERSION, profiles=[])
            return self.discover()
        if method == 'run.admit':
            return self.admit(actor, params)
        if method == 'run.current':
            for run in reversed(self.ledger.runs.values()):
                self.expire(run)
                if run['state'] not in TERMINAL or run['pending']:
                    return dict(run=self.status(run))
            return dict(run=None)
        run = self.ledger.runs.get(params['run_id'])
        if run is None:
            fail('denied')
        self.expire(run)
        if method == 'run.status':
            return self.status(run)
        if method == 'run.effects':
            offset = params['offset']
            return dict(items=run['effects'][offset:offset + 8],
                        next=offset + 8 if len(run['effects']) > offset + 8 else None)
        if method == 'run.artifact':
            if actor != profile.observer or not profile.artifact_delivery:
                fail('denied')
            self.require_artifact_run(run)
            return self.artifact_chunk(run.get('artifact_bytes'), run['artifact'], params['offset'])
        if method in ('run.artifacts', 'run.artifact.read'):
            if actor != profile.observer or not profile.artifact_manifest:
                fail('denied')
            self.require_artifact_run(run)
            manifest = run['artifact_manifest']
            if method == 'run.artifacts':
                return dict(items=[row['evidence'] for row in manifest], byte_limit=MAX_MANIFEST_BYTES)
            index = params['index']
            if index >= len(manifest):
                fail('invalid_params', -32602)
            row = manifest[index]
            return self.artifact_chunk(row['content'], row['evidence'], params['offset'])
        if method == 'run.result':
            if run['state'] not in TERMINAL or run['pending']:
                fail('run_result_unavailable', -32043)
            return self.result(run)
        if method == 'run.report':
            allowed = actor == profile.executor
        elif method == 'run.start':
            allowed = actor == profile.supervisor or (actor == profile.issuer and profile.approval == 'automatic'
                                                       and run['delegation']['supervision'] == 'autonomous')
        else:
            allowed = actor == profile.supervisor
        if not allowed:
            fail('denied')
        return self.command(actor, method, params, run)

    def admit(self, actor, params):
        profile = self.profile
        if actor != profile.issuer or params['profile_id'] != profile.profile_id:
            fail('denied')
        prior = next((r for r in self.ledger.runs.values() if r['admission'] == params['request_id']), None)
        if prior:
            if prior['admission_signature'] != signature('run.admit', params):
                fail('request_conflict', -32044)
            return dict(id=prior['id'], state='admitted', revision=1, generation=1)
        if len(self.ledger.runs) >= MAX_RUNS:
            fail('run_capacity', -32045)
        for existing in self.ledger.runs.values():
            self.expire(existing)
            if (existing['state'] not in TERMINAL or existing['pending']
                    or existing['state'] == 'reconciliation_required'):
                fail('profile_busy', -32043)
            if existing['objective_id'] == params['objective_id']:
                fail('objective_already_admitted', -32050)
        row = self.live_binding(params['objective_id'], params['accepted_revision'])
        now = self.wall_clock()
        expires = min(profile.expires_unix, row.expires_at, now + self.runtime.mission_seconds,
                      now + self.grant_deadline - self.clock())
        if expires <= now:
            fail('run_expired', -32060)
        ident = token_hex(16)
        run = dict(id=ident, state='admitted', revision=1, generation=1, session_id=self.session_id,
                   objective_id=row.id, accepted_revision=row.revision, expires_unix=expires, calls=0,
                   admission=params['request_id'], admission_signature=signature('run.admit', params),
                   commands={}, mutations={}, effects=[], pending=None, report=None, artifact=None,
                   delegation=dict(profile_id=profile.profile_id, capabilities=self.scopes,
                                   approval=profile.approval, supervision=params.get('supervision', profile.supervision),
                                   operator_id=profile.operator_id, runtime=asdict(self.runtime),
                                   call_limit=profile.call_limit, session_id=self.session_id))
        if profile.source_manifest is not None:
            run['delegation']['source_manifest'] = profile.source_manifest
        self.deadlines[ident] = self.clock() + expires - now
        if self.presentation is not None and self.presentation.available and int(expires - now) >= 1:
            with self.session.lock:
                self.visual_grants[ident] = self.session.delegate(
                    'owner', 'observer', VISUAL_CAPABILITY, '*', int(expires - now))
        self.ledger.runs[ident] = run
        self.ledger.save()
        return dict(id=ident, state='admitted', revision=1, generation=1)

    def command(self, actor, method, params, run):
        key = actor + ':' + params['request_id']
        fingerprint = signature(method, params)
        if entry := run['commands'].get(key):
            if entry[0] != fingerprint:
                fail('request_conflict', -32044)
            return entry[1]
        if params['expected_revision'] != run['revision']:
            fail('stale_revision', -32040)
        if len(run['commands']) >= MAX_CONTROLS - int(method != 'run.cancel'):
            fail('run_control_limit', -32045)
        state, pending = run['state'], run['pending']
        if method == 'run.start' and state == 'admitted':
            self.live_binding(run['objective_id'], run['accepted_revision'])
            next_state = 'running' if run['delegation']['supervision'] == 'autonomous' else 'paused'
        elif method == 'run.pause' and state in ACTIVE:
            next_state = 'paused'
        elif method in ('run.continue', 'run.step') and state == 'paused' and pending is None:
            self.live_binding(run['objective_id'], run['accepted_revision'])
            next_state = 'running' if method == 'run.continue' else 'stepping'
        elif method == 'run.cancel' and state not in TERMINAL:
            next_state = 'cancelled'
        elif method == 'run.report' and state in (ACTIVE | {'paused'}) and pending is None:
            self.live_binding(run['objective_id'], run['accepted_revision'])
            try:
                report = OperatorReport.parse(params['assessment'])
            except ValueError:
                fail('invalid_assessment', -32602)
            if report.proposed_digest is not None:
                fail('invalid_assessment', -32602)
            run['report'] = asdict(report)
            run['artifact'], run['artifact_bytes'] = self.artifact_evidence()
            if self.profile.artifact_manifest:
                run['artifact_manifest'] = self.snapshot_manifest()
            next_state = 'completed'
        else:
            fail('invalid_run_state', -32043)
        self.change(run, next_state)
        receipt = self.status(run)
        run['commands'][key] = [fingerprint, receipt]
        self.ledger.save()
        return receipt

    def artifact_evidence(self):
        artifact = self.profile.artifact
        if artifact is None:
            return None, None
        try:
            workspace = Workspace(self.workspace_path)
            try:
                content = workspace.read_bytes(artifact, 262144, stable=True)
            finally:
                workspace.close()
        except (OSError, ValueError):
            return None, None
        evidence = dict(subject=artifact, size=len(content), sha256=sha256(content).hexdigest(),
                        verifier='trusted_workspace_read_after_mediated_dispatch')
        retained = (b64encode(content).decode('ascii')
                    if self.profile.artifact_delivery and len(content) <= MAX_ARTIFACT_BYTES else None)
        return evidence, retained

    def snapshot_manifest(self):
        remaining = MAX_MANIFEST_BYTES
        artifacts = []
        try:
            workspace = Workspace(self.workspace_path)
        except OSError:
            workspace = None
        try:
            for index, subject in enumerate(self.profile.artifact_manifest):
                evidence = dict(index=index, subject=subject, status='unavailable')
                encoded = None
                if workspace is not None:
                    try:
                        content = workspace.read_bytes(subject, remaining, stable=True)
                    except FileNotFoundError:
                        evidence['status'] = 'missing'
                    except ValueError:
                        evidence['status'] = 'byte_limit'
                    except OSError:
                        pass
                    else:
                        evidence.update(status='verified', size=len(content), sha256=sha256(content).hexdigest(),
                                        verifier='trusted_workspace_read_after_mediated_dispatch')
                        encoded = b64encode(content).decode('ascii')
                        remaining -= len(content)
                artifacts.append(dict(evidence=evidence, content=encoded))
        finally:
            if workspace is not None:
                workspace.close()
        return artifacts

    @staticmethod
    def require_artifact_run(run):
        if run['state'] != 'completed' or run['pending']:
            fail('run_artifact_unavailable', -32043)

    @staticmethod
    def artifact_chunk(encoded, evidence, offset):
        if encoded is None:
            fail('run_artifact_unavailable', -32043)
        if offset > evidence['size'] or (offset == evidence['size'] and offset != 0):
            fail('invalid_params', -32602)
        chunk = b64decode(encoded, validate=True)[offset:offset + ARTIFACT_CHUNK_BYTES]
        end = offset + len(chunk)
        return dict(**evidence, offset=offset, data=b64encode(chunk).decode('ascii'),
                    next=end if end < evidence['size'] else None)

    def result(self, run):
        profile = self.profile
        binding = Binding(run['objective_id'], run['accepted_revision'], profile.environment_id,
                          profile.executor_id, profile.executor)
        artifact = run['artifact']
        criteria = []
        if profile.expected_digest:
            criteria.append(digest_criterion(profile.artifact, profile.expected_digest, origin='owner',
                                             principal=profile.issuer, evidence=artifact))
        effects = [dict(subject=row['tool'], operation_id=row['operation'], verifier='desktop_adapter_confirmation')
                   for row in run['effects'] if row['state'] == 'confirmed']
        if artifact:
            effects.append(artifact)
        effects.extend(row['evidence'] for row in run.get('artifact_manifest', [])
                       if row['evidence']['status'] == 'verified')
        report = OperatorReport(**run['report']) if run['report'] is not None else None
        return record(binding, delegation=run['delegation'], execution=run['state'], criteria=criteria,
                      effects=effects, report=report, evidence=[dict(kind='desktop_run', id=run['id']),
                                                                dict(kind='desktop_session', id=run['session_id']),
                                                                dict(kind='desktop_reconciliation',
                                                                     state=self.status(run)['reconciliation'])])

    def invoke_tool(self, external, params):
        name = params['tool']
        if type(name) is not str or name not in self.tools or type(params['arguments']) is not dict:
            fail('invalid_run_tool', -32602)
        tool = self.tools[name]
        with self.fence_lock:
            self.access.require(external)
            run = self.ledger.runs.get(params['run_id'])
            if run is None or external.principal != self.profile.executor:
                fail('denied')
            if self.ledger.failed:
                fail('run_storage_unavailable', -32046)
            self.expire(run)
            fingerprint = signature('run.tool', params)
            if entry := run['mutations'].get(params['request_id']):
                if entry[0] != fingerprint:
                    fail('request_conflict', -32044)
                if entry[1] is None:
                    fail('mutation_outcome_unavailable', -32043)
                return entry[1]
            if run['generation'] != params['generation']:
                fail('stale_generation', -32040)
            if run['state'] not in ACTIVE or run['session_id'] != self.session_id:
                fail('run_fenced', -32043)
            self.live_binding(run['objective_id'], run['accepted_revision'])
            args = params['arguments']
            managed = dict(session=DESKTOP_SESSION)
            if tool.mutation:
                managed.update(lease='', epoch='', generation=0)
            if args.keys() & managed.keys() or not tool.valid(args | managed):
                fail('invalid_tool_arguments', -32602)
            manifest = self.profile.artifact_manifest
            if manifest and (name == 'workspace_write' and args['path'] not in manifest
                             or name in ('app_launch', 'app_open_document') and args['app'] in ('editor', 'writer')
                             and args.get('document') not in manifest):
                fail('artifact_outside_manifest', -32001)
            if run['calls'] >= self.profile.call_limit or (tool.mutation and len(run['mutations']) >= MAX_MUTATIONS):
                fail('run_call_limit', -32045)
            if not self.tool_lock.acquire(blocking=False):
                fail('run_tool_busy', -32005)
        try:
            return self.perform_tool(external, params, run, tool, fingerprint)
        finally:
            self.tool_lock.release()

    def channel(self, run, generation):
        binding = run['id'], generation
        if self.desktop_generation != binding:
            if self.desktop_connection:
                self.clear(self.desktop_connection)
            self.desktop_connection = Connection(self.uid, principal='delegate')
            self.desktop_generation = binding
        return self.desktop_connection

    def perform_tool(self, external, params, run, tool, fingerprint):
        with self.fence_lock:
            if run['generation'] != params['generation'] or run['state'] not in ACTIVE:
                fail('run_fenced', -32043)
            remaining = self.deadline(run)
            run['calls'] += 1
            if tool.mutation:
                run['pending'] = dict(stage='preparing', operation=None, tool=params['tool'],
                                      request_id=params['request_id'])
                run['mutations'][params['request_id']] = [fingerprint, None]
            self.ledger.save()
        if tool is SOURCE_TOOL:
            return self.source_page(params['arguments'])
        result = None
        try:
            internal = self.channel(run, params['generation'])
            args = params['arguments'] | {'session': DESKTOP_SESSION}
            lease = self.lease_arguments(internal, remaining)
            if tool.mutation:
                self.calling = ToolCall(run, params['generation'], external, internal)
                args.update(lease)
            result = self.handle(internal, tool.method, args)
            if not tool.mutation:
                return result
            return {key: result[key] for key in ('status', 'reason', 'operation', 'session_blocked')
                    if key in result}
        except Fault as error:
            if not tool.mutation:
                raise
            result = dict(status='refused', reason=error.message)
            return result
        finally:
            self.calling = None
            if tool.mutation:
                self.finish_tool(run, result)

    def source_page(self, args):
        name, offset = args['path'], args['offset']
        expected = self.profile.source_manifest.get(name)
        if expected is None or offset < 0:
            fail('invalid_source_page', -32602)
        try:
            workspace = Workspace(self.workspace_path)
            try:
                data = workspace.read_bytes(name, MAX_SOURCE, stable=True)
            finally:
                workspace.close()
            if sha256(data).hexdigest() != expected:
                fail('source_changed', -32006)
            if offset >= len(data) or data[offset] & 0xc0 == 0x80:
                fail('invalid_source_page', -32602)
            end = min(offset + SOURCE_PAGE_BYTES, len(data))
            while end < len(data) and data[end] & 0xc0 == 0x80:
                end -= 1
            page = data[offset:end].decode('utf-8')
        except (OSError, ValueError):
            fail('source_unavailable', -32006)
        return dict(path=name, offset=offset, next_offset=end if end < len(data) else None,
                    bytes=len(data), sha256=expected, text=page)

    def lease_arguments(self, connection, remaining):
        with self.session.lock:
            self.session.refresh()
            lease = self.session.lease
            ttl = min(LEASE_SECONDS, remaining)
            if lease is None:
                lease = self.session.acquire('delegate', connection.id, ttl)
            elif lease.expires - self.clock() < min(self.runtime.operation_seconds + 4, ttl):
                self.session.renew('delegate', connection.id, lease.id, lease.generation, lease.epoch, ttl)
            return dict(lease=lease.id, generation=lease.generation, epoch=lease.epoch)

    @contextmanager
    def submission(self, session, connection, operation, capability, target, deadline):
        with self.fence_lock:
            call = self.calling
            if call is None or call.internal is not connection:
                fail('run_fenced', -32043)
            run = call.run
            self.access.require(call.external)
            if run['state'] not in ACTIVE or run['generation'] != call.generation:
                fail('run_fenced', -32043)
            row = self.live_binding(run['objective_id'], run['accepted_revision'])
            deadline = min(deadline, self.clock() + self.deadline(run),
                           self.clock() + row.expires_at - self.wall_clock())
            if deadline <= self.clock():
                fail('run_expired', -32060)
            pending = run['pending']
            pending.update(operation=operation, stage='submission_started')
            self.ledger.save()
            # The same lock guards Registry authorization/commit and run commands through adapter send.
            yield deadline
            pending['stage'] = 'submitted'
            self.ledger.save()

    def finish_tool(self, run, result):
        with self.fence_lock:
            pending = run['pending']
            if result is None:
                result = dict(status='unknown') if pending['operation'] else dict(status='refused', reason='tool_failed')
            reply = {key: result[key] for key in ('status', 'reason', 'operation', 'session_blocked') if key in result}
            if result.get('status') == 'unknown' or result.get('session_blocked'):
                self.change(run, 'reconciliation_required')
            elif run['state'] == 'stepping' and pending['stage'] != 'preparing':
                self.change(run, 'paused')
            if pending['operation']:
                state = 'uncertain' if result.get('status') == 'unknown' else result['status']
                effect = self.ledger.effect(pending, state)
                verified = result.get('evidence', {}).get('state')
                if state == 'confirmed' and isinstance(verified, dict):
                    if pending['tool'] in ('app_open_document', 'writer_save') or (
                            pending['tool'] == 'element_invoke' and verified.get('verifier') == 'linux_dirfd_readback'):
                        effect['verification'] = verified
                if state == 'uncertain' and 'reason' in reply:
                    effect['reason'] = reply['reason']
                run['effects'].append(effect)
            run['mutations'][pending['request_id']][1] = reply
            run['pending'] = None
            self.ledger.save()


@contextmanager
def serve_desktop_runs(runtime_root, state, identities, workspace, session_id, bootstrap, *, presentation=None):
    if type(bootstrap) is not dict or bootstrap.keys() != {'profile', 'runtime', 'verifiers'}:
        raise ValueError('invalid_desktop_run_bootstrap')
    profile, runtime = RunProfile(**bootstrap['profile']), MissionRuntime(**bootstrap['runtime'])
    runtime_root = private_directory(runtime_root, create=False)
    state = private_directory(state, create=False)
    with directory_lock(state), directory_lock(runtime_root):
        if os.path.lexists(state / 'registry.sqlite3') != os.path.lexists(state / 'runs.json'):
            raise ValueError('incomplete_desktop_run_state')
        socket_dir = private_directory(runtime_root / 'socket')
        endpoint = socket_dir / 'control.sock'
        adapter = Adapter('desktop', runtime_root, workspace)
        try:
            broker = DesktopRunBroker(identities, {DESKTOP_SESSION: adapter}, os.getuid(), Journal(state),
                                      profile=profile, runtime=runtime, verifiers=bootstrap['verifiers'],
                                      state=state, session_id=session_id, workspace=workspace, presentation=presentation)
            with legacy_listener(endpoint) as listener, Server(broker, listener, allow_owner=False):
                yield endpoint, adapter
        finally:
            adapter.close()
