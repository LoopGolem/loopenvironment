# SPDX-License-Identifier: Apache-2.0
"""Nonprivileged tests with modeled owner metadata and real directory descriptors."""
from contextlib import closing, contextmanager, redirect_stdout
from dataclasses import astuple
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import socket
import sqlite3
import stat
from tempfile import TemporaryDirectory
from time import monotonic, time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experiments.objective_registry import RegistryError
from experiments.registry_operational import POLICY_FILE, PolicyPin
from experiments.registry_storage import trusted_directory
from experiments.workspace_document import FINAL, enroll_workspace, resource_path, stage_name
from experiments.workspace_effect_lab import DATABASE, initialize_workspace_database
from experiments.workspace_effect_storage import Attempt
from loopbridge.service_ingress import ACCESS_ACL, DEFAULT_ACL, named_user_acl, path_inode
from tools import registry_cross_uid as registry
from tools.registry_cross_uid import EXECUTOR, ISSUER, QualificationError
from tools.workspace_cross_uid import (ADMIN_IDENTIFIERS, APPROVAL, EVIDENCE, EXECUTION, INSPECTION, LIFECYCLE,
                                       MARKER, Evidence, fixture_projection, remove_stale_endpoint, run_session)
from tools.workspace_cross_uid_fixture import CASES, CONTENT, RESOURCES, Layout, Window, pins_to_wire
from tools.workspace_cross_uid_flow import Verifier
from tools.workspace_cross_uid_operator import cleanup, expected_inventory, inspect, remove_inventory, sha_file
from tools.workspace_cross_uid_paths import CONTROL_ACL, CONTROL_MODE, DESKTOP, SERVICE, THIRD, FixtureDirectories

ROOT = (0, 0)
RUN = '0123456789abcdef'
OPERATION = '6' * 32


def record(path, mode, data=b'{}'):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), 'wb') as stream:
        os.fchmod(stream.fileno(), mode)
        stream.write(data)


def prepare_attribution(layout, resources):
    case = CASES['d3']
    resource = resource_path(layout.private, case.scope.resource_id)
    stage = resource / stage_name(OPERATION)
    record(stage, 0o600, CONTENT.encode())
    os.link(stage, resource / FINAL)
    attempt = Attempt(case.scope, OPERATION, ISSUER, EXECUTOR, 2, case.request, 90,
                      2_000_000_000, 'a', 'b', *resources[case.scope.resource_id], len(CONTENT.encode()),
                      *path_inode(stage.stat()))
    values = (*astuple(attempt.scope), *astuple(attempt)[1:])
    # Seed the exact D3 ledger observation; the full rehearsal drives the
    # normal RPC and SQLite writing path.
    with closing(sqlite3.connect(layout.private / DATABASE)) as ledger, ledger:
        ledger.execute('INSERT INTO workspace_attempts VALUES (' + ','.join('?' for _ in values) + ')', values)
        ledger.execute('INSERT INTO workspace_events VALUES (?, 1, 1, ?, ?, ?, ?, ?, NULL, NULL, NULL)',
                       (attempt.id, EXECUTOR, 'dispatched', 'dispatched', 'stepping', 'pending'))
    return resource, stage


