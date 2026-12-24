"""Property-based invariants for model serialization.

``dump_variables`` is the omit-vs-null contract (unset fields are left out,
explicit ``None`` goes out as ``null``) plus camelCase aliases on the wire.
These tests pin that over arbitrary field values, and that the dumped form
parses back to an equal model.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from gtm_linear.models import LinearModel, dump_variables

SETTINGS = settings(max_examples=60, deadline=None)


class _Probe(LinearModel):
    display_name: str | None = None
    retry_count: int | None = None
    include_archived: bool | None = None


@SETTINGS
@given(
    name=st.one_of(st.none(), st.text(max_size=20)),
    count=st.one_of(st.none(), st.integers(min_value=-(10**6), max_value=10**6)),
    archived=st.one_of(st.none(), st.booleans()),
    set_fields=st.sets(
        st.sampled_from(["display_name", "retry_count", "include_archived"]),
        max_size=3,
    ),
)
def test_dump_variables_omits_unset_and_sends_null_for_explicit_none(
    name: str | None,
    count: int | None,
    archived: bool | None,
    set_fields: set[str],
) -> None:
    values = {
        "display_name": name,
        "retry_count": count,
        "include_archived": archived,
    }
    provided = {key: values[key] for key in set_fields}
    model = _Probe(**provided)
    dumped = dump_variables(model)

    aliases = {
        "display_name": "displayName",
        "retry_count": "retryCount",
        "include_archived": "includeArchived",
    }
    expected = {aliases[key]: values[key] for key in set_fields}
    assert dumped == expected
    # Wire form parses back (populate_by_name + aliases) to an equal model.
    assert _Probe.model_validate(dumped) == model


@SETTINGS
@given(extra_key=st.text(alphabet="abcdefghij", min_size=1, max_size=8))
def test_linear_model_ignores_unknown_keys(extra_key: str) -> None:
    """Additive API changes must not break parsing (``extra="ignore"``)."""
    model = _Probe.model_validate({extra_key: "x", "displayName": "n"})
    assert model.display_name == "n"
    assert dump_variables(model) == {"displayName": "n"}
