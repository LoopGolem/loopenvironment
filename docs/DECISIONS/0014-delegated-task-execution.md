# ADR 0014 — Bounded delegated task execution

**Status:** Accepted product direction. The experimental implementation is scoped to the first workspace task.

[ADR 0015](0015-opaque-objectives-and-task-assessment.md) refines the task
contract and leaves the owner delegation, approval and supervision defaults
in effect.

## Context

[ADR 0008](0008-operator-neutral-authority.md) establishes owner-defined authority and
[ADR 0013](0013-loopshell-layout-and-mission-boundaries.md) defines the mediated mission
boundary. The [D.2C workspace profile](../design/LOOPSHELL_V0_8_D2C1_MEDIATED_WORKSPACE.md)
can check exact grants at publication and independently verify the effect.

## Decision

- LoopEnvironment provides scoped execution contexts, operation contracts,
  supervision, observation, and evidence. External orchestration, including
  LoopGolem, owns ongoing responsibilities, planning across tasks, scheduling,
  memory, dependencies, and conversations. LoopEnvironment is independently
  usable with replaceable executors.
- The owner explicitly delegates the execution environment. The default
  product experience is automatic approval for eligible operations and
  autonomous progression. Approval policy and supervision are independent.
  Owners can configure review, paused execution, or supervisor control.
- A trusted authority evaluates current owner policy and issues precise
  LoopBridge grants. An absent, invalid, expired, revoked, or insufficient
  delegation denies the request. Executor or model output supplies proposals.
  Grant issuance and administration stay inside the trusted boundary.
- Distinguish acceptance, proposal, authorization, dispatch, observation,
  confirmation, and task completion. Evidence is checked independently of
  the executor. A structured outcome can ask for clarification or operator
  review. Uncertain effects require reconciliation before further work.

## Consequences

The first [task profile](../design/LOOPSHELL_V0_8_D2D_AGENT_MISSION.md)
uses the Registry accepted revision and a single mediated workspace effect.
A graphical view can consume read-only state with independent grants.
Existing mediation, host isolation, and handoff qualification gates apply.

## Open questions

Owner policy administration, authorized manual review and handoff, and
separate qualification for additional execution profiles require follow-up.
