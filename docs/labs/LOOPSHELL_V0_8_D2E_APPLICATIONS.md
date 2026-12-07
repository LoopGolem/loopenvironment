# V0.8-D.2E.0 — Application interaction in Debian Lab

The experimental `element.summary` RPC returns at most six relevant nodes
per page from a correlated application window. It exposes bounded names and
roles, parent paths, key states including focus, selected interfaces, and
a subset of reported native action labels. Query matching uses role and name.
The response identifies the session, epoch, generation, revision, application,
and window. Parent paths can refer to omitted nodes. A page declares omissions
or incomplete action metadata where detected. All application metadata has
untrusted provenance. Exact values and text use the separately checked
`element.get_value` and `element.get_text` reads.

The existing `desktop.observe` app grant authorizes the projection. Node
references are short-lived and connection-, window-, and session-scoped.
Mutation uses the existing launch or control grant, lease, fresh reference
and per-application action policy. Values may change between observations.
The revision describes broker state. It does not imply an atomic native
AT-SPI tree or exhaustive native event coverage. Use a fresh view after an
effect. Visual capture and private streams retain their own grants.

## Inventory

Inventory came from installed executables and Debian package records.
Current direct observations are limited to the two apps in this experiment.
Entries labeled historical refer to the earlier
[V0.4 results](../LOOPBRIDGE_V0_4.md) and
[V0.6 private profile](../LOOPBRIDGE_V0_6.md).

| Category and installed application | Technology | Semantic support and observed limits |
| --- | --- | --- |
| GNOME Calculator 48.1 | GTK 4 | Correlated frame, buttons and display text. Click actions and dynamic display readback exercised. At least one control advertised an action index AT-SPI could not enumerate. The summary flags those rows. The bounded addition path supports decimal ASCII digits and integer addition. |
| GNOME Text Editor 48.3 | GTK 4 / GtkSourceView | Correlated frame and multiline editable text. Editor launch expects an enrolled workspace document. The editor profile restricts text reads and writes to the intended multiline buffer. |
| Nautilus 48.3 | GTK | Installed and in the existing catalogue. Selection is limited to allowlisted roles and enrolled workspace items. Paths and labels are restricted. Dynamic selection needs a fresh run. Thunar was absent. |
| Firefox ESR 153.7 | Gecko | Historical offline fixture exposes document metadata, input fields, radio buttons and a receipt. Forms are constrained to the verified fixture or configured application policies. General sites and dynamic tree completeness remain unqualified. |
| LibreOffice Writer and Calc 25.2.3 | LibreOffice VCL | Installed. No catalogue entry or verified tree in this run. Text caret, spreadsheet cell references, and action/state support need separate discovery. |
| Foot 1.21, XTerm 398 | Wayland terminal and X11 terminal | Installed. The historical [M1.3 preflight](M1_3_FALLBACK_HUMAN_CONTROL.md) observed missing useful Foot semantics. Shell execution and terminal input remain outside these fixtures. |
| Image editor | — | GIMP, Drawing and Inkscape were absent among the checked candidates. A custom canvas likely needs an application-specific API or separately authorized visuals. |

## Reproduce the graphical task

```sh
python3 -B -m tools.semantic_task_demo
```

Use the existing Debian Lab dependencies for a managed private Sway instance,
including Bubblewrap, Sway, D-Bus, AT-SPI Python bindings, and the two GNOME apps.
The command starts a disposable same-UID headless compositor and an executor
in a separate namespace with the broker socket. The fixture seeds an empty
document through Bridge as the owner. The delegated client launches
Calculator, discovers the controls through the projection, performs four
semantic clicks and checks the display transitions. It then launches the
editor and updates its synthetic buffer. A separate read-only credential
queries the resulting display and buffer. The fixture reports the mutations,
independent readbacks and stale-reference result, then stops the session.

This exercise covers local functional usability. Cross-UID private graphical
security qualification stays **NOT RUN**. The workspace/task authority
profile and the graphical application grants remain separate. Existing D5
and M1.3B classifications and handoff gates remain in force.

## Observed local result

The disposable Debian 13.7 run returned **LOCAL FUNCTIONAL GO**. Five
mediated mutations launched Calculator and produced the display sequence
`2`, `2+`, `2+3`, `5`. The read-only observer independently saw one
result display containing `5`. A reference acquired before the clicks was
rejected as stale. Two mediated mutations launched the editor and replaced
the buffer. The observer matched the synthetic text with SHA-256
`60255ca5f913e1659492e4ef46bda222672cc6f2c489200037f90a5e405d066a`.
The tasks used semantic reads without visual fallback or operator
intervention after setup. The editor proof retains the text in memory
for readback.

## Next applications and measurements

| Order | Representative task | Evidence to capture |
| --- | --- | --- |
| GTK and Nautilus | Edit a synthetic document and select it in an enrolled folder | Mediated call count, readback, stale controls after relaunch, selection reliability |
| Qt | Change and read a widget value in an available disposable Qt application | Roles, value/action coverage, focus and accessibility bridge behavior |
| Firefox | Fill a local form and verify the destination receipt after navigation | Reference invalidation, tree truncation, protected field handling, confirmed state |
| LibreOffice | Edit a Writer paragraph and update a Calc cell with a known expected value | Document identity, selection/context, stable cell lookup, independent readback |
| Electron | Navigate and edit a synthetic UI in an available packaged example | Accessible labels, action support, revision refresh and observer evidence |
| Custom canvas | Identify a simple graphical shape and verify a bounded edit | Semantic gaps, need for separately granted visuals and operator involvement |

