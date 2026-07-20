"""Layer 3's integrity: the read log, and the obligation set it is checked against.

Coverage layer 3 is the only default-deny guarantee that holds at runtime. It is
one comparison — `read_keys() >= required_dimension_keys` — and it can be
defeated from either side without a single line of policy changing:

* **From the left**, by inflating `read_keys()`. `Fact` inherits
  `collections.abc.Mapping`'s mixin readers, which implement `items()`,
  `values()`, `keys()`, `dict(m)` and `__eq__` by calling `self[key]` on every
  key. One ledger write, debug log or test assertion would mark every fact read
  and layer 3 would pass vacuously, forever, silently.
* **From the right**, by deflating the obligation. A required `Dimension` whose
  `fact_keys` is empty (or misspelled) contributes nothing to the required set,
  so it is satisfied no matter what the evaluation actually inspected.

Both are pinned here. Where the M4 body is still `NotImplementedError`, the test
pins the *contract* with `pytest.raises(NotImplementedError)` rather than
skipping — a skipped property is not a tested property.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from covenant.policy.coverage import (
    Dimension,
    EnumDomain,
    UnboundedDomain,
    compile_coverage,
    validate_dimensions,
)
from covenant.policy.dsl.typecheck import PolicyCompileError
from covenant.policy.facts import (
    MISSING,
    DecimalT,
    Fact,
    FactSchema,
    FactValue,
    StrT,
)

# --------------------------------------------------------------------------
# Doubles
# --------------------------------------------------------------------------


class ProbeFact(Fact):
    """A minimally working `Fact`, so read-log behaviour is observable now.

    `Fact.__init__`/`__getitem__`/`read_keys` are M4 stubs, so the real class
    cannot yet demonstrate what it records. This subclass supplies the smallest
    real implementation of exactly those three, and **changes nothing else** —
    in particular it inherits the `Mapping` base and the bulk-read guards, which
    are what is under test. If the guards were absent, this probe's `_reads`
    would fill up on `dict(probe)` and the assertions below would fail.
    """

    __slots__ = ()

    def __init__(self, values: dict[str, FactValue]) -> None:  # noqa: D107
        object.__setattr__(self, "_values", dict(values))
        object.__setattr__(self, "_reads", [])
        object.__setattr__(self, "_bundle_hash", "sha256:probe")

    def __getitem__(self, key: str) -> FactValue:
        self._reads.append(key)  # type: ignore[attr-defined]
        return self._values.get(key, MISSING)  # type: ignore[attr-defined,no-any-return]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)  # type: ignore[attr-defined,no-any-return]

    def __len__(self) -> int:
        return len(self._values)  # type: ignore[attr-defined,arg-type]

    def read_keys(self) -> frozenset[str]:
        return frozenset(self._reads)  # type: ignore[attr-defined]


class _Schema(FactSchema):
    """`FactSchema` with `keys()` filled in; `FactSchema.keys` is an M4 stub."""

    __slots__ = ()

    def keys(self) -> frozenset[str]:
        return frozenset(self.fields)


class _Instrument:
    """Structural `InstrumentLike` carrying only what layer 1.5 reads."""

    class_id = "probe_instrument"
    schema_version = 1

    def __init__(self, dimensions: tuple[Dimension, ...]) -> None:
        self._dimensions = dimensions

    def fact_schema(self) -> FactSchema:
        return _Schema(
            fields={"proposed.tenor_days": DecimalT(), "counterparty.status": StrT()},
            schema_version=1,
        )

    def policy_dimensions(self) -> tuple[Dimension, ...]:
        return self._dimensions

    def build_facts(self, proposal: object, portfolio: object, exposures: object, snapshot: object) -> object:
        raise NotImplementedError

    def normalize(self, proposal: object, snapshot: object) -> object:
        raise NotImplementedError

    def canonical_form(self, proposal: object) -> object:
        raise NotImplementedError


def _bare_fact() -> Fact:
    """An allocated, uninitialized `Fact`.

    `Fact.__init__` is an M4 stub, but the bulk-read guards must fire before any
    value is touched, so a bare instance is the honest way to test them on the
    real class rather than on a subclass.
    """
    return Fact.__new__(Fact)


# --------------------------------------------------------------------------
# The Mapping mixin cannot inflate the read log
# --------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["keys", "values", "items"])
def test_bulk_readers_raise_on_the_real_fact_class(method: str) -> None:
    """`keys()`, `values()`, `items()` are removed, not documented against."""
    with pytest.raises(TypeError, match="coverage layer 3"):
        getattr(_bare_fact(), method)()


def test_dict_of_a_fact_raises() -> None:
    """`dict(fact)` goes through `keys()`, so it is refused transitively."""
    with pytest.raises(TypeError, match="coverage layer 3"):
        dict(_bare_fact())


def test_equality_against_a_dict_raises() -> None:
    """`Mapping.__eq__` is `dict(self) == dict(other)` — the same hole.

    This is the sneakiest instance: a test asserting `facts == {...}` looks
    entirely innocent and would silently saturate the read log.
    """
    with pytest.raises(TypeError, match="coverage layer 3"):
        _ = _bare_fact() == {"proposed.tenor_days": 30}
    with pytest.raises(TypeError, match="coverage layer 3"):
        _ = _bare_fact() != {"proposed.tenor_days": 30}


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(lambda f: f.keys(), id="keys"),
        pytest.param(lambda f: f.values(), id="values"),
        pytest.param(lambda f: f.items(), id="items"),
        pytest.param(dict, id="dict"),
        pytest.param(lambda f: f == {"a": MISSING}, id="eq"),
    ],
)
def test_bulk_access_never_pollutes_the_read_log(operation: object) -> None:
    """The assertion layer 3 depends on: after a refused bulk read, nothing read.

    Asserted on `read_keys()` directly, on a `Fact` that really does record.
    """
    probe = ProbeFact({"a": MISSING, "b": MISSING, "c": MISSING})
    assert probe.read_keys() == frozenset()
    with pytest.raises(TypeError):
        operation(probe)  # type: ignore[operator]
    assert probe.read_keys() == frozenset()


def test_guards_hold_without_importing_covenant_policy_facts() -> None:
    """The guards must be in `Fact`'s class body, not installed by another module.

    `Fact` is authored in `covenant.types`. If the overrides were applied by
    augmenting the class at import of `covenant.policy.facts` (as they once
    were), any module that imports `covenant.types` directly would observe an
    unguarded `Fact` and could saturate the read log — the guarantee would rest
    on import order, which is a convention, not a mechanism.

    Run in a clean interpreter via `subprocess` because this test session has
    already imported `covenant.policy.facts`, so `sys.modules` cannot show the
    property from in here. The subprocess asserts `covenant.policy.facts` is
    genuinely absent before exercising the guards; that assertion is the point.
    """
    program = textwrap.dedent(
        """
        import sys

        import covenant.types as t

        assert "covenant.policy.facts" not in sys.modules, sys.modules.keys()
        assert "covenant.policy" not in sys.modules, sys.modules.keys()

        fact = t.Fact.__new__(t.Fact)
        for label, op in (
            ("keys", lambda f: f.keys()),
            ("values", lambda f: f.values()),
            ("items", lambda f: f.items()),
            ("dict", dict),
            ("eq", lambda f: f == {}),
            ("ne", lambda f: f != {}),
        ):
            try:
                op(fact)
            except TypeError as exc:
                assert "coverage layer 3" in str(exc), (label, exc)
            else:
                raise AssertionError(f"Fact.{label} did not raise without "
                                     "covenant.policy.facts imported")

        assert "covenant.policy.facts" not in sys.modules
        print("OK")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parents[2]),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "OK", result.stdout


