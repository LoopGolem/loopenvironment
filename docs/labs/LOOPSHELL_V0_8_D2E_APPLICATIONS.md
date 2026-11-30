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
