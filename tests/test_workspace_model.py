# SPDX-License-Identifier: Apache-2.0
"""Exercise the real HTTP adapter with a loopback-only synthetic provider."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event, Thread, Timer
from time import monotonic
import unittest

from experiments.workspace_document import CAPABILITY
from tools.workspace_model import ChatPlanner
from tools.workspace_planner import PlanningContext, PlanningStopped
from tools.workspace_task import run_task
from tools.workspace_task_demo import DEFAULT_OBJECTIVE
import test_workspace_task

KEY = 'synthetic-planner-key'
CONTENT = DEFAULT_OBJECTIVE.partition(': ')[2]


@contextmanager
def fake_provider(generate):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            messages = payload['messages']
            context = json.loads(messages[1]['content'])
            seen.append((self.path, self.headers['Authorization'] == 'Bearer ' + KEY, payload, context))
            candidate = generate(context)
            reply = dict(choices=[dict(finish_reason='stop', message=dict(content=candidate))])
            try:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())
            except OSError:
                pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        try:
            yield ChatPlanner(f'http://127.0.0.1:{server.server_port}/v1/chat/completions', 'fixture-model', KEY), seen
        finally:
            server.shutdown()
            thread.join()


def proposed(context, content=CONTENT):
    return json.dumps(dict(operation=CAPABILITY, resource_id=context['capabilities'][0]['resource_id'],
                           payload=dict(content=content)))


class ModelAdapter(unittest.TestCase):
    profile = test_workspace_task.WorkspaceTask.profile

    def test_http_request_and_same_mediated_effect(self):
        with fake_provider(proposed) as (planner, seen), self.profile() as (
                executor, _, _, objective, _, _, final):
            verdict = run_task(executor, objective, planner)
            self.assertEqual(verdict['outcome'], 'awaiting_assessment')
            self.assertEqual(final.read_text(), CONTENT)
            (path, authorized, request, observed), = seen
            self.assertEqual(path, '/v1/chat/completions')
            self.assertTrue(authorized)
            self.assertEqual(request['model'], 'fixture-model')
            self.assertFalse(request['stream'])
            self.assertEqual(observed['objective'], DEFAULT_OBJECTIVE)
            self.assertEqual(observed['capabilities'][0]['operation'], CAPABILITY)
            self.assertNotIn(KEY, json.dumps(request))
            self.assertNotIn(KEY, json.dumps(verdict))

    def test_malformed_output_scope_and_credentials_never_dispatch(self):
        for generate, verdict in (
            (lambda _: '{"outcome":"clarification_required","outcome":"unsupported_objective"}', 'failed'),
            (lambda ctx: proposed(ctx, KEY), 'failed'),
            (lambda ctx: proposed(ctx).replace(ctx['capabilities'][0]['resource_id'], '0' * 32),
             'authorization_denied'),
        ):
            with self.subTest(verdict=verdict), fake_provider(generate) as (planner, _), self.profile() as (
                    executor, _, _, objective, _, _, final):
                result = run_task(executor, objective, planner)
                self.assertEqual(result['outcome'], verdict)
                self.assertNotIn('attempt_id', result)
                self.assertNotIn(KEY, json.dumps(result))
                self.assertFalse(final.exists())

    def test_unrelated_plan_confirms_effect_without_assessing_objective(self):
        with fake_provider(lambda ctx: proposed(ctx, 'Different document text.')) as (
                planner, _), self.profile() as (executor, _, _, objective, _, _, final):
            result = run_task(executor, objective, planner)
            self.assertEqual(result['outcome'], 'awaiting_assessment')
            self.assertIsNone(result['contract']['objective_assessment'])
            self.assertEqual(final.read_text(), 'Different document text.')

    def test_blocked_transport_times_out_and_can_be_cancelled(self):
        release = Event()

        def delayed_response(_):
            release.wait(3)
            return '{"outcome":"unsupported_objective"}'

        with fake_provider(delayed_response) as (planner, _):
            try:
                for cancel, expected in ((False, 'expired'), (True, 'cancelled')):
                    event = Event()
                    timer = Timer(0.15, event.set)
                    if cancel:
                        timer.start()
                    try:
                        context = PlanningContext(monotonic() + (2 if cancel else 0.2), event)
                        with self.assertRaises(PlanningStopped) as stopped:
                            planner.plan(DEFAULT_OBJECTIVE, (), context)
                        self.assertEqual(stopped.exception.outcome, expected)
                    finally:
                        timer.cancel()
            finally:
                release.set()


if __name__ == '__main__':
    unittest.main()
