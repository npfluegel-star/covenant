"""Coverage: proving the rule set actually decided the proposal.

> **The known failure mode** (from Nick's recorded dead-ends): *hand-enumerated
> slot lists that forget siblings.* v3 hardened `params` and left the rest; v4
> covered seven data slots and left the eighth. The fix is not more care. The fix
> is to make the obligation set **generated, never typed by hand**.

Therefore, everywhere in this module, the set of required dimensions comes from
`instrument.policy_dimensions()`. **It is never a literal list in this file, in a
rule, in a config, or in a test fixture.** A reviewer's single most useful check
on any change here is: "where did this obligation set come from?" If the answer
is anything other than the instrument, the change is wrong.

The consequence is the safety property that makes the instrument seam
trustworthy: adding a dimension (say `settlement_type` when NDFs arrive)
instantly fails compilation of every existing permit, and a newly registered
instrument has no permit claiming its dimensions, so every proposal for it hits
`NO_PERMIT → BLOCK`. **New instruments are off by default** and must be enabled
by a ratified policy change. Registration cannot accidentally open a hole. Test
it with a `NullInstrument` fixture.

Three layers
============

**Layer 1 — compile-time totality.** A permit may grant `ALLOW` only if it claims
**every** required dimension of the instrument it applies to. Cheap, exact,
generated from the instrument. Fails the build at ratification.

**Layer 2 — compile-time cell exhaustiveness (nice-to-have).** For `Enum`-domain
dimensions, enumerate the cross-product (cap ~10k cells) and assert each cell is
decided by at least one permit or at least one deny; undecided cells are reported
at ratification as *explicitly undecided → will BLOCK*.

⚠️ This does not scale as instruments and currency pairs multiply. It is
developer experience, **not the guarantee.** Be willing to cap it or drop it
entirely rather than contorting the design to keep it.

**Layer 3 — runtime read-tracking backstop. This is the load-bearing one.**
`Fact.__getitem__` records every key read. After evaluation, assert
`read_keys ⊇ required_dimension_keys` for the permit that fired. A permit that
fired without actually inspecting a required dimension — because short-circuit
evaluation skipped that conjunct — downgrades to
`BLOCK / PERMIT_DID_NOT_INSPECT`.

**This is what makes the claim structural rather than declarative.** Layers 1–2
give good authoring errors and can be weakened under schedule pressure; layer 3
is what actually holds at runtime and must never be made optional, sampled, or
warn-only.

⚠️ Layer 3's limit (design-doc risk 5): `covers:` is an LLM-authored declaration,
and layer 3 only proves a *read happened*. A tautological conjunct
(`and proposed.settlement_type != "__never__"`) technically reads the dimension
and defeats the check. Mitigation to build at compile time: require each claimed
dimension to appear in a comparison against a policy constant or literal, and
flag conjuncts that are trivially true for every value of their operand's type.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar, Final, Protocol, TypeAlias, runtime_checkable

from covenant.policy.decision import ReasonCode
from covenant.policy.dsl.typecheck import PolicyCompileError
from covenant.policy.facts import Fact, FactSchema

__all__ = [
    "MAX_EXHAUSTIVENESS_CELLS",
    "CoverageProof",
    "Dimension",
    "Domain",
    "EnumDomain",
    "HasRules",
    "InstrumentLike",
    "IntervalDomain",
    "RuleLike",
    "UnboundedDomain",
    "UndecidedCell",
    "check_read_coverage",
    "compile_coverage",
    "enumerate_cells",
    "validate_dimensions",
]

MAX_EXHAUSTIVENESS_CELLS: Final[int] = 10_000
"""Layer-2 cap. Above this the cross-product is not enumerated and the proof
records `exhaustiveness_checked=False`. Skipping layer 2 is acceptable; skipping
layer 1 or layer 3 is not."""


# --------------------------------------------------------------------------
# Dimensions and domains
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EnumDomain:
    """A closed set of values. The only domain layer 2 can enumerate."""

    members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class IntervalDomain:
    """A numeric interval, inclusive of both endpoints when present.

    `None` means unbounded on that side. Used by layer 2 to reason about
    threshold locality and by the eval harness to auto-generate `T−ε, T, T+ε`
    cases — the check that catches `<` vs `<=`, the most common LLM
    policy-translation error.
    """

    lo: Decimal | None
    hi: Decimal | None


@dataclass(frozen=True, slots=True)
class UnboundedDomain:
    """No enumerable structure — free strings, ids, dates.

    Excluded from layer-2 enumeration by construction. Still fully subject to
    layers 1 and 3.
    """


Domain: TypeAlias = EnumDomain | IntervalDomain | UnboundedDomain
"""Sealed union of dimension domains."""


@dataclass(frozen=True, slots=True)
class Dimension:
    """One axis of risk the policy is obliged to reason about.

    A dimension is *not* the same thing as a fact. A dimension is the question
    ("has counterparty concentration been considered?"); `fact_keys` names the
    facts that answer it. The distinction is what lets one dimension be answered
    by several facts and lets layer 3 check reads without the rule having to
    name a dimension in its expression.
    """

    name: str
    domain: Domain
    fact_keys: tuple[str, ...]
    """The `FactSchema` keys that answer this dimension. Layer 3 checks reads
    against these, not against `name`.

    **Required, with no default, on purpose.** It previously defaulted to `()`,
    and an empty tuple contributes zero keys to layer 3's obligation set — so a
    required dimension with no `fact_keys` was satisfied *vacuously*, no matter
    what a permit actually inspected. That is the module's own header failure
    mode (a hand-enumerated list that forgets an entry) reintroduced one level
    down: the dimension *names* are generated from the instrument, but this
    mapping is a tuple an instrument author types by hand. Removing the default
    means an author cannot forget it; `validate_dimensions` catches the rest.

    A stronger fix, deferred: derive `fact_keys` from the `FactSchema` itself
    (e.g. by declaring the dimension on the schema field) so the mapping is
    generated rather than accepted. It is deferred because it requires the
    instrument seam (§7) to carry dimension membership on `FactSchema`, which
    changes the `Instrument` protocol and every instrument with it — a change
    that belongs with M4's instrument work, not with a coverage fix. Until then
    `validate_dimensions` is the mechanism, and it must not be optional."""
    required: bool = True
    """A required dimension must be claimed by **every** permit applying to the
    instrument. Optional dimensions exist for authoring convenience; making a
    dimension optional to get a permit to compile is the exact shortcut this
    module exists to prevent, and should be a reviewed decision."""
    description: str = ""


class RuleLike(Protocol):
    """Structural view of one compiled rule — the fields coverage actually uses.

    Narrow on purpose. `coverage` needs a rule's identity, its kind, what it
    claims to cover, and what it applies to; it has no business touching the
    typed expressions. Declaring only these four means a wrong object fails
    under strict mypy at the call site instead of being waved through as `Any`.
    """

    id: str
    kind: str
    covers: tuple[str, ...]
    applies_to: Mapping[str, str]


class HasRules(Protocol):
    """Structural view of a `PolicyBundle` — **referenced, never imported.**

    `bundle.py` imports `facts.py`, and `coverage.py` sits beside it; importing
    `PolicyBundle` here to annotate a parameter would close that loop. The
    previous fix for that was to type the parameter `Any`, which disables
    typechecking on the argument entirely — a Protocol breaks the cycle without
    giving up the check.
    """

    @property
    def rules(self) -> Sequence[RuleLike]: ...


@runtime_checkable
class InstrumentLike(Protocol):
    """Structural view of an instrument — **referenced, never imported.**

    `covenant.policy` must not depend on `covenant.instruments`; the dependency
    runs the other way and an import-linter contract enforces it (design doc §7).
    That is what makes "adding FX swaps costs zero changes to `gate.py`,
    `dsl/*`, `coverage.py`, `ledger/*`" a checked claim rather than an intention.
    Non-policy arguments are typed `Any` on purpose, for the same reason.
    """

    class_id: ClassVar[str]
    schema_version: ClassVar[int]

    def fact_schema(self) -> FactSchema: ...

    def policy_dimensions(self) -> tuple[Dimension, ...]:
        """**The obligation set.** Generated here, never hand-typed anywhere."""
        ...

    def build_facts(
        self, proposal: Any, portfolio: Any, exposures: Any, snapshot: Any
    ) -> Any: ...

    def normalize(self, proposal: Any, snapshot: Any) -> Any: ...

    def canonical_form(self, proposal: Any) -> Any: ...


# --------------------------------------------------------------------------
# The proof
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UndecidedCell:
    """A layer-2 cell no permit and no deny decides.

    Reported at ratification as *explicitly undecided → will BLOCK*. Not an
    error: an undecided cell is safe, merely unintentional.
    """

    assignment: Mapping[str, str]
    """`{dimension_name: member}` for each enum dimension."""


@dataclass(frozen=True, slots=True)
class CoverageProof:
    """Evidence attached to every `Decision` that coverage was actually checked.

    Recorded whether coverage held or not: a failed proof is exactly what
    justifies an `UNCOVERED_DIMENSION` or `PERMIT_DID_NOT_INSPECT` block, and a
    ledger reader must be able to see which dimension was missed.
    """

    instrument_class_id: str
    required_dimensions: tuple[str, ...]
    """Generated from `policy_dimensions()`. If a reviewer ever sees this
    populated from a literal, that is the bug this module exists to prevent."""
    layer1_ok: bool
    """Every applicable permit claims every required dimension."""
    layer2_checked: bool
    """False when the cross-product exceeded `MAX_EXHAUSTIVENESS_CELLS`, or when
    layer 2 is disabled. Not a failure."""
    undecided_cells: tuple[UndecidedCell, ...]
    layer3_ok: bool
    """The firing permit's read set covered every required dimension's facts."""
    read_keys: tuple[str, ...]
    """Every fact key read during evaluation, sorted. The runtime evidence."""
    unread_required_keys: tuple[str, ...]
    """Required dimension fact keys that were never read. Non-empty ⇒
    `layer3_ok` is False."""
    failure_reason: ReasonCode | None
    """`UNCOVERED_DIMENSION` or `PERMIT_DID_NOT_INSPECT`, or `None` when the
    proof holds."""

    @property
    def holds(self) -> bool:
        """`layer1_ok and layer3_ok`. Layer 2 never gates a decision."""
        raise NotImplementedError

    @classmethod
    def failed(cls, instrument_class_id: str, reason: ReasonCode) -> "CoverageProof":
        """A minimal not-holding proof, for the `hard_block` path where the
        instrument or bundle may not have been readable at all."""
        raise NotImplementedError


# --------------------------------------------------------------------------
# Layer 1 + 2 — compile time
# --------------------------------------------------------------------------


def validate_dimensions(instrument: InstrumentLike) -> None:
    """**Layer 1.5 — the obligation set is not allowed to be empty or wrong.**

    Layers 1 and 3 both compute their obligation from `policy_dimensions()`.
    Layer 3's is `{k for d in dims if d.required for k in d.fact_keys}`. Two
    authoring mistakes make that set vacuously satisfiable, and neither is
    caught anywhere else:

    1. **A required dimension with empty `fact_keys`.** It contributes zero
       keys, so layer 3 asserts nothing about it — the dimension is "covered"
       regardless of what the evaluation read. Layer 1 still passes, because
       layer 1 matches on dimension *names*.
    2. **A `fact_keys` entry that is not in the instrument's `FactSchema`.** An
       undeclared key can never be read (the typechecker rejects any rule that
       names it), so it is either permanently unreadable — blocking everything
       — or, far worse, a typo'd sibling of a key that *is* read, leaving the
       real key unchecked. Same vacuity by another route.

    Both are compile-time facts about the instrument alone, so they are caught
    at ratification rather than at 2am. This function is called by
    `compile_coverage` before it does anything else; it is not an optional
    helper and there is no flag that skips it.

    Raises:
        PolicyCompileError: a required dimension has no `fact_keys`, or a
            listed key is absent from `instrument.fact_schema()`.
    """
    schema_keys = instrument.fact_schema().keys()
    class_id = instrument.class_id
    for dimension in instrument.policy_dimensions():
        if dimension.required and not dimension.fact_keys:
            raise PolicyCompileError(
                f"instrument {class_id}: required dimension "
                f"{dimension.name!r} declares no fact_keys, so coverage layer 3 "
                f"would assert nothing about it and every permit would satisfy "
                f"it vacuously. Name the FactSchema keys that answer it."
            )
        unknown = tuple(k for k in dimension.fact_keys if k not in schema_keys)
        if unknown:
            raise PolicyCompileError(
                f"instrument {class_id}: dimension {dimension.name!r} lists "
                f"fact_keys {sorted(unknown)!r} that are not declared in its "
                f"FactSchema. An undeclared key can never be read, so layer 3 "
                f"would either block everything or — if this is a typo for a "
                f"sibling key — silently stop checking the real one."
            )


def compile_coverage(bundle: HasRules, instrument: InstrumentLike) -> CoverageProof:
    """Layers 1 and 2, at bundle-compile / ratification time.

    Calls `validate_dimensions(instrument)` first, unconditionally: layers 1
    and 3 are both only as strong as the obligation set they are handed, and
    this is the single path every ratification takes.

    Layer 1::

        required = {d.name for d in instrument.policy_dimensions() if d.required}
        for r in bundle.rules where r.kind == "permit" and r applies to instrument:
            missing = required - set(r.covers)
            if missing:
                raise PolicyCompileError(
                    f"permit {r.id} does not cover {sorted(missing)}"
                )

    Note `required` is derived, in this function, from the instrument. Do not
    accept it as a parameter, cache it across instruments, or read it from the
    bundle — each of those reintroduces the hand-enumeration failure mode.

    Layer 2 then calls `enumerate_cells` when the cross-product is under
    `MAX_EXHAUSTIVENESS_CELLS`, recording `undecided_cells` for the ratification
    report. Undecided cells do not raise.

    Args:
        bundle: a `PolicyBundle`, seen through the structural `HasRules`
            protocol to keep the import graph acyclic (`bundle.py` → `ast.py`
            → `facts.py`; `coverage` sits beside it) without falling back to
            `Any`, which would disable the check at every call site.

    Raises:
        PolicyCompileError: layer-1 totality failure, or a layer-1.5
            obligation-set defect (see `validate_dimensions`).
    """
    validate_dimensions(instrument)
    raise NotImplementedError


def enumerate_cells(
    bundle: HasRules,
    instrument: InstrumentLike,
    *,
    cap: int = MAX_EXHAUSTIVENESS_CELLS,
) -> tuple[bool, tuple[UndecidedCell, ...]]:
    """Layer 2. Cross-product over `EnumDomain` dimensions only.

    Returns:
        `(checked, undecided_cells)`. `checked` is False when the product
        exceeded `cap` — the honest report is "not checked", never an empty
        undecided list implying a clean result.

    ⚠️ Willingly droppable. If this ever starts driving design decisions, delete
    it; layer 3 is the durable guarantee.
    """
    raise NotImplementedError


# --------------------------------------------------------------------------
# Layer 3 — runtime backstop (load-bearing)
# --------------------------------------------------------------------------


def check_read_coverage(
    facts: Fact,
    instrument: InstrumentLike,
    *,
    firing_permit_ids: tuple[str, ...],
    layer1_ok: bool,
) -> CoverageProof:
    """**The backstop.** Assert the evaluation actually read every required
    dimension.

    Obligation set: `{k for d in instrument.policy_dimensions() if d.required
    for k in d.fact_keys}` — generated, always, from the instrument.

    Compare against `facts.read_keys()` (the union over every rule's fork). If
    any required key was never read, the proof does not hold and the gate must
    downgrade to `BLOCK / PERMIT_DID_NOT_INSPECT`, regardless of what the permit
    claimed in `covers:` and regardless of layer 1 having passed at compile time.

    This function must be called on **every** evaluation that would otherwise
    reach `ALLOW` or `REQUIRES_APPROVAL`. Never sample it, never make it
    warn-only, and never gate it behind a feature flag: it is the only layer
    that holds at runtime, and the two layers above it are authoring
    conveniences by comparison.
    """
    raise NotImplementedError
