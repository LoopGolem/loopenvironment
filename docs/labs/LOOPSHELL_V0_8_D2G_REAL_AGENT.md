# V0.8-D.2G — Real operator activation

The [D.2G.1 runbook](LOOPSHELL_V0_8_D2G1_REAL_MISSIONS.md) records the later
authorized runs and current runtime policy. This page records D.2G.

The activation path uses the Codex CLI and the existing LoopBridge MCP
server. Real model mission qualification is **NOT RUN**. Codex CLI 0.172.0
loaded the isolated MCP profile on Debian Lab. An offline launch reached
a local Codex turn with provider traffic unavailable. The lab had no
explicitly authorized operator login or chat-completions endpoint.

## Activate Mission A

Use the existing Debian Lab with unprivileged Bubblewrap, Sway, D-Bus,
AT-SPI, GNOME Calculator and GNOME Text Editor. From the repository root,
check the installed CLI and isolated profile:

```sh
codex --version
python3 -B -m tools.application_mission_demo --provider codex --probe
```

Create a dedicated Codex CLI profile outside the checkout. Complete its
ChatGPT browser sign-in using the account authorized for the experiment.
The command uses the documented file credential store.

```sh
operator_profile="$HOME/.local/state/loopenvironment/operator-codex"
install -d -m 700 "$operator_profile"
env CODEX_HOME="$operator_profile" codex login -c cli_auth_credentials_store=file
```

Supply the dedicated `auth.json` and a model available to that login.
The explicit invocation authorizes that operator login and model for
the synthetic application mission. The runner mounts the file read-only
and starts with a freshly generated MCP-only profile. Use a fresh sign-in
if the provider requires token refresh. For remote shells, the documented
device login can be used when enabled for the account.
[Codex authentication](https://learn.chatgpt.com/docs/auth)

```sh
python3 -B -m tools.application_mission_demo --provider codex \
  --auth-file "$operator_profile/auth.json" --model 'your-enabled-codex-model' \
  --seconds 165 --max-steps 80 > /tmp/loop-d2g-mission-a.json
```

The exact objective describes the Calculator and Text Editor work and
the artifact path. The fixture enrolls an empty `report.txt`. The expected
result and verification logic are held by the independent fixture. Codex
discovers scoped tools and chooses operations from live observations.

The operator namespace receives its dedicated login, an MCP stdio relay,
and exact-host HTTPS egress for ChatGPT sign-in and inference. The MCP
server holds the delegate credential outside the namespace. It enforces
the tool allowlist, checks the accepted revision before a mutation, and
blocks further mutations after an uncertain result. LoopBridge continues
to enforce app grants, authority expiry, leases, reference validity, and
dispatch. The launch checks separate user, mount, PID, network and IPC
namespaces and checks for the absence of direct workspace, desktop, and
Bridge paths. The Codex profile disables shell and web tools, connectors,
and subagents. [Codex MCP setup](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

The host fixture captures sanitized tool names, read/control/mutation
counts, operation IDs, stale references, fresh observations, turn and
usage counters when available, and elapsed time. Codex tooling does not
expose an exact provider inference request count here. The read-only
observer checks the Calculator result and report. The owner independently
checks the returned operation IDs with `operation.status`. The fixture
matches file bytes after session shutdown and keeps Codex's reported
assessment distinct from verified effects. It retains no raw model output
in evidence. Registry acceptance is checked by the fixture on the
executor's behalf. Registry revision and desktop dispatch are separate
service checks. An atomic production fence between them remains open.

## Alternate authorized endpoint

An existing authorized chat-completions endpoint uses the same objective,
workspace and independent observations with the provider-neutral
reference loop. Configure the full endpoint URL. This example uses an
already running local service:

```sh
LOOP_TASK_MODEL_URL=http://127.0.0.1:11434/v1/chat/completions \
LOOP_TASK_MODEL_NAME='your-installed-model' \
python3 -B -m tools.application_mission_demo --provider model \
  --seconds 165 --max-steps 80 --decision-seconds 45 \
  --response-tokens 2048 --response-bytes 32768
```

Use HTTPS for a non-loopback endpoint. When needed, provide
`LOOP_TASK_MODEL_API_KEY` through the approved secret mechanism. Both
routes accept 10–170 seconds and 1–100 decisions or MCP tool attempts.
Defaults remain 120 seconds and 48 attempts. The disposable owner issues
operator grants for the selected duration. The execution deadline and
earlier grant or lease expiry each bound work. There is no grant renewal.
Chat response bounds are 1–90 seconds, 128–4096 requested tokens and
4096–65536 bytes per reply. Codex uses a separate total output collection
limit of 65536–4194304 bytes via `--output-bytes`. The absolute runtime
budget also applies.

## Local results and follow-up

A live application run with the scripted provider used 33 decisions,
22 reads and 10 mutations in 29.201 seconds. The independent observer
read **65**, the persisted report matched the equation, and the fixture
rechecked the 10 confirmed mutation receipts.
[Scripted regression evidence](evidence/LOOPSHELL_V0_8_D2G_SCRIPTED_REGRESSION.json)

Mission B and Mission C real runs follow a real
Mission A pass. The offline Firefox and Nautilus workflows already have
[local compatibility evidence](LOOPSHELL_V0_8_D2E_APPLICATIONS.md#d2f--compatibility-exercises).
LibreOffice still needs a verified launch and document correlation in
the private profile before bounded editing.

A future external LoopGolem client needs the accepted
objective/revision, scoped executor and session connection, delegated
capabilities and expiry, and the resulting `task-contract/1` with
evidence references. Persistent responsibilities and orchestration belong
to LoopGolem. D5 remains PARTIAL. The M1.3B gates stay independent.
Cross-UID task execution and graphical security for this configuration
are NOT RUN.
