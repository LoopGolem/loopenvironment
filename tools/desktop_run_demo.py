# SPDX-License-Identifier: Apache-2.0
"""Run a caller-delegated Editor mission across independent authenticated connections."""
import argparse
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from secrets import token_hex, token_urlsafe
from tempfile import TemporaryDirectory
from time import time

from experiments.desktop_runs import RunProfile
from loopbridge.identity import Identities
from loopbridge.mission_runtime import MissionRuntime
from loopbridge.private_session import Instance
from loopbridge.protocol import Fault
from loopbridge.writer import OFFICE, TEXT, document_text
from tools.desktop_run import DesktopRunClient

ARTIFACT = 'notes.txt'
CONTENT = 'The desktop run survived its client disconnect.\n'
OBJECTIVE = 'Use Text Editor to save this line in notes.txt: ' + CONTENT


@contextmanager
def provision(root, *, operator_id=None, artifact=ARTIFACT, expected=CONTENT, seconds=300, app='editor'):
    """Trusted local bootstrap. All subsequent client operations use the public RPC."""
    roles = ('issuer', 'executor', 'supervisor', 'observer')
    actors = {role: token_hex(16) for role in roles}
    credentials = {role: token_urlsafe(32) for role in roles}
    verifiers = {actors[role]: sha256(token.encode()).hexdigest() for role, token in credentials.items()}
    profile = RunProfile(token_hex(16), token_hex(16), token_hex(16), operator_id=operator_id or token_hex(16),
                         apps=(app,), artifact=artifact, workspace_write=True,
                         expires_unix=int(time()) + seconds + 60,
                         expected_digest=None if expected is None else sha256(expected.encode()).hexdigest(),
                         **actors)
    state = root / 'state'
    state.mkdir(mode=0o700)
    identities = Identities()
    identities.provision()
    bootstrap = dict(profile=asdict(profile), runtime=asdict(MissionRuntime(seconds)), verifiers=verifiers)
    desktop = Instance(root, identities.manifest(), run_profile=(state, bootstrap))
    try:
        clients = {role: DesktopRunClient(desktop.endpoint, token, timeout=65) for role, token in credentials.items()}
        clients['issuer'].call('executor.register', request_id=token_hex(16), executor_id=profile.executor_id,
                               bound_principal_id=profile.executor, label='Independent operator')
        clients['executor'].call('executor.confirm', request_id=token_hex(16), executor_id=profile.executor_id,
                                  expected_revision=1)
        yield clients, desktop
    finally:
        desktop.stop()


def admit(clients, objective):
    author, executor = clients['issuer'], clients['executor']
    profile, = author.call('run.discover')['profiles']
    offered = author.offer(profile['executor_id'], objective)
    accepted = executor.call('objective.respond', objective_id=offered['id'], expected_revision=offered['revision'],
                             request_id=token_hex(16), decision='accept')
    return author.call('run.admit', profile_id=profile['id'], objective_id=offered['id'],
                       accepted_revision=accepted['revision'], request_id=token_hex(16))


def confirmed(client, run, tool, **args):
    effect = client.tool(run, tool, **args)
    if effect.get('status') != 'confirmed':
        raise RuntimeError(str(effect))
    return effect


def fresh_window(client, run):
    window, = client.tool(run, 'windows_list', app='editor')['windows']
    return window['ref']


def editor_buffer(client, run):
    return client.tool(run, 'element_find', ref=fresh_window(client, run), role='text', name='',
                       interface='EditableText', action='')['element']['ref']


def save_control(client, run):
    return client.tool(run, 'element_find', ref=fresh_window(client, run), role='', name='',
                       interface='', action='page.save')['element']['ref']


