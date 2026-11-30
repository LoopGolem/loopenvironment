# V0.8-D.2C.2 — Cross-UID workspace qualification

**D.2C.2 — EXPERIMENTAL GO within the disposable cross-UID workspace profile.**
The qualification covers creation of a single document per enrolled resource
through LoopBridge's `workspace.document.create` capability. The human
operator reported completing the mandatory A–D scenarios, independent review
through ChatGPT, separately authorized cleanup, and all four Sway checkpoints.
The review approved all mandatory observations and cleanup.

The source audit checked the original sanitized records against the approved
driver and all nine acceptance gates. It corroborated the operator's
reported execution, cleanup and checkpoint outcomes without rerunning the
experiment. [Acceptance matrix](../design/LOOPSHELL_V0_8_D2C2_ACCEPTANCE.md) ·
[Operator runbook](LOOPSHELL_V0_8_D2C2_CROSS_UID_PREFLIGHT.md) ·
[Sanitized machine-readable summary](evidence/LOOPSHELL_V0_8_D2C2_CROSS_UID_WORKSPACE.json)

## Reported run provenance

| Item | Reported value |
| --- | --- |
| Run and fixture | `aa77065992b6bf7d`, `/run/loop-d2c2-aa77065992b6bf7d` |
| Environment | Debian Lab 13.7 in an independent, disposable full VirtualBox clone with regenerated machine identity, distinct hardware UUID and a verified pre-qualification snapshot |
| Identity and approvals | Service 980:980, executor 1000:1000, non-admitted peer 65534:65534, independent root console, explicit 300-second execution approval and separate cleanup authorization |
| Source transfer | Approved Git TAR inherited through the full clone, with independently matching archive digests |
| Driver result | The operator reported exit code 0. The source JSONL records mode `actual` and final classification `pending_operator_review`, which the reviewed driver maps to exit code 0. |
| Original evidence | `workspace-cross-uid/2` sanitized JSONL for this run, with 412 sequential events and SHA-256 `eab52134c265f4bbe6615a9163842a59699d3eee02e9fac1eef018b801c90eb7` |
| Review of the evidence digest | The independent ChatGPT review reported that normalization of chat-transfer newline differences reconstructed the original SHA-256 |

## Source evidence and integrity

The received compressed archive matched the SHA-256 verified by the operator
on both VMs,
`cadccfeda3b861561dba61f8e337a5a228b2f1778a33e13ab143d4036b5fa5b7`.
Each of the 12 extracted files matched its archive member byte for byte,
and the original JSONL matched its expected SHA-256 directly. The repository
retains the 12 reviewed files with their original bytes and records each
SHA-256 in the machine-readable summary. The archive container stays in the
local lab records. [Original sanitized records](evidence/d2c2-aa77065992b6bf7d/) ·
[Per-file digests](evidence/LOOPSHELL_V0_8_D2C2_CROSS_UID_WORKSPACE.json)

The Python audit checked every JSONL row for strict JSON, the exact event
field sets, contiguous sequence numbers 1–412, the same run ID, schema
and mode, and no failure event. It correlated process starts and exits,
RPC decisions, independent filesystem and ledger projections, and
publication counters with the approved driver's cases. All 412 recorded
wall-clock and monotonic samples were strictly ordered and before their
respective approval deadlines. From first to last event, the respective
spans were 10.348257448 s and 10.348256876 s, leaving at least 289 s on each
clock at the last sample. The 300-second duration and issuance decision come
from the operator's account. The sanitized log includes the deadlines and
observed samples. The private approval and execution marker are outside
the transfer. [Original JSONL](evidence/d2c2-aa77065992b6bf7d/evidence.jsonl)

The privacy review checked the driver's permitted event fields, nested
projections, digest and identifier formats, and the interaction log. It
found no unintended private information requiring a derivative. The
fixture projection contains the reviewed source identity, directory pins
and pass flags for clone identity checks. The raw identity values, approval
record, full administrative manifests, raw SQLite and document contents
remain outside the repository evidence.

## Audited actual observations

### Phase A — Linux isolation

**Experimental GO.** The service and executor ran under distinct real
UID/GID pairs. Across all 32 worker startups, supplementary groups were
empty, `NoNewPrivs` was set, and the observed inheritable, permitted,
effective and ambient capability sets were zero. The authenticated
RPC exchanges confirmed the expected `SO_PEERCRED` identities, including
after restart, rejected the invalid bearer and received no ancillary private
descriptors. The non-admitted peer (65534:65534) hit the nominal socket's ACL
and, on the separate challenge socket, reached the broker and was rejected
by its peer admission policy. The nominal socket denial came from Linux;
the challenge socket denial came from LoopBridge.

