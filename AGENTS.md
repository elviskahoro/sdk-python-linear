# Agent Instructions

Use GitHub Issues for all project task tracking. Create, update, label, and
close issues in the repository's GitHub project. Do not use Beads or `bd`.

## Working issues and labels

Canonical source: https://github.com/elviskahoro/oss-hq/blob/main/AGENT-LABELS.md
(this section is an inline copy; follow it before starting any issue).

gh-dash hides issues labeled `status::*` and `gas-city`, so label hygiene
decides what humans see.

### Labels

| Label | Meaning |
| --- | --- |
| `status::in_progress` | Claimed and being worked on by an agent. Do not pick up. |
| `status::blocked` | Waiting on another issue in this repo ("blocked by #N"). |
| `status::blocked-external` | Waiting on something outside the repo (another repo, upstream, a vendor). |
| `status::deferred` | Parked on purpose; revisit date is in a comment. |
| `needs-human` | A person must decide. Agents must not pick up. |
| `gas-city` | Routed to Gas City. Conductor dispatch must not pick up. |
| `stale-claim` | Claim has no recent heartbeat; reclaimable. |

### Picking up work

1. Never pick up an issue labeled `needs-human`, `status::in_progress`,
   `status::blocked`, `status::blocked-external`, `status::deferred`, or
   `gas-city`.
2. An issue labeled `stale-claim` may be reclaimed. Re-claim it and comment
   that you took over.

### Claiming (required before any work)

1. When you start an issue, claim it first: add `status::in_progress`, assign
   yourself, and leave a one-line "starting" comment.
2. If `status::in_progress` is already present, stop. Two agents must never
   work one issue.
3. Re-read the labels right after claiming. If another agent claimed at the
   same moment, back off.
4. For long-running work, comment periodically so the claim does not become a
   `stale-claim`.

### Releasing

1. When done, put `Closes #N` in the PR body and remove `status::in_progress`
   once the PR is open. Merge closes the issue.
2. If you abandon or fail, remove `status::in_progress` and comment what
   happened and what remains. Never leave a dead claim.
3. If you need a decision you cannot make, remove `status::in_progress`, add
   `needs-human`, and comment the exact question. Do not guess. Never remove
   `needs-human` yourself.

### Blocked and deferred

1. Blocked by another issue in this repo: add `status::blocked`, comment
   "blocked by #N", and release the claim.
2. Blocked by something outside the repo: add `status::blocked-external`,
   comment what you are waiting on, and release the claim.
3. Never set `status::deferred` yourself. Only a human parks work.

## Non-Interactive Shell Commands

Always use non-interactive flags with file operations to avoid confirmation
prompts. For example, use `cp -f`, `mv -f`, `rm -f`, and `rm -rf` where the
target is explicit and the operation is intended.

For commands that may prompt, use non-interactive options such as
`BatchMode=yes` for SSH/SCP and `-y` for package installation.

## Build & Test

**Never run anything locally. All commands (tests, lint, codegen checks,
scripts) run in an RWX sandbox.** The sandbox config is `.rwx/sandbox.yml`
(uv + `uv sync` on Python 3.13, repo cloned). `rwx sandbox exec` syncs local
changes up, runs the command, and syncs changes back. The sandbox persists
between calls, is keyed on git branch + config path, and stops after 30 minutes
idle. Authenticate per command with
`RWX_ACCESS_TOKEN="$RWX_ACCESS_TOKEN_ELVISKAHORO"` (see "RWX CLI" below).

```bash
rwx sandbox exec -- uv run pytest -q                                # test suite (network tests deselected)
rwx sandbox exec -- uv run python scripts/gen_operations.py --check # operations/*.graphql vs _spec.toml
rwx sandbox exec -- uv run python scripts/codegen.py --check        # generated models vs pinned schema
rwx sandbox exec -- uv run python scripts/gen_filters.py --check    # generated filter models vs pinned schema
rwx run .rwx/lint.yml --wait                                         # lint/format: Trunk runs ONLY via RWX
rwx sandbox exec -- uvx add-trailing-comma <changed .py files>        # fix add-trailing-comma Trunk fmt failures
rwx sandbox reset                                                   # discard sandbox state and start fresh
```

**Trunk (lint/format) always runs through RWX, never locally and never in
`rwx sandbox exec`** (trunk is not installed there). Push the branch, then
`RWX_ACCESS_TOKEN="$RWX_ACCESS_TOKEN_ELVISKAHORO" rwx run .rwx/lint.yml --wait`
and read failures with `rwx results <run-id>` / `rwx logs <task-id>`. Fix
formatting by hand to match what the log reports, then rerun.

