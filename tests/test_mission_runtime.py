# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from loopbridge.authority import Session
from loopbridge.broker import Broker, Connection
from loopbridge.mission_runtime import MissionRuntime
from loopbridge.protocol import Fault
from loopbridge.service import Journal


class Clock:
    now = 100

    def __call__(self):
        return self.now


class RenewableLeaseTests(unittest.TestCase):
    def test_renewal_preserves_identity_and_expires_at_original_grant(self):
        clock = Clock()
        session = Session('desktop', clock, catalog=('editor',), mission_seconds=3600)
        grant = session.delegate('owner', 'delegate', 'desktop.control', 'app:editor', 350)
        lease = session.acquire('delegate', 'peer', 180)
        args = ('delegate', 'peer', lease.id, lease.generation, lease.epoch)
        clock.now += 120
        with self.assertRaisesRegex(Fault, 'stale_lease'):
            session.renew('delegate', 'another-peer', *args[2:], 180)
        session.pending = 'pending'
        with self.assertRaisesRegex(Fault, 'operation_pending'):
            session.renew(*args, 180)
        session.pending = None
        self.assertIs(session.renew(*args, 180), lease)
        self.assertEqual(lease.expires, 400)
        clock.now = 370
        self.assertEqual(session.renew(*args, 180).expires, grant.expires)
        clock.now = grant.expires
        with self.assertRaisesRegex(Fault, 'grant_denied'):
            session.renew(*args, 180)

    def test_revocation_fences_and_short_profile_still_limits_grants(self):
        clock = Clock()
        session = Session('desktop', clock, catalog=('editor',))
        with self.assertRaisesRegex(Fault, 'invalid_duration'):
            session.delegate('owner', 'delegate', 'desktop.control', 'app:editor', 181)
        grant = session.delegate('owner', 'delegate', 'desktop.control', 'app:editor', 150)
        lease = session.acquire('delegate', 'peer', 120)
        session.revoke('owner', grant.id)
        with self.assertRaisesRegex(Fault, 'grant_denied'):
            session.renew('delegate', 'peer', lease.id, lease.generation, lease.epoch, 120)
        self.assertIsNone(session.lease)


class DispatchBudgetTests(unittest.TestCase):
    def exercise(self, slow_stage):
        clock = Clock()
        methods = []

        class Adapter:
            source = "fixture"

            def call(self, method, arg=None, *, timeout):
                methods.append((method, timeout))
                if method == slow_stage:
                    clock.now += timeout
                return {}

        runtime = MissionRuntime(3600, capability_seconds={'desktop.control': 20})
        with TemporaryDirectory() as folder:
            journal = Journal(Path(folder))
            broker = Broker(None, {'desktop': Adapter()}, 1, journal, clock=clock, mission_runtime=runtime)
            self.assertGreater(broker.connection_limits[1], 3600)
            session = broker.sessions['desktop']
            connection = Connection(1, principal='owner')
            lease = session.acquire('owner', connection.id, 180)
            params = dict(lease=lease.id, generation=lease.generation, epoch=lease.epoch)
            if slow_stage == 'prepare':
                with self.assertRaisesRegex(Fault, 'operation_timeout'):
                    broker.dispatch(session, connection, params, 'prepare', 'input', '*', 'desktop.control', None)
                self.assertEqual(methods, [('prepare', 20)])
                self.assertFalse(journal.blocked(session.id))
            else:
                result = broker.dispatch(session, connection, params, 'prepare', 'input', '*', 'desktop.control', None)
                self.assertEqual(result['status'], 'unknown')
                self.assertEqual(methods, [('prepare', 20), ('send', 20)])
                self.assertTrue(journal.blocked(session.id))

    def test_deadline_before_dispatch_has_no_effect(self):
        self.exercise('prepare')

    def test_deadline_after_send_preserves_uncertainty(self):
        self.exercise('send')
