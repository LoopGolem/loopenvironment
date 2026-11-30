# SPDX-License-Identifier: Apache-2.0
"""Focused private-session checks for Nautilus selection and the offline Firefox form."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep

from loopbridge.identity import Identities
from loopbridge.private_session import Instance
from loopbridge.protocol import Fault, VERSION
from tools.application_operator import SessionTools
from tools.loopbridge_desktop_demo import grant, writable
from tools.mcp_mission import choose, require
from tools.semantic_task_demo import confirmed
from tools.workspace_planner import PlanningContext, PlanningStopped
from tools.workspace_task import Client


@contextmanager
def profile(app, *, workspace=False):
    identities = Identities()
    credentials = identities.provision()
    with TemporaryDirectory(prefix='lbcompat-', dir='/tmp') as directory:
        session = Instance(Path(directory), identities.manifest())
        try:
            with Client(session.endpoint, credentials['owner']).connect(VERSION, 20) as owner:
                if workspace:
                    seed = writable(owner)
                    confirmed(owner, 'workspace.mkdir', **seed, path='drafts')
                    confirmed(owner, 'workspace.write', **seed, path='drafts/report.txt', text='Synthetic report.')
                    owner.call('release', **seed)
                    grant(owner, 'delegate', 'workspace.read', 'workspace')
                for actor in ('delegate', 'observer'):
                    grant(owner, actor, 'session.discover')
                    grant(owner, actor, 'desktop.observe', 'app:' + app)
                for capability in ('app.launch', 'desktop.control'):
                    grant(owner, 'delegate', capability, 'app:' + app)

            with Client(session.endpoint, credentials['delegate']).connect(VERSION, 30) as operator, Client(
                    session.endpoint, credentials['observer']).connect(VERSION, 10) as observer:
                context = PlanningContext(monotonic() + 75, Event())
                writer = SessionTools(operator, 'desktop', context)
                reader = SessionTools(observer, 'desktop', context)
                writer.catalogue()
                reader.catalogue()
                try:
                    yield writer, reader
                finally:
                    writer.close()
        finally:
            session.stop()


def call(tools, name, **arguments):
    result = tools.invoke(name, arguments)
    require(result.get('status') not in ('refused', 'unknown', 'unavailable'),
            result.get('reason', 'unconfirmed_' + name))
    return result


def window(tools, app):
    for _ in range(10):
        rows = call(tools, 'windows_list', app=app)['windows']
        if len(rows) == 1 and rows[0]['ref']:
            return rows[0]['ref']
        sleep(0.2)
    raise RuntimeError('semantic_window_unavailable')


def nautilus_table(tools):
    for _ in range(10):
        view = tools.invoke('element_summary', dict(ref=window(tools, 'files'), query='table', offset=0))
        if view.get('reason') in ('target_unavailable', 'stale_reference', 'snapshot_required'):
            sleep(0.2)
            continue
        require('elements' in view, view.get('reason', 'nautilus_summary_unavailable'))
        candidates = [node for node in view['elements']
                      if node['role'] == 'table' and 'Selection' in node['interfaces']]
        require(len(candidates) <= 1 and view['next'] is None, 'nautilus_selection_target_ambiguous')
        if candidates and candidates[0]['children'] == 1:
            return candidates[0]['ref']
        sleep(0.2)
    raise RuntimeError('nautilus_workspace_grid_not_ready')


def nautilus():
    with profile('files', workspace=True) as (operator, observer):
        listing = call(operator, 'workspace_list', directory='drafts', offset=0)
        require(listing['entries'] == [dict(name='report.txt', kind='file')], 'workspace_fixture_changed')
        opened = call(operator, 'app_open_directory', app='files', directory='drafts')
        table = nautilus_table(operator)
        selected = call(operator, 'element_select', ref=table, index=0)
        require(opened['status'] == selected['status'] == 'confirmed', 'nautilus_effect_unconfirmed')
        readback = call(observer, 'element_get_selection', ref=nautilus_table(observer))
        require(readback['indices'] == [0], 'nautilus_selection_unconfirmed')
        return dict(directory='drafts', item='report.txt', selected_indices=readback['indices'],
                    open_operation=opened['operation'], selection_operation=selected['operation'],
                    observer_source=readback['source'])


def page(tools):
    return call(tools, 'web_discover', ref=window(tools, 'browser'))


def firefox():
    with profile('browser') as (operator, observer):
        opened = call(operator, 'web_open', app='browser')
        search = choose(page(operator)['controls'], 'link', 'Search records')
        call(operator, 'web_activate', ref=search['ref'])
        form = page(operator)
        require(form['page'] == 'search' and all(row['name'] != 'Private example' for row in form['controls']),
                'offline_fixture_form_changed')
        field = choose(form['controls'], 'textbox', 'Record description')
        call(operator, 'web_set_text', ref=field['ref'], text='Harbor')
        stale = operator.invoke('web_set_text', dict(ref=field['ref'], text='Other'))
        require(stale.get('reason') == 'stale_reference', 'stale_web_reference_accepted')
        region = choose(page(operator)['controls'], 'combobox', 'Region')
        north = next(option['value'] for option in region['options'] if option['label'] == 'North')
        call(operator, 'web_select', ref=region['ref'], option=north)
        submit = choose(page(operator)['controls'], 'button', 'Run search')
        submitted = call(operator, 'web_activate', ref=submit['ref'])
        results = page(observer)
        table, = [table for table in results['tables'] if table['name'] == 'Search results']
        rows = table['rows']
        require(results['page'] == 'results' and not table['truncated'] and len(rows) == 2
                and all(row[2] == 'north' and 'Harbor' in row[1] for row in rows), 'offline_results_mismatch')
        return dict(network=opened['evidence']['state']['network'], submit_operation=submitted['operation'],
                    observer_source=results['source'], rows=rows, stale_reference=stale['reason'])


def main():
    report = {}
    for task in (nautilus, firefox):
        try:
            report[task.__name__] = dict(classification='LOCAL FUNCTIONAL GO', **task())
        except (AssertionError, EOFError, Fault, OSError, RuntimeError, ValueError, PlanningStopped) as error:
            reason = error.message if isinstance(error, Fault) else str(error) or type(error).__name__
            report[task.__name__] = dict(classification='PARTIAL', reason=reason)
    print(json.dumps(report, indent=2))
    return int(any(item['classification'] != 'LOCAL FUNCTIONAL GO' for item in report.values()))


if __name__ == '__main__':
    raise SystemExit(main())
