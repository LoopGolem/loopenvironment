# V0.8-D.2D.3 — Generic execution contract

[ADR 0015](../DECISIONS/0015-opaque-objectives-and-task-assessment.md) separates
objective interpretation, authority, effect verification and assessment.
The task record is `task-contract/1`. The bounded workspace profile exposes
it over `workspace-task/2`. The desktop run service returns the same record
over `desktop-run/1` with an operation timeline and optional artifact evidence.
The Registry is the authenticated source of opaque objective text. Audit
projections carry its identity and accepted revision to avoid redistributing
objective text through operation grants.

| Record field | Source and meaning |
| --- | --- |
| `binding` | Objective ID, accepted revision, environment ID, registered executor ID and authenticated principal |
| `delegation` | Trusted workspace policy and grant issuer, or the desktop grant IDs and scoped principal |
| `execution` | The profile's operation or session lifecycle state |
| `independently_verified_effects` | Retained evidence from the mediation layer or a trusted observer |
| `criteria` | Optional supported comparisons, labeled with origin and principal and evaluated against independent evidence |
| `objective_assessment` | An authenticated operator's reported outcome and bounded reason, or null |
| `evidence` | References to the relevant attempt, objective revision or session |

Assessments support `completed`, `clarification_required`, `failed`,
`uncertain`, `cancelled` and `limit_reached`. A confirmed operation can
leave the objective assessment empty. The profile can report uncertainty
about an operation even when an operator submits a completion claim.
Independent verification can prove a structured criterion within its evidence
scope. Judging the rest of the objective remains an operator or orchestrator
decision.

## Workspace profile

The profile retains one bounded create operation per accepted objective
revision. The owner provisioner pins the environment, workspace resource,
registered executor, executor principal, objective issuer, distinct grant
issuer and deadline. An optional `OwnerCriterion` pins the objective ID,
accepted revision and expected SHA-256 of that resource's artifact. The
broker captures the exact criterion at admission. An operator may propose a
SHA-256 for the same resource through its report. This proposal has
`operator_proposed` provenance and does not change the owner criterion.

The broker compares both digests against the D.2C ledger only after ordered
dispatch, independent inode and digest observation, and durable confirmation.
The historical effect is evidence for the publication that occurred. The
workspace fence validates current authority at the publication syscall.
Neither matching nor mismatching criteria participate in operation
authorization. Existing exact grants, pause, resume, cancel, revocation,
expiry, and recovery rules apply.

| Method in `workspace-task/2` | Exact parameters or result |
| --- | --- |
| `task.catalogue` | `objective_id`, `accepted_revision`, `executor_id`. Returns the delegated environment, capability, resource, approval and supervision. |
| `task.propose` | Catalogue binding plus `environment_id`, `capability`, `resource_id`, `content`, `digest`, `attempt_id`, `request_id`, `ttl_seconds`. Returns the durable paused admission receipt. |
| `task.status` | `attempt_id` and a current exact audit grant. Returns the task projection and its contract. |
| `task.report` | Catalogue binding plus `environment_id`, `attempt_id`, and `assessment`. Assessment accepts `outcome` and optional `reason` and `proposed_digest`. |

Reporting requires the active delegation, accepted revision, authenticated
executor and exact audit grant, and an attempt outside the open operation
states. It does not advance an attempt. Exact retries are idempotent while
reporting authority is current. A different report conflicts. An unrelated
verification claim or unsupported predicate fails validation. Report storage
contains only the structured outcome, bounded reason and optional proposed
digest. Use the existing `effect.*` operations for supervision and audit.

A confirmed v2 effect without an assessment returns `awaiting_assessment`.
A completed operator report with a mismatching owner criterion returns
`operator_review_required`, with the original report and negative criterion
check in the projection. An independently verified owner criterion is
visible before an operator report. Clarification or failure prior to
admission is a client outcome because no effect attempt exists yet.

## Transition from workspace-task/1

`workspace-task/1` retains read-only status for legacy admissions with an
exact audit grant. Its confirmed effects project `operator_review_required`.
`workspace-task/2` also exposes that retained evidence with an explicit
`admission_version`. No objective text is reinterpreted to backfill criteria
or reports. Existing workspace-effect databases remain readable under the
old validated schema. Fresh databases include the task metadata table.
Creating v2 tasks in an old database returns `task_storage_unavailable`.
An in-place migration is deferred. Preserve the old ledger and provision a
fresh profile for v2 admission. Reopening task status after restart still
requires trusted reissuance of exact audit grants.

