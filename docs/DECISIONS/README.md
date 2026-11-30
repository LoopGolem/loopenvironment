# Architecture decision records

ADRs preserve **why** a decision was made, its status, and what remains undecided. They are not implementation checklists or proof that a feature already works.

**Current interpretation:** [ADR 0010](0010-linux-environment-not-os.md) supersedes ADR 0001's standalone-OS requirement. LoopEnvironment runs on existing Linux with LoopBridge at the center and optional images. [ADR 0008](0008-operator-neutral-authority.md) maintains principal-neutral authority and [ADR 0009](0009-native-loopteach.md) sets the direction for native LoopTeach. Earlier ADR texts remain preserved.

[ADR 0011](0011-session-presentation-and-operator-shell.md) establishes independent private sessions, a separate presentation plane, streaming as the initial presentation path and the LoopEnvironment Shell as an authorized supervision client.

[ADR 0012](0012-trusted-service-identity-boundary.md) accepts the **architectural direction** of a distinct Linux service identity for the private-session runtime (D1). Implementation and qualification are pending; the host security gate remains PARTIAL.

[ADR 0013](0013-loopshell-layout-and-mission-boundaries.md) refines the graphical Shell under ADRs 0008 and 0011: fixed-region layout, mediated commands, mission/session/view distinctions and staged V0.8 implementation.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-os-product-boundaries.md) | Independent agent-oriented operating system | Superseded by 0010 (historical) |
| [0002](0002-native-loopbridge.md) | Native, provider-neutral LoopBridge | Accepted |
| [0003](0003-open-source-and-licensing.md) | Open development and Apache-2.0 for original work | Accepted |
| [0004](0004-desktop-and-human-observation.md) | Real GUI, semantic-first control, human observation | Accepted |
| [0005](0005-security-and-transport.md) | Permissioned bridge, transport independence, local-first | Accepted |
| [0006](0006-mandatory-agent-mediation.md) | Mandatory LoopBridge mediation and agent isolation | Accepted |
| [0007](0007-unified-input-mediation.md) | Unified input mediation and distributed enforcement | Accepted; clarified by 0008 |
| [0008](0008-operator-neutral-authority.md) | Owner/principal-neutral authority and delegated takeover | Accepted |
| [0009](0009-native-loopteach.md) | Native LoopTeach and persistent application semantics | Accepted product direction |
| [0010](0010-linux-environment-not-os.md) | Agent-oriented Linux environment, central LoopBridge, optional image | Accepted; supersedes 0001 |
| [0011](0011-session-presentation-and-operator-shell.md) | Independent session presentation and operator supervision | Accepted — architectural direction |
| [0012](0012-trusted-service-identity-boundary.md) | Dedicated private-session Linux service identity | Accepted — design only; not deployed |
| [0013](0013-loopshell-layout-and-mission-boundaries.md) | LoopShell layout and mediated mission/session interface | Accepted direction; unimplemented |
| [0014](0014-delegated-task-execution.md) | Bounded delegated task execution | Accepted direction |
| [0015](0015-opaque-objectives-and-task-assessment.md) | Opaque objectives and task assessment | Accepted experimental direction |

## ADR workflow

New records follow the pattern: **Context**, **Decision**, **Consequences**, **Open questions**, **Status**.

Accepted product principles should not be silently replaced by choosing a particular toolkit or library. Technical choices (Linux base, compositor, RPC framework, implementation language, virtual display, capture protocol) require a new ADR after experiments.

When a decision changes, leave its history intact and add a superseding record explaining the change. Keep documents and the roadmap synchronized with adopted decisions.

ADRs describe architecture only. Production readiness depends on implementation, tests, and independent security review.
