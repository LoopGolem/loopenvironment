# V0.8-D.2C.2 — Cross-UID workspace qualification

**D.2C.2 — EXPERIMENTAL GO within the disposable cross-UID workspace profile.**
The qualification covers creation of a single document per enrolled resource
through LoopBridge's `workspace.document.create` capability. The human
operator reported completing the mandatory A–D scenarios, independent review
through ChatGPT, separately authorized cleanup, and all four Sway checkpoints.
The review approved all mandatory observations and cleanup.

The actual observations below come from the operator-supplied account of
that run and its independent review. Codex consolidated the account and
checked the repository provenance. [Acceptance matrix](../design/LOOPSHELL_V0_8_D2C2_ACCEPTANCE.md) ·
[Operator runbook](LOOPSHELL_V0_8_D2C2_CROSS_UID_PREFLIGHT.md) ·
[Sanitized machine-readable summary](evidence/LOOPSHELL_V0_8_D2C2_CROSS_UID_WORKSPACE.json)

## Reported run provenance

| Item | Reported value |
| --- | --- |
| Run and fixture | `aa77065992b6bf7d`, `/run/loop-d2c2-aa77065992b6bf7d` |
| Environment | Debian Lab 13.7 in an independent, disposable full VirtualBox clone with regenerated machine identity, distinct hardware UUID and a verified pre-qualification snapshot |
| Identity and approvals | Service 980:980, executor 1000:1000, non-admitted peer 65534:65534, independent root console, explicit 300-second execution approval and separate cleanup authorization |
| Source transfer | Approved Git TAR inherited through the full clone, with independently matching archive digests |
| Driver result | Mode `actual`, exit code 0, classification `pending_operator_review` |
| Original evidence | `workspace-cross-uid/2` sanitized JSONL with 412 sequential events and SHA-256 `eab52134c265f4bbe6615a9163842a59699d3eee02e9fac1eef018b801c90eb7` |
| Review of the evidence digest | The independent ChatGPT review reported that normalization of chat-transfer newline differences reconstructed the original SHA-256 |

The original sanitized JSONL, sanitized inspection and cleanup summaries,
and Sway snapshots and comparison files were unavailable to Codex during
consolidation. This record carries the operator's reported digests and
outcomes. A byte-level or per-event audit needs the original sanitized JSONL,
the sanitized inspection and cleanup summaries, and the four sanitized
component snapshots with their three comparison outputs. Checkpoint
timestamps, component digests, event identifiers and private records are
omitted.

## Reported actual observations

### Phase A — Linux isolation

**Experimental GO.** The service and executor ran under distinct real
UID/GID pairs. Their supplementary groups were cleared, no new privileges
was set, and the relevant Linux capability sets were zero. The authenticated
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
authority. The reviewed checks covered the exact capability, resource,
attempt, executor, accepted objective revision and payload digest, as well
as principal binding and grant validity. Status, audit, control and
performance required separate permissions.

Admission paused with an empty resource. An authorized preparation step
created private staging while the final name stayed absent. A separate
authorized step published the file through an atomic no-replace hard link.
The independent verifier inspected the filesystem and corroborated the
authenticated audit against durable SQLite dispatch, observation and
confirmation.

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

The final counters recorded 11 actual adapter publication calls and 11
successful hard links, seven expected zero-publication cases, zero untracked
calls and zero automatic recovery publication calls.

### Phase D — Broker interruption and recovery

**Experimental GO.** Three actual `SIGKILL` interruptions spanned four
distinct broker instances. The run verified exact-process termination and
guarded stale socket removal and retained the database, policy and resource
pins across restarts.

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

**Experimental GO.** Operator inspection recorded 32 identified processes,
all exited, with no live fixture sockets or fixture mounts. Inspection
validated the exact inventory and pinned metadata, verified the retained
evidence digest and preserved the installed `loopbridge.service` baseline.
The inspection SHA-256 was
`801795a8a5988cffe04adf7ef781f36434cab744efe76966e5fb95fc3e0ff95c`.
The separately authorized guarded cleanup returned
`status: cleanup_complete` and `fixture_absent: true`, with a matching
evidence SHA-256 and preserved installed-unit baseline. Cleanup used the
validated inventory without generic recursive removal.

The checkpoints were `before`, `prepared`, `before-cleanup` and
`after-cleanup`. Each of the last three compared against `before` returned
`result: unchanged` and empty `missing_components`, `structural_changed`,
`dynamic_changed` and `unexpected_dynamic` lists. All seven structural
and five dynamic components were present and preserved at every checkpoint.
[Comparison methodology](LOOPSHELL_V0_8_D2B1_CROSS_UID_PREFLIGHT.md#baseline-gráfico-para-qualificações-futuras)

## Acceptance gate mapping

All rows record an experimental GO from operator review for this profile.
The scenario names D1 through D3 in the run refer to interruption cases
inside acceptance gate D1.

| Gate | Observed evidence |
| --- | --- |
| A1 — Linux identities and ingress | [Phase A](#phase-a--linux-isolation) records the actual UID/GIDs, worker hardening, nominal connection, bidirectional peer checks on startup and restart, invalid bearer rejection and UID 65534 denial at the socket ACL and broker. |
| A2 — Direct resource denial | [Phase A](#phase-a--linux-isolation) records the four groups of kernel denials and the ancillary descriptor check. [Phase B](#phase-b--mediated-environmental-effect) records the trusted verifier's positive file and ledger observations. |
| B1 — Exact authority | [Phase B](#phase-b--mediated-environmental-effect) records Registry acceptance, the binding and mismatch checks for capability, resource, revision, attempt, executor, principal and digest, and the permission separation. [Phase C](#phase-c--supervision-and-effect-boundary) covers revoked, replaced and expired grants. |
| B2 — Authorized real effect | [Phase B](#phase-b--mediated-environmental-effect) records empty, staged-only and published observations, the pinned file metadata and digest, and independent SQLite confirmation. [Phase A](#phase-a--linux-isolation) records continued direct-access denial. |
| C — Fence and supervision | [Phase C](#phase-c--supervision-and-effect-boundary) records the before/after cases, concurrent winner, lost reply, divergent replay and publication counts. |
| D1 — Interruption and recovery | [Phase D](#phase-d--broker-interruption-and-recovery) records the three kills, exact restart guards, retained pins, reconciled and uncertain outcomes and absence of automatic redispatch. |
| D2 — Explicit reissuance | [Phase D](#phase-d--broker-interruption-and-recovery) records pre-reissuance denials, individually reissued status, audit and receipt permissions and fresh authorization for a new attempt and request. [Phase A](#phase-a--linux-isolation) records repeat kernel denials. |
| E1 — Cleanup and installed service preservation | [Phase E](#phase-e--guarded-cleanup-and-sway-baseline) records process exits, socket and mount checks, the exact inventory and metadata validation, retained evidence digest, separate guarded cleanup and installed-unit preservation. |
| E2 — Revised Sway baseline | [Phase E](#phase-e--guarded-cleanup-and-sway-baseline) records all four snapshots by checkpoint, three unchanged comparisons and all 12 preserved components. |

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

The source and runbook describe the expected observations and their event
types. The gate mapping records the reviewed outcomes supplied by the
operator.

## Local regressions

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
  the full inspection record. That embedded record is the available source
  for the manifest contents.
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
