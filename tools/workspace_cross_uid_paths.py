# SPDX-License-Identifier: Apache-2.0
"""Descriptor-relative access to the approved D.2C.2 fixture."""
from contextlib import contextmanager
import os
import stat
import struct

from experiments.registry_storage import trusted_directory
from experiments.workspace_document import resource_path
from loopbridge.service_ingress import DEFAULT_ACL, named_user_acl, path_inode, read_acl
from tools import registry_cross_uid as registry
from tools.registry_cross_uid import QualificationError, check_metadata, require
from tools.workspace_cross_uid_fixture import RESOURCES

SERVICE = (980, 980)
DESKTOP = (1000, 1000)
THIRD = (65534, 65534)
# The three fixture identities read the bound control records locally.
# The owning group and other users get no access.
_UNDEFINED = 0xffffffff
CONTROL_MODE = 0o440
CONTROL_ACL = struct.pack('<I', 2) + b''.join(
    struct.pack('<HHI', tag, permissions, uid) for tag, permissions, uid in (
        (0x01, 4, _UNDEFINED), *((0x02, 4, uid) for uid in (SERVICE[0], DESKTOP[0], THIRD[0])),
        (0x04, 0, _UNDEFINED), (0x10, 4, _UNDEFINED), (0x20, 0, _UNDEFINED)))
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


@contextmanager
def _open_directory(parent, name, owner, mode, pin, acl=None):
    try:
        fd = os.open(name, FLAGS, dir_fd=parent)
    except OSError:
        raise QualificationError('cannot_open_fixture_directory') from None
    try:
        info = check_metadata(os.fstat(fd), owner, mode, stat.S_ISDIR, 'unsafe_fixture_directory')
        require(path_inode(info) == pin and path_inode(os.stat(name, dir_fd=parent, follow_symlinks=False)) == pin,
                'fixture_directory_replaced')
        require(read_acl(fd) == acl and read_acl(fd, DEFAULT_ACL) is None, 'unsafe_fixture_acl')
        yield fd
    finally:
        os.close(fd)


class FixtureDirectories:
    """Anchor access at the fixture root and open only its designated children."""

    def __init__(self, layout, *, marker=None):
        self.layout = layout
        self.approved = marker is not None
        if self.approved:
            run_id = marker['run_id']
            require(os.geteuid() == 0 and registry.RUN_ID.fullmatch(run_id)
                    and layout.root == registry.BASE / f'loop-d2c2-{run_id}', 'invalid_operator_fixture')
            self.owner = (0, 0)
            self.service = SERVICE
            self.root_mode = 0o755
            self.root_pin = tuple(marker['root_pin'])
            require(marker['children'].keys() == {'private', 'ingress', 'challenge'}, 'invalid_fixture_inventory')
            self.children = {name: tuple(pin) for name, pin in marker['children'].items()}
        else:
            require(os.geteuid() != 0, 'rehearsal_requires_non_root')
            self.owner = self.service = (os.geteuid(), os.getegid())
            self.root_mode = 0o700
            self.root_pin = path_inode(layout.root.lstat())
            self.children = {name: path_inode((layout.root / name).lstat()) for name in ('private', 'ingress')}

    @contextmanager
    def parent(self):
        with trusted_directory(self.layout.root.parent) as fd:
            if self.approved:
                check_metadata(os.fstat(fd), self.owner, 0o755, stat.S_ISDIR, 'unsafe_run_parent')
                require(read_acl(fd) is None and read_acl(fd, DEFAULT_ACL) is None, 'unsafe_run_parent_acl')
            yield fd

    @contextmanager
    def root(self):
        with self.parent() as parent, _open_directory(parent, self.layout.root.name, self.owner,
                                                       self.root_mode, self.root_pin) as fd:
            yield fd

    @contextmanager
    def workspace(self, private_pin, *, resource=None, resource_pin=None):
        require(private_pin == self.children['private'], 'private_pin_changed')
        require((resource is None and resource_pin is None) or (resource in RESOURCES and resource_pin is not None),
                'invalid_operator_resource')
        with self.root() as root, _open_directory(root, 'private', self.service, 0o700, private_pin) as private:
            if resource is None:
                yield private
            else:
                name = resource_path(self.layout.private, resource).name
                with _open_directory(private, name, self.service, 0o700, resource_pin) as fd:
                    yield fd

    @contextmanager
    def ingress(self, name='ingress'):
        require(name in ('ingress', 'challenge') and name in self.children, 'invalid_operator_ingress')
        client = DESKTOP[0] if name == 'ingress' else THIRD[0]
        acl = named_user_acl(client, 7, 1) if self.approved else None
        with self.root() as root, _open_directory(root, name, self.service, 0o710 if self.approved else 0o700,
                                                 self.children[name], acl) as fd:
            yield fd
