# V0.8-D.2D — Proposed supervised agent mission

**Proposed.** The first experiment would have an autonomous client select a
structured plan from a bounded natural-language objective and request one real
workspace effect. Start with a deterministic planner so planning and permission
checks can be reproduced offline. A person, deterministic software or an
LLM-backed client can serve as the executor behind the same authenticated
contract. Planner choice and execution location convey no authority.

Natural-language objective → structured plan → capability request →
separate authorization → supervised execution → independently verified result.

Reuse the Registry objective lifecycle and the opt-in `workspace-effect/1`
profile. The only proposed effect is `workspace.document.create` in one
pre-enrolled disposable resource. The planner is a client outside the trusted
service. LoopBridge remains the mandatory path for the protected effect, and
the Linux workspace boundary stays in force. The proposal follows the
accepted owner, mediation and Shell architecture. [Cross-UID evidence](../labs/LOOPSHELL_V0_8_D2C2_CROSS_UID_WORKSPACE.md) ·
[Capability contract](LOOPSHELL_V0_8_D2C1_MEDIATED_WORKSPACE.md) ·
[ADR 0006](../DECISIONS/0006-mandatory-agent-mediation.md) ·
[ADR 0008](../DECISIONS/0008-operator-neutral-authority.md) ·
[ADR 0013](../DECISIONS/0013-loopshell-layout-and-mission-boundaries.md)

## Responsibilities and transitions

| Stage | Proposed behavior |
| --- | --- |
| Objective | An authorized initiator delegates a natural-language objective through the Registry. The planner receives the objective and its accepted revision within the executor's granted scope. Acceptance establishes receipt of the objective. |
| Planning and request | The client selects an operation from the single-capability profile or reports an ambiguous or unsupported objective. It submits a bounded proposal with the objective ID and accepted revision, executor, opaque resource ID, proposed attempt and request IDs, requested TTL, expected payload digest and a success criterion. The authorized approval path gets the canonical payload needed to verify the binding. Edits to the operation, scope or payload require a new proposal and review. |
| Authority | An authenticated owner or separately authorized delegate reviews the exact request. An independent trusted provisioner issues scoped, expiring `authorize` and `perform` grants and the separate control and observation grants needed for the experiment. LoopBridge validates current Registry bindings and exact grants at admission and at the effect boundary. The planner has permission to propose work. The issuing credentials and interface remain outside its authority. |
| Supervision | Admission starts paused. An authorized executor or supervisor advances preparation and publication under the existing per-action grants. The supervisor can pause or cancel within the documented boundary, and the issuer can revoke. The attempt records durable intent, current stage and the decision-time fence. |
| Effect execution | The trusted adapter prepares the bytes and publishes using the fixed no-replace operation in the pinned resource. The planner operates through authenticated LoopBridge requests with an opaque resource ID. |
| Confirmation | The adapter inspects the published inode and records observations and confirmation separately from dispatch. A trusted verifier outside the planner correlates the authorized scope, expected payload digest and durable operation with independent filesystem and ledger observations. Missing or conflicting evidence leaves the result uncertain and blocks automatic redispatch. |
| Mission completion | A separately authorized mission decision compares the verified effect with the objective's declared success criterion and records the verdict and evidence reference. A receipt reports command history. An effect confirmation and the mission verdict remain distinct even in this single-effect experiment. Denied, cancelled, expired or uncertain attempts produce explicit outcomes and can require operator review. |

Bound the experiment to one objective revision, one valid proposal and one
authorized effect per mission. Set an overall deadline with a bounded wait
for approval and execution. A lost reply can be resolved by authorized
receipt retrieval. New work after rejection, expiry or interruption requires
a separate decision, fresh identifiers and exact grants. The experiment
should stop in a visible review state if the effect remains uncertain.

## Observer view

A proposed read-only mission view in LoopShell or the structured client
would correlate the allowed objective and revision, current plan and target,
approval state and expiry, attempt progress, and result. Use the granted
Registry, status and audit projections to show who proposed, approved and
advanced the operation when those identities are visible to the observer.
Render awaiting approval, paused, preparing, publishing, confirmed,
reconciled, denied and uncertain states explicitly. Show mission completion
only when its recorded verdict is available. A stale projection after
disconnect should refresh from authorized snapshots before presenting a
current state.

The observer's grants govern visibility of objective text, scope and
audit evidence. The proposed view can show a redacted objective summary and
an approved digest or evidence reference where allowed. Private paths, raw
document bytes and credentials stay out of the view. Control remains a
separately granted operation. Opening observation leaves the active
controller and actuation mode unchanged. [LoopShell mission and session model](LOOPSHELL_V0_8.md)

## Proposed acceptance outline

| Gate | Evidence required before experimental GO |
| --- | --- |
| Plan selection | Start with a natural-language objective. Observe the deterministic client generate a schema-valid proposal for the enrolled resource without an operator constructing the RPC. Demonstrate an unsupported or ambiguous objective stops without dispatch. |
| Independent authority | Capture acceptance, the separately authenticated approval decision and the exact granted scope. Withhold approval and attempt a self-grant or changed scope, revision or payload. Show denial and an absent final document. |
| Supervised real effect | On an approved isolated disposable profile, observe the paused attempt, private staging after preparation, and one publication after a distinct authorized advance. Demonstrate a pre-publication stop and a post-publication control request with the original effect retained. Verify direct access denial from the new client's actual execution context. |
| Independent confirmation | Match the exact operation and expected digest in filesystem and durable ledger evidence. Exercise lost transport or broker interruption, and show that uncertain attribution does not advance mission completion or trigger effect replay. |
| Observable mission | A separately authorized observer can follow objective, plan, authorization, progress, verified result and mission verdict. Demonstrate denied control, scoped redaction and correct state after a reconnect. |
| Review and cleanup | Reconcile publication counters with authorized attempts, review the sanitized record independently and complete separately approved fixture cleanup. Keep the result scoped to the demonstrated planner, capability and environment. |

Open design questions include the proposal format, the holder of the mission
completion decision and the storage and projection of mission state. The
outline leaves model choice, runtime integration and UI implementation for
later review. Any real-model run would need its own evidence.
