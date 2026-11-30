# SPDX-License-Identifier: Apache-2.0
"""Single-request chat-completions planner. Runs outside the trusted broker."""
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPSConnection
import json
import os
import select
import subprocess
import sys
from time import monotonic
from urllib.parse import urlsplit

from loopbridge.protocol import MAX_FRAME, unique_object
from tools.workspace_planner import PlanningContext, PlanningStopped

MAX_RESPONSE = 24_576
MAX_MODEL_SECONDS = 55
SYSTEM = (
    'Plan one operation from the supplied capability catalogue for the user objective. '
    'Return one JSON object with exactly operation, resource_id, and payload. '
    'Use the listed operation and resource_id. For workspace.document.create, payload is '
    '{"content":"the exact document text"}. If no operation can do the task, return '
    '{"outcome":"unsupported_objective"}. If information is missing, return '
    '{"outcome":"clarification_required"}. Return JSON only.'
)


def _invalid_constant(_):
    raise ValueError('invalid_json_constant')


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=_invalid_constant)


def _endpoint(value):
    endpoint = urlsplit(value)
    if (endpoint.scheme not in ('http', 'https') or not endpoint.hostname
            or endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment
            or not endpoint.path.endswith('/chat/completions')
            or (endpoint.scheme == 'http' and endpoint.hostname not in ('127.0.0.1', '::1', 'localhost'))):
        raise ValueError('invalid_model_endpoint')
    # Access validates the port even if the caller only needs the URL.
    _ = endpoint.port
    return endpoint


@dataclass(frozen=True)
class ChatPlanner:
    endpoint: str
    model: str
    api_key: str = field(default='', repr=False)
    response_tokens: int = 1024
    response_bytes: int = MAX_RESPONSE
    decision_seconds: int = MAX_MODEL_SECONDS

    def __post_init__(self):
        _endpoint(self.endpoint)
        if (type(self.response_tokens) is not int or not 128 <= self.response_tokens <= 4096
                or type(self.response_bytes) is not int or not 4096 <= self.response_bytes <= 65536
                or type(self.decision_seconds) is not int or not 1 <= self.decision_seconds <= 90):
            raise ValueError('invalid_model_budget')
        if (not 1 <= len(self.model) <= 160 or not self.model.isprintable()
                or len(self.api_key) > 2048 or any(not 33 <= ord(char) <= 126 for char in self.api_key)):
            raise ValueError('invalid_model_configuration')

    @classmethod
    def from_environment(cls, **limits):
        try:
            return cls(os.environ['LOOP_TASK_MODEL_URL'], os.environ['LOOP_TASK_MODEL_NAME'],
                       os.environ.get('LOOP_TASK_MODEL_API_KEY', ''), **limits)
        except (KeyError, ValueError):
            raise PlanningStopped('failed', 'model_configuration_required') from None

    def plan(self, objective, capabilities, context):
        context.remaining()
        return self.complete(SYSTEM, dict(objective=objective, capabilities=capabilities), context)

    def complete(self, instructions, data, context):
        context.remaining()
        serialized = json.dumps(data)
        if self.api_key and any(self.api_key in value for value in (self.endpoint, self.model, serialized)):
            raise PlanningStopped('failed', 'credential_in_planner_input')
        request = dict(model=self.model, stream=False, max_tokens=self.response_tokens, messages=[
            dict(role='system', content=instructions),
            dict(role='user', content=serialized),
        ])
        # The helper owns the network socket. Its process can be stopped even
        # during DNS, a slow TLS peer or an incomplete response body.
        worker_input = json.dumps(dict(endpoint=self.endpoint, api_key=self.api_key, request=request,
                                       response_bytes=self.response_bytes, decision_seconds=self.decision_seconds)).encode()
        bounded = PlanningContext(min(context.deadline, monotonic() + self.decision_seconds),
                                  context.cancelled)
        try:
            with subprocess.Popen([sys.executable, '-B', '-m', 'tools.workspace_model'], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  env={'PATH': os.defpath}) as worker:
                try:
                    data = worker_input
                    while True:
                        remaining = bounded.remaining()
                        try:
                            output, _ = worker.communicate(input=data, timeout=min(0.1, remaining))
                            break
                        except subprocess.TimeoutExpired:
                            data = None
                    bounded.remaining()
                    if worker.returncode != 0:
                        raise PlanningStopped('failed', 'model_call_failed')
                finally:
                    if worker.poll() is None:
                        worker.kill()
                        worker.wait()
            reply = decode(output)
            if reply.keys() == {'error'}:
                reason = reply['error']
                if reason not in ('invalid_model_response', 'model_call_failed'):
                    reason = 'model_call_failed'
                raise PlanningStopped('failed', reason)
            candidate = reply['candidate']
            if self.api_key and self.api_key in json.dumps(candidate):
                raise PlanningStopped('failed', 'credential_in_planner_output')
            return candidate
        except (OSError, ValueError, KeyError, TypeError, RecursionError, UnicodeError):
            raise PlanningStopped('failed', 'model_call_failed') from None


def _request(config):
    endpoint = _endpoint(config['endpoint'])
    connect = HTTPSConnection if endpoint.scheme == 'https' else HTTPConnection
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if config['api_key']:
        headers['Authorization'] = 'Bearer ' + config['api_key']
    with_connection = connect(endpoint.hostname, endpoint.port, timeout=config['decision_seconds'])
    try:
        with_connection.request('POST', endpoint.path, json.dumps(config['request']).encode(), headers)
        response = with_connection.getresponse()
        if response.status != 200:
            return {'error': 'model_call_failed'}
        data = response.read(config['response_bytes'] + 1)
    finally:
        with_connection.close()
    try:
        if len(data) > config['response_bytes']:
            raise ValueError
        choice, = decode(data)['choices']
        content = choice['message']['content']
        if (choice['finish_reason'] != 'stop' or type(content) is not str
                or len(content.encode('utf-8')) >= MAX_FRAME):
            raise ValueError
        return {'candidate': decode(content)}
    except (KeyError, TypeError, ValueError, UnicodeError, RecursionError):
        return {'error': 'invalid_model_response'}


class RelayPlanner:
    """One bounded exchange on a private fixture stream with a planner-only client."""
    def plan(self, objective, capabilities, context):
        print(json.dumps(dict(objective=objective, capabilities=capabilities)), flush=True)
        if not select.select([sys.stdin], [], [], context.remaining())[0]:
            context.remaining()
            raise PlanningStopped('expired', 'model_relay_timeout')
        try:
            raw = sys.stdin.readline(MAX_FRAME + 1)
            if len(raw) > MAX_FRAME or not raw.endswith('\n'):
                raise ValueError
            reply = decode(raw)
            if reply.keys() == {'candidate'}:
                return reply['candidate']
            if (reply.keys() == {'outcome', 'reason'}
                    and reply['outcome'] in ('failed', 'expired', 'cancelled')
                    and reply['reason'] in ('model_call_failed', 'invalid_model_response',
                                            'task_deadline', 'cancelled_before_dispatch',
                                            'credential_in_planner_input', 'credential_in_planner_output')):
                raise PlanningStopped(reply['outcome'], reply['reason'])
        except (AttributeError, ValueError, RecursionError, UnicodeError):
            pass
        raise PlanningStopped('failed', 'invalid_model_relay')


if __name__ == '__main__':
    try:
        config = decode(sys.stdin.buffer.read(65_537))
        print(json.dumps(_request(config), ensure_ascii=True))
    except Exception:
        print('{"error":"model_call_failed"}')
