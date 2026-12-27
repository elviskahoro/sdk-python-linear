## Summary

`scripts/codegen.py` and `scripts/pydantic_plugin.py` build the SDK's models with Strawberry's **experimental** codegen: `strawberry schema-codegen` (SDL → Strawberry types) and `strawberry codegen` (operations → result/variable classes). We carry workarounds for 15 separate defects and limitations. This issue catalogues every one, re-tested on 2026-10-24 against the versions we pin, so we know which workarounds are still load-bearing and what each one costs.

**Tested with:** strawberry-graphql 0.328.2, graphql-core 3.3.0, Python 3.11 (3.12 and 3.13 for the ordering case). Each case was run with a minimal SDL or operation and the stock CLI, and the generated module was checked with `ast.parse` and `import`.

**Result (updated 2026-10-24, re-tested on 0.336.2, the latest release, as well):**
- **All 15 still reproduce on 0.328.2.** On 0.336.2, BUG-2 is fixed (strawberry-graphql/strawberry#4725); the other 14 reproduce.
- U1 is **not** fixed, as first reported here: it is order-dependent (strawberry-graphql/strawberry#4744).
- U8 is an **infinite** recursion on self-referential inputs, not a depth limit (strawberry-graphql/strawberry#4736).
- The live defects without an existing upstream report are now filed upstream; see the *Upstream* column.

**Status update (2026-11-14):** pinned 0.340.1; U5 fixed in 0.340.1 (#4737, workaround removed in #220); U1 workaround removed (#209); the `[strawberry]` extra and `_schema.py` are retired (#202). Remaining workarounds: BUG-1/3/4/5/6/8, U2, U6, U8, U9 (all upstream reports still open).

**Status update (2026-12-27):** pinned 0.349.0; U6 fixed in 0.349.0 (strawberry-graphql/strawberry#4740, fixed in strawberry-graphql/strawberry#4746; workaround dropped in #369). Remaining workarounds: BUG-1/3/4/6/8, U2, U8, U9 (all upstream reports still open). BUG-5 was already dropped in #363 (0.347.1); the table and BUG-5 section below now match `scripts/codegen.py`.

**Status update (2026-12-27, unpark triage):** unparked from `status::deferred` (revisit was 2027-01-21). PyPI latest is 0.350.0 (`print_definition` only; no watched defect fixes). Re-checked upstream: still open — BUG-1 (#4090/#4093), BUG-3 (#4543), BUG-4/BUG-8 (#4378; fix PR #4380 closed unmerged 2026-12-21), BUG-6 (#4735), U2 (#4742), U8 (#4736), U9 (#4739). Floor bumped to `>=0.350.0` after codegen/tests pass on that release. Next catalogue revisit when a watched upstream item closes **and** ships past our floor.

**Earlier status update:** U1 is fixed upstream in 0.337.2, and U3 and U4 in 0.337.1; the stale BUG-2/U8 comments in `scripts/codegen.py` are corrected and each workaround is tagged with its upstream report. Work on our side is tracked in #155.

Related: #146 (replace this pipeline with Ariadne Codegen once it supports graphql-core 3.3), #132 (a bug in our own workaround code).

## At a glance

| ID | Defect | Stage | Reproduces (0.328.2 / 0.336.2) | Hits Linear's schema | Upstream |
| --- | --- | --- | --- | --- | --- |
| BUG-1 | `directive` definitions crash the generator | schema-codegen | yes / yes | yes, `directive @oneOf on INPUT_OBJECT` | strawberry-graphql/strawberry#4090, strawberry-graphql/strawberry#4093 (PRs) |
| BUG-2 | Description quoting can emit invalid Python | schema-codegen | yes / **fixed** | 6 of 11,367 descriptions | strawberry-graphql/strawberry#4725 (merged) |
| BUG-3 | Keyword enum values emit invalid Python | schema-codegen | yes / yes | `continue` | strawberry-graphql/strawberry#4543 (PR) |
| BUG-4 | `JSON` scalar emitted as nonexistent `strawberry.JSON` | schema-codegen | yes / yes | `JSON` | strawberry-graphql/strawberry#4378; #4380 (PR closed unmerged) |
| BUG-5 | Definitions emitted in SDL order, so a default precedes its enum | schema-codegen | yes / **fixed** | sort inputs with enum defaults | strawberry-graphql/strawberry#4734 (closed; fixed in 0.347.1; workaround dropped in #363) |
| BUG-6 | Field arguments dropped, so input types are unreachable and every mutation fails | schema-codegen → codegen | yes / yes | 666 argumented fields | strawberry-graphql/strawberry#4735 |
| BUG-7 | Argumented fields emitted as plain attributes | schema-codegen | yes / yes | same 666 | strawberry-graphql/strawberry#4735 |
| BUG-8 | Custom scalars use the deprecated `strawberry.scalar(cls)` form | schema-codegen | yes / yes | 16 custom scalars | strawberry-graphql/strawberry#4378, strawberry-graphql/strawberry#4380 |
| U1 | Nested fragment spread raises `StopIteration` unless the inner fragment is defined first | codegen | yes / yes (order-dependent) | n/a | strawberry-graphql/strawberry#4744 (closed; fixed in 0.337.2; our workaround dropped in #209) |
| U2 | Shared fragment duplicated per operation | codegen | yes / yes | 12 shared fragments | strawberry-graphql/strawberry#4742 |
| U3 | `PythonPlugin` aborts on custom scalars it can't map | codegen | yes / yes | `JSON`, `JSONObject`, `TimelessDate`, ... | strawberry-graphql/strawberry#4741 (fixed in 0.337.1) |
| U4 | Unused `List` import in every list-bearing module | codegen | yes / yes | most modules | strawberry-graphql/strawberry#4738 (closed; fixed in 0.337.1) |
| U5 | Nullable input fields become `Optional[Optional[X]]` | schema-codegen → codegen | yes / yes | every nullable input field | strawberry-graphql/strawberry#4737 (closed; fixed in 0.340.1; workaround dropped in #220) |
| U6 | Invalid operations fail with a bare `AssertionError` | codegen | yes / **fixed** | n/a (any typo) | strawberry-graphql/strawberry#4740 (closed; fixed in 0.349.0; workaround dropped in #369) |
| U7 | `--app-dir` accepts only one directory | codegen CLI | yes / yes | n/a | not filed (minor) |
| U8 | Large self-referential inputs overflow the recursion limit | codegen | yes / yes | `IssueFilter`, `TeamFilter`, `WorkflowStateFilter` (+ five more in `OPAQUE_INPUTS`) | strawberry-graphql/strawberry#4736; spike vs #4758: [200-strawberry-4758-filter-spike.md](https://github.com/elviskahoro/sdk-python-linear/blob/main/github/issues/200-strawberry-4758-filter-spike.md) |
| U9 | Enum placement in output depends on the Python version | codegen | yes / yes | every module with an enum | strawberry-graphql/strawberry#4739 |

## `strawberry schema-codegen` (SDL → Strawberry types)

### BUG-1: directive definitions raise `NotImplementedError`
```graphql
directive @internal on FIELD_DEFINITION
type Query { a: String }
```
`NotImplementedError: Unknown definition None`. Linear's SDL declares `directive @oneOf on INPUT_OBJECT`, so the generator cannot run on the schema at all without this.
**Workaround:** strip every `DirectiveDefinitionNode` before generation ([`_sanitize_sdl`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L372)). That also means the mirror loses `@oneOf` semantics.

### BUG-2: description quoting can emit invalid Python (narrower than documented)
Our comment says "an apostrophe emits invalid Python". On 0.328.2 that is no longer accurate:

| Description content | Result |
| --- | --- |
| `Linear's issue` (apostrophe only) | parses and imports |
| `Say "hi"` (double quotes only) | parses and imports |
| backslash, multi-line, embedded `"""` | parses and imports |
| `He said "hi" and it's fine` (**both** `"` and `'`) | **`SyntaxError: unterminated string literal`**, emitted as `description='He said "hi" and it's fine'` |

Linear's schema has 6 descriptions containing both characters (out of 11,367).
**Correction:** this only affected the retired `_schema.py` mirror. `strawberry codegen` never copies descriptions into operation models, even when they are present (strawberry-graphql/strawberry#4743), so the scrub did **not** gate SDK model docs; that is #150.
**Workaround (removed):** description stripping in `_sanitize_sdl` was deleted after strawberry 0.336.2 shipped the fix (#162).

### BUG-3: keyword enum values emit invalid Python
```graphql
enum Action { continue pass none }
```
`SyntaxError: invalid syntax: '    continue = "continue"'`. Linear's schema has one: `continue`.
**Workaround:** rename to `continue_` in the SDL before generation ([`_sanitize_sdl`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L383)).

### BUG-4: `scalar JSON` emitted as `strawberry.JSON`, which doesn't exist
`AttributeError: module 'strawberry' has no attribute 'JSON'` on import. The real scalar is `strawberry.scalars.JSON`.
**Workaround:** text-replace with an import of `strawberry.scalars.JSON` ([`_patch_schema_module`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L475)).

### BUG-5: definitions emitted in SDL order, so an enum default can precede its enum (FIXED in strawberry 0.347.1, strawberry#4760)
```graphql
input SortInput { nulls: Nulls = last }
enum Nulls { first last }
```
`NameError: name 'Nulls' is not defined` at import: `nulls: strawberry.Maybe[Nulls | None] = Nulls.last` runs before `class Nulls`. Linear's sort inputs default to enum members (`PaginationNulls.last`).
**Workaround (removed):** SDL definition reordering in `_sanitize_sdl` was deleted once strawberry 0.347.1 emits enums before inputs that default to them (strawberry-graphql/strawberry#4734; #363).

### BUG-6 / BUG-7: field arguments are dropped
```graphql
input IssueInput { title: String! }
type Issue { id: ID! comments(first: Int): [String!]! }
type Query { issue(id: ID!): Issue }
type Mutation { create(input: IssueInput!): Issue }
```
- `Query.issue` and `Issue.comments` are emitted as plain class attributes with no arguments (BUG-7).
- Input types become unreachable from the schema, so `strawberry codegen` on `mutation M($i: IssueInput!) { create(input: $i) { id } }` dies with a bare `AssertionError` (BUG-6).
- 666 argumented fields in Linear's schema are affected; every mutation we generate depends on the fix.

**Workarounds** (the largest and most fragile part of the pipeline):
- Re-emit full argument lists into the pruned SDL ([`_prune`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L353)).
- Regex-patch `strawberry.Schema(...)` to register every input, enum and scalar via `types=[...]` ([L506](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L506)).
- Rebuild `Query`/`Mutation` and every argumented nested type as resolvers by splicing ASTs ([`_restore_field_arguments`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L601)).

**Knock-on bug:** #132. The rebuild hard-codes `= None` and drops SDL argument defaults.

### BUG-8: custom scalars use the deprecated class form
Emits `X = strawberry.scalar(NewType("X", object), ...)`. Importing with `-W error::DeprecationWarning` fails: *"Passing a class to strawberry.scalar() is deprecated. Use StrawberryConfig.scalar_map instead"*. The generator emits a form its own library deprecates, and Linear has 16 custom scalars.
**Workaround:** regex-rewrite to `NewType` aliases plus a generated `StrawberryConfig(scalar_map=...)` ([`_migrate_scalar_definitions`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L423)). It fails loudly if the emitted shape drifts.

## `strawberry codegen` (operations → classes)

### U1: nested fragment spread raises unless the inner fragment comes first (corrected)
`operations/_spec.toml` inlines nested objects instead of spreading fragments because "strawberry codegen raises on a fragment that contains a fragment spread". The first version of this issue said that was fixed. It is not; it is **order-dependent**:
- `fragment IssueFields { assignee { ...UserFields } }` works only if `UserFields` is defined **before** `IssueFields` in the document. Otherwise `StopIteration` (the spread is resolved with `next()` over already-collected types).
- Our `_compose` appends fragments sorted by name, so our real pipeline fails.
- A selection can't mix a spread with other fields either ("Queries with Fragments cannot currently include separate fields").

Upstream: strawberry-graphql/strawberry#4744. **Our fix:** compose fragments dependencies-first. Verified end to end: `issue.assignee` becomes the shared `UserFields`. Tracked in #149.

### U2: shared fragments are duplicated per operation
Each operation is processed independently. Two operations spreading `UserFields` produce two distinct `class UserFields` (one per module), so `isinstance` is useless across methods.
**Workaround:** hoist byte-identical fragment classes into `_generated/fragments.py`; fail if two copies differ ([`_hoist_fragments`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L690)).

### U3: `PythonPlugin` aborts on custom scalars it can't map
`AssertionError: Scalar type must have a python type: JSONObject`. Every non-builtin scalar needs a Python type, and there is no config hook for that.
**Workaround:** subclass `PythonPlugin` with our own scalar map. The plugin API's `PythonType` also assumes a single importable name, which breaks `dict[str, Any]`, so we subclass that too ([`pydantic_plugin.py`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/pydantic_plugin.py#L30)).

### U4: unused `List` import
Modules with list fields emit `from typing import List` but use `list[...]`.
**Workaround:** regenerate the import block from names the body actually references ([`generate_code`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/pydantic_plugin.py#L119)).

### U5: nullable input fields become `Optional[Optional[X]]` (FIXED in strawberry 0.340.1, strawberry#4759)
`schema-codegen` emits nullable input fields as `strawberry.Maybe[str | None]`. `codegen` then renders them as `title: Optional[Optional[str]] = None`.
**Workaround (removed):** the plugin collapse was deleted once strawberry 0.340.1 shipped the fix.

### U6: invalid operations fail with a bare `AssertionError` (FIXED in strawberry 0.349.0, strawberry#4746)
`query Q { viewer { nope } }` used to give `AssertionError: User,nope`: no message, location or operation name.
**Workaround (removed):** the graphql-core pre-validation in `_collect` was deleted once strawberry 0.349.0 reports GraphQL errors with file and location (#369). `tests/test_operations_validate.py` still gates operations against the full pinned SDL.

### U7: `--app-dir` takes one directory
The run needs two on the path: the generated schema module (temp dir) and the repo root (for the plugin).
**Workaround:** inject `PYTHONPATH` around the subprocess ([`_run`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L851)).

### U8: large self-referential inputs overflow the recursion limit
With `OPAQUE_INPUTS` emptied, the pruned schema grows to 163 types. Schema-codegen and importing/building the `strawberry.Schema` both **succeed**; **`strawberry codegen` over our operations then fails with `RecursionError: maximum recursion depth exceeded`**. Our comment attributes this to schema building, which is wrong: it is the operation codegen.
The root cause is a **cycle**, not depth: `_collect_type_from_strawberry_type` recurses into input fields with no cycle detection, so any self-referential input (`and: [IssueFilter!]`) never terminates. A 3-line input reproduces it, and `sys.setrecursionlimit(100_000)` does not help. Upstream: strawberry-graphql/strawberry#4736. Decision on typed filters: #154.
**Workaround:** treat `IssueFilter`, `TeamFilter` and `WorkflowStateFilter` as opaque scalars ([`OPAQUE_INPUTS`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L101)).
**Cost:** this is why SDK users pass filters as `dict[str, Any]`, with no type checking or autocomplete. For comparison, Ariadne generated the same closure (~90 models) without trouble (#146).

### U9: enum placement depends on the Python version
Same schema, operation and strawberry version: on 3.11 and 3.12 the enum class comes after the result classes; on 3.13 it comes first (different bytes). `codegen.py --check` would fail depending on which Python CI uses.
**Workaround:** reorder enums deterministically after generation ([`_canonicalize_enum_placement`](https://github.com/elviskahoro/sdk-python-linear/blob/35708cd666c3edea8b617f110461bc23e18899b4/scripts/codegen.py#L779)).

## What this costs us

**SDK users:**
- No field docs on generated operation models (`strawberry codegen` ignores descriptions; #150).
- Untyped filter dicts (U8 workaround).
- Generated-code bugs that come from the workaround layer itself (#132).

**Maintainers:**
- ~1,250 lines of generator code, a large share of it regex and AST splicing over another tool's output.
- Several guards that exist only to fail loudly when Strawberry's output shape drifts (BUG-6/7/8 and the `strawberry.Schema(...)` rewrite). Any Strawberry release can break the pipeline in ways that are hard to diagnose.
- The pairing of `strawberry-graphql` with graphql-core majors has broken before (0.316 vs graphql-core 3.3, see `pyproject.toml`).

## Upstream watchlist

Every open upstream report in the table above is on the daily closed-issue check in [`oss-hq/.rwx/data/watched-issues.json`](https://github.com/elviskahoro/oss-hq/blob/main/.rwx/data/watched-issues.json) (added in elviskahoro/oss-hq#171). When one closes, the cron alerts in Slack with a note naming the workaround to revisit. The most important ones to follow:
- strawberry-graphql/strawberry#4758 (fix for strawberry-graphql/strawberry#4736, U8): merging and releasing it unblocks #200.
- strawberry-graphql/strawberry#4090 / strawberry-graphql/strawberry#4093: the two competing PRs for BUG-1.

An alert means the item closed, not that a release shipped it. Check the release before removing a workaround.

## Next steps

Per-workaround follow-ups: docstrings #150, shared nested fragments #149, enum/assignment behaviour #152, typed filters #154 / #200, drop U9 when strawberry#4739 ships (#386). The #155 umbrella is closed; remaining catalogue work is upstream-driven (this issue) or filed separately.
Long term: #146 (replace the pipeline once Ariadne supports graphql-core 3.3).