# --------------------------------------------------------------------------
# The single-key readers are correct, and stay correct
# --------------------------------------------------------------------------


def test_contains_records_exactly_the_key_touched() -> None:
    """`in` is implemented on one `self[key]`; pinned so a refactor can't widen it."""
    probe = ProbeFact({"a": MISSING, "b": MISSING, "c": MISSING})
    _ = "b" in probe
    assert probe.read_keys() == frozenset({"b"})


def test_get_records_exactly_the_key_touched() -> None:
    """Same for `.get()`, including a key that is not present."""
    probe = ProbeFact({"a": MISSING, "b": MISSING, "c": MISSING})
    probe.get("a")
    probe.get("absent")
    assert probe.read_keys() == frozenset({"a", "absent"})


def test_getitem_records_the_key() -> None:
    """The one sanctioned reader. Everything layer 3 sees comes from here."""
    probe = ProbeFact({"a": MISSING})
    probe["a"]
    assert probe.read_keys() == frozenset({"a"})


def test_iteration_does_not_record() -> None:
    """`__iter__` is for serialization and debugging; recording there is the bug."""
    probe = ProbeFact({"a": MISSING, "b": MISSING})
    assert list(probe) == ["a", "b"]
    assert probe.read_keys() == frozenset()


# --------------------------------------------------------------------------
# The real Fact's own accessors — contract pins (M4 bodies not landed)
# --------------------------------------------------------------------------


