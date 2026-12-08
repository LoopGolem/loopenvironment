# V0.8-D.2H — Generic desktop runs and supervision

Integration II adds owner-seeded source files, manifest delivery and
durable operator report retries to the
[desktop run contract](../design/LOOPSHELL_V0_8_D2D3_TASK_CONTRACT.md#desktop-run1).
The deterministic Editor and Writer commands below remain the native
application reproducers. The real Integration II Writer save was
verified from the retained flat OpenDocument output.

The lab starts on `efab837`, the merged revision of PR #50. Its
provider-neutral direction and real A–C evidence remain in the
[D.2G.1 runbook](LOOPSHELL_V0_8_D2G1_REAL_MISSIONS.md). D.2H uses a new
opt-in private profile. Registry and desktop mutation submission share
one trusted admission boundary in that profile.

## Reproduce

From the repository root on the Debian Lab with the existing private
Sway dependencies, run the independent authenticated clients against a
real desktop. The scenarios use named Unix sockets and separate
issuer, executor, supervisor, and observer credentials. Each client
reconnects for its next call.

```sh
python3 -B -m tools.desktop_run_demo
python3 -B -m tools.desktop_run_demo --writer
python3 -B -m tools.writer_startup_probe calc
python3 -B -m unittest discover -s tests -p 'test_desktop_runs.py'
python3 -B -m unittest discover -s tests
```

The Editor scenario offers and accepts an opaque objective, admits and
starts a run, pauses, performs one supervised write, then continues. The
executor edits the seeded file in GNOME Text Editor and invokes native
save. The read-only observer checks lifecycle status, retrieves the
assessment and artifact digest, and receives a refused write. A second
run demonstrates cancellation. The fixture holds the directory and app
bootstrap. The client uses the same RPC that a separate process or .NET
adapter would use.

For a new real mission, use the dedicated [Codex operator login](LOOPSHELL_V0_8_D2G_REAL_AGENT.md#activate-mission-a).
Codex is an optional adapter that receives only its own login, bounded
provider egress and an MCP relay in the namespace. The external client
holds the scoped LoopBridge executor credential. The relay calls
`desktop-run/1`; the runner and fence operate independently of Codex.

```sh
operator_profile="$HOME/.local/state/loopenvironment/operator-codex"
env CODEX_HOME="$operator_profile" codex login -c cli_auth_credentials_store=file status
python3 -B -m tools.desktop_run_codex \
  --auth-file "$operator_profile/auth.json" --model gpt-6.2-sol --seconds 165
```

The real run completed in **103.659 seconds** on Codex CLI 0.172.0,
`gpt-6.2-sol`, low reasoning effort. The supervisor fenced the initial
run, authorized one tool submission to seed the file, and resumed a new
run generation. The model used 13 tools with ten reads and three
confirmed mutations, including native save. The separately authenticated
observer retrieved the matching SHA-256 of the 42-byte `external-run.txt`
and all four confirmed IDs, including the seed. The single CLI turn
reported 167,284 input tokens, 135,680 cached input tokens and 566 output
tokens. Exact provider inference request counts were unavailable.
[Run evidence](evidence/LOOPSHELL_V0_8_D2H_DESKTOP_RUNS.json)

## Hosting and retention

The host command accepts owner-generated JSON with `profile`, `runtime`,
and `verifiers`. Use [RunProfile](../../experiments/desktop_runs.py) and
[MissionRuntime](../../loopbridge/mission_runtime.py) for the exact fields.
The four opaque role IDs in `profile` each map to a SHA-256 verifier in
`verifiers`. Generate separate 32-byte URL-safe credentials and deliver
them separately to their holders. The trusted host prints just its Unix
socket and desktop session identity. Stop it with Ctrl-C.

```sh
python3 -B -m tools.desktop_run_host --config "$provisioned_profile" --state "$private_state_dir"
python3 -B -m tools.desktop_run --endpoint "$bridge_socket" \
  --credential-file "$observer_credential_file" run.discover
```

The broker retains the Registry and run snapshot in the private state
directory. A desktop restart starts a new session with a new identity.
The owner can restart the host with the same configuration and state
path to retrieve retained outcomes. A live run becomes `interrupted`
when service state is recovered, or `reconciliation_required` when a
submission might have crossed. Client disconnects leave live runs
admitted or running. An external adapter can reconnect within the same
generation, and application state stays in the desktop. The service
retains the independently read artifact digest and receipt references.
The workspace itself is disposable. An independent observer reopened
an identical cancelled task contract after a real service restart
with a new desktop session.

The lab retains at most 16 runs per profile without automatic eviction,
32 lifecycle command receipts and 32 mutation attempts per run. The
owner can configure up to 256 tool calls. The service denies admissions
at capacity. Keep the state directory for audit when provisioning a
fresh profile. This is an opt-in local same-UID service. Deployment under
a distinct service identity retains its own qualification gates.

## External operator activation

Run the trusted host as above. Enroll and confirm the executor through
`registry/1` before starting the operator. The operator holds only its
own LoopBridge executor credential. The external submitter uses the
issuer role and the observer retrieves results.

```sh
python3 -B -m tools.desktop_run_operator \
  --endpoint "$bridge_socket" --credential-file "$executor_credential_file" \
  --state "$private_operator_state" --adapter codex \
  --auth-file "$operator_profile/auth.json" --model gpt-6.2-sol
```

The same entry point accepts the deterministic adapter for bounded lab
objectives of the form `Write exactly this text to the enrolled artifact: <text>`.
The operator accepts the offered objective and waits for the issuer to
admit and start the run. It stops the local provider turn on pause or
generation change. The next authorized generation has a fresh turn
and fresh observations of the retained desktop. To reattach an operator
to a known run, supply `--run-id` and reuse the same private operator
state. The durable generation claim prevents blind repeats after an
ambiguous turn. The co-located broker still fences native submission
independently of provider or operator-process liveness.

## Writer and Calc

Writer runs only when the trusted host enrolls `writer` and mounts the
Debian LibreOffice registry read-only. The adapter supervises the
installed launcher, correlates one private Sway window with the native
process, and binds the single Writer document's URI and workspace inode.
The worker limits its UNO calls to reading or replacing the plain text
and storing the enrolled flat ODF file. Save verification reopens the
file through the workspace descriptor and checks its ODF paragraphs and
SHA-256 independently of UNO. The example uses a small unformatted
synthetic `.fodt`. The input seed accepts only plain paragraphs.
After the adapter retained one native connection and bounded readback
retries, fresh runs confirmed the native save and matched the paragraph
and whole-file digests. Reopening a rich or Writer-reserialized input
through this restricted seed profile and other office formats remain
open.

The Calc comparison reproduced the UNO startup exception with default
mounts. With the read-only registry and one first-start restart, it
found a private `libreoffice-calc` window and one same-PID AT-SPI frame.
Calc document and cell mediation remain open.

D5 remains **PARTIAL**. The local dispatch acknowledgement orders
mutations submitted through this profile. M1.3B compositor and semantic
preemption, D5 host isolation, and cross-UID graphical qualification
remain independent. See the [external run contract](../design/LOOPSHELL_V0_8_D2D3_TASK_CONTRACT.md#desktop-run1).