def demonstrate(clients):
    author, operator = clients['issuer'], clients['executor']
    supervisor, observer = clients['supervisor'], clients['observer']
    admitted = admit(clients, OBJECTIVE)
    started = author.control('start', admitted)
    paused = supervisor.control('pause', started)
    assert paused['new_mutations_fenced'] and paused['pending'] is None
    assert observer.call('run.status', run_id=started['id'])['state'] == 'paused'
    try:
        observer.tool(paused, 'workspace_write', path=ARTIFACT, text='unauthorized')
    except Fault as error:
        assert error.message == 'denied'
    else:
        raise RuntimeError('observer_mutation_allowed')
    stepping = supervisor.control('step', paused)
    confirmed(operator, stepping, 'workspace_write', path=ARTIFACT, text='')
    paused_again = observer.call('run.status', run_id=stepping['id'])
    assert paused_again['state'] == 'paused' and paused_again['new_mutations_fenced']
    resumed = supervisor.control('continue', paused_again)
    confirmed(operator, resumed, 'app_open_document', app='editor', document=ARTIFACT)
    confirmed(operator, resumed, 'element_set_text', ref=editor_buffer(operator, resumed), text=CONTENT.rstrip('\n'))
    confirmed(operator, resumed, 'element_invoke', ref=save_control(operator, resumed), action='page.save')
    assert operator.tool(resumed, 'workspace_read', path=ARTIFACT)['text'] == CONTENT
    operator.call('run.report', run_id=resumed['id'], expected_revision=resumed['revision'],
                  request_id=token_hex(16), assessment={'outcome': 'completed'})
    contract = observer.call('run.result', run_id=resumed['id'])
    assert contract['criteria'][0]['status'] == 'satisfied'
    effects = observer.call('run.effects', run_id=resumed['id'], offset=0)
    assert len(effects['items']) == 4 and all(row['state'] == 'confirmed' for row in effects['items'])
    abandoned = author.control('start', admit(clients, 'Demonstrate authorized cancellation.'))
    cancelled = supervisor.control('cancel', abandoned)
    assert cancelled['new_mutations_fenced'] and cancelled['pending'] is None
    return dict(classification='LOCAL FUNCTIONAL GO', provider='deterministic', contract=contract, effects=effects,
                lifecycle=['admitted', 'running', 'paused', 'stepping', 'paused', 'running', 'completed'],
                cancellation=observer.call('run.result', run_id=cancelled['id'])['execution'])


WRITER_ARTIFACT = 'document.fodt'
WRITER_TEXT = 'Writer saved a scoped document.  It preserved spaces.\n\nThe next line survived native save.'


def demonstrate_writer(clients, workspace):
    seed = (f'<?xml version="1.0" encoding="UTF-8"?>'
            f'<office:document xmlns:office="{OFFICE}" xmlns:text="{TEXT}" '
            'office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">'
            '<office:body><office:text><text:p>Original paragraph.</text:p></office:text></office:body>'
            '</office:document>')
    author, operator, observer = clients['issuer'], clients['executor'], clients['observer']
    run = author.control('start', admit(clients, 'Replace the enrolled Writer document text and save it.'))
    confirmed(operator, run, 'workspace_write', path=WRITER_ARTIFACT, text=seed)
    confirmed(operator, run, 'app_open_document', app='writer', document=WRITER_ARTIFACT)
    assert operator.tool(run, 'writer_read_text', app='writer')['text'] == 'Original paragraph.'
    confirmed(operator, run, 'writer_replace_text', app='writer', text=WRITER_TEXT)
    confirmed(operator, run, 'writer_save', app='writer')
    operator.call('run.report', run_id=run['id'], expected_revision=run['revision'],
                  request_id=token_hex(16), assessment={'outcome': 'completed'})
    result = observer.call('run.result', run_id=run['id'])
    data = (workspace / WRITER_ARTIFACT).read_bytes()
    assert document_text(data) == WRITER_TEXT
    assert any(row.get('sha256') == sha256(data).hexdigest() for row in result['independently_verified_effects'])
    return dict(classification='LOCAL FUNCTIONAL GO', provider='deterministic', contract=result,
                effects=observer.call('run.effects', run_id=run['id'], offset=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--writer', action='store_true', help='Exercise the opt-in Writer flat ODF profile')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='lbrun-', dir='/tmp') as directory:
        if args.writer:
            with provision(Path(directory), app='writer', artifact=WRITER_ARTIFACT, expected=None) as (clients, desktop):
                evidence = demonstrate_writer(clients, desktop.workspace)
        else:
            with provision(Path(directory)) as (clients, _):
                evidence = demonstrate(clients)
    print(json.dumps(evidence, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
