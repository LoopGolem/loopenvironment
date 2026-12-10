# SPDX-License-Identifier: Apache-2.0
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from base64 import b64decode
from pathlib import Path
from secrets import token_hex, token_urlsafe
from tempfile import TemporaryDirectory
from threading import Event
from time import time
import unittest

from experiments.desktop_runs import DesktopRunBroker, RunLedger, RunProfile, VERSION
from experiments.registry_rpc import VERSION as REGISTRY
from loopbridge.broker import Connection
from loopbridge.identity import Identities
from loopbridge.mission_runtime import MissionRuntime
from loopbridge.protocol import Fault
from loopbridge.presentation import Presentation
from loopbridge.service import Journal


class Adapter:
    source = 'controlled_fixture'

    def __init__(self):
        self.block = None
        self.fail = None
        self.reached = Event()
        self.release = Event()
        self.calls = []

    def call(self, method, argument=None, *, timeout=None):
        self.calls.append(method)
        if method == self.block:
            self.reached.set()
            if not self.release.wait(4):
                raise RuntimeError('test_stage_not_released')
        if method == self.fail:
            raise OSError('test_adapter_disconnected')
        return {}


class DesktopRuns(unittest.TestCase):
    def setUp(self):
        self.enroll(artifact='synthetic.txt', artifact_delivery=True)

    def enroll(self, *, supervised=False, presentation=None, **delivery):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.adapter = Adapter()
        self.addCleanup(self.adapter.release.set)
        roles = ('issuer', 'executor', 'supervisor', 'observer')
        actors = {role: token_hex(16) for role in roles}
        credentials = {role: token_urlsafe(32) for role in roles}
        verifiers = {actors[role]: sha256(token.encode()).hexdigest() for role, token in credentials.items()}
        self.profile = RunProfile(token_hex(16), token_hex(16), token_hex(16), operator_id=token_hex(16),
                                  apps=('editor',), expires_unix=int(time()) + 600, workspace_write=True,
                                  **delivery, **actors)
        self.broker = DesktopRunBroker(Identities(), {'desktop': self.adapter}, os.getuid(), Journal(self.root),
                                       profile=self.profile, runtime=MissionRuntime(120), verifiers=verifiers,
                                       state=self.root, session_id='1' * 16, workspace=self.root, presentation=presentation)
        self.connections = {role: Connection(os.getuid()) for role in roles}
        for role in roles:
            self.call(role, 'auth', credential=credentials[role])
        executor = self.profile.executor_id
        self.registry('issuer', 'executor.register', executor_id=executor, request_id=token_hex(16),
                      bound_principal_id=self.profile.executor, label='Fixture')
        self.registry('executor', 'executor.confirm', executor_id=executor, request_id=token_hex(16),
                      expected_revision=1)
        objective = token_hex(16)
        self.registry('issuer', 'objective.create', executor_id=executor, request_id=token_hex(16),
                      objective_id=objective, text='Exercise a bounded write.', ttl_seconds=120)
        self.registry('issuer', 'objective.offer', objective_id=objective, request_id=token_hex(16),
                      expected_revision=1)
        self.registry('executor', 'objective.respond', objective_id=objective, request_id=token_hex(16),
                      expected_revision=2, decision='accept')
        self.admitted = self.call('issuer', 'run.admit', profile_id=self.profile.profile_id,
                                  objective_id=objective, accepted_revision=3, request_id=token_hex(16),
                                  **({'supervision': 'supervised'} if supervised else {}))
        self.started = self.admitted if supervised else self.control('issuer', 'start', self.admitted)

    def test_seed_manifest_and_stricter_run_supervision(self):
        source = {'source.txt': sha256(b'original').hexdigest()}
        self.enroll(supervised=True, artifact_manifest=('report.txt',), source_manifest=source)
        self.assertEqual(self.call('observer', 'run.discover')['profiles'][0]['source_manifest'], source)
        with self.assertRaisesRegex(Fault, 'denied'):
            self.control('issuer', 'start', self.admitted)
        paused = self.control('supervisor', 'start', self.admitted)
        self.assertTrue(paused['new_mutations_fenced'])
        self.assertEqual(paused['state'], 'paused')
        self.assertEqual(self.control('supervisor', 'continue', paused)['state'], 'running')
        cancelled = self.control('supervisor', 'cancel', self.status())
        result = self.call('observer', 'run.result', run_id=cancelled['id'])
        self.assertEqual(result['delegation']['source_manifest'], source)
        self.assertEqual(result['delegation']['supervision'], 'supervised')

    def test_source_read_pages_preserve_utf8_and_recheck_pinned_bytes(self):
        source = ('a' * 1023 + 'é' + 'b' * 3500).encode()
        digest = sha256(source).hexdigest()
        self.enroll(artifact_manifest=('report.txt',), source_manifest={'records.csv': digest})
        path = self.root / 'records.csv'
        path.write_bytes(source)
        def read(offset, name='records.csv'):
            return self.call('executor', 'run.tool', run_id=self.started['id'],
                             generation=self.started['generation'], request_id=token_hex(16),
                             tool='source_read_page', arguments={'path': name, 'offset': offset})
        offset = 0
        output = bytearray()
        while offset is not None:
            page = read(offset)
            self.assertEqual(page['sha256'], digest)
            self.assertEqual(page['bytes'], len(source))
            output.extend(page['text'].encode())
            offset = page['next_offset']
        self.assertEqual(output, source)
        with self.assertRaisesRegex(Fault, 'invalid_source_page'):
            read(1024)
        with self.assertRaisesRegex(Fault, 'invalid_source_page'):
            read(0, 'other.csv')
        path.write_bytes(source + b'!')
        with self.assertRaisesRegex(Fault, 'source_changed'):
            read(0)

    def test_visual_binds_only_observer_and_closes_without_affecting_execution(self):
        session = '1' * 16
        visual = Presentation(session, helper=Path('/bin/true'))
        self.enroll(visual=True, presentation=visual, artifact_manifest=('report.txt',))
        run = self.started['id']
        args = dict(run_id=run, environment_id=self.profile.environment_id, session_id=session)
        with self.assertRaisesRegex(Fault, 'denied'):
            self.call('executor', 'run.visual.open', **args)
        with self.assertRaisesRegex(Fault, 'denied'):
            self.call('observer', 'run.visual.open', **(args | {'environment_id': '0' * 32}))
        frame = self.call('observer', 'run.visual.open', **args)
        self.assertEqual((frame['run_id'], frame['privateId'], frame['input']), (run, session, False))
        self.assertFalse(self.broker.session.permits('observer', 'desktop.control', 'app:editor'))
        self.assertEqual(self.status()['generation'], self.started['generation'])
        self.broker.disconnect(self.connections['observer'])
        self.assertEqual(visual.streams[frame['stream']].state, 'closed')
        self.call('supervisor', 'run.visual.revoke', run_id=run)
        self.assertTrue(self.broker.ledger.runs[run]['visual_revoked'])
        self.assertEqual(self.broker.ledger.runs[run]['state'], 'running')

    def test_instance_rejects_changed_source_before_startup(self):
        from loopbridge.private_session import Instance

        with self.assertRaisesRegex(ValueError, 'desktop_source_manifest_mismatch'):
            Instance(self.root, {}, run_profile=(self.root, {'profile': {
                'source_manifest': {'source.txt': sha256(b'original').hexdigest()},
            }}), run_seed={'source.txt': 'changed'})

    def call(self, role, method, **params):
        return self.broker.handle_request(self.connections[role], VERSION, method, params)

    def registry(self, role, method, **params):
        return self.broker.handle_request(self.connections[role], REGISTRY, method, params)

    def control(self, role, name, state, request_id=None):
        return self.call(role, 'run.' + name, run_id=state['id'], expected_revision=state['revision'],
                         request_id=request_id or token_hex(16))

    def status(self):
        return self.call('observer', 'run.status', run_id=self.started['id'])

    def write(self, state, request_id):
        return self.call('executor', 'run.tool', run_id=state['id'], generation=state['generation'],
                         request_id=request_id, tool='workspace_write',
                         arguments={'path': 'synthetic.txt', 'text': 'next'})

    def test_manifest_retains_exact_outputs_without_expected_digest(self):
        self.enroll(artifact_manifest=('summary.txt', 'data.json', 'oversize.txt', 'missing.txt'))
        report = b'result' * 12500
        (self.root / 'summary.txt').write_bytes(report)
        (self.root / 'data.json').write_bytes(b'{}')
        (self.root / 'oversize.txt').write_bytes(b'X' * 62000)
        (self.root / 'source.csv').write_bytes(b'input')
        with self.assertRaisesRegex(Fault, 'artifact_outside_manifest'):
            self.call('executor', 'run.tool', run_id=self.started['id'], generation=self.started['generation'],
                      request_id=token_hex(16), tool='workspace_write', arguments={'path': 'source.csv', 'text': 'other'})
        with self.assertRaisesRegex(Fault, 'artifact_outside_manifest'):
            self.call('executor', 'run.tool', run_id=self.started['id'], generation=self.started['generation'],
                      request_id=token_hex(16), tool='app_open_document',
                      arguments={'app': 'editor', 'document': 'source.csv'})
        ident = self.started['id']
        self.call('executor', 'run.report', run_id=ident, expected_revision=self.started['revision'],
                  request_id=token_hex(16), assessment={'outcome': 'completed'})
        rows = self.call('observer', 'run.artifacts', run_id=ident)['items']
        self.assertEqual([row['status'] for row in rows], ['verified', 'verified', 'byte_limit', 'missing'])
        self.assertEqual(rows[0]['sha256'], sha256(report).hexdigest())
        (self.root / 'summary.txt').unlink()
        received = b''
        offset = 0
        while offset is not None:
            chunk = self.call('observer', 'run.artifact.read', run_id=ident, index=0, offset=offset)
            self.assertEqual(chunk['sha256'], rows[0]['sha256'])
            received += b64decode(chunk['data'])
            offset = chunk['next']
        self.assertEqual(report, received)
        with self.assertRaisesRegex(Fault, 'denied'):
            self.call('executor', 'run.artifact.read', run_id=ident, index=0, offset=0)
        with self.assertRaisesRegex(Fault, 'invalid_params'):
            self.call('observer', 'run.artifact.read', run_id=ident, index=0, offset=0, path='source.csv')
        result = self.call('observer', 'run.result', run_id=ident)
        self.assertEqual(result['criteria'], [])
        self.assertEqual(result['objective_assessment']['kind'], 'operator_reported')
        self.assertEqual(len(result['independently_verified_effects']), 2)

    def test_pause_acknowledges_preparation_and_prevents_submission(self):
        self.adapter.block = 'desktop.prepare'
        request_id = token_hex(16)
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.write, self.started, request_id)
            try:
                self.assertTrue(self.adapter.reached.wait(2))
                pause_id = token_hex(16)
                pause = self.control('supervisor', 'pause', self.started, pause_id)
                self.assertTrue(pause['new_mutations_fenced'])
                self.assertEqual(pause['pending']['stage'], 'preparing')
                self.assertEqual(self.control('supervisor', 'pause', self.started, pause_id), pause)
                with self.assertRaisesRegex(Fault, 'denied'):
                    self.control('observer', 'continue', pause)
            finally:
                self.adapter.release.set()
            refused = pending.result(2)
        self.assertEqual(refused, {'status': 'refused', 'reason': 'run_fenced'})
        self.assertEqual(self.adapter.calls, ['desktop.prepare'])
        self.assertEqual(self.write(self.started, request_id), refused)
        with self.assertRaisesRegex(Fault, 'stale_generation'):
            self.write(self.started, token_hex(16))
        resumed = self.control('supervisor', 'continue', self.status())
        self.assertEqual(self.write(resumed, token_hex(16))['status'], 'confirmed')

    def test_cancel_after_send_retains_submitted_and_late_confirmed_effect(self):
        self.adapter.block = 'confirm'
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.write, self.started, token_hex(16))
            try:
                self.assertTrue(self.adapter.reached.wait(2))
                receipt = self.control('supervisor', 'cancel', self.started)
                self.assertTrue(receipt['new_mutations_fenced'])
                self.assertEqual(receipt['pending']['stage'], 'submitted')
                self.assertEqual(receipt['reconciliation'], 'awaiting_confirmation')
                with self.assertRaisesRegex(Fault, 'run_result_unavailable'):
                    self.call('observer', 'run.result', run_id=receipt['id'])
            finally:
                self.adapter.release.set()
            self.assertEqual(pending.result(2)['status'], 'confirmed')
        result = self.call('observer', 'run.result', run_id=self.started['id'])
        self.assertEqual(result['execution'], 'cancelled')
        self.assertEqual(len(result['independently_verified_effects']), 1)
        self.assertIsNone(result['objective_assessment'])
        self.assertEqual(self.status()['reconciliation'], 'confirmed')

    def test_registry_revoke_and_send_share_the_fence(self):
        self.adapter.block = 'desktop.prepare'
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.write, self.started, token_hex(16))
            try:
                self.assertTrue(self.adapter.reached.wait(2))
                receipt = self.registry('supervisor', 'executor.revoke', executor_id=self.profile.executor_id,
                                        request_id=token_hex(16), expected_revision=2)
                self.assertEqual(receipt['state'], 'revoked')
                self.assertTrue(receipt['desktop_fence']['runs'][0]['new_mutations_fenced'])
            finally:
                self.adapter.release.set()
            self.assertEqual(pending.result(2)['status'], 'refused')
        self.assertNotIn('send', self.adapter.calls)
        self.assertEqual(self.status()['state'], 'revoked')

    def test_pause_waits_for_the_submission_claim(self):
        self.adapter.block = 'send'
        entering_pause = Event()

        def pause():
            entering_pause.set()
            return self.control('supervisor', 'pause', self.started)

        with ThreadPoolExecutor(2) as pool:
            operation = pool.submit(self.write, self.started, token_hex(16))
            try:
                self.assertTrue(self.adapter.reached.wait(2))
                control = pool.submit(pause)
                self.assertTrue(entering_pause.wait(2))
                with self.assertRaises(TimeoutError):
                    control.result(.05)
            finally:
                self.adapter.release.set()
            self.assertTrue(control.result(2)['new_mutations_fenced'])
            self.assertEqual(operation.result(2)['status'], 'confirmed')

    def test_uncertainty_is_retained_and_an_identical_request_never_replays(self):
        self.adapter.fail = 'confirm'
        request_id = token_hex(16)
        first = self.write(self.started, request_id)
        self.assertEqual(first['status'], 'unknown')
        self.assertEqual(self.status()['reconciliation'], 'required')
        self.assertEqual(self.write(self.started, request_id), first)
        with self.assertRaisesRegex(Fault, 'invalid_run_state'):
            self.control('supervisor', 'continue', self.status())
        self.assertEqual(self.adapter.calls, ['desktop.prepare', 'send', 'confirm'])

    def test_restart_classifies_durable_submission_as_uncertain(self):
        run = self.broker.ledger.runs[self.started['id']]
        run['pending'] = dict(stage='submission_started', operation=token_hex(16), tool='workspace_write',
                              request_id=token_hex(16))
        self.broker.ledger.save()
        recovered = RunLedger(self.root, self.broker.ledger.profile).runs[run['id']]
        self.assertEqual(recovered['state'], 'reconciliation_required')
        self.assertEqual(recovered['effects'][0]['state'], 'uncertain')
        self.assertIsNone(recovered['pending'])

    def test_restart_resolves_a_cancelled_preparation_without_an_effect(self):
        run = self.broker.ledger.runs[self.started['id']]
        request_id = token_hex(16)
        run['state'] = 'cancelled'
        run['pending'] = dict(stage='preparing', operation=None, tool='workspace_write', request_id=request_id)
        run['mutations'][request_id] = ['fingerprint', None]
        self.broker.ledger.save()
        recovered = RunLedger(self.root, self.broker.ledger.profile).runs[run['id']]
        self.assertEqual(recovered['state'], 'cancelled')
        self.assertEqual(recovered['effects'], [])
        self.assertIsNone(recovered['pending'])
        self.assertEqual(recovered['mutations'][request_id][1]['reason'], 'interrupted_before_submission')

    def test_artifact_requires_observer_and_retains_verified_terminal_bytes(self):
        artifact = self.root / 'synthetic.txt'
        original = 'verified text\n' * 210
        artifact.write_text(original)
        run_id = self.started['id']
        self.assertEqual(self.call('executor', 'run.current')['run']['id'], run_id)
        with self.assertRaisesRegex(Fault, 'run_artifact_unavailable'):
            self.call('observer', 'run.artifact', run_id=run_id, offset=0)
        self.call('executor', 'run.report', run_id=run_id, request_id=token_hex(16),
                  expected_revision=self.started['revision'], assessment={'outcome': 'completed'})
        self.assertIsNone(self.call('executor', 'run.current')['run'])
        artifact.write_text('newer unverified workspace content')
        for actor in ('issuer', 'executor', 'supervisor'):
            with self.assertRaisesRegex(Fault, 'denied'):
                self.call(actor, 'run.artifact', run_id=run_id, offset=0)
        first = self.call('observer', 'run.artifact', run_id=run_id, offset=0)
        last = self.call('observer', 'run.artifact', run_id=run_id, offset=first['next'])
        self.assertEqual(first['sha256'], sha256(original.encode()).hexdigest())
        self.assertEqual(first['sha256'], last['sha256'])
        self.assertEqual(b64decode(first['data']) + b64decode(last['data']), original.encode())
        self.assertIsNone(last['next'])
