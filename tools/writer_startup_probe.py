# SPDX-License-Identifier: Apache-2.0
"""Compare Debian Writer or Calc startup in disposable namespaces."""
import argparse
import json
import os
from pathlib import Path
from secrets import token_hex
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from loopbridge.linux_desktop import sway, windows
from loopbridge.private_session import inherited_display, terminate

EXECUTABLE = '/usr/lib/libreoffice/program/soffice.bin'
REGISTRY = '/etc/libreoffice/registry'
ROOT = Path(__file__).resolve().parents[1]
RESULT_PREFIX = b'writer-probe:'


def launch(log, application):
    return subprocess.Popen(
        [EXECUTABLE, '-env:UserInstallation=file:///tmp/profile', '--' + application, '--norestore',
         '--nofirststartwizard'], env=os.environ | {'SAL_USE_VCLPLUGIN': 'gtk3'},
        stdin=subprocess.DEVNULL, stdout=log, stderr=log)


def inside(application):
    import pyatspi

    Path('/tmp/sway.conf').write_text('output HEADLESS-1 mode 800x600\nseat seat0 fallback true\n')
    compositor = subprocess.Popen(['/usr/bin/sway', '-c', '/tmp/sway.conf'],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    office = None
    restarted = False
    window_id = None
    frame_count = 0
    try:
        os.environ.update(inherited_display(compositor))
        with TemporaryDirectory(dir='/tmp') as directory:
            path = Path(directory) / 'writer.log'
            with path.open('wb') as log:
                office = launch(log, application)
                deadline = monotonic() + 10
                while monotonic() < deadline:
                    exit_code = office.poll()
                    if exit_code == 81 and not restarted:
                        office = launch(log, application)
                        restarted = True
                        continue
                    if exit_code is not None:
                        break
                    matches = [row for row in windows(sway('get_tree'))
                               if row['pid'] == office.pid and row['shell'] == 'xdg_shell']
                    if len(matches) == 1 and matches[0]['app_id'] == 'libreoffice-' + application:
                        window_id = matches[0]['app_id']
                        frames = [node for app in pyatspi.Registry.getDesktop(0)
                                  if app.get_process_id() == office.pid
                                  for node in app if node.getRoleName() == 'frame']
                        frame_count = len(frames)
                        if frame_count == 1:
                            break
                    sleep(.1)
            with path.open('rb') as log:
                uno_error = b'com::sun::star::uno::RuntimeException' in log.read(4096)
        return dict(registry_visible=Path('/usr/lib/libreoffice/share/registry/main.xcd').is_file(),
                    restarted=restarted, exit_code=office.poll(), window_app_id=window_id,
                    same_pid_atspi_frames=frame_count, uno_runtime_exception=uno_error)
    finally:
        if office is not None:
            terminate(office, timeout=2)
        terminate(compositor, timeout=2)


def probe(root, *, mount_registry, application):
    uid, gid = os.getuid(), os.getgid()
    (root / 'passwd').write_text(f'loopbridge:x:{uid}:{gid}:Writer probe:/tmp/home:/bin/false\n')
    (root / 'group').write_text(f'loopbridge:x:{gid}:\n')
    (root / 'machine-id').write_text(token_hex(16) + '\n')
    command = ['bwrap', '--unshare-all', '--die-with-parent', '--cap-drop', 'ALL', '--clearenv',
               '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin', '--symlink', 'usr/lib', '/lib',
               '--symlink', 'usr/lib64', '/lib64', '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp',
               '--ro-bind', '/etc/fonts', '/etc/fonts', '--dir', '/tmp/home', '--perms', '0700',
               '--dir', '/private/run']
    for name in ('passwd', 'group', 'machine-id'):
        command += ['--ro-bind', str(root / name), '/etc/' + name]
    command += ['--ro-bind', str(ROOT / 'loopbridge'), '/app/loopbridge',
                '--ro-bind', str(Path(__file__).resolve()), '/app/tools/writer_startup_probe.py',
                '--ro-bind', '/usr/share/dbus-1/services/org.a11y.Bus.service',
                '/private/dbus-services/org.a11y.Bus.service']
    if mount_registry:
        command += ['--ro-bind', REGISTRY, REGISTRY]
    env = dict(PATH='/usr/bin', HOME='/tmp/home', XDG_RUNTIME_DIR='/private/run',
               WLR_BACKENDS='headless', WLR_RENDERER='pixman', WLR_HEADLESS_OUTPUTS='1',
               GDK_BACKEND='wayland', LANG='C.UTF-8', GTK_USE_PORTAL='0', GIO_USE_VFS='local',
               GSETTINGS_BACKEND='memory')
    for key, value in env.items():
        command += ['--setenv', key, value]
    command += ['--chdir', '/app', '--', '/usr/bin/dbus-run-session',
                '--config-file=/app/loopbridge/private_dbus.conf', '--',
                '/usr/bin/python3', '-B', '-m', 'tools.writer_startup_probe', '--inside', application]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, check=True, timeout=32)
    # D-Bus-activated accessibility services can write to the same stdout.
    records = [line.removeprefix(RESULT_PREFIX) for line in result.stdout.splitlines()
               if line.startswith(RESULT_PREFIX)]
    if len(records) != 1:
        raise RuntimeError('writer_probe_result_missing')
    return json.loads(records[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('application', choices=('writer', 'calc'), default='writer', nargs='?')
    parser.add_argument('--inside', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inside:
        print(RESULT_PREFIX.decode() + json.dumps(inside(args.application)))
        return 0
    with TemporaryDirectory(prefix='lbwriter-', dir='/tmp') as directory:
        root = Path(directory)
        before = probe(root, mount_registry=False, application=args.application)
        after = probe(root, mount_registry=True, application=args.application)
    print(json.dumps(dict(default_namespace=before, with_read_only_registry=after), indent=2))
    return int(after['window_app_id'] != 'libreoffice-' + args.application or after['same_pid_atspi_frames'] != 1)


if __name__ == '__main__':
    raise SystemExit(main())