Automatic approval inside owner delegation and autonomous advancement
remain the defaults. A supervised executor may admit an operation and
await a separately authorized supervisor. Manual approval stops before
grant issuance. The current profile has no reviewed-resume RPC.

## External client handoff

LoopBridge provides local authenticated RPC and MCP surfaces. The owner
enrolls the executor, grants authority and provisions a profile before
an independent client delegates work. Scheduling and responsibilities
can stay in an external orchestration client.

| Client need | Available interface |
| --- | --- |
| Discover execution capability | In an enrolled desktop, use `discover`, `session.access`, `session.features` and `app.list`, or MCP `tools/list`. In a workspace task, use `task.catalogue` with the accepted binding. |
| Delegate an objective | The scoped author calls `objective.create` and `objective.offer` in `registry/1`. The bound executor uses `objective.list_offers`, `objective.status` and `objective.respond`. An accepted objective identifies the work. The profile provides separate effect authority. |
| Observe lifecycle | Authorized clients read `objective.status` and `executor.status` in `registry/1`. For a workspace attempt, use `task.status` with an exact status grant. Desktop sessions expose authorized state and operation receipts separately. |
| Pause, continue or cancel | The workspace supervisor can call `effect.pause`, `effect.continue` or `effect.cancel` with `attempt_id`, `expected_revision` and a fresh `request_id`. Use `workspace-effect/1` and the exact attempt grants. The control affects prospective workspace publication under its existing fence. |
| Retrieve the outcome | Workspace `task.status` returns `task-contract/1`. `effect.audit` returns ledger evidence for the authorized attempt. The disposable desktop runner emits a local terminal task contract, with owner-rechecked receipt IDs and any independent artifact evidence. |

The following additive `registry/1` methods use the same bounded
grammar, authorization and durable receipts as the existing Registry.

| Method | Exact parameters and behavior |
| --- | --- |
| `objective.execution` | `objective_id`, `executor_id`, `expected_revision`. Requires `registry.objective.read` for the exact executor and its bound principal. On success returns `id`, `state`, `revision`, `executor_id`, `issuer_id`, and `expires_unix_ms`. Rejects unavailable executors, stale revisions and expired objectives. |
| `executor.suspend`, `executor.resume`, `executor.revoke` | `executor_id`, `expected_revision`, `request_id`. Requires `registry.executor.manage` on that executor. Returns the historical transition receipt. Consult `executor.status` with its separate read grant for current state. |

