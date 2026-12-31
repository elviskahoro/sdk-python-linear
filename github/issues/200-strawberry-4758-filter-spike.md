## Summary

Issue [#200](https://github.com/elviskahoro/sdk-python-linear/issues/200) tests whether [strawberry-graphql/strawberry#4758](https://github.com/strawberry-graphql/strawberry/pull/4758) fixes the `RecursionError` that forces `OPAQUE_INPUTS` in `scripts/codegen.py` (U8 / strawberry-graphql/strawberry#4736). This document is the durable record of scratch spikes run against Linear's pinned schema; it does not change the repo pin, empty `OPAQUE_INPUTS`, or ship typed filters.

**Gate (2026-12-27):** #4758 is still **open** (`CHANGES_REQUESTED` on head `4c19d9fc037f71344e98644016daa2a2a3e2a9f4`). Latest strawberry release is **0.350.0**; the fix is not in any release yet. Keep `dict[str, Any]` filters ([#154](https://github.com/elviskahoro/sdk-python-linear/issues/154) Option 1) until merge **and** a stable release, then rerun this procedure against the **released** version (not a PR SHA).

**Verdict:** Provisional spikes pass on Linear's full filter closure when #4758's `query_codegen.py` + Python plugin changes are applied on top of the repo pin (**0.349.0**). Recommendation: **(a)** wait for release, then bump strawberry, empty `OPAQUE_INPUTS`, and land the small `pydantic_plugin.py` patch below; **(c)** keep dict filters until then. [#199](https://github.com/elviskahoro/sdk-python-linear/issues/199) (Option 2 generator) stays superseded if **(a)** ships.

Related catalogue: [147-strawberry-codegen-catalogue.md](./147-strawberry-codegen-catalogue.md) (U8 row).

## Problem

`strawberry codegen` (stage 4) recurses forever on self-referential input types such as `and: [IssueFilter!]`. With `OPAQUE_INPUTS` emptied, stage 3 (`schema-codegen`) completes on Linear's pruned SDL (~200 input types), then stage 4 fails. The six filters in `OPAQUE_INPUTS` (plus `CommentFilter`) are stubbed as opaque scalars so codegen terminates; callers pass plain dicts ([`scripts/codegen.py`](../../scripts/codegen.py)).

Upstream fix PR #4758 registers input types before field walks and quotes forward references in strawberry's Python plugin. It does **not** touch this repo's [`scripts/pydantic_plugin.py`](../../scripts/pydantic_plugin.py).

## How to rerun (scratch only)

All steps use a **git worktree or copy outside the main tree** and a throwaway venv. Do **not** commit `OPAQUE_INPUTS = set()`, pin changes, or generated output to `main`.

1. **Install dependencies** matching `uv.lock` (`strawberry-graphql[cli]==0.349.0`, `graphql-core==3.3.0`, editable install of this package).

2. **Baseline:** set `OPAQUE_INPUTS = set()` in the scratch copy's `scripts/codegen.py`. Run `python scripts/codegen.py`. Expect stage 3 OK, stage 4 `RecursionError` in `_convert_variable_definitions` (~10–20s).

3. **Faithful PR probe:** installing `git+https://github.com/strawberry-graphql/strawberry@refs/pull/4758/head` alone is **misleading** — that commit's `pyproject.toml` reports 0.337.2 and stage 4 can fail earlier with unrelated `NameError`s fixed only on 0.349.x. Instead, keep **0.349.0** and overlay only these files from PR head `4c19d9f`:
   - `strawberry/cli/plugins/query_codegen.py`
   - `strawberry/codegen/plugins/python.py`  
   (paths under the installed `site-packages/strawberry/`.)

4. **Plugin prototype** (not committed until post-release implementation): patch scratch `scripts/pydantic_plugin.py` so filter input classes parse and reject typos — see [Plugin patch](#plugin-patch-prototype) below. Add `"Field"` and `"ConfigDict"` to `KNOWN_IMPORTS` in scratch `scripts/codegen.py`.

5. Run `python scripts/codegen.py`, then `python scripts/codegen.py --check`. Record line counts, opaque type count in pruned SDL, import time (`time python -c "import gtm_linear._generated"`), round-trip `model_validate` / `model_dump(by_alias=True, exclude_none=True)` on a realistic `ListIssues` filter, and typo probe `{"team": {"lables": {"name": {"eq": "x"}}}}` with `extra="forbid"` on filter classes.

6. Optional: full suite via `rwx sandbox exec -- uv run pytest -q` on the expanded generated tree (696 passed on 2026-12-21 retest).

## Results (provisional, PR head `4c19d9f` on 0.349.0)

| Step | Result |
| --- | --- |
| Baseline 0.349.0, `OPAQUE_INPUTS` emptied | **Fail as expected** — `RecursionError` in stage 4 (re-verified 2026-12-27 in scratch worktree). |
| Codegen with PR file overlay + plugin prototype | **Pass** — pruned SDL ~202 types, 0 opaque, 51 operations; ~25s including format. |
| `codegen.py --check` | **Pass** after one regenerate (2026-12-27). |
| Generated size | ~3.7k → ~36.7k lines committed baseline vs expanded; ~1,305 pydantic classes vs ~225. Filter closure still **duplicated per operation module** (~2.8k lines each in `ListIssues`, `SearchIssues`, CLI resolve helpers). Hoist/dedupe required before exposing typed filters. |
| Import `gtm_linear._generated` | **~1.47s** eager on expanded tree (committed tree ~0.24s). `defer_build=True` on filter classes reduces cost (~0.66s in earlier probe). |
| Round-trip filter | **Pass** — realistic filter with `team`, `and`, `or`, `labels`, `state`. |
| Typo trap `lables` | With `LinearModel` (`extra="ignore"`): silently broadens. With per-filter `extra="forbid"`: **`ValidationError`** (`extra_forbidden`). Typed filters must ship with `forbid` + regression test. |
| `pydantic_plugin` forward refs | No `model_rebuild()` needed; strawberry's `_print_field` emits quoted refs (`Optional[list["IssueFilter"]]`). |
| Keyword fields `in`, `and`, `or`, `not` | Generated module **does not parse** without `Field(alias=...)` workaround. |
| U5 (`Optional[Optional]`) | 0 occurrences in expanded output on recent runs despite `Nullable*Filter` branches. |
| Other U-items (step 8) | Not systematically re-audited each run; deprecation scan ran as part of codegen without new flags. |
| Full pytest | **696 passed**, 59 skipped (2026-12-21 RWX retest); not re-run 2026-12-27 session. |

### PR caveats

- Input type cache keyed by **name** (fine for one schema per run; Linear has no generic inputs; Greptile asked for a cache-key fix for generics on #4758).
- Fix scope: cycles through **operation variable** input types — matches our usage.
- Maintainer **changes requested** on `4c19d9f`; expect the branch to move before merge.

## Plugin patch (prototype)

Apply only in scratch or in the post-release implementation issue; do not merge while the gate is open.

```diff
+import keyword
@@ _print_field
         line = super()._print_field(field)
+        if keyword.iskeyword(field.name):
+            self.imports["pydantic"].add("Field")
+            name, _, rest = line.partition(":")
+            if rest.rstrip().endswith("= None"):
+                rest = rest.removesuffix(" = None")
+                line = f'{name}_:{rest} = Field(default=None, alias="{field.name}")'
+            else:
+                line = f'{name}_:{rest} = Field(alias="{field.name}")'
@@ _print_object_body (before fields)
+        if type_.name.endswith(("Filter", "Comparator")):
+            self.imports["pydantic"].add("ConfigDict")
+            lines.append(textwrap.indent(
+                'model_config = ConfigDict(extra="forbid", defer_build=True)', indent))
```

Also add to `KNOWN_IMPORTS` in `scripts/codegen.py`:

```python
    "Field": "pydantic",
    "ConfigDict": "pydantic",
```

`LinearModel` stays unchanged; pydantic merges child `model_config`. Prefer detecting input types by role, not only the `Filter`/`Comparator` suffix, in the real implementation.

## What emptying `OPAQUE_INPUTS` touches

- [`scripts/codegen.py`](../../scripts/codegen.py): `close_over_input`, pruned SDL `scalar` lines, deprecation scan, `scalar_map` for codegen variables.
- [`scripts/deprecations.py`](../../scripts/deprecations.py): full filter closure walked.
- [`scripts/gen_operations.py`](../../scripts/gen_operations.py): passes `OPAQUE_INPUTS` through.
- [`scripts/pydantic_plugin.py`](../../scripts/pydantic_plugin.py): `SCALARS_TO_PYTHON_TYPES` stubs become inert once filters expand.
- Public API: [`tests/test_queries.py`](../../tests/test_queries.py) pins typed filters as non-public — decide deliberately before exposure.

## Recommendation

| Option | When |
| --- | --- |
| **(a) Wait for #4758 release** | Default. Then bump pin, empty `OPAQUE_INPUTS`, plugin patch, dedupe shared inputs, `extra="forbid"` + tests, measure import cost. |
| **(b) #199 generator now** | Only if a #199 flip condition fires **and** #4758 is still absent; Dec-2025/2026 spikes suggest avoiding duplicate work. |
| **(c) Keep dicts** | Safe default until **(a)**; typo trap remains — server validates, client can broaden queries on typos. |

## Housekeeping when the gate closes

- Rerun this procedure on the **released** strawberry version.
- File implementation PR: pin bump, `OPAQUE_INPUTS` removal, plugin patch, closure hoisting, tests.
- Update [#155](https://github.com/elviskahoro/sdk-python-linear/issues/155) parity table; close [#199](https://github.com/elviskahoro/sdk-python-linear/issues/199) if superseded.
- Update `OPAQUE_INPUTS` comment in `codegen.py` if rationale changes again.

## Links

- Issue: [#200](https://github.com/elviskahoro/sdk-python-linear/issues/200)
- Decision: [#154](https://github.com/elviskahoro/sdk-python-linear/issues/154)
- Deferred generator: [#199](https://github.com/elviskahoro/sdk-python-linear/issues/199)
- Parent: [#155](https://github.com/elviskahoro/sdk-python-linear/issues/155)
- Upstream: [strawberry#4736](https://github.com/strawberry-graphql/strawberry/issues/4736), [strawberry#4758](https://github.com/strawberry-graphql/strawberry/pull/4758)
## Results: strawberry 0.350.4+ (2026-12-31)

strawberry#4758 merged 2026-12-30 and first shipped in **0.350.4** (locked: 0.350.5). Verified in the repo, not scratch:

| Check | Result |
| --- | --- |
| `OPAQUE_INPUTS` emptied, floor `>=0.350.4` | `codegen.py` generates the full filter closure (205 types, 0 opaque) |
| First failure | `in` (and `and`/`or`) field names are Python keywords: a SyntaxError in generated code |
| Fix | `scripts/pydantic_plugin.py` `_keyword_alias`: attribute `in_` with `Field(alias="in")`; wire name preserved (`tests/test_codegen_keyword_fields.py`) |
| `codegen.py --check`, `gen_operations.py --check`, `gen_filters.py --check` | pass |
| `pytest -q` | 744 passed, 59 skipped |
| Trunk (`rwx run .rwx/lint.yml`) | succeeded |

Kept deliberately:

- Public filter arguments are still `dict[str, Any]`. The plugin maps any input named `*Filter` to a dict in `*Variables` fields (`_dict_typed`). Switching them to typed models changes call sites and is a separate change.
- `gtm_linear/_generated_filters/` and `scripts/gen_filters.py` stay. They supply the `extra="forbid"` typo guarantee that the generated models (`LinearModel`, `extra="ignore"`) do not.

Open cost: the expanded closure is emitted into each of the 53 operation modules, about 35k added generated lines. The next change should dedupe shared inputs into `fragments.py` or a shared module and measure import time.
