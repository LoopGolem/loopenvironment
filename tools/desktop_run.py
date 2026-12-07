# SPDX-License-Identifier: Apache-2.0
"""Independent Unix RPC client for desktop-run/1 and registry/1."""
import argparse
import json
from pathlib import Path
from secrets import token_hex

from tools.workspace_task import Client

VERSION = 'desktop-run/1'
REGISTRY = 'registry/1'


class DesktopRunClient:
    def __init__(self, endpoint, credential, *, timeout=30):
        self.transport = Client(endpoint, credential)
        self.timeout = timeout

    def call(self, method, **params):
        version = VERSION if method.startswith('run.') else REGISTRY
        with self.transport.connect(version, self.timeout) as rpc:
            return rpc.call(method, **params)

    def offer(self, executor_id, text, *, ttl_seconds=300):
        objective_id = token_hex(16)
        created = self.call('objective.create', request_id=token_hex(16), objective_id=objective_id,
                            executor_id=executor_id, text=text, ttl_seconds=ttl_seconds)
        return self.call('objective.offer', request_id=token_hex(16), objective_id=objective_id,
                         expected_revision=created['revision'])

    def control(self, method, run):
        return self.call('run.' + method, run_id=run['id'], expected_revision=run['revision'],
                         request_id=token_hex(16))

    def tool(self, run, name, /, **arguments):
        return self.call('run.tool', run_id=run['id'], generation=run['generation'],
                         request_id=token_hex(16), tool=name, arguments=arguments)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', type=Path, required=True)
    parser.add_argument('--credential-file', type=Path, required=True,
                        help='An enrolled LoopBridge credential file outside the checkout')
    parser.add_argument('method')
    parser.add_argument('params', nargs='?', default='{}', help='Exact JSON-RPC parameters as a JSON object')
    args = parser.parse_args()
    with args.credential_file.open() as source:
        credential = source.read(129).strip()
    reply = DesktopRunClient(args.endpoint, credential).call(args.method, **json.loads(args.params))
    print(json.dumps(reply, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