Executor controls apply to all objectives assigned to that executor.
Suspension prevents new accepted-revision checks from succeeding.
Resumption permits fresh checks within the original validity window.
Revocation is terminal for the registration and withdraws its open
offers. Accepted objective history remains available to its authorized
issuer. A desktop owner can revoke desktop grants independently, using
the broker's session fence. Registry control receipts express a
Registry transition. A desktop action that already passed the Registry
check may cross the later desktop dispatch fence. See the
[race analysis](../labs/LOOPSHELL_V0_8_D2G1_REAL_MISSIONS.md#registry-revocation-and-desktop-dispatch).

## desktop-run/1

The D.2H profile serves `registry/1` and `desktop-run/1` over the
existing newline-framed Unix JSON-RPC transport. Authenticate on every
connection with `auth(credential)`. A wire envelope contains `jsonrpc`
equal to `"2.0"`, `version`, an increasing integer `id`, `method`, and
an exact `params` object. Frames are at most 8,192 bytes. IDs are
32 lowercase hexadecimal characters. Revision and generation are
positive integers bounded by 2⁵³−1.

The owner pins an environment, private desktop and executor registration
with four separately enrolled principals. The issuer can offer and
admit objectives. The executor can accept an offer, invoke scoped
tools and report an assessment. The supervisor can control the run.
All four can use the read-only run projections. Observer credentials
confer no desktop effect or administration grants. The profile's
`operator_id` names the enrolled adapter configuration. RPC authorization
uses the executor principal's credential.

| Method | Exact parameters and result |
| --- | --- |
| `run.discover` | None. Returns the eligible profile, apps and scopes, budgets, execution policy, and typed tool descriptions. |
| `run.current` | None. Returns `{"run": ...}` with the current unsettled run visible to the enrolled profile, or `null` in that field. An operator uses it to attach after start or reconnect. |
| `run.admit` | `profile_id`, `objective_id`, `accepted_revision`, `request_id`. The issuer admits an objective previously accepted by the executor. Optional `supervision: "supervised"` requires the stricter run policy and is part of the idempotency fingerprint. Returns a run ID, lifecycle revision and generation. |
| `run.start` | `run_id`, `expected_revision`, `request_id`. The issuer can start an automatic autonomous profile. A supervisor can start any enrolled profile. Starting a supervised profile leaves it paused. A supervisor's start supplies explicit approval for a manual profile. |
| `run.pause`, `run.continue`, `run.step`, `run.cancel` | Same fields as start. Supervisor only. `step` authorizes one native submission. Scoped reads may precede it. An operation refused before submission leaves the step armed. |
| `run.tool` | `run_id`, `generation`, `request_id`, `tool`, `arguments`. Executor only. Use the discovered schema. The broker injects session and lease fields internally. |
| `run.status` | `run_id`. Returns current lifecycle state, revision, generation, expiry, prospective fence and pending mutation state. |
| `run.effects` | `run_id`, zero-based `offset`. Returns up to eight operation receipts and the next offset if present. |
| `run.report` | `run_id`, `expected_revision`, `request_id`, `assessment`. Executor only. When no mutation is pending, records a structured outcome and closes the run. |
| `run.result` | `run_id`. Returns the terminal `task-contract/1` once pending work settles. Objective assessment and independent effects remain separately attributed. |
| `run.artifact` | `run_id`, byte `offset`. Observer only on a profile with explicit artifact delivery. Returns the enrolled subject, size, SHA-256, verification provenance, Base64 `data`, and the next byte offset or null. |
| `run.artifacts` | `run_id`. Observer only on a manifest profile. Returns the enrolled ordinal and subject with a terminal snapshot status for each entry and the aggregate byte limit. |
| `run.artifact.read` | `run_id`, zero-based manifest `index`, byte `offset`. Observer only on a manifest profile. Returns the verified entry metadata, Base64 data and next byte offset or null. |

An owner can enable `artifact_delivery` for one exact relative artifact
path. The broker snapshots at most 65,536 bytes from that path during
terminal reporting and stores those exact bytes alongside the
independently computed digest. The observer reads chunks of up to 2,048
bytes. Every chunk repeats the identity and digest. Client verification
rehashes the complete byte stream before retaining it. Delivery has no
caller-supplied filesystem path. Larger artifacts can retain digest
evidence without retained bytes. History and the delivery feature
survive service and workspace shutdown.

An owner may instead configure `artifact_manifest` with one to four
unique exact relative paths, in delivery order. The profile exposes
the subjects and a 131,072-byte aggregate retention budget in discovery.
Mediated workspace writes and Editor or Writer document launches on a
manifest profile are restricted to these subjects. Other enrolled
workspace data can be read through the existing bounded read tools.
The trusted host can accept an explicit `--seed` JSON map of up to eight
flat UTF-8 workspace files before desktop startup. Each seed entry uses
the existing mediated text size limit. Owner provisioning happens
before runtime credentials can reach the desktop service.

Manifest profiles may also enroll a `source_manifest` of up to eight
flat source subjects and lowercase SHA-256 digests. The desktop host
checks them against the exact seed bytes before starting the desktop.
Sources and writable artifact subjects must be disjoint. Discovery
and the run's terminal delegation carry these pinned identities. A
reviewer compares its original input bytes to this record. Semantic
judgments stay outside LoopBridge.

The broker snapshots the outputs in manifest order when it records
a terminal operator report. Each row records one of `verified`,
`missing`, `unavailable` or `byte_limit`. A verified row contains
the digest, byte size and verifier, also recorded as an independent
effect in the terminal contract. The observer downloads by ordinal
and rehashes the complete bytes. A chunk repeats its manifest identity
and carries at most 2,048 raw bytes. Reads use descriptor-relative
workspace checks and verify that the file identity and metadata stay
stable across the snapshot. This establishes the integrity of the
retained bytes. The exact-digest legacy owner criterion remains
optional. The report remains an attributed operator assessment.
External clients can review the work against the objective and source
material under their own acceptance policy.

The run ledger retains up to 16 runs and has a 4 MiB snapshot ceiling.
It preserves prior results and unresolved evidence. Admission reaches
a hard limit when the ledger is full.

`run.start` admits the active lifecycle generation. A separately
enrolled operator process can discover the profile, accept an offer
through `registry/1` and attach to the active handle. Operator adapters
use the same tool protocol and report their assessment as the executor.
The experimental Codex adapter keeps provider login material and the
LoopBridge executor credential outside the orchestration client. It
records a local claim before starting a provider turn. A restarted
operator can retry a durably prepared report with the same request ID
and revision after a transport interruption. An interrupted turn with
a claim and no prepared assessment requires supervisor inspection.
Once pending work settles, an authorized pause and continuation can
rotate the generation for a fresh provider turn. A run marked
`reconciliation_required` stays fenced. Pause keeps the desktop state
and continuation requires fresh observations.

Only a supervisor can start a run that selected supervised admission.
Start leaves the run paused and confirms that new mutations are fenced.
Continue or Step requires an explicit current run revision. An issuer's
choice at admission can require supervision under an autonomous owner
profile. The owner profile can independently require supervision.

Control revisions change with lifecycle transitions. A pause, continue
or step rotates the run generation. The broker retires earlier desktop
references before serving the new generation. Reacquire observations
after resumption. Admitted and paused runs keep their application state
while the same desktop stays live. Adapter execution can reconnect to
an active generation without transferring ownership or resetting
budgets. The broker renews short leases on demand within the original
mission and grant window.

An exact admission or control retry returns its historical receipt.
Each mutation attempt deduplicates by request ID and request fingerprint.
A changed payload on the same ID conflicts. If a submission outcome
cannot be recovered, identical retries return its known durable result
or an unavailable outcome. Neither retries nor a new generation replay
an uncertain effect. Reads are repeatable and count against the tool
budget. Run status is a distinct read operation. A completed lifecycle
state records that reporting finished. The assessment outcome and owner
criterion convey the actual task result.

### Desktop submission fence

The final Broker dispatch holds the desktop session lock and the same
authority lock that serializes this profile's Registry commits and
supervisor commands. It checks the accepted objective, executor,
run generation, original expiry and actual operation grant after
adapter preparation. It records the durable submission intent and
holds the interlock through adapter submit. If pause, cancellation or
revocation commits first, no later operation from the fenced generation
reaches send. A control receipt can show `preparing` when a worker
still has work before the fence. `submitted` means adapter send
returned. The operation can confirm after the control receipt. The
`confirmed_after_fence` receipt and `reconciliation=confirmed` status
record that late confirmation. Unknown delivery or confirmation makes
the run `reconciliation_required`. The service fences later mutations
and retains evidence for explicit owner reconciliation.

This guarantee requires the combined Registry/desktop profile and its
private storage ownership. Separately deployed D.2G.1 paths still have
the documented inter-service race. A process loss during the submission
interval is classified conservatively even if the native application
may have done nothing. Native cancellation and graphical takeover
require their own delivery barriers. No in-session unknown-effect
clearance is exposed by this milestone.

Workspace tasks retain their own publication and audit contract. See
the [D.2H runbook](../labs/LOOPSHELL_V0_8_D2H_DESKTOP_RUNS.md) for the
host, independent client and real-model rehearsal.

## Reproduce

From the repository root with Python 3 and unprivileged Bubblewrap:

```sh
python3 -B -m tools.workspace_task_demo
python3 -B -m tools.workspace_task_demo --paused
python3 -B -m tools.workspace_task_demo \
  --expected-sha256 3b50d56a1a73f70c9c14ff55d82c1128aa0e778a45fea48fa1d9205110cce89e
python3 -B -m unittest discover -s tests -p 'test_workspace_task.py'
```

The first run exercises optional criteria. The third enrolls an owner
digest independently of the unchanged default objective text. The
deterministic client makes its own assessment for the reference phrase.
The single-proposal chat planner demonstrates planning only and leaves a
confirmed effect awaiting assessment. For the iterative decision-provider
path and real application readback, see the [application runbook](../labs/LOOPSHELL_V0_8_D2E_APPLICATIONS.md#reproduce-the-integrated-mission).

## Seeded workload pages and run observation

An owner-supplied seed supports up to eight flat UTF-8 files, each up to
32,768 bytes and at most 65,536 decoded bytes in total including the native
document draft. The encoded seed is limited to 393,216 bytes. Existing
workspace write and native output restrictions still apply. The
`source_read_page` tool is advertised for profiles with pinned sources.
Start with byte `offset: 0` and follow `next_offset` until null. Each
page contains at most 1,024 UTF-8 bytes and includes the source's full size
and SHA-256. The broker reads the bounded subject through the workspace
descriptor, verifies stable identity and the owner digest, and refuses
unknown subjects, changed contents or offsets inside a UTF-8 character.
Each accepted tool request consumes the run's tool-call budget.

A profile can explicitly enable `visual`. `run.visual.open` on
`desktop-run/1` requires its observer credential and exact `run_id`,
`environment_id` and `session_id`. The response upgrades the same
connection to the existing `unix_stream_upgrade_v1` BGRX stream and adds
the bound run, environment and observer identifiers to the metadata.
The broker gives the presentation plane a read-only grant at admission.
The stream ends at disconnect, grant expiry, terminal run transition or
supervisor `run.visual.revoke`. Revocation is retained in the run ledger.
Opening and closing the view leaves the run generation and control lease
unchanged. The supervisor's revocation acknowledges the stream fence. Data
already delivered or present in client buffers remains observable.

## LoopGolem preview qualification

### Development-VM evidence

The Integration VI-A Debian candidate selects LoopEnvironment
`4e15b5b77ece9e7e3ebad72c1209e8a584ebbc32` for the bundled
`desktop-preview/5` runtime. The Debian development VM ran 640 regression
tests with eight skips. The confined Codex 0.175.0 profile probe confirmed
the LoopBridge MCP entry without credentials or provider egress. The
local Writer fixture confirmed native open, edit and save and independently
matched the saved FODT to the reported digest. The first fixture launch
ended during private desktop readiness before mission admission. A repeat
with startup diagnostics completed. The older startup probe separately
timed out querying the Sway tree. Neither result identifies the cause of
the earlier uncertain Writer mutation.

The preceding [LoopGolem graphical rehearsal](https://github.com/LoopGolem/loopgolem/blob/ba42d487e51c70d3923d09f6c4076f6f41489ff1/docs/integrations/consumer-preview-qualification.md)
exercised this runtime with an existing independently authorized account.
It confirmed the run-bound read-only Writer view, mediated operations and
independent delivery of the native and text outputs. The definitive
candidate's offline package qualification was a separate pass. Clean
Debian installation, fresh account enrollment and the consumer mission
were outside those development-VM passes.

### Clean consumer evidence

On December 10, 2026, the maintainer installed the definitive candidate
on a new Debian 13.7 amd64 GNOME guest and verified that it embedded
LoopEnvironment `4e15b5b77ece9e7e3ebad72c1209e8a584ebbc32` and LoopGolem
`ba42d487e51c70d3923d09f6c4076f6f41489ff1`. After fresh official account
enrollment, an autonomous facilities dispatch mission exercised pinned
source reads, live run-bound read-only Writer observation, and mediated
Writer and workspace operations. It recorded four confirmed mutations
with zero uncertain or refused mutations. Both artifacts were independently
verified and exported. The owner accepted both outputs, recovered the
accepted mission from history after reopening LoopGolem and exported the
native document again with identical bytes.

These results are maintainer-reported and were independently reviewed
through screenshots by the technical collaborator. The published record
contains the supplied observations. [Structured maintainer qualification](https://github.com/LoopGolem/loopgolem/blob/27cfce516fa287b92719358618558dbe0b4f466a/docs/integrations/evidence/integration-vi-a/maintainer-qualification.json)

**LoopEnvironment PR #55 is GO for the bounded Debian preview runtime.**
Merge it before LoopGolem PR #71. Integration VI-A is GO within the
demonstrated functional scope. D5, M1.3B, cross-service ordering,
cross-UID graphical isolation and interactive clean-Windows qualification
retain their separate gates.