def test_fact_accessors_are_still_unimplemented() -> None:
    """Pins that `bindings`/`fork`/`bundle_hash` have no body yet.

    When they land they must read from the internal store, never through
    `self[...]`, or they pollute the very log they report. This test fails the
    moment a body appears, which is the prompt to check that.
    """
    bare = _bare_fact()
    for accessor in (bare.read_keys, bare.bindings, bare.fork):
        with pytest.raises(NotImplementedError):
            accessor()
    with pytest.raises(NotImplementedError):
        _ = bare.bundle_hash
    with pytest.raises(NotImplementedError):
        Fact({}, bundle_hash="sha256:x")


# --------------------------------------------------------------------------
# The obligation set cannot be vacuous (layer 1.5)
# --------------------------------------------------------------------------


def test_fact_keys_has_no_default() -> None:
    """An author cannot forget `fact_keys`: it is a required field."""
    with pytest.raises(TypeError):
        Dimension(name="tenor", domain=UnboundedDomain())  # type: ignore[call-arg]


def test_required_dimension_with_empty_fact_keys_fails_compilation() -> None:
    """CRITICAL 2: zero keys means layer 3 asserts nothing about the dimension."""
    instrument = _Instrument(
        (
            Dimension(name="tenor", domain=UnboundedDomain(), fact_keys=()),
        )
    )
    with pytest.raises(PolicyCompileError, match="declares no fact_keys"):
        validate_dimensions(instrument)


def test_empty_fact_keys_fails_on_the_compile_coverage_path() -> None:
    """The check is wired into `compile_coverage`, not an optional helper.

    It must fire *before* the (still unimplemented) layer-1 body, so this
    raising `PolicyCompileError` rather than `NotImplementedError` is the
    evidence that it cannot be skipped.
    """
    instrument = _Instrument(
        (Dimension(name="tenor", domain=UnboundedDomain(), fact_keys=()),)
    )
    with pytest.raises(PolicyCompileError):
        compile_coverage(object(), instrument)  # type: ignore[arg-type]


def test_fact_key_absent_from_the_schema_fails_compilation() -> None:
    """A typo'd key is unreadable — the same vacuity by another route."""
    instrument = _Instrument(
        (
            Dimension(
                name="tenor",
                domain=UnboundedDomain(),
                fact_keys=("proposed.tenor_dayz",),
            ),
        )
    )
    with pytest.raises(PolicyCompileError, match="not declared in its"):
        validate_dimensions(instrument)
    with pytest.raises(PolicyCompileError):
        compile_coverage(object(), instrument)  # type: ignore[arg-type]


def test_optional_dimension_may_have_empty_fact_keys() -> None:
    """Scope pin: only `required=True` dimensions carry a layer-3 obligation."""
    instrument = _Instrument(
        (Dimension(name="notes", domain=UnboundedDomain(), fact_keys=(), required=False),)
    )
    validate_dimensions(instrument)


def test_valid_dimensions_pass_and_reach_the_unimplemented_layer_1() -> None:
    """A well-formed obligation set clears 1.5 and hits the M4 stub beneath it."""
    instrument = _Instrument(
        (
            Dimension(
                name="tenor",
                domain=UnboundedDomain(),
                fact_keys=("proposed.tenor_days",),
            ),
            Dimension(
                name="counterparty",
                domain=EnumDomain(members=("approved", "suspended")),
                fact_keys=("counterparty.status",),
            ),
        )
    )
    validate_dimensions(instrument)
    with pytest.raises(NotImplementedError):
        compile_coverage(object(), instrument)  # type: ignore[arg-type]
