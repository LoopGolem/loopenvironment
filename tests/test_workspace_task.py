# SPDX-License-Identifier: Apache-2.0
"""Focused task/authority integration checks over the existing workspace effect."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import Event
from time import time
import unittest
from unittest.mock import patch

from experiments.registry_rpc import VERSION as REGISTRY
from experiments.workspace_document import CAPABILITY, FINAL, DocumentCreate, Observation, resource_path
from experiments.workspace_effect_lab import VERSION as WORKSPACE
from experiments.workspace_effect_storage import WorkspaceRegistry
from experiments.workspace_tasks import LEGACY, VERSION
from loopbridge.protocol import Fault
from tools.workspace_task import Client, DeterministicPlanner, run_task
from tools.workspace_task_demo import DEFAULT_OBJECTIVE, fixture


class WorkspaceTask(unittest.TestCase):
    @contextmanager
    def profile(self, objective=DEFAULT_OBJECTIVE, **configuration):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with fixture(root, objective, **configuration) as (endpoint, credential, observer, supervisor,
                                                               objective_id, policy, effects):
                yield (Client(endpoint, credential), observer, supervisor, objective_id, policy, effects,
                       resource_path(root, policy.resource_id) / FINAL)

    def test_autonomous_completion_requires_independently_verified_effect(self):
        now = int(time())
        digest = sha256(DEFAULT_OBJECTIVE.partition(': ')[2].encode()).hexdigest()
        with self.profile(wall_clock=lambda: now, expected_digest=digest) as (
                executor, observer, _, objective_id, policy, effects, path):
            result = run_task(executor, objective_id, DeterministicPlanner())
            self.assertEqual(result['outcome'], 'completed')
            contract = result['contract']
            self.assertEqual(contract['criteria'][0]['status'], 'satisfied')
            self.assertEqual(contract['criteria'][0]['principal'], policy.objective_issuer)
            self.assertEqual(contract['objective_assessment']['kind'], 'operator_reported')
            self.assertEqual(contract['objective_assessment']['principal'], policy.executor_principal)
            self.assertEqual(result['authorization']['issuer'], policy.grant_issuer)
            self.assertEqual(result['authorization']['performer'], policy.executor_principal)
            self.assertEqual(result['digest'], sha256(path.read_bytes()).hexdigest())
            self.assertLess(result['progress']['dispatched_revision'], result['effect']['observed_revision'])
            self.assertLess(result['effect']['observed_revision'], result['effect']['confirmed_revision'])
            with observer.connect(VERSION, 5) as rpc:
                self.assertEqual(rpc.call('task.status', attempt_id=result['attempt_id']), result)
                effects.revoke_task_delegation()
                now = result['authorization']['expires_unix_ms'] // 1000
                self.assertEqual(rpc.call('task.status', attempt_id=result['attempt_id']), result)
                with self.assertRaisesRegex(Fault, '^denied$'):
                    rpc.call('effect.continue', attempt_id=result['attempt_id'], expected_revision=1,
                             request_id=token_hex(16))
            with observer.connect(WORKSPACE, 5) as rpc:
                audit = rpc.call('effect.audit', attempt_id=result['attempt_id'], after_revision=0)
            self.assertEqual(audit['events'][0]['reason'], policy.provenance)
            self.assertEqual(path.read_text(), DEFAULT_OBJECTIVE.partition(': ')[2])
            self.assertNotIn(str(path.parent), str(result))
            self.assertNotIn(path.read_text(), str(result))

    def proposal(self, executor, objective_id, policy):
        with executor.connect(REGISTRY, 5) as rpc:
            rpc.call('objective.respond', request_id=token_hex(16), objective_id=objective_id,
                     expected_revision=2, decision='accept')
        content = DEFAULT_OBJECTIVE.partition(': ')[2]
        return dict(objective_id=objective_id, executor_id=policy.executor_id, accepted_revision=3,
                    environment_id=policy.environment_id, resource_id=policy.resource_id, capability=CAPABILITY,
                    content=content, digest=sha256(content.encode()).hexdigest(), attempt_id=token_hex(16),
                    request_id=token_hex(16), ttl_seconds=30)

    def test_grants_are_independent_exact_and_one_attempt_per_revision(self):
        with self.profile() as (executor, _, _, objective_id, policy, _, path):
            proposal = self.proposal(executor, objective_id, policy)
            direct = {key: value for key, value in proposal.items() if key not in ('environment_id', 'digest')}
            with executor.connect(VERSION, 5) as rpc:
                with self.assertRaisesRegex(Fault, '^method_not_found$'):
                    rpc.call('effect.grant', **direct)
                for changed in (dict(resource_id=token_hex(16)), dict(accepted_revision=2),
                                dict(environment_id=token_hex(16)), dict(content='Changed')):
                    with self.assertRaisesRegex(Fault, '^denied$'):
                        rpc.call('task.propose', **(proposal | changed))
                receipt = rpc.call('task.propose', **proposal)
                self.assertEqual(receipt, rpc.call('task.propose', **proposal))
                other = 'Another valid payload'
                with self.assertRaisesRegex(Fault, '^request_conflict$'):
                    rpc.call('task.propose', **(proposal | dict(content=other, digest=sha256(other.encode()).hexdigest())))
                with self.assertRaisesRegex(Fault, '^request_conflict$'):
                    rpc.call('task.propose', **(proposal | dict(attempt_id=token_hex(16), request_id=token_hex(16))))
                with self.assertRaisesRegex(Fault, '^denied$'):
                    rpc.call('effect.authorize', **direct)
                self.assertEqual(rpc.call('task.status', attempt_id=receipt['id'])['outcome'], 'paused')
            self.assertFalse(path.exists())

    def test_opaque_objective_does_not_authorize_or_assess_by_text(self):
        for expected in (None, '0' * 64):
            with self.subTest(expected=expected), self.profile(
                    'Open Calculator and calculate 2 + 3', expected_digest=expected) as (
                    executor, observer, _, objective_id, policy, effects, path):
                proposal = self.proposal(executor, objective_id, policy)
                attempt = {'attempt_id': proposal['attempt_id']}
                report = {key: proposal[key] for key in
                          ('objective_id', 'accepted_revision', 'executor_id', 'environment_id', 'attempt_id')}
                with executor.connect(VERSION, 5) as rpc:
                    receipt = rpc.call('task.propose', **proposal)
                    rpc.call('effect.continue', **attempt, expected_revision=receipt['revision'],
                             request_id=token_hex(16))
                    view = rpc.call('task.status', **attempt)
                    self.assertEqual(view['outcome'], 'awaiting_assessment')
                    self.assertEqual(view['effect']['state'], 'confirmed')
                    self.assertIsNone(view['contract']['objective_assessment'])
                    for claim in ({'outcome': 'verified'}, {'outcome': 'completed', 'verification': True},
                                  {'outcome': 'completed', 'proposed_digest': {'script': 'anything'}}):
                        with self.assertRaisesRegex(Fault, '^invalid_assessment$'):
                            rpc.call('task.report', **report, assessment=claim)
                    assessment = dict(outcome='completed', proposed_digest=proposal['digest'])
                    with self.assertRaisesRegex(Fault, '^denied$'):
                        rpc.call('task.report', **(report | {'accepted_revision': 2}), assessment=assessment)
                    with observer.connect(VERSION, 5) as other:
                        with self.assertRaisesRegex(Fault, '^denied$'):
                            other.call('task.report', **report, assessment=assessment)
                    recorded = rpc.call('task.report', **report, assessment=assessment)
                    self.assertEqual(rpc.call('task.report', **report, assessment=assessment), recorded)
                    with self.assertRaisesRegex(Fault, '^request_conflict$'):
                        rpc.call('task.report', **report, assessment={'outcome': 'failed'})
                    view = rpc.call('task.status', **attempt)
                    self.assertEqual(view['outcome'], 'operator_review_required' if expected else 'completed')
                    self.assertEqual(view['contract']['objective_assessment']['kind'], 'operator_reported')
                    criteria = view['contract']['criteria']
                    self.assertEqual(criteria[-1]['status'], 'satisfied')
                    self.assertEqual(criteria[-1]['origin'], 'operator_proposed')
                    self.assertEqual(criteria[-1]['principal'], policy.executor_principal)
                    if expected:
                        self.assertEqual((criteria[0]['origin'], criteria[0]['status']), ('owner', 'not_satisfied'))
                    effects.revoke_task_delegation()
                    with self.assertRaisesRegex(Fault, '^denied$'):
                        rpc.call('task.report', **report, assessment=assessment)
                self.assertEqual(path.read_text(), proposal['content'])

    def test_historical_unrelated_effect_remains_confirmed_without_a_completed_task(self):
        with self.profile('Open the calculator and calculate 2 + 3') as (
                executor, observer, _, objective_id, policy, _, path):
            proposal = self.proposal(executor, objective_id, policy)
            attempt = {'attempt_id': proposal['attempt_id']}
            with executor.connect(VERSION, 5) as rpc:
                # Retain the original ledger shape without a v2 task record.
                with patch('experiments.workspace_effect_storage.Transaction.create_task'):
                    receipt = rpc.call('task.propose', **proposal)
                rpc.call('effect.continue', **attempt, expected_revision=receipt['revision'],
                         request_id=token_hex(16))
            with observer.connect(VERSION, 5) as rpc:
                view = rpc.call('task.status', **attempt)
            self.assertEqual(view['outcome'], 'operator_review_required')
            self.assertEqual(view['effect']['state'], 'confirmed')
            self.assertEqual(view['admission_version'], LEGACY)
            with observer.connect(LEGACY, 5) as rpc:
                self.assertEqual(rpc.call('task.status', **attempt)['outcome'], 'operator_review_required')
            self.assertIsNotNone(view['effect']['confirmed_revision'])
            self.assertEqual(path.read_text(), proposal['content'])

    def test_report_refusal_preserves_confirmed_effect(self):
        with self.profile() as (executor, _, _, oid, _, _, path):
            with patch('experiments.workspace_effect_lab.WorkspaceEffects._task_report',
                       side_effect=Fault(-32001, 'denied')):
                view = run_task(executor, oid, DeterministicPlanner())
            self.assertEqual(view['outcome'], 'awaiting_assessment')
            self.assertEqual(view['assessment_submission'], 'authorization_denied')
            self.assertEqual(view['effect']['state'], 'confirmed')
            self.assertTrue(path.is_file())

    def test_legacy_database_keeps_effect_schema_and_refuses_v2_admission(self):
        with patch.object(WorkspaceRegistry, 'schema', WorkspaceRegistry.legacy_schema):
            with self.profile() as (executor, _, _, oid, policy, _, path):
                proposal = self.proposal(executor, oid, policy)
                with executor.connect(VERSION, 5) as rpc:
                    with self.assertRaisesRegex(Fault, '^task_storage_unavailable$'):
                        rpc.call('task.propose', **proposal)
                self.assertFalse(path.exists())

    def test_expired_objective_stops_reporting_with_confirmed_audit_still_readable(self):
        now = int(time())
        with self.profile(wall_clock=lambda: now) as (executor, observer, _, oid, policy, _, path):
            proposal = self.proposal(executor, oid, policy)
            attempt = {'attempt_id': proposal['attempt_id']}
            report = {key: proposal[key] for key in
                      ('objective_id', 'accepted_revision', 'executor_id', 'environment_id', 'attempt_id')}
            with executor.connect(VERSION, 5) as rpc:
                receipt = rpc.call('task.propose', **proposal)
                rpc.call('effect.continue', **attempt, expected_revision=receipt['revision'],
                         request_id=token_hex(16))
                now += 151
                with self.assertRaisesRegex(Fault, '^authorization_expired$'):
                    rpc.call('task.report', **report, assessment={'outcome': 'completed'})
            with observer.connect(VERSION, 5) as rpc:
                view = rpc.call('task.status', **attempt)
                self.assertEqual(view['outcome'], 'awaiting_assessment')
                self.assertEqual(view['effect']['state'], 'confirmed')
                self.assertIsNone(view['contract']['objective_assessment'])
            self.assertTrue(path.is_file())

    def test_missing_revoked_expired_and_manual_policy(self):
        for configuration, verdict in ((dict(delegated=False), 'authorization_denied'),
                                       (dict(approval='manual'), 'operator_review_required'),
                                       (dict(revoke=True), 'authorization_denied')):
            revoke = configuration.pop('revoke', False)
            with self.subTest(verdict=verdict), self.profile(**configuration) as (
                    executor, _, _, objective_id, _, effects, path):
                if revoke:
                    effects.revoke_task_delegation()
                self.assertEqual(run_task(executor, objective_id, DeterministicPlanner())['outcome'], verdict)
                self.assertFalse(path.exists())

        now = int(time())
        with self.profile(wall_clock=lambda: now, delegation_window=20) as (
                executor, _, _, objective_id, _, _, path):
            now += 21
            self.assertEqual(run_task(executor, objective_id, DeterministicPlanner())['outcome'], 'expired')
            self.assertFalse(path.exists())

    def test_revocation_after_preparation_and_operator_cancel(self):
        for revoke in (False, True):
            with self.subTest(revoke=revoke), self.profile() as (
                    executor, observer, supervisor, objective_id, _, effects, path):
                result = run_task(executor, objective_id, DeterministicPlanner(), paused=True)
                attempt = {'attempt_id': result['attempt_id']}
                self.assertEqual(result['outcome'], 'paused')
                with supervisor.connect(WORKSPACE, 5) as rpc:
                    rpc.call('effect.step', **attempt, expected_revision=1, request_id=token_hex(16))
                    prepared = rpc.call('effect.status', **attempt)
                    self.assertEqual((prepared['state'], prepared['supervision']), ('prepared', 'paused'))
                    self.assertFalse(path.exists())
                    if revoke:
                        effects.revoke_task_delegation()
                        with self.assertRaisesRegex(Fault, '^denied$'):
                            rpc.call('effect.continue', **attempt, expected_revision=prepared['revision'],
                                     request_id=token_hex(16))
                    else:
                        rpc.call('effect.cancel', **attempt, expected_revision=prepared['revision'],
                                 request_id=token_hex(16))
                with observer.connect(VERSION, 5) as rpc:
                    view = rpc.call('task.status', **attempt)
                self.assertEqual(view['outcome'], 'authorization_denied' if revoke else 'cancelled')
                if revoke:
                    self.assertEqual(view['progress']['supervision'], 'paused')
                    self.assertEqual(view['progress']['revision'], prepared['revision'])
                self.assertFalse(path.exists())

    def test_paused_attempt_expiry_is_visible_under_the_independent_read_grant(self):
        now = int(time())
        with self.profile(wall_clock=lambda: now) as (executor, observer, _, oid, _, _, path):
            result = run_task(executor, oid, DeterministicPlanner(), paused=True)
            self.assertEqual(result['outcome'], 'paused')
            now = result['authorization']['expires_unix_ms'] // 1000
            with observer.connect(VERSION, 5) as rpc:
                view = rpc.call('task.status', attempt_id=result['attempt_id'])
            self.assertEqual(view['outcome'], 'expired')
            self.assertEqual(view['progress'], result['progress'])
            self.assertEqual(view['effect']['state'], 'none')
            self.assertFalse(path.exists())

    def test_owner_can_require_supervised_progress_independent_of_approval(self):
        with self.profile(supervision='supervised') as (executor, observer, supervisor, oid, _, _, path):
            result = run_task(executor, oid, DeterministicPlanner())
            self.assertEqual(result['authorization']['decision'], 'automatic')
            self.assertEqual(result['outcome'], 'paused')
            params = dict(attempt_id=result['attempt_id'], expected_revision=1, request_id=token_hex(16))
            with executor.connect(WORKSPACE, 5) as rpc, self.assertRaisesRegex(Fault, '^denied$'):
                rpc.call('effect.continue', **params)
            self.assertFalse(path.exists())
            with supervisor.connect(WORKSPACE, 5) as rpc:
                rpc.call('effect.continue', **params)
            with observer.connect(VERSION, 5) as rpc:
                self.assertEqual(rpc.call('task.status', attempt_id=result['attempt_id'])['outcome'],
                                 'awaiting_assessment')
            self.assertTrue(path.exists())

    def test_failed_and_uncertain_effects_cannot_complete_a_task(self):
        cases = [
            (patch.object(DocumentCreate, 'prepare', side_effect=OSError), 'failed', False),
            (patch.object(DocumentCreate, 'inspect', return_value=Observation('matching')), 'uncertain', True),
        ]
        for fault, expected, exists in cases:
            with self.subTest(outcome=expected), self.profile() as (executor, observer, _, oid, _, _, path), fault:
                result = run_task(executor, oid, DeterministicPlanner())
                self.assertEqual(result['outcome'], expected)
                self.assertIsNone(result['effect']['confirmed_revision'])
                self.assertEqual(path.exists(), exists)
                with observer.connect(WORKSPACE, 5) as rpc:
                    audit = rpc.call('effect.audit', attempt_id=result['attempt_id'], after_revision=0)
                    self.assertLessEqual(sum(event['kind'] == 'dispatched' for event in audit['events']), 1)

    def test_planner_outcomes_stop_before_authorization(self):
        class Malformed:
            def plan(self, objective, options, context):
                return dict(operation=CAPABILITY, resource_id=options[0]['resource_id'], payload=[])

        for text, planner, outcome in (
            ('Open a calculator', DeterministicPlanner(), 'unsupported_objective'),
            ('Create a document containing:', DeterministicPlanner(), 'clarification_required'),
            (DEFAULT_OBJECTIVE, Malformed(), 'failed'),
        ):
            with self.subTest(outcome=outcome), self.profile(text) as (executor, _, _, oid, _, _, path):
                result = run_task(executor, oid, planner)
                self.assertEqual(result['outcome'], outcome)
                self.assertNotIn('attempt_id', result)
                self.assertFalse(path.exists())

        with self.profile() as (executor, _, _, oid, _, _, path):
            cancelled = Event()
            cancelled.set()
            self.assertEqual(run_task(executor, oid, DeterministicPlanner(), cancelled=cancelled)['outcome'],
                             'cancelled')
            self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
