# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase

from tools.desktop_run_operator import activate


class OperatorReportRecovery(TestCase):
    def test_provider_deadline_and_lost_report_reply_do_not_restart_inference(self):
        run = dict(id='run', state='running', revision=2, generation=2, calls=0, objective_id='objective',
                   accepted_revision=3, expires_unix=time() + 100)
        profile = dict(id='profile', executor_id='executor', call_limit=20)
        requests = []
        turns = []

        class Client:
            def call(self, method, **params):
                if method == 'objective.status':
                    return dict(id='objective', executor_id='executor', text='Test objective', state='accepted',
                                revision=3, expires_unix_ms=int((time() + 100) * 1000))
                if method == 'run.status':
                    return run
                if method != 'run.report':
                    raise AssertionError(method)
                requests.append(params)
                if len(requests) == 1:
                    raise EOFError

        def adapter(_root, _operator, _run, _objective, _profile, context):
            turns.append(True)
            context.cancelled.set()  # Provider collection deadline, while the owner's run is still live.
            return dict(assessment=dict(outcome='limit_reached', reason='operator_deadline'))

        with TemporaryDirectory() as folder:
            client = Client()
            state = Path(folder)
            first = activate(client, client, run, profile, state, adapter, 10)
            second = activate(client, client, run, profile, state, adapter, 10)
            self.assertEqual(first['report'], 'report_transport_interrupted')
            self.assertEqual(second['report'], 'reported')
            self.assertEqual(len(turns), 1)
            self.assertEqual(requests[0], requests[1])

    def test_existing_claim_without_assessment_requires_fresh_generation(self):
        run = dict(id='run', state='running', revision=2, generation=2, calls=0, objective_id='objective',
                   accepted_revision=3, expires_unix=time() + 100)
        profile = dict(id='profile', executor_id='executor', call_limit=20)

        class Client:
            def call(self, method, **_):
                if method != 'objective.status':
                    raise AssertionError(method)
                return dict(id='objective', executor_id='executor', text='Test objective', state='accepted',
                            revision=3, expires_unix_ms=int((time() + 100) * 1000))

        with TemporaryDirectory() as folder:
            state = Path(folder)
            (state / 'profile-run-2.turn').touch()
            client = Client()
            result = activate(client, client, run, profile, state, None, 10)
            self.assertEqual(result['stopped'], 'generation_already_claimed')
