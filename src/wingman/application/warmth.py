"""Deterministic warmth: how close a path to a person is (RFC-020, #599).

Arithmetic over what the workspace actually knows, decomposed so each point
names the signal behind it rather than collapsing into one opaque score. No
model call, no guessing. The person export, people list and people brief all
read the same numbers from here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from wingman.application.similarity import company_key
from wingman.domain.person import Person, PersonOrigin


@dataclass(frozen=True)
class WarmthSignal:
    """One named, independently auditable component of the warmth vector (RFC-020)."""

    name: str
    points: int
    description: str


@dataclass(frozen=True)
class Warmth:
    """A person's warmth score, its label, and the signals that produced it."""

    score: int
    label: str
    signals: tuple[WarmthSignal, ...]

    @property
    def summary(self) -> str:
        """'warm (3): direct connection; 1 shared-company connection'."""
        detail = "; ".join(signal.description for signal in self.signals)
        return f"{self.label} ({self.score})" + (f": {detail}" if detail else "")


def warmth_signals(person: Person, common_count: int) -> list[WarmthSignal]:
    """The signals for one person, given how many shared-company connections they have."""
    signals: list[WarmthSignal] = []
    if person.connected_on or person.origin is PersonOrigin.LINKEDIN_CONNECTIONS:
        since = f" since {person.connected_on}" if person.connected_on else ""
        signals.append(WarmthSignal("direct_connection", 2, f"direct connection{since}"))
    if common_count:
        points = 2 if common_count >= 3 else 1
        plural = "s" if common_count != 1 else ""
        signals.append(
            WarmthSignal(
                "shared_connections", points, f"{common_count} shared-company connection{plural}"
            )
        )
    return signals


def warmth_label(signals: Iterable[WarmthSignal]) -> tuple[int, str]:
    score = sum(signal.points for signal in signals)
    label = "cold" if score == 0 else "cool" if score == 1 else "warm" if score <= 3 else "hot"
    return score, label


def shared_company_connections(person: Person, people: Iterable[Person]) -> list[Person]:
    """The user's own LinkedIn connections at this person's company, them excluded."""
    if not person.company:
        return []
    key = company_key(person.company)
    return [
        other
        for other in people
        if other.person_id != person.person_id
        and other.origin is PersonOrigin.LINKEDIN_CONNECTIONS
        and company_key(other.company or "") == key
    ]


def assess_warmth(person: Person, people: Iterable[Person]) -> Warmth:
    """Score one person against everyone else in the workspace."""
    signals = warmth_signals(person, len(shared_company_connections(person, people)))
    score, label = warmth_label(signals)
    return Warmth(score, label, tuple(signals))


def assess_all(people: list[Person]) -> dict[str, Warmth]:
    """Warmth for every person, keyed by person_id: the same numbers as
    assess_warmth, with the company counts built once instead of per person."""
    by_company: dict[str, int] = {}
    for other in people:
        if other.origin is PersonOrigin.LINKEDIN_CONNECTIONS:
            key = company_key(other.company or "")
            by_company[key] = by_company.get(key, 0) + 1
    result: dict[str, Warmth] = {}
    for person in people:
        common = 0
        if person.company:
            common = by_company.get(company_key(person.company), 0)
            if person.origin is PersonOrigin.LINKEDIN_CONNECTIONS:
                common -= 1  # never count them as their own shared connection
        signals = warmth_signals(person, common)
        score, label = warmth_label(signals)
        result[person.person_id] = Warmth(score, label, tuple(signals))
    return result