@contextmanager
def distinct_owner_fixture():
    with TemporaryDirectory(prefix='loop-d2c2-owner-model-') as parent:
        base = Path(parent)
        base.chmod(0o755)
        layout = Layout(base / ('loop-d2c2-' + RUN))
        layout.root.mkdir(mode=0o755)
        layout.private.mkdir(mode=0o700)
        layout.ingress.mkdir(mode=0o710)
        layout.challenge.mkdir(mode=0o710)
        resources = {resource: enroll_workspace(layout.private, resource) for resource in RESOURCES}
        db = initialize_workspace_database(layout.private)
        policy = b'fixture policy pin'
        record(layout.private / POLICY_FILE, 0o600, policy)
        pins = pins_to_wire(db, resources, PolicyPin(1, sha256(policy).hexdigest()))
        resource, stage = prepare_attribution(layout, resources)
        for name in (MARKER, APPROVAL, EXECUTION):
            record(layout.root / name, CONTROL_MODE)
        for name in (LIFECYCLE, EVIDENCE, INSPECTION):
            record(layout.root / name, 0o600)

        actual_fstat, actual_stat = os.fstat, os.stat
        metadata = {}
        for path in (base, layout.root, *layout.root.rglob('*')):
            info = path.stat()
            service = (path in (layout.private, layout.ingress, layout.challenge) or layout.private in path.parents)
            uid, gid = SERVICE if service else ROOT
            metadata[path_inode(info)] = dict(st_uid=uid, st_gid=gid)
        acls = {
            (path_inode(layout.ingress.stat()), ACCESS_ACL): named_user_acl(DESKTOP[0], 7, 1),
            (path_inode(layout.challenge.stat()), ACCESS_ACL): named_user_acl(THIRD[0], 7, 1),
            **{(path_inode((layout.root / name).stat()), ACCESS_ACL): CONTROL_ACL
               for name in (MARKER, APPROVAL, EXECUTION)},
        }
        # The real kernel supplies inodes, file data, descriptors, link counts
        # and no-follow results. Only identity, ACL and negative-mode inputs
        # are modeled, without chown or ACL changes.
        def observe(original):
            overrides = metadata.get(path_inode(original))
            if overrides is None:
                return original
            result = {key: getattr(original, key) for key in dir(original) if key.startswith('st_')}
            return SimpleNamespace(**(result | overrides))

        def acl(fd_or_path, name=ACCESS_ACL):
            info = actual_fstat(fd_or_path) if isinstance(fd_or_path, int) else actual_stat(fd_or_path)
            return acls.get((path_inode(info), name))

        marker = dict(run_id=RUN, revision='a' * 40, archive_sha256='b' * 64,
                      machine_id='12343210432143214321432143214321', boot_id='1e538d87-0689-4584-bbed-1239e6f54d14',
                      source_dmi='bc6243d8-a058-489c-8709-8b34dba89c19', clone_dmi='3e41f395-fdf0-428a-aff2-0ea554066594',
                      hostname='private-host', snapshot='private-snapshot',
                      root_pin=list(path_inode(layout.root.stat())),
                      children={name: list(path_inode((layout.root / name).stat()))
                                for name in ('private', 'ingress', 'challenge')})
        with (patch.object(os, 'fstat', side_effect=lambda fd: observe(actual_fstat(fd))),
              patch.object(os, 'stat', side_effect=lambda *args, **kw: observe(actual_stat(*args, **kw))),
              patch.object(os, 'geteuid', return_value=0),
              patch.object(registry, 'BASE', base),
              patch('tools.workspace_cross_uid_paths.read_acl', side_effect=acl),
              patch('tools.workspace_cross_uid_flow.read_acl', side_effect=acl),
              patch('tools.workspace_cross_uid_operator.read_acl', side_effect=acl),
              patch('tools.workspace_cross_uid.read_acl', side_effect=acl)):
            directories = FixtureDirectories(layout, marker=marker)
            yield SimpleNamespace(layout=layout, pins=pins, marker=marker, verifier=Verifier(directories, pins),
                                  metadata=metadata, acls=acls, resource=resource, stage=stage)