All **40 direct resource probes** under the executor UID returned kernel
`EACCES` (errno 13). The probes covered traversal and listing of the private
root and enrolled resource, reads of the database, policy and staged file,
and access through the service's private descriptor under `/proc`.
The staged checkpoints tested direct document creation. The published
checkpoints tested direct final-file reading, opening for write and
additional entry creation. The trusted verifier could inspect the staged
and published file as a positive control.

| Checkpoint | Kernel denials |
| --- | ---: |
| Base staged | 9 |
| Base published | 11 |
| D1 recovery, published | 11 |
| D2 recovery, staged | 9 |

### Phase B — Mediated environmental effect

**Experimental GO.** The Registry recorded registration, confirmation, an
objective offer and acceptance. Acceptance alone gave no capability
authority. The audit matched denied requests for principal, resource,
attempt, executor, revision and payload mismatches. The wrong capability
was rejected as invalid parameters. Status, audit, control and performance
required separate permissions.

Admission paused with an empty resource. An authorized preparation step
created private staging while the final name stayed absent. A separate
authorized step published the file through an atomic no-replace hard link.
The independent verifier inspected the filesystem and corroborated the
authenticated audit against durable SQLite dispatch, observation and
confirmation. Across A–D the source includes 67 filesystem observations
and 18 independently checked ledger projections.

| Base file observation | Value |
| --- | --- |
| Device and inode | 24 and 2199 |
| Owner and group | 980:980 |
| Mode and size | `0600`, 37 bytes |
| Link count | 1 at staging, 2 after publication |
| SHA-256 | `c78ababb615c315453476ec705bd700b9cadbbadaf8627c5834b9f9af0bfd0d1` |

Mediated creation succeeded while the executor's direct reads, opens for
write and creation attempts were denied.

### Phase C — Supervision and effect boundary

**Experimental GO.** A pre-publication pause held the final name absent
until a new authorized step. Pre-publication cancellation, revocation,
grant replacement and expiry prevented the effect. Post-publication pause,
cancellation, revocation and expiry preserved the observed effect. The
concurrent pair produced one winner and retained its inode and digest without
overwrite. After the RPC reply was discarded, an authorized replay returned
the historical receipt and a divergent replay was rejected.

The audit independently summed the last counter snapshot per broker
generation (9, 0, 1, 1) and matched the driver's final totals. There were
11 adapter publication calls and 11 successful hard links, with zero
untracked calls. The seven expected zero-publication cases were
`pre_cancel`, `pre_revoke`, `pre_replace`, `pre_expire`, `race_loser`,
`occupied` and `d2`. All recovery counter snapshots were empty.

### Phase D — Broker interruption and recovery

**Experimental GO.** Three actual `SIGKILL` interruptions spanned four
distinct broker instances. The audit matched each interruption to the
broker's `-9` exit and stale endpoint removal for that broker's pinned
socket. The database, policy and resource pins matched across all four
broker-ready records.

| Scenario | Reviewed recovery observation |
| --- | --- |
| D1, after the link | The original inode and digest survived. Independent inspection attributed the effect, and the reopened broker durably recorded `reconciled`. |
| D2, dispatch only | The final name was absent after durable dispatch. The outcome remained `uncertain`. |
| D3, attribution withdrawn | The final file retained its inode and digest after deliberate removal of its staging link. The outcome remained `uncertain` despite matching content. |

Recovery issued no automatic replay and restored no volatile capability
authority. The review verified that reads and controls were denied before
reissuance, that status, audit and historical receipt authority were
explicitly reissued in narrow scopes, and that new work needed a fresh
attempt, request ID and exact authorization. The real direct-access probes
again returned `EACCES` at the D1 and D2 recovery checkpoints.

### Phase E — Guarded cleanup and Sway baseline

**Experimental GO.** The audit paired 32 worker starts and 32 exits by
PID, start ticks and role. There were 29 normal exits and three broker
`SIGKILL` exits. The preparation projection matched sequence 1. Inspection
and cleanup matched the run ID and original JSONL digest. The inspection
summary recorded all identified processes exited, live fixture sockets
absent and fixture mounts absent. It reported the full inspection record
SHA-256
`801795a8a5988cffe04adf7ef781f36434cab744efe76966e5fb95fc3e0ff95c`.
The separately authorized cleanup returned `cleanup_complete` and
`fixture_absent: true`. Both summaries recorded the same installed-unit
digest. The public preparation projection omits the private
`loopbridge.service` baseline digest. The approved inspection and cleanup
paths require that baseline to match and validate pinned inventory and
access rules before exact-entry removal. These checks are supported by the
successful summaries, the reviewed code and the operator's review. The
full inspection manifest, inventory and operator authorization remain
private. [Preparation](evidence/d2c2-aa77065992b6bf7d/prepared.json) ·
[Inspection summary](evidence/d2c2-aa77065992b6bf7d/inspection-summary.json) ·
[Cleanup summary](evidence/d2c2-aa77065992b6bf7d/cleanup.json)