Trunk's Python formatter is the `add-trailing-comma@4.0.0` plugin
(`elviskahoro/oss-linter-trunk-add-trailing-comma`) configured in
`.trunk/trunk.yaml`, **not `ruff format`** — `ruff format` alone can pass in
the sandbox while Trunk lint still fails, and the two interact (ruff format
collapses some multi-line constructs, after which add-trailing-comma expects
trailing commas on the remaining multi-line defs/calls). When
`rwx run .rwx/lint.yml --wait` reports `add-trailing-comma` failures (the
task log says `✖ N unformatted files`; read it with `rwx logs <task-id>`, not
just the run summary), fix with the sandbox command above
(`uvx add-trailing-comma <changed .py files>` inside `rwx sandbox exec`, per
the never-run-locally rule), then rerun lint. The
`README.md:3:6 trunk/ignore-does-nothing` note is pre-existing and
non-blocking — do not chase it.

Other sandbox commands: `rwx sandbox start --wait`, `push`, `list`, `stop`.
Full-pipeline runs: `rwx run .rwx/tests.yml --wait`. Docs:
https://www.rwx.com/docs/sandboxes. Skill: `rwx skill status|update`.
**Never edit `.agents/skills/rwx/SKILL.md`**: the RWX CLI maintains it, and
local edits make `rwx skill update` skip it. Put repo-specific RWX guidance in
this file (see "RWX CLI" below).

CI core logic (pytest, generated-code checks, lean-install) lives in `ci/`
(Dagger SDK program; `ci/run.sh <test|lean-install|all>`, see
`ci/README.md`). Dagger needs Docker, so from a cloud workspace validate with
`rwx run .rwx/tests.yml --wait`. CI runs pytest through `ci/` inside Dagger;
Captain (`captain run <suite>`, suites in
`.captain/config.yml`) still wraps the network suites; locally keep using `uv run pytest -q`.

## RWX CLI

CI runs on RWX (`.rwx/`). Auth uses per-org tokens injected as
`RWX_ACCESS_TOKEN_<ORG>`; this repo uses the `ELVISKAHORO` one, passed per
command (`RWX_ACCESS_TOKEN="$RWX_ACCESS_TOKEN_ELVISKAHORO" rwx whoami`), never
printed. `rwx run .rwx/<file>.yml --wait` runs a pipeline against the working
tree without committing; `rwx results`/`rwx logs` read output; `rwx lint`
validates configs. Generic RWX guide: `.agents/skills/rwx/SKILL.md` (CLI-managed,
do not edit). Repo-specific details follow.

### CI pipelines (`.rwx/`)

| File | Trigger | Purpose |
| --- | --- | --- |
| `tests.yml` | github push (main), pull_request, weekly cron, cli | pytest through Captain, codegen checks |
| `lint.yml` | github pull_request, push (main), cli | Trunk lint |
| `integration-tests.yml` | github push (main), pull_request (owner-authored PRs), weekly cron, cli | live-API tests (`-m network`), needs vault key |
| `publish.yml` | github push (tags `v*`), cli | release build |
| `dagger-ref-drift.yml` | cron (weekly), cli, dispatch | Dagger ref drift check |
| `roborev.yml` | `cli` only | advisory roborev review of the branch vs `origin/main`; needs `FIREWORKS_API_KEY` (default vault) |
| `pyright.yml`, `pyrefly.yml` | `cli` only | on-demand type checks, never run on PRs |

### Auth: one injected token per RWX organization

List token names (never values):

```bash
env | grep -E '^RW[XC]_ACCESS_TOKEN_' | cut -d= -f1
```

Names look like `RWX_ACCESS_TOKEN_<ORG>` (prefix may be `RWC_`); `<ORG>` is the
uppercased org. The CLI reads only `RWX_ACCESS_TOKEN` (or `--access-token`), so
pass it per command instead of exporting, and never print it. Run, task and log
IDs only resolve under the org that owns them; on not-found/unauthorized, try
the other token. Never run `rwx ... --help` with real credentials in the
environment without `env -u <VAR>` (clap prints `[env: ...]` defaults).

`allowed-tools` pre-approves only plain read-only `rwx` calls. Commands with an
env-var prefix, a pipeline or `mktemp` may still prompt for approval.

### Running a pipeline

`rwx run` sends a git patch, so no commit or push is needed (HEAD's closest
ancestor on `origin` must exist). The patch includes unpushed commits, staged,
unstaged and untracked files; `.gitignore`d files are excluded and Git LFS
changes error. `RWX_DISABLE_GIT_PATCH=1` turns it off.

