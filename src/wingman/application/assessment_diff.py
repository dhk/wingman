"""Did anything change between the last two assessments of one role? (#499)

Compares the opportunity's last two runs requirement by requirement and
reports each verdict that moved, plus requirements that appeared or
disappeared. Requirement ids are minted per extraction, so a requirement
is matched across runs by its name, folded for case and spacing.

The point is the case the issue found: the same posting and the same
profile, and six requirements swung. When both runs recorded their inputs
and neither changed, a changed verdict is a fact about the assessor, not
news about the job, and the report says so first. Deterministic: no model
call, local data only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from wingman.application.opportunity_lifecycle import resolve_opportunity
from wingman.domain.opportunity import AssessmentRun, FitVerdict, count_verdicts
from wingman.infrastructure.storage import Storage

# Higher is better. A move down this order is a regression.
_RANK = {FitVerdict.MET: 3, FitVerdict.PARTIAL: 2, FitVerdict.UNKNOWN: 1, FitVerdict.GAP: 0}


def _key(name: str) -> str:
    return " ".join(name.casefold().split())


@dataclass
class Transition:
    requirement: str
    before: FitVerdict
    after: FitVerdict

    @property
    def regressed(self) -> bool:
        return _RANK[self.after] < _RANK[self.before]


@dataclass
class AssessmentDiff:
    opportunity_id: str
    title: str
    runs: int
    before: AssessmentRun | None = None
    after: AssessmentRun | None = None
    changed: list[Transition] = field(default_factory=list)
    unchanged: int = 0
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    # True or False when both runs recorded their inputs; None when one
    # was backfilled from before #499 and cannot say.
    posting_changed: bool | None = None
    profile_changed: bool | None = None
    criteria_changed: bool | None = None
    mode_changed: bool | None = None
    filter_change: str | None = None

    @property
    def inputs_unchanged(self) -> bool:
        return (
            self.posting_changed is False
            and self.profile_changed is False
            and self.criteria_changed is False
            and self.mode_changed is False
        )

    @property
    def verdicts_moved(self) -> bool:
        return bool(self.changed or self.added or self.removed or self.filter_change)


def _verdicts(run: AssessmentRun) -> dict[str, tuple[str, FitVerdict]]:
    """Verdicts keyed by requirement name, in extraction order.

    Two requirements can share a name (different detail or evidence): the
    second becomes 'name #2', and so on, so every verdict is compared and
    none is dropped. Same-named requirements are matched by their order.
    """
    names = {req.requirement_id: req.name for req in run.requirements}
    order = {req.requirement_id: index for index, req in enumerate(run.requirements)}
    out: dict[str, tuple[str, FitVerdict]] = {}
    seen: dict[str, int] = {}
    for assessment in sorted(run.assessments, key=lambda a: order.get(a.requirement_id, 0)):
        name = names.get(assessment.requirement_id)
        if name is None:
            continue
        base = _key(name)
        seen[base] = seen.get(base, 0) + 1
        label = name if seen[base] == 1 else f"{name} #{seen[base]}"
        key = base if seen[base] == 1 else f"{base} #{seen[base]}"
        out[key] = (label, assessment.verdict)
    return out


def _filter_change(before: AssessmentRun, after: AssessmentRun) -> str | None:
    """How the hard-filter outcome changed, or None when it did not."""
    old = before.filtered.clause if before.filtered else None
    new = after.filtered.clause if after.filtered else None
    if old == new:
        return None
    if old is None:
        return f"now filtered by: {new}"
    if new is None:
        return f"no longer filtered (was: {old})"
    return f"filtered by a different clause: {old} → {new}"


def diff_runs(before: AssessmentRun, after: AssessmentRun) -> AssessmentDiff:
    old, new = _verdicts(before), _verdicts(after)
    result = AssessmentDiff(after.opportunity_id, "", 2, before=before, after=after)
    for key, (name, verdict) in new.items():
        if key not in old:
            result.added.append(f"{name} ({verdict.value})")
        elif old[key][1] is verdict:
            result.unchanged += 1
        else:
            result.changed.append(Transition(name, old[key][1], verdict))
    result.removed = [
        f"{name} ({verdict.value})" for key, (name, verdict) in old.items() if key not in new
    ]
    result.filter_change = _filter_change(before, after)
    if not before.backfilled and not after.backfilled:
        result.posting_changed = before.posting_hash != after.posting_hash
        result.profile_changed = before.profile_fingerprint != after.profile_fingerprint
        result.criteria_changed = before.criteria_hash != after.criteria_hash
        result.mode_changed = before.forced != after.forced
    return result


def assessment_diff(ref: str, storage: Storage) -> AssessmentDiff:
    """The last two runs of one opportunity, by id, id prefix or title fragment."""
    opportunity = resolve_opportunity(ref, storage)
    runs = storage.list_assessment_runs(opportunity.opportunity_id)
    if len(runs) < 2:
        return AssessmentDiff(opportunity.opportunity_id, opportunity.title, len(runs))
    result = diff_runs(runs[-2], runs[-1])
    result.title = opportunity.title
    result.runs = len(runs)
    return result


def _counts(run: AssessmentRun) -> str:
    if run.filtered is not None:
        return f"filtered ({run.filtered.clause})"
    counts = count_verdicts(run.assessments)
    return ", ".join(f"{counts[v]} {v.value}" for v in FitVerdict)


def render_assessment_diff(diff: AssessmentDiff) -> str:
    head = f"{diff.title} ({diff.opportunity_id[:8]})"
    if diff.before is None or diff.after is None:
        times = "once" if diff.runs == 1 else f"{diff.runs} times"
        return f"{head} has been assessed {times} since runs were recorded; nothing to compare."
    lines: list[str] = []
    regressions = [t for t in diff.changed if t.regressed]
    if diff.inputs_unchanged and diff.verdicts_moved:
        lines.append(
            f"Changed on unchanged inputs: {head}. The posting text and the profile are the "
            "same as last time, so these moves come from the assessor, not the job."
        )
        if regressions:
            lines.append(f"{len(regressions)} requirement(s) regressed.")
    elif not diff.verdicts_moved:
        lines.append(f"No verdict changed for {head}.")
    else:
        lines.append(f"What changed for {head}:")
    stamp = "%Y-%m-%d %H:%M UTC"
    lines += [
        "",
        f"- Before ({diff.before.created_at.strftime(stamp)}): {_counts(diff.before)}",
        f"- After ({diff.after.created_at.strftime(stamp)}): {_counts(diff.after)}",
    ]
    if diff.posting_changed is None:
        lines.append(
            "- Inputs: unknown. The earlier run was saved before inputs were recorded (#499)."
        )
    else:

        def said(flag: bool | None) -> str:
            return "changed" if flag else "unchanged"

        forced = (
            " A full assessment was forced past the hard filters in one run."
            if (diff.mode_changed)
            else ""
        )
        lines.append(
            f"- Inputs: posting text {said(diff.posting_changed)}, profile "
            f"{said(diff.profile_changed)}, job criteria {said(diff.criteria_changed)}.{forced}"
        )
    if diff.filter_change:
        lines.append(f"- Hard filter: {diff.filter_change}.")
    if diff.changed:
        lines += ["", "Moved:"]
        for t in diff.changed:
            arrow = "down" if t.regressed else "up"
            lines.append(f"- {t.requirement}: {t.before.value} → {t.after.value} ({arrow})")
    if diff.added:
        lines += ["", "New this run: " + "; ".join(diff.added)]
    if diff.removed:
        lines += ["", "Gone this run: " + "; ".join(diff.removed)]
    if diff.unchanged:
        lines += ["", f"{diff.unchanged} requirement(s) kept their verdict."]
    return "\n".join(lines)