class AdministrativeTraversal(unittest.TestCase):
    def test_modeled_root_can_verify_storage_and_enrolled_resources(self):
        with distinct_owner_fixture() as fixture:
            verified = fixture.verifier.policy_and_storage()
            self.assertEqual(verified['resources'], fixture.pins['resources'])
            self.assertEqual(fixture.verifier.service, SERVICE)

    def test_historical_service_traversal_still_enforces_original_owner_rule(self):
        with distinct_owner_fixture() as fixture:
            with self.assertRaisesRegex(RegistryError, 'storage_unavailable'):
                with trusted_directory(fixture.resource):
                    self.fail('root unexpectedly accepted the service-owned ancestor')
            with patch.object(os, 'geteuid', return_value=SERVICE[0]):
                with trusted_directory(fixture.resource) as fd:
                    self.assertEqual(os.fstat(fd).st_uid, SERVICE[0])
            with patch.object(os, 'geteuid', return_value=1000):
                with self.assertRaisesRegex(RegistryError, 'storage_unavailable'):
                    with trusted_directory(fixture.resource):
                        self.fail('unrelated UID unexpectedly accepted the ancestor')
                with self.assertRaisesRegex(QualificationError, 'invalid_operator_fixture'):
                    FixtureDirectories(fixture.layout, marker=fixture.marker)

    def test_rejects_unrelated_owner_wrong_group_mode_acl_and_resource_pin(self):
        with distinct_owner_fixture() as fixture:
            subject = path_inode(fixture.layout.private.stat())
            reader = fixture.verifier
            for changes in ({'st_uid': 2300}, {'st_gid': 2301}, {'st_mode': stat.S_IFDIR | 0o720}):
                with self.subTest(changes=changes):
                    saved = fixture.metadata[subject]
                    fixture.metadata[subject] = saved | changes
                    with self.assertRaisesRegex(QualificationError, 'unsafe_fixture_directory'):
                        reader.policy_and_storage()
                    fixture.metadata[subject] = saved
            for kind in (ACCESS_ACL, DEFAULT_ACL):
                with self.subTest(kind=kind):
                    fixture.acls[subject, kind] = b'unexpected-acl'
                    with self.assertRaisesRegex(QualificationError, 'unsafe_fixture_acl'):
                        reader.policy_and_storage()
                    del fixture.acls[subject, kind]
            key = CASES['d3'].scope.resource_id
            pin = reader.resources[key]
            for bad in ((pin[0] + 1, pin[1]), (pin[0], pin[1] + 1)):
                reader.resources[key] = bad
                with self.assertRaisesRegex(QualificationError, 'fixture_directory_replaced'):
                    reader.policy_and_storage()
            with self.assertRaisesRegex(QualificationError, 'invalid_operator_resource'):
                with reader.directories.workspace(reader.db.directory, resource='9' * 32, resource_pin=pin):
                    self.fail('an unenrolled resource was opened')

    def test_rejects_unapproved_writable_fixture_parent(self):
        with distinct_owner_fixture() as fixture:
            parent = path_inode(fixture.layout.root.parent.stat())
            fixture.metadata[parent]['st_mode'] = stat.S_IFDIR | 0o775
            with self.assertRaisesRegex(QualificationError, 'unsafe_run_parent'):
                fixture.verifier.policy_and_storage()

    def test_rejects_symlink_and_same_owner_substituted_ancestors(self):
        with distinct_owner_fixture() as fixture:
            private = fixture.layout.private
            retained = private.with_name('retained')
            private.rename(retained)
            private.symlink_to(retained, target_is_directory=True)
            with self.assertRaisesRegex(QualificationError, 'cannot_open_fixture_directory'):
                fixture.verifier.policy_and_storage()
            private.unlink()
            private.mkdir(mode=0o700)
            fixture.metadata[path_inode(private.stat())] = dict(st_uid=SERVICE[0], st_gid=SERVICE[1])
            with self.assertRaisesRegex(QualificationError, 'fixture_directory_replaced'):
                fixture.verifier.policy_and_storage()

    def test_independent_file_observation_and_d3_removal_keep_final_inode(self):
        with distinct_owner_fixture() as fixture:
            verify = fixture.verifier
            published = verify.file('d3', 'published')
            self.assertEqual(published['file']['nlink'], 2)
            self.assertEqual(published['file']['uid'], SERVICE[0])
            self.assertEqual(published['file']['sha256'], sha256(CONTENT.encode()).hexdigest())
            with self.assertRaisesRegex(QualificationError, 'invalid_attribution_fixture'):
                verify.withdraw_attribution('base', lambda: None)
            after = verify.withdraw_attribution('d3', lambda: None)
            self.assertFalse(fixture.stage.exists())
            self.assertFalse(after['staging'])
            self.assertEqual(after['file'], published['file'] | {'nlink': 1})
            self.assertEqual((fixture.resource / FINAL).read_bytes(), CONTENT.encode())

    def test_stale_socket_removal_requires_pinned_service_ingress(self):
        with distinct_owner_fixture() as fixture:
            endpoint = fixture.layout.endpoint
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(endpoint))
                endpoint.chmod(0o620)
                pin = path_inode(endpoint.lstat())
            fixture.metadata[pin] = dict(st_uid=SERVICE[0], st_gid=SERVICE[1])
            fixture.acls[pin, ACCESS_ACL] = named_user_acl(DESKTOP[0], 6, 2)
            ingress = path_inode(fixture.layout.ingress.stat())
            fixture.acls[ingress, DEFAULT_ACL] = b'unapproved-default'
            with self.assertRaisesRegex(QualificationError, 'unsafe_fixture_acl'):
                remove_stale_endpoint(fixture.verifier.directories, pin, exited=True)
            self.assertTrue(endpoint.is_socket())
            del fixture.acls[ingress, DEFAULT_ACL]
            remove_stale_endpoint(fixture.verifier.directories, pin, exited=True)
            self.assertFalse(endpoint.exists())

    def test_inventory_and_cleanup_traverse_exact_pinned_service_entries(self):
        with distinct_owner_fixture() as fixture:
            stage_key = fixture.stage.relative_to(fixture.layout.root).as_posix()
            extra = fixture.resource / 'unapproved'
            os.link(fixture.stage, extra)
            with self.assertRaisesRegex(QualificationError, 'unexpected_resource_artifact'):
                expected_inventory(fixture.verifier)
            extra.unlink()
            inventory = expected_inventory(fixture.verifier)
            self.assertIn(stage_key, inventory)
            self.assertEqual(inventory[stage_key]['uid'], SERVICE[0])
            remove_inventory(fixture.verifier, inventory, sha_file(fixture.layout.root / INSPECTION))
            self.assertFalse(fixture.layout.root.exists())

    def test_bad_traversal_precondition_blocks_all_deletion(self):
        with distinct_owner_fixture() as fixture:
            inventory = expected_inventory(fixture.verifier)
            before = {*fixture.layout.root.rglob('*')}
            resource_pin = path_inode(fixture.resource.stat())
            fixture.acls[resource_pin, DEFAULT_ACL] = b'unexpected-default'
            with patch('tools.workspace_cross_uid_operator.os.unlink') as unlink, patch(
                    'tools.workspace_cross_uid_operator.os.rmdir') as rmdir:
                with self.assertRaisesRegex(QualificationError, 'unsafe_fixture_acl'):
                    remove_inventory(fixture.verifier, inventory, sha_file(fixture.layout.root / INSPECTION))
                unlink.assert_not_called()
                rmdir.assert_not_called()
            self.assertEqual(before, {*fixture.layout.root.rglob('*')})

    def test_cleanup_requires_original_evidence_bytes(self):
        with distinct_owner_fixture() as fixture:
            root = fixture.layout.root
            evidence = root / EVIDENCE
            evidence.write_bytes(b'{"event":"original"}\n')
            current = dict(evidence_sha256=sha_file(evidence), entries=expected_inventory(fixture.verifier),
                           installed_unit_sha256='f' * 64)
            (root / INSPECTION).write_text(json.dumps(current))
            retained = root.parent / 'retained-evidence.jsonl'
            retained.write_bytes(b'{"event":"filtered"}\n')
            args = SimpleNamespace(confirm_run=RUN, run_id=RUN, inspection_sha256=sha_file(root / INSPECTION),
                                   retained_evidence=retained)
            with (patch('tools.workspace_cross_uid_operator.cleanup_observation',
                        return_value=(current, fixture.verifier)),
                  patch('tools.workspace_cross_uid_operator.installed_unit', return_value='f' * 64),
                  redirect_stdout(StringIO())):
                with self.assertRaisesRegex(QualificationError, 'cleanup_evidence_mismatch'):
                    cleanup(args, fixture.layout)
                self.assertTrue(fixture.stage.exists())
                retained.write_bytes(evidence.read_bytes())
                cleanup(args, fixture.layout)
                self.assertFalse(root.exists())
                self.assertEqual(sha_file(retained), current['evidence_sha256'])


