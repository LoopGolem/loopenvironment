# SPDX-License-Identifier: Apache-2.0
"""Host a provider-neutral desktop profile using owner-provisioned verifiers."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from loopbridge.identity import Identities
from loopbridge.private_session import Instance
from loopbridge.protocol import unique_object
from loopbridge.service import private_directory
from loopbridge.workspace import Workspace, MAX_SOURCE, MAX_SEEDED_BYTES


def read_seed(path):
    with path.open('rb') as source:
        data = source.read(393217)
    if len(data) > 393216:
        raise ValueError('desktop_seed_limit')
    seed = json.loads(data, object_pairs_hook=unique_object)
    if type(seed) is not dict or len(seed) > 8:
        raise ValueError('invalid_desktop_seed')
    sizes = []
    for name, text in seed.items():
        if len(Workspace.components(name)) != 1 or type(text) is not str or len(text.encode()) > MAX_SOURCE:
            raise ValueError('invalid_desktop_seed')
        sizes.append(len(text.encode()))
    if sum(sizes) > MAX_SEEDED_BYTES:
        raise ValueError('desktop_seed_limit')
    return seed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview-contract', action='version', version='desktop-preview/5')
    parser.add_argument('--config', type=Path, required=True, help='Trusted JSON profile, runtime and verifiers')
    parser.add_argument('--state', type=Path, required=True, help='Private directory for retained Registry and run evidence')
    parser.add_argument('--seed', type=Path, help='Owner-supplied JSON map of up to eight flat UTF-8 workspace files')
    args = parser.parse_args()
    with args.config.open('rb') as handle:
        bootstrap = json.loads(handle.read(4097), object_pairs_hook=unique_object)
    state = private_directory(args.state.resolve())
    identities = Identities()
    identities.provision()
    with TemporaryDirectory(prefix='lbhost-', dir='/tmp') as root:
        session = Instance(Path(root), identities.manifest(), run_profile=(state, bootstrap),
                           run_seed=read_seed(args.seed) if args.seed else None)
        try:
            print(json.dumps(dict(endpoint=str(session.endpoint), session_id=session.id)), flush=True)
            while session.check_running():
                sleep(.2)
            return 1
        except KeyboardInterrupt:
            return 0
        finally:
            session.stop()


if __name__ == '__main__':
    raise SystemExit(main())
