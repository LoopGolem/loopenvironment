# SPDX-License-Identifier: Apache-2.0
"""Opt-in Writer profile for one enrolled flat OpenDocument text file."""
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
from secrets import token_hex
import subprocess
from time import monotonic, sleep
from xml.etree import ElementTree

from .adapter import Refused
from .browser import process_tree
from .linux_desktop import sway, wait_for, windows
from .semantic_operations import Prepared

LAUNCHER = '/usr/lib/libreoffice/program/oosplash'
EXECUTABLE = '/usr/lib/libreoffice/program/soffice.bin'
REGISTRY = '/etc/libreoffice/registry'
APP_ID = 'libreoffice-writer'
GTK_PLUGIN = '/usr/lib/libreoffice/program/libvclplug_gtk3lo.so'
OFFICE = 'urn:oasis:names:tc:opendocument:xmlns:office:1.0'
TEXT = 'urn:oasis:names:tc:opendocument:xmlns:text:1.0'
MAX_DOCUMENT_BYTES = 262144
MAX_TEXT = 1600


def available():
    return (os.environ.get('LOOPBRIDGE_WRITER_PROFILE') == '1'
            and Path(REGISTRY, 'main.xcd').is_file() and os.access(LAUNCHER, os.X_OK)
            and Path(GTK_PLUGIN).is_file()
            and importlib.util.find_spec('uno') is not None)


def document_text(data, *, seed=False):
    if b'<!' in data or b'\0' in data:
        raise ValueError('writer_markup_unsupported')
    if seed:
        # Only the optional leading XML declaration may be a processing instruction.
        remainder = data.lstrip()
        if remainder.startswith(b'<?xml '):
            _, _, remainder = remainder.partition(b'?>')
        if b'<?' in remainder:
            raise ValueError('writer_markup_unsupported')
    root = ElementTree.fromstring(data.decode('utf-8'))
    if root.tag != f'{{{OFFICE}}}document':
        raise ValueError('writer_format_unsupported')
    body = root.find(f'{{{OFFICE}}}body/{{{OFFICE}}}text')
    if body is None:
        raise ValueError('writer_text_missing')
    paragraphs = body.findall(f'{{{TEXT}}}p')
    if not paragraphs or seed and any(len(paragraph) for paragraph in paragraphs):
        raise ValueError('writer_paragraph_unsupported')
    if seed and (len(root) != 1 or len(root[0]) != 1 or len(body) != len(paragraphs)
                 or root[0].attrib or body.attrib or any(paragraph.attrib for paragraph in paragraphs)
                 or root.get(f'{{{OFFICE}}}mimetype') != 'application/vnd.oasis.opendocument.text'
                 or not root.attrib.keys() <= {f'{{{OFFICE}}}mimetype', f'{{{OFFICE}}}version'}):
        raise ValueError('writer_seed_must_be_plain_flat_odf')
    result = []
    total = 0
    for paragraph in paragraphs:
        pieces = [paragraph.text or '']
        paragraph_length = len(pieces[0])
        for child in paragraph:
            if len(child) or child.text:
                raise ValueError('writer_paragraph_unsupported')
            if child.tag == f'{{{TEXT}}}line-break' and not child.attrib:
                whitespace = '\n'
            elif child.tag == f'{{{TEXT}}}s' and child.attrib.keys() <= {f'{{{TEXT}}}c'}:
                value = child.get(f'{{{TEXT}}}c', '1')
                if len(value) > 4 or not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= MAX_TEXT:
                    raise ValueError('writer_paragraph_unsupported')
                whitespace = ' ' * int(value)
            else:
                raise ValueError('writer_paragraph_unsupported')
            tail = child.tail or ''
            paragraph_length += len(whitespace) + len(tail)
            if paragraph_length > MAX_TEXT:
                raise ValueError('writer_text_limit')
            pieces.extend((whitespace, tail))
        total += paragraph_length + bool(result)
        if total > MAX_TEXT:
            raise ValueError('writer_text_limit')
        result.append(''.join(pieces))
    return '\n'.join(result)