Record task verdict, read and mutation counts, usefulness of the projection,
available actions, expected versus observed state, stale-reference handling,
visual fallback and human intervention per representative task. Fix the
first reproducible gap for each profile before expanding the catalogue.

## Reproduce the integrated mission

D.2E.1–D.2E.3 exercise the [generic task contract](../design/LOOPSHELL_V0_8_D2D3_TASK_CONTRACT.md)
with a private, offline Sway session. On the Debian Lab with the existing
Bubblewrap, Sway, D-Bus, AT-SPI, GNOME Calculator and GNOME Text Editor
packages, run from the repository root:

```sh
python3 -B -m tools.application_mission_demo
python3 -B -m unittest discover -s tests -p 'test_application_operator.py'
python3 -B -m unittest discover -s tests
```

The owner enrolls an empty synthetic `report.txt`, offers the opaque
objective through Registry RPC, and grants observation and control over
the two apps. The editor save verifier requires the existing workspace
write grant. Only the disposable workspace is enrolled. The operator
uses its own credentials and a namespace containing the two Bridge
sockets. It accepts the objective, uses the MCP catalogue and application
observations to call the existing Bridge operations, and reports an
assessment. The fixture checks the accepted revision before each mediated
mutation. LoopBridge checks its own grants, live lease, target and fences
at dispatch. Registry and desktop dispatch are separate services in this
fixture. A production integration that needs an atomic Registry revision
fence at desktop dispatch remains open.

The default provider is a **scripted synthetic regression fixture**. Its
choices use the app catalogue and freshly observed controls. The
replaceable operator loop allows one call per decision, a 48-step budget
and a 120-second deadline in this fixture. It makes stale references
visible to the provider for a fresh observation, and stops after a
mutation with uncertain delivery or confirmation. Cancellation is
checked between decisions and before dispatch. In-flight effects follow
the existing broker confirmation and reconciliation rules.

An independent desktop observer reads the Calculator display and the
saved workspace file. The trusted fixture reads the file again after the
session stops. The accepted revision is 3. Calculator showed **65**.
The persisted report held the line `27 + 38 = 65` and matched SHA-256
`96272ad85cb1baf7ed31766711e64293755ea7feeb807c755cc50f876f808a7a`.
The owner criterion matched. The authenticated executor separately
reported completion. The evidence includes confirmed mutation receipts
and the two independent checks. [Recorded mission](evidence/LOOPSHELL_V0_8_D2E3_APPLICATION_MISSION.json)

### Enable a real model

Real-model qualification is **NOT RUN**. The Lab had no configured
authorized model endpoint. The historical Codex/MCP runner requires an
explicit auth file and is a separate experiment. To use the iterative
model path, provision an authorized chat-completions endpoint and a model
that can return one structured JSON decision per turn. This example uses
an already running local endpoint:

```sh
export LOOP_TASK_MODEL_URL=http://127.0.0.1:11434/v1/chat/completions
export LOOP_TASK_MODEL_NAME='your-installed-model'
python3 -B -m tools.application_mission_demo --provider model
```

Set the full `/chat/completions` URL for your endpoint. Use HTTPS for
non-loopback endpoints. When a bearer key is required, provide
`LOOP_TASK_MODEL_API_KEY` through your existing secret mechanism. The
model receives the synthetic objective, scoped tool descriptions and a
bounded window of recent observations. The operator stays in its
namespace. The host relay holds the model key and forwards structured
decisions. The independent checks are the same as in the synthetic run.

## D.2F — Compatibility exercises

```sh
python3 -B -m tools.application_compat_demo
```

- **GNOME Text Editor 48.3.** An authorized semantic text replacement and
  native `page.save` produced the file verified after the session stopped
  in the integrated mission.
- **Nautilus 48.3.** The operator opened the enrolled `drafts` directory and
  selected its single synthetic `report.txt`. A read-only AT-SPI observer
  reported selected child index 0. The selection policy validates the
  launched workspace subdirectory, its frame title and the enrolled entry
  at preparation and dispatch. The proof covers a one-file directory.
  Host path and sidebar labels stay redacted.
- **Firefox ESR 153.7.** An authorized operator used the packaged offline
  form to search for Harbor in North. A separate observer verified result
  rows `R-101` and `R-104`. An expired field reference was refused after
  mutation. The fixture used the private network namespace.
- **LibreOffice Writer and Calc 25.2.3.** Both packages and GTK3 support are
  installed. Disposable catalogue probes did not establish a correlated
  window. A Writer direct-binary launch returned an unknown effect and
  the process exited. The Calc wrapper reported `Failed to open display`
  and exited. No office editing was run. A verified launch path with stable
  process, Wayland window and document correlation is the next dependency,
  followed by readback of a Writer paragraph or Calc cell. The later
  [Writer startup probe](LOOPSHELL_V0_8_D2G1_REAL_MISSIONS.md#libreoffice-writer-startup)
  correlates a private Writer window with AT-SPI and identifies the
  required Debian registry mount.

[Recorded compatibility results](evidence/LOOPSHELL_V0_8_D2F_COMPATIBILITY.json)

These are local functional exercises. New cross-UID task and private
graphical security qualification are **NOT RUN**. D5 remains **PARTIAL**.
The M1.3B preemption classifications remain in force.
