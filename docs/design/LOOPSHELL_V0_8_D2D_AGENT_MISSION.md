# V0.8-D.2D — Bounded autonomous workspace task

> Historical D.2D.1–D.2D.2 record for `workspace-task/1`. For current
> behavior and reproduction, see the [D.2D.3 contract](LOOPSHELL_V0_8_D2D3_TASK_CONTRACT.md).


**D.2D.1 — IMPLEMENTED and LOCAL FUNCTIONAL GO** on the disposable same-UID
workspace fixture with a Bubblewrap-confined executor. **D.2D.2 — IMPLEMENTED**
for the planner contract and HTTP adapter, with local synthetic transport
validation. Live model execution and new cross-UID qualification are
**NOT RUN**. [Architecture decision](../DECISIONS/0014-delegated-task-execution.md) ·
[Workspace capability](LOOPSHELL_V0_8_D2C1_MEDIATED_WORKSPACE.md) ·
[Historical D.2C.2 qualification](../labs/LOOPSHELL_V0_8_D2C2_CROSS_UID_WORKSPACE.md)

## Run the disposable task

From the repository root on Linux with Python 3 and a working unprivileged
Bubblewrap installation:

```sh
python3 -B -m tools.workspace_task_demo \
  --objective 'Create a document containing: LoopEnvironment autonomous execution demonstration.'
```

The fixture enrolls a disposable resource, registers an executor, and offers
the objective via Registry RPC. It runs the executor in separate namespaces
with the source code and only the selected LoopBridge socket mounted.
The executor receives its own synthetic credential through a private stream.
The trusted fixture separately authenticates an observer, checks the ledger,
and compares the staged and published inode and the published SHA-256. The
fixture cleans up its temporary resources after the run. The JSON reports
the independent check, identifiers, and ledger events.

The local demonstration accepted Registry revision 3 and admitted the
attempt paused at ledger revision 1. Preparation, dispatch, observation,
and confirmation appeared at revisions 4, 5, 6, and 7. The independent
file and ledger comparison matched SHA-256
`3b50d56a1a73f70c9c14ff55d82c1128aa0e778a45fea48fa1d9205110cce89e`.
A separate paused run stopped at revision 1 with effect `none`.

Add `--paused` to leave the attempt at paused admission before the disposable
fixture exits. The reference client supports a configured endpoint and
prompts for the principal's credential:

```sh
python3 -B -m tools.workspace_task --socket "$BRIDGE_SOCKET" run "$OBJECTIVE_ID"
python3 -B -m tools.workspace_task --socket "$BRIDGE_SOCKET" status "$ATTEMPT_ID"
```

Supply `--service PID UID GID` before the subcommand for explicitly
provisioned cross-UID ingress. The client checks the kernel peer identity.
A trusted provisioner must first configure the pinned workspace profile,
its Registry grants, and the owner delegation.

## Task contract and authority

The experimental JSON-RPC version is `workspace-task/1`. The Registry
objective ID and accepted revision identify a task. The Registry supplies
objective text and executor identity after authentication. Each delegated
profile explicitly provisions one opaque environment ID, enrolled resource,
executor principal and registration, objective issuer, separate grant
issuer, and deadline. The capability catalogue contains the bounded
`workspace.document.create` operation. A trusted profile can optionally
provision independent supervisors and read-only observers.

| RPC | Required input | Result |
| --- | --- | --- |
| `task.catalogue` | Objective ID, accepted revision, executor ID | Authorized capability, opaque environment and resource ID, payload bound, approval and supervision modes |
| `task.propose` | Same binding, environment, capability, resource, UTF-8 content, SHA-256 digest, attempt ID, request ID, TTL | Exact grant issuance and durable paused admission, or a structured fault |
| `task.status` | Attempt ID and exact audit grant | Redacted task projection with policy and request provenance, ledger revisions for preparation and dispatch, observed and confirmed revisions, and a verdict |

