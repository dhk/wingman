---
id: values
version: 0.1.0
archetype: nomination
experience_promise: >
  You finish having said, in your own words, what you admire and what you
  will not be part of, with a clear view of what that says you value.
duration_min: 20
sensitivity: [personal-values, opinions-about-people, opinions-about-organisations, felt-responses]
writes: [goals_plan]
routes: [values, reactions]
---

## card: name
explain: >
  This is about what you value, seen through people you would welcome or avoid
  and organisations you would be proud or unwilling to be part of. Only your
  own words become evidence, and nothing is saved until you confirm it.
  Anything you captured before is kept and you can add to it. The naming
  happens in the Perspectives interview, and this loop waits here for you.
type: handoff
ask: Where would you like to start?
exit:
  - label: Name people and organisations
    route: values
  - label: React to things you've read (optional extra)
    route: reactions

## card: felt
explain: This checks how the experience landed for you. Your rating and reason stay in this workspace.
type: scale_then_free_text
ask: How do you feel about what you have said you value so far?
stores_with: [loop_id, loop_version]
