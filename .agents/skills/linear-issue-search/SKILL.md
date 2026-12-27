---
name: linear-issue-search
description: Use when searching Linear issues for a specific team and you might otherwise conclude nothing exists. Covers team-filter verification, synonym expansion, and listing recent open issues before any not-found claim.
---

# Linear issue search (team-scoped)

Agents often miss issues because a team filter silently returned other teams' rows or because the first keyword did not match the title.

## CLI (`gtm-linear search`)

1. Always pass `--team KEY` when the user names a team (Email, MSG, AI, etc.).
2. Pass context synonyms with repeatable `--also TERM` (e.g. payment context → `--also invoice --also "payment failed"`).
3. Read stderr for `warning: team filter … dropped … hit(s) from other team(s)` — those rows were excluded on purpose.
4. Before telling the user nothing exists, read the not-found footer: `searches tried`, `team scope`, and `recent open on team`.
5. With `--json` and `--team`, an empty result may be `{"results":[],"searchReport":{...}}` instead of `[]`.

## Linear MCP (`SearchEntities` / `ListIssues`)

1. When filtering by team, **verify every hit's team** matches the intended team id or key; discard or warn on mismatches instead of showing them.
2. Expand the query from conversation context (vendor name, product, error strings) and run multiple searches before giving up.
3. If still empty, **list the team's recent open issues** (`ListIssues` with team filter and open state) and mention identifiers tried.
4. Any not-found answer must list **queries tried** and **teams searched**.

## Fuzzy team / project / user names

The CLI ranks near-miss references and either resolves the best match (stderr `note: resolved …`) or returns **closest** candidates instead of guessing. Mutation previews include a one-line `resolvedIntent` / `resolved:` summary before `--apply`.