The audit recomputed all three comparisons from the four original snapshots
using the reviewed Sway collector's `compare` function. The four snapshots
were byte-identical and each contained all seven structural and five dynamic
component digests. Each recomputed result matched its transferred
comparison, `unchanged` with empty `missing_components`,
`structural_changed`, `dynamic_changed` and `unexpected_dynamic` lists.
The operator log declared no expected dynamic changes, recorded TTY3
transitions and confirmed the shared clipboard decision. A–D ran between
the logged switch to TTY3 and the later return. The log places that return
about six hours and 36 minutes after the final driver event and supplies
no account of the intervening interval. That interval is outside the
observed event span and does not affect the checkpoint comparisons.
[Sway snapshots and comparison files](evidence/d2c2-aa77065992b6bf7d/) ·
[Operator interaction log](evidence/d2c2-aa77065992b6bf7d/sway-operator-log.txt) ·
[Comparison methodology](LOOPSHELL_V0_8_D2B1_CROSS_UID_PREFLIGHT.md#baseline-gráfico-para-qualificações-futuras)

## Acceptance gate mapping

All rows retain their reviewed experimental GO for this profile. The
interruption cases D1–D3 fall under acceptance gate D1. The sequence
references are inclusive and match line numbers in the original JSONL.
Phase E runs outside that stream. Sequence 412 ends A–D and leaves E
pending for operator review. [Original JSONL](evidence/d2c2-aa77065992b6bf7d/evidence.jsonl)

| Gate | Audited source evidence |
| --- | --- |
| A1 — Linux identities and ingress | Sequences 2–17, 265–274, 314–323 and 364–373 cover worker hardening, startup and restart peer checks. Sequence 17 distinguishes the UID 65534 nominal socket ACL denial from broker admission denial on the challenge socket. |
| A2 — Direct resource denial | Sequences 14, 274, 323 and 373 record the ancillary descriptor checks. Sequences 55, 59, 291 and 340 give the four kernel probe sets. Sequences 53–54, 57–58, 290 and 339 give the positive file or ledger observations. |
| B1 — Exact authority | Sequences 18–36 cover Registry acceptance, grant configuration and denied mismatches. Sequences 40–50 cover read, audit, control and performance separation. Sequences 103–108, 118–123 and 133–138 cover revocation, replacement and expiry. |
| B2 — Authorized real effect | Sequences 37–39 give paused admission with no final name. Sequences 51–59 give preparation, file metadata, the publication receipt, independent file and ledger confirmation, and repeated direct denials. |
| C — Fence and supervision | Sequences 60–138 cover the pre-link cases, 139–198 the post-link cases, 199–225 concurrency, and 226–240 lost reply and replay. Sequence 404 gives the final totals and seven zero-publication cases. |
| D1 — Interruption and recovery | Sequence 3 gives initial pins. Sequences 249–267, 300–316 and 349–366 cover the dispatch edges, interruptions, stale socket guards, and same pins across distinct brokers. Sequences 285, 334 and 384 give durable outcomes. Sequences 267, 289, 316, 338, 366 and 388 show zero recovery calls and links. |
| D2 — Explicit reissuance | Sequences 275–291, 324–340 and 374–389 cover disabled volatile authority, narrow status, audit and receipt reissuance, and repeat kernel denials in D1 and D2. Sequences 390–403 cover fresh attempt and request identity and exact authorization. |
| E1 — Cleanup and installed service preservation | Sequence 1 matches the preparation record. Process exit rows are at 16, 22, 253, 256–263, 304, 307–312, 353, 357–362 and 405–411. Preparation, inspection and cleanup share the run ID. Inspection and cleanup agree on the evidence and installed-unit digests. [Inspection summary](evidence/d2c2-aa77065992b6bf7d/inspection-summary.json) · [Cleanup summary](evidence/d2c2-aa77065992b6bf7d/cleanup.json) |
| E2 — Revised Sway baseline | The four snapshots, three comparison files and interaction log carry this gate outside the JSONL. All 12 component digests and all comparison results matched. [Sway records](evidence/d2c2-aa77065992b6bf7d/) |

## Repository verification and static review

GitHub records [PR #45](https://github.com/LoopGolem/loopenvironment/pull/45)
as merged into `main`, with reviewed head
`3c1cd6c515fab6e9210c374f014263f32fcc48c9` and single-parent squash commit
`c16cc6002ccb46538a805782e3624ec0c0a1db22`. Both commits have tree
`0ce28b492a75cf0ab9cc02c90d80a3041614b444`. A local
`git -c tar.umask=0022 archive --format=tar 3c1cd6c515fab6e9210c374f014263f32fcc48c9 | sha256sum`
reproduced the approved TAR SHA-256
`d07971e5d38a28d326bea8ad2b9e0ddc93eb0cc8843f0d084ab7debc6f07d74c`.
Git embeds commit metadata in a commit TAR, so matching trees alone do not
make the squash commit's archive identical to the approved TAR.

The contract places the final authority and expiry decision after pinned
storage, resource and grant checks. It takes the final clock sample and
hands off to the link syscall under the same policy mutex. The test's
virtual capability expiry used a synthetic clock. The real execution
approval used independent wall-clock and monotonic bounds. Scheduling and
syscall latency can separate the sampled decision from kernel entry,
visibility and completion. The classification applies to this
decision-time authority fence. [D.2C.1 contract](../design/LOOPSHELL_V0_8_D2C1_MEDIATED_WORKSPACE.md) ·
[Runbook timing and interruption protocol](LOOPSHELL_V0_8_D2C2_CROSS_UID_PREFLIGHT.md#execute-only-after-independent-operator-authorization)

The driver, collector, experimental service and test trees used for local
review match the approved revision. The source audit corroborated the
prior report's gate outcomes, counters and digests. It added measured
execution timing, exit classifications and file-level provenance.

## Local regressions during initial consolidation

The following unprivileged suites passed in the consolidation worktree.
The cross-UID driver rehearsal used the same local UID for both peers.
The operator path tests modeled ownership and ACL observations, and the
Sway collector tests used synthetic fixtures.

| Command | Tests passed |
| --- | ---: |
| `python3 -B -m unittest discover -s tests -p 'test_workspace_effect.py'` | 30 |
| `python3 -B -m unittest discover -s tests -p 'test_workspace_cross_uid*.py'` | 21 |
| `python3 -B -m unittest discover -s tests -p 'test_sway_baseline.py'` | 8 |

## Interpretation

The kernel denials and successful mediated creation together support the
workspace boundary for the tested identities and resources. D1 establishes
that the real filesystem effect survived broker process interruption with
retained storage. The Sway comparisons establish equivalence at the four
captured points.

## Operational adaptations and limits

- The operator explicitly left shared clipboard enabled and reported
  restricting the other host–guest channels. Complete host–guest isolation
  remains unqualified.
- The operator prepared administrative scripts in the graphical terminal
  and executed them in an independent TTY. The initial console check
  rejected a sudo-created pseudoterminal. An ancestry-based check
  established the TTY origin.
- The operator normalized the mixed-endian SMBIOS UUID representation.
  A pre-provisioning boot-hash discrepancy was resolved by reverifying
  the current clone identity and approved archive. Its original cause
  remains inconclusive. The operator had yet to authorize execution.
- The inspection script omitted a standalone copy of the original fixture
  manifest. The operator reported that its contents are retained inside
  the private full inspection record. The sanitized transfer contains
  the fixture projection and the full inspection record's reported digest.
- Direct denial covers the probed fixture resources and tested process
  identities. Comprehensive resource isolation for either UID and
  production deployment remain unqualified.
- The recovery evidence covers process interruption with retained storage.
  Host power loss, filesystem rollback and a universal exactly-once
  guarantee remain outside the qualification.
- Real private graphical resources are **NOT RUN**. Checkpoint equivalence
  leaves continuous graphical isolation untested. No autonomous agent or
  LLM participated in execution.

## Milestone classifications

| Gate | Classification |
| --- | --- |
| D.2B.2 | Historical **PARTIAL**, including the inconclusive graphical baseline for that run. [D.2B.2 report](LOOPSHELL_V0_8_D2B2_CROSS_UID_EXECUTION.md) |
| D.2C.1 | **Experimental local GO** for its disposable same-UID profile. [D.2C.1 report](LOOPSHELL_V0_8_D2C1_MEDIATED_WORKSPACE.md) |
| D.2C.2 | **Experimental cross-UID GO** for `workspace.document.create` within the qualified disposable workspace profile. |
| Real private graphical resources | **NOT RUN** in this qualification. |
| D5 host security | **PARTIAL**. [D5 matrix](../design/TRUSTED_SERVICE_BOUNDARY_V1.md#acceptance-matrix-for-eventual-d5) |
| M1.3B | Independent trusted input and semantic enforcement gates. [M1.3B assessment](M1_3B_TRUSTED_INPUT_FEASIBILITY.md) |
| D.2D | **Proposed**, implementation and qualification pending. [Architecture and acceptance outline](../design/LOOPSHELL_V0_8_D2D_AGENT_MISSION.md) |