The existing `effect.*` methods handle status, audit, step, continue,
pause, and cancellation, subject to individual grants. The admission
event records the policy ID in the existing workspace ledger. Keep an
environment ID stable for the lifetime of its immutable delegation. Use a
fresh ID for changed policy. There is one task admission per accepted
objective revision. An exact receipt replay requires current pinned grants;
a changed scope, digest, request, or attempt never inherits the decision.

The trusted broker checks the accepted objective, enrolled issuer and
executor, current delegation, explicit resource, payload digest and TTL.
This profile supports only the literal `Create a document containing: <text>`
directive. The broker matches the proposal against the exact owner-authored
text before issuing grants. An unrelated objective returns
`unsupported_objective`, and a directive without content returns
`clarification_required`. The broker issues the existing exact workspace
grants under the same identity mutex as Registry, grant generation checks,
and the publication fence.
The grant issuer is distinct from the executor. The executor has no
issuance endpoint or issuer credential. Revocation through the trusted
profile invalidates outstanding mutation grants at the existing fence.
Independently granted observation remains available through its deadline.
The policy and grants are provisioned explicitly on startup. Restart
recovery inspects retained workspace evidence. Reopening a task projection
after restart requires explicit read grant reissuance.

Automatic approval is the default in a valid owner delegation.
`approval='manual'` returns `operator_review_required` before grant issuance.
A reviewed-resume protocol is an extension point. Supervision is independent.
Admission is paused in both execution styles. The default
`supervision='autonomous'` lets the executor explicitly call `continue`.
With `supervision='supervised'`, only a separately configured supervisor
can advance. A configured supervisor retains independent step, pause,
continue and cancel rights.

The server projects `completed` when the ledger shows dispatch, independent
observation and durable confirmation, and the verified digest matches the
literal directive in the accepted objective. A historical confirmed effect
without that match remains confirmed and returns `operator_review_required`
as its task outcome.

While the ledger shows paused supervision, `task.status` checks the current
delegation, objective binding, pinned grants, deadlines and availability of
a valid advance grant. Its outcome is `authorization_denied` for revoked or
missing authority and `expired` for expired authority. The projection leaves
the recorded supervision, revision and effect intact. A valid read grant is
still required. Confirmed effects and matching completed outcomes remain
readable under that grant after mutation authority ends.

Other outcomes include cancelled, failed, and uncertain. Lost replies can
be investigated through separately authorized status and audit. The
reference client sends a single advance and leaves uncertain work for review.

## Planner interface and live configuration

A planner receives the authorized objective and a capability catalogue.
It returns a JSON proposal with exactly `operation`, `resource_id` and a
`payload` containing `content`, or an explicit unsupported or clarification
outcome. The executor independently validates the shape, target, UTF-8
limit and digest before submitting the proposal. The broker evaluates it
again under the delegation. Local plan failures and results omit document
bytes, private paths, credentials, and raw provider responses.

The deterministic planner interprets the documented document-creation
phrase. The optional adapter performs one non-streaming chat-completions
request with a bounded response and deadline. Cancellation terminates the
local HTTP helper. For the disposable demo, the fixture relays one
planning exchange to the configured endpoint, and the namespace-confined
executor retains its local-only network view. Authorize sending the
synthetic input to the configured endpoint before use.

```sh
export LOOP_TASK_MODEL_URL=http://127.0.0.1:11434/v1/chat/completions
export LOOP_TASK_MODEL_NAME=your-installed-model
python3 -B -m tools.workspace_task_demo --planner llm
```

Use an explicit HTTPS chat-completions URL for a non-loopback provider.
If the endpoint requires a bearer key, inject `LOOP_TASK_MODEL_API_KEY` into
the process environment using your approved secret mechanism. The adapter
uses the key only on the configured request, skips redirects, and neither
prints the key nor passes it into the sandbox. LoopBridge has no provider
dependency. The [Ollama compatibility contract](https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx)
is one endpoint option. Local validation used a loopback fake provider.
The HTTP adapter made one request and completed the mediated effect with
the isolated relay fixture. Focused tests also checked malformed and
out-of-scope responses, secret redaction, timeout and cancellation.
