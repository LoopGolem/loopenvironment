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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True, help='Trusted JSON profile, runtime and verifiers')
    parser.add_argument('--state', type=Path, required=True, help='Private directory for retained Registry and run evidence')
    args = parser.parse_args()
    with args.config.open('rb') as handle:
        bootstrap = json.loads(handle.read(4097), object_pairs_hook=unique_object)
    state = private_directory(args.state.resolve())
    identities = Identities()
    identities.provision()
    with TemporaryDirectory(prefix='lbhost-', dir='/tmp') as root:
        session = Instance(Path(root), identities.manifest(), run_profile=(state, bootstrap))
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
