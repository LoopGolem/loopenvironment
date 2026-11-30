# SPDX-License-Identifier: Apache-2.0
"""Observe and operate Calculator and Text Editor through a disposable private Bridge."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from loopbridge.identity import Identities
from loopbridge.private_session import Instance
from loopbridge.protocol import Fault, VERSION
from tools.loopbridge_desktop_demo import SESSION, grant, writable
from tools.workspace_task import Client
from tools.workspace_task_demo import sandbox_rpc

EDITOR_TEXT = 'Synthetic text verified through LoopBridge.'
CALCULATOR_RESULT = str(2 + 3)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def summary(rpc, app, query='', *, pages=8):
    windows = rpc.call('window.list', **SESSION, app=app)['windows']
    require(len(windows) == 1 and windows[0]['semantic'] == 'correlated', 'ambiguous_window')
    ref = windows[0]['ref']
    offset = 0
    view, rows = None, []
    for _ in range(pages):
        page = rpc.call('element.summary', **SESSION, ref=ref, query=query, offset=offset)
        identity = tuple(page[key] for key in ('session', 'epoch', 'revision', 'generation', 'app', 'window'))
        require(view is None or view == identity, 'snapshot_changed')
        view = identity
        rows.extend(page['elements'])
        offset = page['next']
        if offset is None:
            require(not page['truncated'], 'summary_truncated')
            return rows
    raise ValueError('summary_page_limit')


def find(rpc, app, query, predicate):
    matches = [row for row in summary(rpc, app, query) if predicate(row)]
    require(len(matches) == 1, 'ambiguous_control')
    return matches[0]


def text_entries(rpc, app):
    return [row for row in summary(rpc, app, 'text')
            if row['role'] == 'text' and 'Text' in row['interfaces']]


def read_text(rpc, entry):
    result = rpc.call('element.get_text', **SESSION, ref=entry['ref'])
    require(not result['truncated'], 'text_truncated')
    return result['text']


def confirmed(rpc, command, **params):
    result = rpc.call(command, **params)
    require(result['status'] == 'confirmed', result.get('reason', 'effect_' + result['status']))
    return result


def calculator(rpc, lease):
    confirmed(rpc, 'app.launch', **lease, app='calculator')
    displays = text_entries(rpc, 'calculator')
    before = {tuple(item['path']): read_text(rpc, item) for item in displays}
    steps = []
    for key, expected in zip(('2', '+', '3', '='), ('2', '2+', '2+3', CALCULATOR_RESULT)):
        control = find(rpc, 'calculator', key,
                       lambda row: row['name'] == key and 'click' in row['native_actions'])
        result = confirmed(rpc, 'element.invoke', **lease, ref=control['ref'], action='click')
        require(result['evidence']['state']['display'] == expected, 'unexpected_display')
        steps.append(expected)
    try:
        read_text(rpc, displays[0])
    except Fault as error:
        require(error.message == 'stale_reference', 'unexpected_reference_fault')
    else:
        raise ValueError('old_reference_remained_valid')
    require(len(before) >= 1, 'calculator_display_missing')
    return dict(operations=5, display_steps=steps, stale_reference_rejected=True)


def editor_entry(rpc):
    return find(rpc, 'editor', 'text', lambda row: {'editable', 'multi_line'} <= set(row['state'])
                and 'EditableText' in row['interfaces'])


def executor(endpoint):
    credential = sys.stdin.readline(128).strip()
    report = {'classification': 'PARTIAL', 'stage': 'authenticate'}
    try:
        with Client(endpoint, credential).connect(VERSION, 20) as rpc:
            lease = writable(rpc)
            report['stage'] = 'calculator'
            report['calculator'] = calculator(rpc, lease)
            report['stage'] = 'editor'
            confirmed(rpc, 'app.launch', **lease, app='editor')
            document = editor_entry(rpc)
            confirmed(rpc, 'element.set_text', **lease, ref=document['ref'], text=EDITOR_TEXT)
            report['editor'] = dict(operations=2)
            rpc.call('release', **lease)
            report.update(classification='LOCAL FUNCTIONAL GO', stage='readback')
    except (AssertionError, EOFError, Fault, OSError, ValueError) as error:
        reason = error.message if isinstance(error, Fault) else str(error) if isinstance(error, ValueError) else None
        report['reason'] = reason or type(error).__name__
    return report


def run():
    with TemporaryDirectory(prefix='lbapp-', dir='/tmp') as directory:
        identities = Identities()
        credentials = identities.provision()
        session = Instance(Path(directory), identities.manifest())
        try:
            with Client(session.endpoint, credentials['owner']).connect(VERSION, 15) as rpc:
                seed = writable(rpc)
                confirmed(rpc, 'workspace.write', **seed, path='report.txt', text='')
                rpc.call('release', **seed)
                for principal in ('delegate', 'observer'):
                    grant(rpc, principal, 'session.discover')
                    for app in ('calculator', 'editor'):
                        grant(rpc, principal, 'desktop.observe', 'app:' + app)
                for app in ('calculator', 'editor'):
                    for capability in ('app.launch', 'desktop.control'):
                        grant(rpc, 'delegate', capability, 'app:' + app)
            endpoint = '/bridge/' + session.endpoint.name
            command = sandbox_rpc(session.endpoint) + ['-m', 'tools.semantic_task_demo', '--inside', endpoint]
            process = subprocess.run(command, input=credentials['delegate'] + '\n', text=True,
                                     capture_output=True, timeout=90, env={'PATH': '/usr/bin'})
            if not process.stdout:
                return dict(classification='BLOCKED', stage='isolated_client')
            report = json.loads(process.stdout)
            if 'calculator' in report:
                with Client(session.endpoint, credentials['observer']).connect(VERSION, 15) as rpc:
                    values = [read_text(rpc, item) for item in text_entries(rpc, 'calculator')]
                    report['calculator']['independently_verified'] = values.count(CALCULATOR_RESULT) == 1
                    if 'editor' in report:
                        text = read_text(rpc, editor_entry(rpc))
                        report['editor'].update(independently_verified=text == EDITOR_TEXT,
                                                sha256=sha256(text.encode()).hexdigest())
                if report['classification'] == 'LOCAL FUNCTIONAL GO':
                    if all(report[app]['independently_verified'] for app in ('calculator', 'editor')):
                        report['stage'] = 'completed'
                    else:
                        report.update(classification='PARTIAL', reason='independent_readback_mismatch')
            return report
        finally:
            session.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        report = executor(args.inside) if args.inside else run()
    except (AssertionError, EOFError, Fault, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        reason = error.message if isinstance(error, Fault) else str(error) if isinstance(error, RuntimeError) else None
        report = dict(classification='BLOCKED', stage='fixture_or_readback', reason=reason or type(error).__name__)
    print(json.dumps(report, indent=2))
    return int(report['classification'] != 'LOCAL FUNCTIONAL GO')


if __name__ == '__main__':
    raise SystemExit(main())
