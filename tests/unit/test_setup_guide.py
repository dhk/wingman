"""First-run guidance from inside the conversation (#360).

The walkthrough is written for a person who never touches a terminal, and
lives in a repository they do not have. This is that advice, answering from
the workspace they are actually standing in.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wingman.application.completeness import compute_completeness
from wingman.application.setup_guide import render_setup_guide
from wingman.infrastructure.config import ENV_DATA_DIR, load_config
from wingman.infrastructure.storage import Storage
from wingman.infrastructure.tenants import Tenant


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(ENV_DATA_DIR, str(tmp_path / "ws"))
    config = load_config()
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True, exist_ok=True)
    Storage(config.db_path).close()
    return tmp_path


def _guide(config=None) -> str:
    config = config or load_config()
    with Storage(config.db_path) as storage:
        return render_setup_guide(config, compute_completeness(storage, config))


def test_first_run_leads_with_promise_opener_and_doors(workspace: Path) -> None:
    """Onboarding slice 1: a workspace with no finished steps gets the
    promise, opener and doors — the completeness checklist, criteria
    first, waits until goal and time are known. A checklist before
    listening contradicts the opener."""
    guide = _guide()

    assert "Job searching asks a lot of you" in guide
    assert "emotional burden" in guide
    assert "What do you want to achieve here today?" in guide
    assert "What brought you here today?" in guide
    assert "How much time do you have" in guide
    assert "who drives" in guide
    assert "in whatever form you have it" in guide
    assert "LinkedIn, even if you are unhappy with it" in guide
    assert "Values first is the recommendation" in guide
    assert "Only five minutes?" in guide
    assert "earned readout" in guide
    # The deferred checklist, and its criteria-first head, are absent.
    assert "What to do next" not in guide
    assert "Set your job criteria" not in guide
    assert guide.index("Job searching asks") < guide.index("Ways in")
    assert guide.index("Ways in") < guide.index("Where to look")


def test_established_workspace_keeps_the_completeness_checklist(workspace: Path) -> None:
    """The other half of slice 1: once a step is finished, the guide is
    the established rendering — completeness checklist, criteria among
    the computed actions, finished steps named."""
    from wingman.application.job_scoring import criteria_path

    config = load_config()
    criteria_path(config).write_text("# Job criteria\n\nAnything.\n", encoding="utf-8")

    guide = _guide(config)

    assert "What to do next" in guide
    assert "Already done here" in guide
    assert "Job searching asks a lot of you" not in guide
    assert guide.index("What to do next") < guide.index("Where to look")


def test_interview_captures_alone_end_the_first_run(workspace: Path) -> None:
    """The recommended Values-first path fills nothing but captures, and
    must not be answered with the welcome and an invitation to start over."""
    from wingman.application.interview import capture_interview_reaction

    config = load_config()
    with Storage(config.db_path) as storage:
        capture_interview_reaction(
            "values_pro", "Ada Lovelace", "she showed her work", config, storage
        )

    guide = _guide(config)

    assert "Job searching asks a lot of you" not in guide
    assert "Where you are with wingman" in guide
    assert "What to do next" in guide
    assert "1 interview answer captured" in guide


def test_first_run_still_delivers_an_operator_message(workspace: Path) -> None:
    """setup_guide acknowledges operator delivery after rendering, so the
    first-run branch deferring the checklist must not burn a once-only
    operator message unread (#224)."""
    from wingman.infrastructure.broadcast import OperatorMessage

    config = load_config()
    with Storage(config.db_path) as storage:
        report = compute_completeness(storage, config)
    report.operator_action = OperatorMessage(
        id="test-operator-1",
        action="Re-ingest your CV",
        why="The parser changed.",
        how="upload it again",
    )

    guide = render_setup_guide(config, report)

    assert "Re-ingest your CV" in guide
    assert "not something wingman measured" in guide
    assert "Set your job criteria" not in guide


def test_donation_protocol_is_copy_only_in_wingman_flow_docstring() -> None:
    """Slice 1 donation: one optional $10 ask after the second payoff in
    the conversation, no state, no cross-session memory claim."""
    from wingman import mcp_server

    doc = mcp_server.wingman_flow.__doc__ or ""
    assert "https://buymeacoffee.com/davehk" in doc
    assert "$10" in doc
    assert "second substantial payoff" in doc
    assert "never at welcome" in doc
    assert "do not claim Wingman will remember" in doc


def test_a_finished_step_is_named_as_finished(workspace: Path) -> None:
    """Somebody who set their criteria an hour ago and is then told to set
    their criteria stops trusting the rest of the advice."""
    from wingman.application.job_scoring import criteria_path

    config = load_config()
    criteria_path(config).write_text("# Job criteria\n\nAnything.\n", encoding="utf-8")

    guide = _guide(config)

    assert "Already done here" in guide
    assert "job criteria set" in guide
    assert "let's set up my job criteria" not in guide


def test_a_hosted_tenant_is_not_told_to_schedule_what_already_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The most common wrong answer, and it sends them after somebody else's
    job. A tenant-bound config is self-identifying, so this is checkable."""
    monkeypatch.delenv(ENV_DATA_DIR, raising=False)
    data_dir = tmp_path / "tenants" / "riley"
    data_dir.mkdir(parents=True)
    Storage(data_dir / "wingman.db").close()
    config = Tenant(slug="riley", data_dir=data_dir).config()

    guide = _guide(config)

    assert "already happens for you" in guide
    assert "cron" not in guide
    assert "no daemon" not in guide


def test_somebody_running_their_own_copy_is_told_to_schedule_it(workspace: Path) -> None:
    guide = _guide()

    assert "yours to schedule" in guide
    assert "cron or launchd" in guide


def test_it_points_at_the_standing_rhythm_without_inventing_one(workspace: Path) -> None:
    """The cadence is #359's interview to run, not a number this guesses."""
    guide = _guide()

    assert "standing rhythm" in guide
    for guessed in ("every Monday", "8am", "daily at"):
        assert guessed not in guide


def test_it_names_the_three_places_to_look(workspace: Path) -> None:
    guide = _guide()

    for surface in ("Profile", "Progress", "what's my status"):
        assert surface in guide


def test_the_title_follows_the_workspace(workspace: Path) -> None:
    """Nobody with an established workspace asks how to set up, so a
    first-run heading is how this tool stops being called by the people it
    still has answers for (#365)."""
    from wingman.application.job_scoring import criteria_path

    assert _guide().startswith("Getting set up with wingman")

    config = load_config()
    criteria_path(config).write_text("# Job criteria\n\nSet.\n", encoding="utf-8")

    assert _guide(config).startswith("Where you are with wingman")


def test_criteria_are_shown_as_revisitable_not_finished_forever(workspace: Path) -> None:
    """Criteria age — the digest already nags at a month old — and every
    opening is scored against them until somebody revisits."""
    from wingman.application.job_scoring import criteria_path

    guide = _guide()
    assert "review my job criteria" not in guide  # nothing to revisit yet

    config = load_config()
    criteria_path(config).write_text("# Job criteria\n\nSet.\n", encoding="utf-8")
    guide = _guide(config)

    assert "review my job criteria" in guide
    assert "They age" in guide