class EvidenceProjection(unittest.TestCase):
    def test_actual_run_start_projects_local_manifest_and_rejects_leaks(self):
        with distinct_owner_fixture() as fixture:
            out = StringIO()
            with (patch('tools.workspace_cross_uid.Session.start', side_effect=QualificationError('fixture_stopped')),
                  patch('tools.workspace_cross_uid.write_json')):
                result = run_session(fixture.layout, RUN, Window(time() + 10, monotonic() + 10), out, real=True,
                                     marker=fixture.marker)
            self.assertEqual(result, 1)
            row = json.loads(out.getvalue().splitlines()[0])
            projection = fixture_projection(fixture.marker)
            self.assertEqual(row['fixture'], projection)
            self.assertEqual(projection['revision'], fixture.marker['revision'])
            self.assertEqual(projection['archive_sha256'], fixture.marker['archive_sha256'])
            self.assertEqual(projection['fixture_pins']['root'], fixture.marker['root_pin'])
            self.assertTrue(all(projection['identity_checks'].values()))
            for key in (*ADMIN_IDENTIFIERS, 'hostname', 'snapshot'):
                self.assertNotIn(key, out.getvalue())
                self.assertNotIn(fixture.marker[key], out.getvalue())

            emit = Evidence(StringIO(), mode='actual', run_id=RUN, marker=fixture.marker)
            with self.assertRaisesRegex(QualificationError, 'local_fields_in_evidence'):
                emit('run_started', fixture=fixture.marker, linux_isolation='pending', wall_deadline=1,
                     monotonic_deadline=1)
            for key in ADMIN_IDENTIFIERS:
                with self.subTest(key=key), self.assertRaisesRegex(QualificationError, 'secret_in_evidence'):
                    emit('failure', check=fixture.marker[key].upper(), classification='partial')


    def test_inspection_summary_keeps_original_manifest_local(self):
        with distinct_owner_fixture() as fixture:
            (fixture.layout.root / INSPECTION).unlink()
            observation = dict(fixture=fixture.marker, broker_pids=[100], identified_processes=1,
                               all_identified_exited=True, sockets_absent=True, mounts_absent=True,
                               installed_unit_sha256='d' * 64, evidence_sha256='a' * 64)
            # No operator command or privilege change is invoked.
            output = StringIO()
            with (patch('tools.workspace_cross_uid_operator.cleanup_observation',
                        return_value=(observation, fixture.verifier)),
                  redirect_stdout(output)):
                inspect(SimpleNamespace(run_id=RUN), fixture.layout)
            summary = json.loads(output.getvalue())
            self.assertEqual(summary['evidence_sha256'], observation['evidence_sha256'])
            local = fixture.layout.root / INSPECTION
            self.assertEqual(summary['inspection_sha256'], sha_file(local))
            self.assertEqual(json.loads(local.read_text()), observation)
            self.assertEqual(stat.S_IMODE(local.stat().st_mode), 0o600)
            for key in (*ADMIN_IDENTIFIERS, 'hostname', 'snapshot'):
                self.assertNotIn(fixture.marker[key], output.getvalue())
