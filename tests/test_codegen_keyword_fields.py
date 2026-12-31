"""Input fields named after Python keywords (`in`, `and`, `or`) keep their wire name.

strawberry codegen emits the GraphQL field `in` verbatim, which is a SyntaxError.
``pydantic_plugin._keyword_alias`` renames the attribute to ``in_`` and aliases it
back to ``in`` so the request body still carries Linear's field name.
"""

from __future__ import annotations

import importlib
import pkgutil

import gtm_linear._generated as generated
import gtm_linear._generated_filters as filters
from scripts.pydantic_plugin import _keyword_alias


def test_keyword_alias_renames_and_aliases_optional_field() -> None:
    line = "in: Optional[list[Any]] = None"
    assert _keyword_alias("in", line) == (
        'in_: Optional[list[Any]] = Field(default=None, alias="in")'
    )


def test_keyword_alias_handles_required_field() -> None:
    line = "and: list[IssueFilter]"
    assert _keyword_alias("and", line) == (
        'and_: list[IssueFilter] = Field(alias="and")'
    )


def test_generated_keyword_fields_round_trip_wire_name() -> None:
    seen = 0
    modules = [filters]
    for info in pkgutil.iter_modules(generated.__path__):
        modules.append(importlib.import_module(f"{generated.__name__}.{info.name}"))
    for module in modules:
        for obj in vars(module).values():
            fields = getattr(obj, "model_fields", None)
            if not fields or "in_" not in fields:
                continue
            seen += 1
            assert fields["in_"].alias == "in"
            dumped = obj.model_validate({"in": []}).model_dump(by_alias=True)
            assert dumped["in"] == []
    assert seen > 0
