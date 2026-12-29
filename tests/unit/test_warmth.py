"""Warmth is one deterministic function shared by export, list and brief (#599)."""

from wingman.application.warmth import (
    assess_all,
    assess_warmth,
    shared_company_connections,
)
from wingman.domain.person import Person, PersonOrigin


def _people() -> list[Person]:
    return [
        Person(name="Jane Author", origin=PersonOrigin.MANUAL, company="ExplainCo"),
        Person(
            name="Carol Colleague",
            origin=PersonOrigin.LINKEDIN_CONNECTIONS,
            company="ExplainCo",
            connected_on="2021-04-02",
        ),
        *(
            Person(name=f"Peer {n}", origin=PersonOrigin.LINKEDIN_CONNECTIONS, company="Acme")
            for n in range(4)
        ),
        Person(name="Stranger", origin=PersonOrigin.MANUAL),
    ]


def test_signals_name_every_point() -> None:
    people = _people()
    jane, carol, peer, stranger = people[0], people[1], people[2], people[-1]
    assert assess_warmth(jane, people).summary == "cool (1): 1 shared-company connection"
    # Carol is a direct connection; she is never her own shared connection.
    assert assess_warmth(carol, people).summary == ("warm (2): direct connection since 2021-04-02")
    assert [p.name for p in shared_company_connections(carol, people)] == []
    # Three or more colleagues is two points.
    assert assess_warmth(peer, people).summary == (
        "hot (4): direct connection; 3 shared-company connections"
    )
    assert assess_warmth(stranger, people).summary == "cold (0)"


def test_assess_all_matches_one_at_a_time() -> None:
    people = _people()
    every = assess_all(people)
    assert every == {person.person_id: assess_warmth(person, people) for person in people}
