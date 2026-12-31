"""The base model every generated Linear type inherits.

This is the only hand-written model in the SDK. Everything else under
``gtm_linear/_generated/`` is produced from Linear's schema by scripts/codegen.py.
"""

import keyword
from typing import Any

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class LinearModel(BaseModel):
    """Base model for API payloads, and the base every generated model inherits.

    ``extra="ignore"`` means a field Linear adds to a response is dropped rather
    than raising, so the SDK keeps working across additive API changes.

    ``alias_generator`` bridges the naming gap in both directions: Linear speaks
    camelCase on the wire, generated models expose snake_case attributes. Parsing
    works on the alias, and ``model_dump(by_alias=True)`` writes camelCase back out.
    ``populate_by_name`` additionally allows constructing models with the Python
    field names, which is what callers actually type.
    """

    model_config = ConfigDict(
        extra="ignore",
        alias_generator=to_camel,
        populate_by_name=True,
        validate_assignment=True,
    )


def _filter_alias(name: str) -> str:
    """Wire name for a filter field.

    Python keywords take a trailing underscore in the attribute (``and_``, ``or_``,
    ``in_``) and drop it on the wire. An explicit ``alias=`` would make pyright name
    the ``__init__`` keyword ``and``, which is not a legal argument, so the mapping
    lives here instead.
    """
    bare = name.removesuffix("_")
    if keyword.iskeyword(bare):
        return bare
    return to_camel(name)


class FilterModel(LinearModel):
    """Base for the generated filter inputs in ``gtm_linear._generated_filters``.

    Filters are caller-authored, unlike responses: an unknown key is almost
    always a typo (``lables`` for ``labels``), and ``extra="ignore"`` would
    silently drop it and broaden the query. ``extra="forbid"`` turns that into
    a client-side ``ValidationError``. ``defer_build`` keeps the (large,
    self-referential) filter closure off the import path: pydantic builds each
    model's core schema on first validation, by which time the generated
    module is fully loaded and forward references resolve.
    """

    model_config = ConfigDict(
        extra="forbid",
        defer_build=True,
        alias_generator=_filter_alias,
    )


def dump_variables(model: BaseModel) -> dict[str, Any]:
    """Serialize a variables or input model the way Linear expects it.

    ``exclude_unset`` separates "omit" from "send null": a field never passed is
    left out, while one explicitly set to None goes out as ``null``.
    """
    return model.model_dump(mode="json", by_alias=True, exclude_unset=True)
