# ADR 0015 — Opaque objectives and task assessment

**Status** Accepted experimental direction.

## Context

[ADR 0014](0014-delegated-task-execution.md) establishes scoped delegated
execution. The first workspace task recognized a literal document directive
inside the broker. It used the directive to constrain the payload and decide
whether the objective was met. The [D.2C publication verifier](../design/LOOPSHELL_V0_8_D2C1_MEDIATED_WORKSPACE.md)
can confirm a workspace effect independently of that interpretation.

## Decision

- The Registry accepts and versions objective text. Trusted execution profiles
  use the accepted objective's identity and revision, issuer, executor binding
  and expiry. They treat the text as opaque.
- The owner defines the environment and grants. Operators decide which eligible
  operations to request. LoopBridge mediates those operations and checks effects
  through its existing verifiers. The authority check has no dependency on
  an operator's plan or assessment.
- An authenticated operator or external orchestrator assesses the objective.
  Task reporting records the principal and accepted revision. Reported
  completion and independently verified effects have separate fields. A
  confirmed effect alone leaves a task awaiting assessment.
- An owner may enroll structured criteria for an accepted objective revision.
  Trusted profiles may compare supported criteria to independently checked
  evidence within the delegated environment. Operator-proposed criteria
  retain their own provenance. Criteria and reports confer no execution grants.
- Automatic approval and autonomous progression remain the defaults within the
  owner delegation. Supervision, manual review, revocation, publication, and
  graphical preemption retain their independent enforcement boundaries.

## Consequences

This record supersedes the literal authorization and completion rules of the
[first workspace contract](../design/LOOPSHELL_V0_8_D2D_AGENT_MISSION.md).
The [current contract](../design/LOOPSHELL_V0_8_D2D3_TASK_CONTRACT.md) describes
the RPC transition and the shared record used by the application mission.
The deterministic client can still interpret the original demonstration phrase.
Model selection and planning stay outside the broker.

## Open questions

The profiles still need common provisioning and storage across multiple
execution environments, an orchestrator assessment grant, and a review protocol
for owner-selected manual approval. Evidence from independent verifiers
retains the scope and limits of its originating profile.
