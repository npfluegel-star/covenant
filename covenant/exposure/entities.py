"""Legal entities, consolidation groups, and **temporal** functional currency.

Domain spec §1.3 (data model), §1.2 (the definition that must not be backwards),
§4.9 (functional currency determination is a judgment, not a computation).

---

## Functional currency is temporal

`Entity.functional_currency` is **not** a constant. A subsidiary's functional
currency can change (a change in the primary economic environment; a
reorganization; adoption of hyperinflationary accounting). The pair
``(functional_currency, functional_currency_effective_from)`` therefore
describes one *interval* of an entity's history, and every exposure question is
asked **as of a date**:

    functional_ccy(entity, as_of) -> Currency

Any code that reads `entity.functional_currency` without a date is asking the
wrong question, and will silently reclassify historical exposures when a
currency change is recorded. That is the same class of bug as overwriting a
forecast in place: it restates a conclusion that was already asserted.

## Functional currency determination is a judgment the system must not make

Determining an entity's functional currency is in the judgment column of the
crux table (§4.9). The system stores the determination and the assertion that
backs it — ``{claim, asserter_user_id, asserted_at, evidence_refs[],
reviewer_id, review_date}`` — it does not derive it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Iterable, Mapping

from covenant.market.conventions import Currency

__all__ = [
    "AccountingFramework",
    "FunctionalCurrencyPeriod",
    "Entity",
    "Group",
    "EntityRegistry",
    "functional_ccy",
]


class AccountingFramework(Enum):
    """Which standards a group reports under.

    This is a **branch point, not a label.** IFRS 9 and US GAAP diverge on:
    CFH ineffectiveness (ASU 2017-12 eliminated it; IFRS 9 retained the
    lower-of test), net position hedging (IFRS permits for FX CFH; ASC 815 does
    not), basis adjustment for non-financial hedged items, voluntary
    de-designation, and cost-of-hedging mechanics (§4.3, §4.8). Reporting an
    IFRS answer under US GAAP is the most common implementation bug in the
    field.
    """

    US_GAAP = "US_GAAP"
    IFRS = "IFRS"


@dataclass(frozen=True)
class FunctionalCurrencyPeriod:
    """One interval of an entity's functional-currency history.

    Attributes:
        currency: The functional currency in force over this interval.
        effective_from: Inclusive start. There is no `effective_to` field: the
            interval ends where the next period begins, so the history cannot
            represent a gap or an overlap by construction.
        determination_assertion_ref: Pointer to the assertion object recording
            the **named human** who determined this functional currency, when,
            and against what evidence. Functional-currency determination is a
            judgment (§4.9) — the system stores the assertion, it never computes
            the conclusion.
        recorded_at: When this period was written to the system. With
            `effective_from` this makes the entity history bitemporal too: you
            can ask what the system *believed* the functional currency was at
            the time a decision was taken.
    """

    currency: Currency
    effective_from: date
    determination_assertion_ref: str | None = None
    recorded_at: date | None = None


@dataclass(frozen=True)
class Entity:
    """A legal entity in a consolidation group.

    Field list per domain-spec §1.3.

    ⚠️ **Exposure is defined relative to *this entity's* functional currency,
    never the group's reporting currency** (§1.2). A USD receivable in a
    USD-functional US subsidiary is not an exposure, no matter what the group
    reports in.

    Attributes:
        entity_id: Stable identifier.
        legal_name: Registered name.
        jurisdiction: Country/state of incorporation. Drives UMR/EMIR scope
            flags, which are jurisdictionally fragmented and configured per
            entity rather than hardcoded (§3.4).
        parent_entity_id: Immediate parent, or `None` for the top of the group.
        functional_currency_history: The **temporal** functional currency, as an
            ordered tuple of :class:`FunctionalCurrencyPeriod` in ascending
            `effective_from` order. Read it with :func:`functional_ccy`, which
            requires an `as_of` date — never index it directly.
        presentation_currency: The currency this entity's own statements are
            presented in. Distinct from functional currency; translation from
            functional to presentation moves through CTA/OCI.
        consolidation_group_id: The :class:`Group` this entity consolidates
            into.
        ownership_pct: Parent's ownership, as `Decimal` (`0`–`1`). Never
            `float`.
        is_hyperinflationary: ASC 830-10-45-11 / IAS 29. Changes the
            remeasurement mechanics entirely; flagged rather than inferred.
    """

    entity_id: str
    legal_name: str
    jurisdiction: str
    parent_entity_id: str | None
    functional_currency_history: tuple[FunctionalCurrencyPeriod, ...]
    presentation_currency: Currency
    consolidation_group_id: str
    ownership_pct: Decimal
    is_hyperinflationary: bool = False

    @property
    def functional_currency(self) -> Currency:
        """Deliberately **not** provided as a date-free property.

        Reading a functional currency without an `as_of` date is the temporal
        bug this module exists to prevent. Use :func:`functional_ccy` or
        :meth:`functional_currency_at`.

        Raises:
            NotImplementedError: always — this accessor is intentionally
                unavailable.
        """
        raise NotImplementedError(
            "functional currency is temporal: call functional_ccy(entity, as_of)"
        )

    def functional_currency_at(self, as_of: date) -> Currency:
        """The functional currency in force on `as_of`.

        Raises:
            LookupError: if `as_of` precedes the first recorded period. An
                entity with no determined functional currency on the valuation
                date must fail loudly — under invariant 1 nothing may be
                inferred from the absence of information.
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


@dataclass(frozen=True)
class Group:
    """A consolidation group.

    Attributes:
        group_id: Stable identifier.
        reporting_currency: The consolidated reporting currency. **Drives
            translation only.** It has no bearing on whether an entity-level
            exposure exists (§1.2, §5 Tier-1 question 1).
        fiscal_calendar_id: The fiscal calendar tenor buckets align to.
            Non-Gregorian fiscal calendars (4-4-5) are why bucketing is
            calendar-driven rather than month-arithmetic (§1.8).
        accounting_framework: US GAAP or IFRS — see
            :class:`AccountingFramework`. Branch on it; do not blend.
    """

    group_id: str
    reporting_currency: Currency
    fiscal_calendar_id: str
    accounting_framework: AccountingFramework


@dataclass(frozen=True)
class EntityRegistry:
    """Immutable lookup over the entities and groups in scope for a run.

    Frozen and content-addressable so the entity structure a decision was made
    against can be inlined into provenance and replayed.
    """

    entities: Mapping[str, Entity] = field(default_factory=dict)
    groups: Mapping[str, Group] = field(default_factory=dict)

    def entity(self, entity_id: str) -> Entity:
        """Look up an entity.

        Raises:
            KeyError: on an unknown id — never returns a placeholder.
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def group_of(self, entity_id: str, as_of: date) -> Group:
        """The consolidation group an entity belonged to on `as_of`.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def descendants(self, entity_id: str, as_of: date) -> Iterable[Entity]:
        """Entities consolidating under `entity_id` on `as_of`.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


def functional_ccy(entity: Entity, as_of: date) -> Currency:
    """The functional currency of `entity` as of `as_of`.

    **The canonical accessor.** Every exposure test in this package is written
    against this function rather than against a stored field, because the
    functional currency is temporal and an exposure conclusion is only valid for
    the date it was asked about.

    Raises:
        LookupError: if no period covers `as_of`.
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError
