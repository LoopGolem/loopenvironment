# D.2G.1 — Real operator missions and scoped runtime

The authorized dedicated ChatGPT login advertised `gpt-6.2-sol` as its
default model. Codex CLI 0.172.0 used that model with low reasoning effort
inside the D.2G namespace. The fixture offered objectives and scoped grants.
The model chose all application tools. The owner performed the initial
login separately. There was no human intervention during execution.

| Mission | Operator phase | Reads / mutation attempts / confirmed | Independent result |
| --- | ---: | ---: | --- |
| A, Calculator and Text Editor | 96.839 s | 44 / 11 / 10 | Calculator displayed 65 and the saved report contained the equation. |
| B, offline Firefox | 53.019 s | 17 / 6 / 6 | The final catalogue results contained R-101 and R-104. The persisted report matched their names and counts. |
| C, Nautilus | 54.201 s | 19 / 2 / 2 | The enrolled `drafts/report.txt` was independently observed as selected. |
| C, extended policy | 78.105 s | 27 / 2 / 2 | A one-hour mission with a 600-second delegation completed and recorded one automatic lease renewal. |

The workspace observer and a disk read after session stop agreed for
both persisted reports. Owner RPC independently rechecked the confirmed
mutation IDs. The four operator assessments were `completed` and are
bound to accepted objective revisions. Mission A recovered from one
refused editor open. No uncertain mutation or runtime timeout appeared
in the four runs. The evidence retains the observation and assessment
provenance, tool activity, timing, and available usage counters.
[Real mission evidence](evidence/LOOPSHELL_V0_8_D2G1_REAL_MISSIONS.json)

These four runs were recovered from the unpublished `d277b58` worktree
on top of merged PRs #47–49. The dedicated profile still reported
`Logged in using ChatGPT`. An auth-free probe of the isolated MCP
configuration passed before the follow-up run.

## Reproduce

From a Debian Lab checkout with the [dedicated operator setup](LOOPSHELL_V0_8_D2G_REAL_AGENT.md#activate-mission-a):

```sh
operator_profile="$HOME/.local/state/loopenvironment/operator-codex"
env CODEX_HOME="$operator_profile" codex login -c cli_auth_credentials_store=file status
python3 -B -m tools.application_mission_demo --provider codex --probe
for mission in calculator browser files; do
  python3 -B -m tools.application_mission_demo --provider codex --mission "$mission" \
    --auth-file "$operator_profile/auth.json" --model gpt-6.2-sol \
    --seconds 165 --max-steps 80 || break
done

python3 -B -m tools.application_mission_demo --provider codex --mission files \
  --auth-file "$operator_profile/auth.json" --model gpt-6.2-sol \
  --seconds 3600 --delegation-seconds 600 --max-steps 60

python3 -B -m unittest discover -s tests
```

## Owner-supplied objective

The local runner accepts an opaque UTF-8 objective of up to 2,048 bytes
and a set of catalogue apps selected by the owner. The same profile
supports the confined Codex and chat-completions decision providers.
An optional relative artifact path seeds an empty file in the disposable
workspace. A write grant covers that disposable workspace. It must be
requested explicitly for custom missions, including native editor save.
The runner records the independent live and post-stop artifact read and
checks an optional owner-supplied SHA-256. The local GO classification
requires a matching criterion and a separate completed assessment.
Mission output for a custom objective excludes its text. The temporary
workspace is removed when the runner exits. The emitted contract
retains the independent readback digest and operation references.

```sh
objective_dir=$(mktemp -d)
printf '%s\n' 'Use GNOME Text Editor to edit the enrolled notes.txt. Replace its contents with exactly the line Scoped execution ready. followed by a newline. Save from Text Editor and verify the saved document.' > "$objective_dir/objective.txt"
digest=$(printf '%s\n' 'Scoped execution ready.' | sha256sum | cut -d ' ' -f 1)
operator_profile="$HOME/.local/state/loopenvironment/operator-codex"
python3 -B -m tools.application_mission_demo --provider codex \
  --objective-file "$objective_dir/objective.txt" --app editor \
  --artifact notes.txt --expected-sha256 "$digest" --workspace-write \
  --auth-file "$operator_profile/auth.json" --model gpt-6.2-sol \
  --seconds 165 --delegation-seconds 150 --max-steps 36
```

The follow-up run took **146.615 s** with 18 reads, five confirmed
mutations, two lease control calls and one renewal. Codex chose
the native Text Editor save action twice. An independent observer
and the post-stop file read agreed on the 24-byte artifact. Its
SHA-256 satisfied the owner criterion. The owner separately rechecked
all five operation IDs. The reporter recorded one CLI turn,
300,107 input tokens, 258,816 cached input tokens and 987 output
tokens. The exact count of provider inference requests is unavailable.
[Custom mission evidence](evidence/LOOPSHELL_V0_8_D2G1_CUSTOM_OBJECTIVE.json)

The follow-up local scripted Calculator run reproduced 65 and the
persisted equation. The scripted compatibility run reproduced both
Nautilus selection and the offline Firefox results.

```sh
python3 -B -m tools.application_mission_demo
python3 -B -m tools.application_compat_demo
python3 -B -m unittest discover -s tests -p 'test_trusted_registry_rpc.py'
```

## Runtime limits

The disposable Codex profile defaults to a one-hour mission. An explicit
`--seconds` accepts up to 86,400 seconds, and a shorter
`--delegation-seconds` bounds owner-issued desktop grants independently.
Registry objective and policy expiry are provisioned for the run. The
trusted gateway opens a short Registry connection for each check. The
desktop connection and both provider relays are provisioned against
the mission window. Earlier Registry, grant, or lease expiry takes
precedence. The reference-provider demo retains its shorter experimental
profile.

Control leases remain at most 180 seconds. Renewal uses the same
authenticated desktop principal, connection, epoch and generation.
The trusted MCP gateway checks the current objective revision before
requesting renewal and bounds renewal by the mission and delegation.
The desktop enforces current live grants, pending state, lease validity,
and revocation under its session lock. A missed or revoked lease requires
fresh admission. Renewal never issues a grant. Closing the connection
releases the lease.

Mutation budgets default to 60 seconds across adapter preparation,
submission and confirmation. `--operation-seconds` sets a default and
`--capability-timeout capability=seconds` sets an individual cap.
The gateway bounds MCP tool attempts and retained output independently.
The model relay can enforce a per-decision deadline. Codex HTTPS egress
enforces the separately configurable `--model-idle-seconds` progress
limit, tunnel byte caps, and mission deadline. Absolute per-inference
timing for a streaming, opaque provider connection requires a
provider-aware cancellation signal. Cancel with Ctrl-C. The gateway
stops further work on an uncertain effect. A pre-dispatch timeout
leaves no effect intent. A timeout after submission retains an
uncertain intent until reconciliation.

The extended-policy run exercised provisioning and renewal. A 24-hour
soak, safe refresh of short-lived provider auth, restart recovery,
supervised long-run cancellation, and production ingress remain
qualification work.

## Registry revocation and desktop dispatch

The gateway calls `objective.execution` before a mutation or lease
renewal. The Registry checks current read permission, exact recipient
and accepted revision, executor availability and the objective deadline
in one transaction. The response omits objective text. A suspension,
revocation, policy change or expiry can still take effect after that
transaction ends while the desktop RPC is queued or the adapter is
preparing. The desktop acquires its own session lock, rechecks
the lease, grants and references, journals the intent and dispatches.
That lock does not track the Registry commit order. A revoked
objective can therefore reach the adapter through this window.

Production needs a single ordered admission fence for the accepted
objective revision and desktop submission. One implementation is to
bind the objective and executor to the desktop operation at the
trusted broker, then run the last accepted-revision check and the
irreversible dispatch claim under a shared revocation interlock.
For separate services, revocation must be applied at that same fence
and acknowledged there before reporting success. Operations crossing
first can leave a confirmed effect or an uncertain in-flight effect.
Committed effects require evidence-based reconciliation. Another
preflight Registry read cannot close the race.

## LibreOffice Writer startup

```sh
python3 -B -m tools.writer_startup_probe
```

The trusted Debian diagnostic launches Writer with GTK3 in a fresh,
network-isolated Sway namespace. The installed package symlinks
`/usr/lib/libreoffice/share/registry/main.xcd` to
`/etc/libreoffice/registry/main.xcd`. With the default mounts, Writer
exits on a UNO runtime exception before producing a window. With only its
registry additionally mounted read-only, the diagnostic handles one
first-start restart (exit 81) and finds one Wayland
`libreoffice-writer` window and one AT-SPI frame with the same PID.
This is a trusted startup probe. Mediated Writer launch, document
correlation and editing remain open.

The [external client contract](../design/LOOPSHELL_V0_8_D2D3_TASK_CONTRACT.md#external-client-handoff)
describes current discovery, supervision and evidence interfaces.

This is local functional evidence. D5 is PARTIAL. The independent M1.3B
gates still apply. New cross-UID task and private graphical security
qualification are NOT RUN.