```bash
rwx run .rwx/tests.yml --wait --fail-fast
rwx run .rwx/tests.yml --target <task-key> --wait   # one task + deps
rwx run .rwx/pyright.yml --wait --init paths="gtm_linear/client.py"
rwx run .rwx/pyrefly.yml --wait --init paths="gtm_linear/client.py"
rwx run .rwx/integration-tests.yml --wait           # live API, vault key
```

Keep `commit-sha: ${{ event.git.sha }}` in each `on:` trigger and
`ref: ${{ init.commit-sha }}` on `git/clone`; that wiring makes the patch apply.
Use `--json` to parse, `--title` to label.

### Results, logs, artifacts

```bash
rwx runs list
rwx results <run-id>                                   # status + failures
rwx logs <run-id> --task <task-key> --output "$(mktemp -d)"
rwx logs <task-id>
rwx artifacts --help
```

A green run is not proof a step worked. Read the logs for steps that talk to
third parties (Trunk prints `Error Encountered`; an empty JUnit glob uploads
nothing and passes unless `--allow-empty-test-results=false`).

### Authoring and debugging

```bash
rwx lint .rwx/<name>.yml                    # run after every edit
rwx docs pull /migrating/rwx-reference      # syntax reference; do not truncate
rwx docs search "<query>"; rwx docs pull <path>
rwx sandbox exec -- <command>               # persistent sandbox
rwx retry <run-id> / rwx debug <task-id> / rwx ssh <task-id>
```

Read docs with `rwx docs pull` via Bash, not WebFetch. Also available:
`rwx resolve` / `rwx update` (package and base-image versions), `rwx cancel`,
`rwx dispatch`, `rwx crons`.

### Vaults and secrets

`LINEAR_API_KEY` lives in the `sdk-python-linear-it` vault. A vault needs repo
grants `REPO:**`, `REPO:*/*`, `REPO:main`, "Allow public repositories" on
(UI-only), and for `rwx run` dispatches `rwx vaults access allow --vault <name>
--email <user>`. Branch patterns do not cross `/`. Do not read secrets, and
confirm with the user before changing grants. Details: `.entire/agent-guide.md`
("RWX access", "Creating a vault").

## Landing PRs

PRs land with a squash merge through the GitHub CLI.

- Merge only when the user has approved landing — an explicit ask, or a
  yes after CI is green. Merging is never automatic and is
  irreversible, so otherwise stop after opening the PR.
- Merge with `gh pr merge <pr-number> --squash` (a number, not a URL or
  branch name). Always pass `--squash`; never `--merge` or `--rebase`.
  Never pass `--auto` unless the user asks for it.
- Check once: `gh pr view <pr-number> --json state,mergeStateStatus` (or
  `gh pr checks <pr-number>`). Report the state and stop. Never poll in a
  loop.
- Never use `--admin` to bypass branch protection.
- If the merge is blocked (failing checks, required review, conflicts),
  report the blocker and let the user decide; push a fix to the PR branch
  if asked.
- Refuse to merge from main or a protected branch.
- A `Closes #N` line in the PR body auto-closes the issue when the PR
  merges. Do not close the issue by hand beforehand.

## Architecture Overview

`gtm_linear` is a typed SDK over Linear's GraphQL API: `client.py` owns the
HTTP transport and the error contract, `queries.py`/`mutations.py` expose the
typed read/write paths, `pagination.py` drives cursor connections, and
`workflow.py` is the CLI-friendly facade. Everything under
`gtm_linear/_generated/` is produced by
`scripts/codegen.py` from the pinned SDL in `schema/` and the operations in
`operations/` — never edit generated files by hand; regenerate instead.

## Conventions & Patterns

- Generated code is lint-ignored (see `.trunk/trunk.yaml`); fixes belong in the
  generator, and `codegen.py --check` fails CI on drift.
- Errors raise the typed hierarchy in `exceptions.py`; no bare `KeyError`/`ValueError`
  from the transport layer.