class Writer:
    def __init__(self, workspace, home):
        self.workspace, self.home = workspace, home
        self.launcher = self.identity = self.file = self.path = self.pipe = None
        self.file_identity = None
        self.desktop = None

    def running(self):
        return self.launcher is not None and self.launcher.poll() is None

    def close(self):
        if self.running():
            self.launcher.terminate()
            try:
                self.launcher.wait(2)
            except subprocess.TimeoutExpired:
                self.launcher.kill()
                self.launcher.wait()

    def window(self, *, pin=False):
        if not self.running():
            raise Refused('writer_not_running')
        family = process_tree(self.launcher.pid)
        records = [row for row in windows(sway('get_tree')) if row['pid'] in family]
        matches = [row for row in records if row['app_id'] == APP_ID and row['shell'] == 'xdg_shell']
        if len(matches) != 1 or len(records) != 1:
            raise Refused('writer_window_unavailable_or_ambiguous')
        row = matches[0]
        identity = family[row['pid']]
        if (identity[2:] != (os.getuid(), EXECUTABLE) or (not pin and self.identity != identity)):
            raise Refused('writer_process_identity_changed')
        return row, identity

    def document(self, *, pin=False):
        import uno
        from com.sun.star.connection import NoConnectException

        row, identity = self.window(pin=pin)
        if self.path != self.workspace.file_path(self.file):
            raise Refused('writer_document_path_changed')
        with self.workspace.opened(self.file) as (_, info):
            if (info.st_dev, info.st_ino) != self.file_identity:
                raise Refused('writer_document_inode_changed')
        if self.desktop is None:
            context = uno.getComponentContext()
            resolver = context.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver', context)
            try:
                remote = resolver.resolve(f'uno:pipe,name={self.pipe};urp;StarOffice.ComponentContext')
            except NoConnectException:
                raise Refused('writer_native_endpoint_unavailable') from None
            self.desktop = remote.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop', remote)
        components = self.desktop.getComponents().createEnumeration()
        if not components.hasMoreElements():
            raise Refused('writer_document_unavailable')
        doc = components.nextElement()
        if (components.hasMoreElements() or not doc.supportsService('com.sun.star.text.TextDocument')
                or uno.systemPathToFileUrl(self.path) != doc.getURL() or doc.isReadonly()):
            raise Refused('writer_document_identity_changed')
        if pin:
            self.identity = identity
        return row, doc

    def prepare_launch(self, document):
        if not available() or not document or not document.endswith('.fodt'):
            raise Refused('writer_fodt_required')
        if self.running():
            raise Refused('application_already_running')
        try:
            path = self.workspace.file_path(document)
            with self.workspace.opened(document) as (_, info):
                inode = info.st_dev, info.st_ino
            text = document_text(self.workspace.read_bytes(document, MAX_DOCUMENT_BYTES), seed=True)
        except (OSError, ValueError, ElementTree.ParseError):
            raise Refused('writer_document_unavailable') from None
        if len(text) > MAX_TEXT:
            raise Refused('workspace_size_limit')
        self.home.mkdir(mode=0o700, exist_ok=True)
        pipe = 'loopbridge-' + token_hex(16)
        env = {name: os.environ[name] for name in ('WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS')}
        env.update(HOME=str(self.home), PATH='/usr/bin', LANG='C.UTF-8', SAL_USE_VCLPLUGIN='gtk3',
                   GDK_BACKEND='wayland', GTK_USE_PORTAL='0', GIO_USE_VFS='local', GSETTINGS_BACKEND='memory')

        def send():
            with self.workspace.opened(document) as (_, info):
                if (info.st_dev, info.st_ino) != inode:
                    raise Refused('writer_document_inode_changed')
            self.launcher = subprocess.Popen([LAUNCHER, '-env:UserInstallation=' + (self.home / 'user').as_uri(),
                                              '--writer', '--nologo', '--norestore', '--nofirststartwizard',
                                              f'--accept=pipe,name={pipe};urp;StarOffice.ServiceManager', path],
                                             env=env, cwd=self.home, stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.file, self.path, self.pipe, self.identity = document, path, pipe, None
            self.file_identity = inode
            self.desktop = None

        return Prepared(send, self.confirm_launch)

    def confirm_launch(self):
        deadline = monotonic() + 23
        reason = 'writer_confirmation_unavailable'
        while monotonic() < deadline:
            if not self.running():
                raise Refused('application_exited_during_launch')
            try:
                row, _ = self.document(pin=True)
                return dict(app='writer', window=str(row['id']), document=self.file,
                            verifier='sway_pid_and_uno_document_url')
            except Refused as error:
                reason = error.reason
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                reason = 'writer_confirmation_unavailable'
            sleep(.15)
        raise Refused(reason)

    def read(self):
        _, doc = self.document()
        text = doc.Text.String
        if len(text) > MAX_TEXT:
            raise Refused('workspace_size_limit')
        return dict(text=text, document=self.file, source='writer_uno')

    def prepare(self, method, params):
        _, doc = self.document()
        before = doc.Text.String
        text = params.get('text', before)
        if len(text) > MAX_TEXT or any(not char.isprintable() and char != '\n' for char in text):
            raise Refused('writer_text_limit')
        if method == 'writer.replace_text':
            def replace():
                _, target = self.document()
                if target.Text.String != before:
                    raise Refused('writer_buffer_changed')
                target.Text.String = text

            def readback():
                if self.read()['text'] != text:
                    raise Refused('writer_text_unconfirmed')
                return dict(document=self.file, verifier='writer_uno_buffer', size=len(text.encode()))

            return Prepared(replace, lambda: wait_for(readback, timeout=5))

        def save():
            _, target = self.document()
            if target.Text.String != before:
                raise Refused('writer_buffer_changed')
            target.store()

        def verify():
            with self.workspace.opened(self.file) as (fd, info):
                with os.fdopen(os.dup(fd), 'rb') as source:
                    data = source.read(MAX_DOCUMENT_BYTES + 1)
                if len(data) > MAX_DOCUMENT_BYTES or document_text(data) != before:
                    raise Refused('writer_save_unconfirmed')
                self.file_identity = info.st_dev, info.st_ino
            return dict(document=self.file, sha256=sha256(data).hexdigest(), size=len(data),
                        verifier='independent_flat_odf_readback')

        return Prepared(save, lambda: wait_for(verify, timeout=5))
