r"""Detects Linear changing its schema out from under the pinned copy.

A vendored snapshot cannot detect upstream drift by construction, so this test
refetches. It is marked ``network`` and deselected by default (see ``addopts`` in
pyproject.toml); CI runs it on every run (the `schema-drift` task). The source is Linear's public SDK repo,
so no API key is involved.

When this fails, refresh the pin and regenerate:

    curl -sL -o schema/linear.graphql \\
      https://raw.githubusercontent.com/linear/linear/master/packages/sdk/src/schema.graphql
    uv run python scripts/codegen.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx2 as httpx
import pytest
from graphql import build_schema, parse, validate

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from scripts import codegen  # noqa: E402

OPERATIONS = codegen._operation_paths()
SCHEMA_URL = "https://raw.githubusercontent.com/linear/linear/master/packages/sdk/src/schema.graphql"

# Review reads use the internal ``diff`` query and ``PullRequest`` types that
# our pinned SDL includes (via workspace introspection) but Linear has not yet
# published in the public SDK schema on GitHub. Drop each stem when upstream ships it.
_UPSTREAM_VALIDATION_SKIPS = frozenset({"GetReview", "CliGetReview"})


@pytest.mark.network
def test_operations_still_valid_against_upstream_schema() -> None:
    response = httpx.get(SCHEMA_URL, timeout=60.0, follow_redirects=True)
    response.raise_for_status()
    upstream = build_schema(response.text)

    fragments = codegen._fragment_definitions()
    failures: list[str] = []
    tracked = [p for p in OPERATIONS if p.stem not in _UPSTREAM_VALIDATION_SKIPS]
    composed = [(p.name, codegen._compose(p, fragments)) for p in tracked]
    failures.extend(
        f"deprecated: {d}" for d in codegen._deprecations(upstream, composed)
    )
    for path in tracked:
        document = parse(codegen._compose(path, fragments))
        errors = validate(upstream, document)
        failures.extend(f"{path.name}: {e.message}" for e in errors)

    assert not failures, (
        "Linear's schema has drifted from the pinned copy:\n"
        + "\n".join(f"    {f}" for f in failures)
    )