- `ruff.toml` and `pyrightconfig.json` at the repo root are repo-local copies
  of the shared oss-linter-trunk plugin configs (once present they supersede
  the plugin's exported ones); re-copy their base sections on plugin upgrades.
- Tests intentionally exercise `_private` internals and use `assert` — scoped
  per-file ignores in `ruff.toml` cover this; do not add per-line noqas for it.
- RWX CI changes: a green run is not proof a step worked. Read the task's
  logs (`rwx logs`) for steps that talk to third parties; the Trunk CLI
  prints `Error Encountered` (usually with a nonzero exit, but check the
  banner too), and an empty JUnit glob uploads nothing and passes unless
  `--allow-empty-test-results=false`. The workspace has no `.git`, so
  `trunk flakytests upload` needs `--use-uncloned-repo` plus the `--repo-*`
  overrides. A new vault must have "Allow public repositories" on
  (UI-only) and, for `rwx run` dispatches, an `rwx vaults access allow
  --email` entry for the account user. See `.entire/agent-guide.md`,
  "Creating a vault".



<!-- entire-agent:begin -->
Read .entire/agent-guide.md for this repository's workflow, source inspection, and verification guidance.
@.entire/agent-guide.md
<!-- entire-agent:end -->

Live-API tests (`-m network`) need the vault key: push the branch, then
`rwx run .rwx/integration-tests.yml --wait` (see `.entire/agent-guide.md`,
"RWX access").

## Pullfrog (automated CI fixes)

Pullfrog runs on RWX (`.rwx/pullfrog.yml`, required status `RWX: pullfrog-approval`):
it reviews same-repo PRs and posts no comments. The rules below apply to any
Pullfrog or agent fix commit pushed to PR branches. CI stays the independent gate
(see elviskahoro/flox-conductor-sandbox#111):

- Before pushing, run `uv run pytest -q`; do not push a fix you have not run.
- Make at most 3 automatic fix attempts per PR, then stop and comment with
  what failed. Do not retry the same fix in a loop.
- Never weaken, skip, delete, or loosen tests/assertions to get a check green.
  If a test looks flaky or wrong, say so in a comment and leave it to a human.
- The automated Pullfrog fix bot must not edit `.rwx/`, `.github/`, vault or
  branch-protection configuration.
- Interactive agents working an owner-assigned issue may edit `.rwx/` (and
  `.github/` workflows) on their own PR branch to fix CI infrastructure
  failures, including runner sizing (`defaults.runner` cpus/memory; RWX
  rejects some combinations such as 2 CPUs with 32 GB, so raise them
  together, e.g. 8 CPUs / 32gb). Before pushing, run `rwx lint`, run the
  gate (`rwx run .rwx/pullfrog.yml --init pr=<n> --init ref=<sha> --wait`),
  and read the task logs. Vault, secret, and branch-protection edits stay
  human-only for everyone.
- Do not add secrets or touch the `sdk-python-linear-it` vault. Integration
  tests are gated to PRs authored by the repo owner or by `github-actions[bot]`
  on `release/v*` branches (the gate in `.rwx/integration-tests.yml` checks
  the PR author, not the commit author),
  so they skip Pullfrog-authored PRs — but a Pullfrog-pushed fix commit on a
  human-authored PR still triggers the live-API suite and resolves the vault
  key unattended, which is why the pre-push `pytest -q` applies to every
  push, not only Pullfrog-authored ones.

The RWX `pullfrog-approval` gate (`.rwx/pullfrog.yml`) reviews same-repo PRs to
main and fails unless the verdict approves. Manual run:
`rwx run .rwx/pullfrog.yml --init pr=<n>`.

To retrigger the gate, rerun it with the RWX CLI
(`RWX_ACCESS_TOKEN="$RWX_ACCESS_TOKEN_ELVISKAHORO" rwx run .rwx/pullfrog.yml --init pr=<n> [--init ref=<sha>] --wait`).
Pullfrog is not triggered by `@pullfrog` PR comments.

If the gate log says `PROVIDER UNAVAILABLE` (`Add credits to continue`), the
model provider is out of credits and there is no verdict. Top up credits, rerun
the gate on the PR head (`--init pr=<n> --init ref=<sha>`), then rerun the
release workflow. Do not merge with `--admin` unless the owner approves.

## Roborev review gate

`roborev` is not installed in cloud sandboxes. Commit, then run
`RWX_ACCESS_TOKEN="$RWX_ACCESS_TOKEN_ELVISKAHORO" rwx run .rwx/roborev.yml --wait`
(dispatch-only; uses `.roborev.toml` and the `AI_GATEWAY_API_KEY` and
`GATEWAY_MODELS` in the `code-review` vault). It reviews `merge-base(origin/main, HEAD)..HEAD` and fails
unless roborev prints `Review Passed`; read findings with `rwx results` /
`rwx logs`. Record "skipped" only if `rwx` itself is unavailable.

## PR issue links

PR bodies need `Closes #N`, `Refs #N` (partial work), or `No issue: <reason>`.
`.rwx/check-pr-issue-link.yml` (`scripts/check-pr-issue-link.sh`) enforces it;
bot-authored PRs are skipped. The check is advisory until made a required check.
