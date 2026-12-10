---
name: rwx
metadata:
  version: "0.2.0"
description: >-
  Used to create, modify, or understand an RWX CI/CD config or any other file in
  a `.rwx` directory. TRIGGER when: the user asks about RWX; wants to create or
  modify an RWX config; says things like "CI failed", "CI is red", or "tests are
  failing in CI"; asks "what's failing on my PR / branch / commit?"; wants to 
  run tests or build steps in a sandbox; wants to debug test failures, check a 
  run status, fetch logs/artifacts, or start a run loop.
argument-hint: [optional description, e.g. "CI pipeline with tests and deploy"]
allowed-tools:
  Bash(rwx lint *), Bash(rwx docs *), Bash(rwx logs *), Bash(rwx artifacts *),
  Bash(rwx results *), Bash(rwx whoami), Bash(rwx * --help)
---

# Using RWX

Ensure the user is signed in and on the latest version of the RWX CLI before
getting started: `rwx whoami`

## RWX Run Definition Syntax

When working with RWX, it is extremely important to use the reference
documentation. Run the following command to pull the reference documentation.
The output is already constrained in size, and it is very important to not
truncate the output of this command.

`rwx docs pull /migrating/rwx-reference`

If you encounter a question not covered by these references, use
`rwx docs search "<query>"` to find the relevant documentation page, then
`rwx docs pull` the result.

## Executing Runs

If the user chooses, you can kick off an actual run on RWX:

`rwx run .rwx/<file>.yml --wait`

When the run finishes, results will be shown, and you can iterate until the run
passes.

You do not need to commit or push to invoke a run with RWX, even if the run
definition references a commit sha. RWX will automatically patch the git clone
with the local contents.

## Check CI / run results or status of a branch

If you have been asked to check on run failures or CI failures, or if you have
been asked to check the current run status of the current branch or a given
branch:

`rwx results -h`

## Sandboxes

If the user mentions using a sandbox:

`rwx sandbox exec -- <command>`

## Generate or Modify RWX Config

You may have been tasked with creating, modifying, or understanding/explaining
an RWX CI/CD config for this project. Use the same aforementioned documentation.

When making changes, you can run validation on the config:

    rwx lint .rwx/<name>.yml

# RWX in this repo (local additions)


## Trunk always runs via RWX

Never run `trunk` locally or in `rwx sandbox exec` (not installed there). Run
lint/format with `rwx run .rwx/lint.yml --wait` (after pushing the branch), then
read the `trunk-check-pr` task logs with `rwx logs`. Rerun after fixing.

## Repo CI pipelines and auth

CI definitions live in `.rwx/`:

| File | Trigger | Purpose |
| --- | --- | --- |
| `tests.yml` | github push (main), pull_request, weekly cron, cli | pytest through Captain, codegen checks |
| `lint.yml` | github pull_request, push (main), cli | Trunk lint |
| `integration-tests.yml` | github push (main), pull_request (owner-authored PRs), weekly cron, cli | live-API tests (`-m network`), needs vault key |
| `publish.yml` | github push (tags `v*`), cli | release build |
| `dagger-ref-drift.yml` | cron (weekly), cli, dispatch | Dagger ref drift check |
| `roborev.yml` | `cli` only | advisory roborev review of the branch vs `origin/main`; needs `FIREWORKS_API_KEY` (default vault) |
| `pyright.yml`, `pyrefly.yml` | `cli` only | on-demand type checks, never run on PRs |

## Auth: one injected token per RWX organization

List token names (never values):

    env | grep -E '^RW[XC]_ACCESS_TOKEN_' | cut -d= -f1

Names look like `RWX_ACCESS_TOKEN_<ORG>` (prefix may be `RWC_`); `<ORG>` is the
uppercased org. This repo belongs to `elviskahoro`, so use `*_ELVISKAHORO`. The
CLI reads only `RWX_ACCESS_TOKEN` (or `--access-token`), so pass it per command
instead of exporting, and never print it:

    RWX_ACCESS_TOKEN="$RWX_ACCESS_TOKEN_ELVISKAHORO" rwx whoami   # confirm org

Run, task and log IDs only resolve under the org that owns them; on
not-found/unauthorized, try the other token. Never run `rwx ... --help` with real
credentials in the environment without `env -u <VAR>` (clap prints `[env: ...]`
defaults).

`allowed-tools` pre-approves only plain read-only `rwx` calls. Commands with an
env-var prefix, a pipeline or `mktemp` (including the token-selection and log
examples here) may still prompt for approval.

## Running a pipeline

`rwx run` sends a git patch, so no commit or push is needed (HEAD's closest
ancestor on `origin` must exist). The patch includes unpushed commits, staged,
unstaged and untracked files; `.gitignore`d files are excluded and Git LFS
changes error. `RWX_DISABLE_GIT_PATCH=1` turns it off.

    rwx run .rwx/tests.yml --wait --fail-fast
    rwx run .rwx/tests.yml --target <task-key> --wait   # one task + deps
    rwx run .rwx/pyright.yml --wait --init paths="gtm_linear/client.py"
    rwx run .rwx/pyrefly.yml --wait --init paths="gtm_linear/client.py"
    rwx run .rwx/integration-tests.yml --wait           # live API, vault key

Keep `commit-sha: ${{ event.git.sha }}` in each `on:` trigger and
`ref: ${{ init.commit-sha }}` on `git/clone`; that wiring makes the patch apply.
Use `--json` to parse, `--title` to label.

## Results, logs, artifacts

    rwx runs list
    rwx results <run-id>                                   # status + failures
    rwx logs <run-id> --task <task-key> --output "$(mktemp -d)"
    rwx logs <task-id>
    rwx artifacts --help

A green run is not proof a step worked. Read the logs for steps that talk to
third parties (Trunk prints `Error Encountered`; an empty JUnit glob uploads
nothing and passes unless `--allow-empty-test-results=false`).

## Authoring and debugging

    rwx lint .rwx/<name>.yml                    # run after every edit
    rwx docs pull /migrating/rwx-reference      # syntax reference; do not truncate
    rwx docs search "<query>"; rwx docs pull <path>
    rwx sandbox exec -- <command>               # persistent sandbox
    rwx retry <run-id> / rwx debug <task-id> / rwx ssh <task-id>

Read docs with `rwx docs pull` via Bash, not WebFetch. Also available:
`rwx resolve` / `rwx update` (package and base-image versions), `rwx cancel`,
`rwx dispatch`, `rwx crons`.

## Vaults and secrets

`LINEAR_API_KEY` lives in the `sdk-python-linear-it` vault. A vault needs repo
grants `REPO:**`, `REPO:*/*`, `REPO:main`, "Allow public repositories" on
(UI-only), and for `rwx run` dispatches `rwx vaults access allow --vault <name>
--email <user>`. Branch patterns do not cross `/`. Do not read secrets, and
confirm with the user before changing grants. Details: `.entire/agent-guide.md`
("RWX access", "Creating a vault").
