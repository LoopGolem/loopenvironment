# SPDX-License-Identifier: Apache-2.0
from collections import OrderedDict
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from loopbridge.adapter import Refused
from loopbridge.desktop import Desktop, Target
from loopbridge.semantic_operations import SemanticOperations, semantic_signature


class Accessible:
    def __init__(self, role, name='', interfaces=(), flags=('showing', 'sensitive')):
        self.role, self.name, self.interfaces, self.flags = role, name, interfaces, flags
        self.children = []
        self.selection = []
        self.currentValue, self.minimumValue, self.maximumValue = (0, 0, 10)

    @property
    def childCount(self):
        return len(self.children)

    @property
    def nSelectedChildren(self):
        return len(self.selection)

    def __getitem__(self, index):
        return self.children[index]

    def getRoleName(self):
        return self.role

    def get_interfaces(self):
        return self.interfaces

    def getState(self):
        return self

    def getStates(self):
        return [SimpleNamespace(value_name='ATSPI_STATE_' + flag.upper()) for flag in self.flags]

    def queryValue(self):
        return self

    def querySelection(self):
        return self

    def selectChild(self, index):
        self.selection = [index]
        return True

    def getSelectedChild(self, index):
        return self.children[self.selection[index]]


class Adapter:
    def __init__(self, node):
        self.node = node
        self.workspace = SimpleNamespace(file_path=self.file_path, directory_path=lambda directory: '/' + directory)
        self.apps = {'files': SimpleNamespace(directory='drafts')}
        self.frame = SimpleNamespace(name='drafts')

    @staticmethod
    def file_path(name):
        if name != 'drafts/memo.txt':
            raise FileNotFoundError

    def resolve(self, app, ref, element):
        return SimpleNamespace(signature=semantic_signature(self.node), app=app, frame=self.frame), self.node

    workspace_selection_path = Desktop.workspace_selection_path


class CommonSemanticsTests(unittest.TestCase):
    def test_value_interface_and_policy_gate(self):
        node = Accessible('slider', interfaces=('Value',))
        semantics = SemanticOperations(Adapter(node))
        params = dict(ref='live', value=3.5)
        with self.assertRaisesRegex(Refused, 'operation_outside_app_policy'):
            semantics.prepare('element.set_value', 'files', params)
        prepared = semantics.prepare('element.set_value', 'calculator', params)
        prepared.send()
        self.assertEqual(prepared.verify(), dict(value=3.5))
        for value in (-1, 11, True):
            with self.assertRaisesRegex(Refused, 'invalid_value'):
                semantics.prepare('element.set_value', 'calculator', dict(ref='live', value=value))

    def test_projected_selection_validates_policy_and_child_identity_again(self):
        container = Accessible('table', interfaces=('Selection',))
        file = Accessible('table cell', 'memo.txt', flags=('showing', 'sensitive', 'selectable'))
        outside = Accessible('table cell', 'Personal', flags=('showing', 'sensitive', 'selectable'))
        container.children = [file, outside]
        adapter = Adapter(container)
        semantics = SemanticOperations(adapter)
        params = dict(ref='live', index=0)
        with self.assertRaisesRegex(Refused, 'unsupported_selection'):
            semantics.prepare('element.select', 'editor', params)
        with self.assertRaisesRegex(Refused, 'selection_outside_workspace'):
            semantics.prepare('element.select', 'files', dict(ref='live', index=1))
        prepared = semantics.prepare('element.select', 'files', params)
        container.children.reverse()
        with self.assertRaisesRegex(Refused, 'selection_target_changed'):
            prepared.send()
        container.children.reverse()
        adapter.frame.name = 'other'
        with self.assertRaisesRegex(Refused, 'workspace_directory_changed'):
            prepared.send()
        adapter.frame.name = 'drafts'
        prepared.send()
        self.assertEqual(prepared.verify(), dict(indices=[0]))
        self.assertEqual(semantics.read('element.get_selection', 'files', params)['indices'], [0])

    def test_unsupported_action_cannot_fall_back_to_arbitrary_invocation(self):
        node = Accessible('button', 'Danger', interfaces=('Action',))
        node.queryAction = lambda: SimpleNamespace(nActions=2, getName=lambda _: 'click')
        semantics = SemanticOperations(Adapter(node))
        with self.assertRaisesRegex(Refused, 'ambiguous_action'):
            semantics.prepare('element.invoke', 'calculator', dict(ref='live', action='click'))


class SemanticSummaryTests(unittest.TestCase):
    def test_compact_projection_reports_partial_action_metadata_and_hides_protected_nodes(self):
        root = Accessible('frame', 'Calculator')
        button = Accessible('button', 'Add', interfaces=('Action',))
        protected = Accessible('password text', 'hidden', interfaces=('Text',))
        button.queryAction = lambda: SimpleNamespace(nActions=1, getName=lambda _: self.unavailable())
        root.children = [button, protected]
        desktop = Desktop.__new__(Desktop)
        desktop.workspace = None
        desktop.references = OrderedDict()
        desktop.atspi_errors = (RuntimeError,)
        desktop.resolve = lambda *_: (Target('calculator', {'id': 123}, root, None), root)
        view = desktop.search('calculator', 'window', '', 0, compact=True)
        frame, control = view['elements']
        self.assertEqual(frame['path'], [])
        self.assertEqual(control['parent'], [])
        self.assertEqual(control['role'], 'button')
        self.assertEqual(control['native_actions'], [])
        self.assertTrue(control['actions_incomplete'])
        self.assertEqual(view['trust'], 'untrusted_observation')
        self.assertEqual(len(desktop.references), 2)

    @staticmethod
    def unavailable():
        raise RuntimeError('native action absent')

    def test_addition_requires_one_bounded_expression_and_fresh_display(self):
        desktop = Desktop.__new__(Desktop)
        target = Target('calculator', {'id': 1}, object(), None)
        desktop.match = lambda _: ([target.window], target.frame, 0, 0)
        with patch('loopbridge.desktop.texts', side_effect=[{'a': '2+3'}, {'a': '4+5'}]):
            prepared = desktop.prepare_addition(target, '=', lambda: self.fail('stale display dispatched'))
            with self.assertRaisesRegex(Refused, '^calculator_display_changed$'):
                prepared.send()
        with patch('loopbridge.desktop.texts', return_value={'a': '2*3'}):
            with self.assertRaisesRegex(Refused, '^calculator_addition_precondition$'):
                desktop.prepare_addition(target, '=', lambda: None)
