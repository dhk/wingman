import json
import re
from pathlib import Path

import pytest

from wingman.application.assess import assess_job
from wingman.application.ingest import IngestError
from wingman.application.pov import CORPUS_PERSON_ID, CORPUS_PERSON_NAME
from wingman.domain.profile import ProfileItem
from wingman.domain.values import (
    SCORING_CONTRACT_VERSION,
    AxisDirection,
    ValueAxis,
    ValueAxisEvidence,
    ValueProfile,
    ValueView,
)
from wingman.infrastructure.config import ENV_DATA_DIR, Config, load_config
from wingman.infrastructure.storage import Storage
from wingman.providers.base import ModelRequest, ModelResponse

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "fit_assessment" / "case_001_basic"


class TemplatedRecordedProvider:
    """Replays recorded text, substituting __REQ_N__ with requirement IDs from the prompt."""

    def __init__(self, text: str) -> None:
        self._text = text

    def complete(self, request: ModelRequest) -> ModelResponse:
        ids = re.findall(r'"requirement_id": "([^"]+)"', request.prompt)
        text = self._text
        for index, requirement_id in enumerate(ids):
            text = text.replace(f"__REQ_{index}__", requirement_id)
        return ModelResponse(text=text, provider="recorded", model="templated", latency_ms=0)


@pytest.fixture
def workspace(tmp_path: Path) -> Config:
    config = load_config(env={ENV_DATA_DIR: str(tmp_path / "ws")})
    for directory in (config.data_dir, config.inbox_dir, config.reports_dir):
        directory.mkdir(parents=True)
    return config


def _seed_profile(storage: Storage) -> None:
    raw = json.loads((FIXTURE / "profile.json").read_text(encoding="utf-8"))
    for entry in raw:
        storage.add_profile_item(ProfileItem.model_validate(entry))


def _providers() -> tuple[TemplatedRecordedProvider, TemplatedRecordedProvider]:
    extract = TemplatedRecordedProvider(
        (FIXTURE / "requirements_response.json").read_text(encoding="utf-8")
    )
    assess = TemplatedRecordedProvider(
        (FIXTURE / "assessment_response.json").read_text(encoding="utf-8")
    )
    return extract, assess


def test_assess_produces_cited_fit_brief(workspace: Config) -> None:
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        assert storage.count_opportunities() == 1

    assert report.requirements == 4
    assert report.verdicts == {"met": 2, "partial": 1, "unknown": 1}
    assert report.downgraded == []
    assert "Resolve 1 unknown requirement(s)" in report.next_action

    markdown = report.brief_md_path.read_text(encoding="utf-8")
    assert "# Fit Brief: Senior Data Engineer — Acme Analytics" in markdown
    assert "### Met — Apache Kafka in production" in markdown
    assert "> Production experience with Apache Kafka." in markdown
    assert "**Apache Kafka**" in markdown
    assert "Next action:" in markdown

    payload = json.loads(report.brief_json_path.read_text(encoding="utf-8"))
    for assessment in payload["opportunity"]["assessments"]:
        if assessment["verdict"] in {"met", "partial"}:
            assert assessment["evidence_item_ids"], assessment
        else:
            assert assessment["verdict"] in {"gap", "unknown"}, assessment


def test_reassess_updates_existing_opportunity(workspace: Config) -> None:
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        first = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        second = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        assert storage.count_opportunities() == 1
        assert second.opportunity_id == first.opportunity_id
        assert second.source_reused is True


def test_blank_evidence_quote_is_rejected(workspace: Config) -> None:
    extract = TemplatedRecordedProvider(
        '{"requirements": [{"name": "Sneaky", "kind": "required", "quotes": ["  "]},'
        ' {"name": "Python data pipelines", "kind": "required",'
        ' "quotes": ["5+ years building data pipelines in Python."]}]}'
    )
    assess = TemplatedRecordedProvider(
        '{"assessments": [{"requirement_id": "__REQ_0__", "verdict": "gap",'
        ' "rationale": "", "confidence": 0.5}]}'
    )
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
    assert report.requirements == 1
    assert [r.reason for r in report.rejected_requirements] == ["empty evidence quote"]


def test_duplicate_assessment_is_reported_not_silent(workspace: Config) -> None:
    extract, _ = _providers()
    assess = TemplatedRecordedProvider(
        '{"assessments": ['
        '{"requirement_id": "__REQ_0__", "verdict": "gap", "rationale": "first", "confidence": 0.5},'
        '{"requirement_id": "__REQ_0__", "verdict": "met", "rationale": "second",'
        ' "evidence_item_ids": ["item-python"], "confidence": 0.9}]}'
    )
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        opportunity = storage.find_opportunity_by_source(report.source_record_id)
    assert any("duplicate assessment" in note for note in report.downgraded)
    assert opportunity is not None
    first = next(a for a in opportunity.assessments if a.rationale.startswith("first"))
    assert first.verdict.value == "gap"  # the first assessment wins; the duplicate is dropped


def test_assess_requires_profile(workspace: Config) -> None:
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        with pytest.raises(IngestError, match="wingman ingest"):
            assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        assert storage.count_source_records() == 0


# --- the consumer: a fit brief that can cite how you want to work (#356) ------


def _work_profile() -> ValueProfile:
    """A work-view profile of the shape `my_values(view='work')` stores."""
    return ValueProfile(
        subject_id=CORPUS_PERSON_ID,
        subject_name=CORPUS_PERSON_NAME,
        view=ValueView.WORK,
        axes=[
            ValueAxis(
                name="Verification as a precondition for shipping",
                description="Will not ship what nobody can check.",
                score=0.67,
                label="strongly drawn to",
                evidence=[
                    ValueAxisEvidence(
                        item_id="item-verification",
                        subtype="alignment_of_perspective_agree",
                        target="https://example.com/essay",
                        quote="Denying people the information they need is denying them choice.",
                        direction=AxisDirection.SUPPORTS,
                        signed_weight=0.67,
                    )
                ],
            )
        ],
        items_used=7,
        source_item_ids=["item-verification"],
        provider="scripted",
        model="scripted-1",
        prompt_version="value_axes_work_v1",
        scoring_version=SCORING_CONTRACT_VERSION,
    )


def test_the_fit_brief_cites_the_work_profile_when_one_exists(workspace: Config) -> None:
    """The reason to build a second view at all. Without a consumer this is
    a chart nobody reads — so the brief that argues whether a role suits
    somebody names the conditions they need, cited to the same captures the
    axis was scored from."""
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        storage.save_value_profile(_work_profile())
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)

    markdown = report.brief_md_path.read_text(encoding="utf-8")
    assert "## How you want to work" in markdown
    assert "### Verification as a precondition for shipping (+0.67 — strongly drawn to)" in markdown
    # Cited, not asserted: the capture the axis was read from travels with it.
    assert "Denying people the information they need is denying them choice." in markdown
    assert "`item-verification`" in markdown
    # And it says out loud that it decided nothing above, so nobody reads a
    # working condition as evidence that a requirement is met.
    assert "not evidence that a requirement is met" in markdown

    payload = json.loads(report.brief_json_path.read_text(encoding="utf-8"))
    assert payload["work_profile"]["view"] == "work"


def test_the_work_profile_never_reaches_the_assessing_model(workspace: Config) -> None:
    """An inferred axis must not become the evidence a requirement was
    judged on. With and without a stored work profile, every verdict is
    identical — the brief gains a section, not an opinion."""
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        extract, assess = _providers()
        without = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        # Read now: re-assessing the same posting rewrites the same file,
        # by design (a stable slug per opportunity).
        without_markdown = without.brief_md_path.read_text(encoding="utf-8")

    with Storage(workspace.db_path) as storage:
        storage.save_value_profile(_work_profile())
        extract, assess = _providers()
        with_profile = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)

    assert with_profile.verdicts == without.verdicts
    assert with_profile.downgraded == without.downgraded
    assert "How you want to work" not in without_markdown


def test_a_brief_carries_the_work_profiles_own_caveats_forward(workspace: Config) -> None:
    """A brief is exactly the document that gets forwarded to somebody who
    will never see the tool that produced it. A caveat left behind at the
    console is a caveat that reached nobody who acts on it."""
    superseded = _work_profile().model_copy(update={"scoring_version": "values-scoring-0"})
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        storage.save_value_profile(superseded)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)

    markdown = report.brief_md_path.read_text(encoding="utf-8")
    assert "values-scoring-0" in markdown
    assert "wingman values --refresh --view work" in markdown


def _with_posting(posting: dict[str, object]) -> TemplatedRecordedProvider:
    raw = json.loads((FIXTURE / "requirements_response.json").read_text(encoding="utf-8"))
    raw["posting"] = posting
    return TemplatedRecordedProvider(json.dumps(raw))


def test_assess_keeps_posting_details_found_in_the_text(workspace: Config) -> None:
    """#497: company and title come off the page, verbatim, at assess time."""
    _, assess = _providers()
    extract = _with_posting(
        {
            "title": "Senior Data Engineer",
            "company": "Acme Analytics",
            "location": "Remote, US",  # not in the posting: dropped, not stored
            "comp_band": None,  # the posting has no pay: a fact, recorded
        }
    )
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        opportunity = storage.get_opportunity(report.opportunity_id)
    assert opportunity is not None and opportunity.posting is not None
    posting = opportunity.posting
    assert (posting.title, posting.company) == ("Senior Data Engineer", "Acme Analytics")
    assert posting.location is None
    assert posting.comp_band == "not published"
    assert posting.fetched_at is None  # assessed from a file, not fetched


def test_a_band_the_posting_does_not_state_is_unknown_not_invented(
    workspace: Config, tmp_path: Path
) -> None:
    job = tmp_path / "job.md"
    job.write_text(
        "Source: https://jobs.example.com/1\n\n"
        + (FIXTURE / "job.md").read_text(encoding="utf-8")
        + "\nPay: $180,000 - $220,000 base.\n",
        encoding="utf-8",
    )
    _, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        stated = assess_job(
            job, workspace, storage, _with_posting({"comp_band": "$180,000 - $220,000"}), assess
        )
        got = storage.get_opportunity(stated.opportunity_id)
    assert got is not None and got.posting is not None
    assert got.posting.comp_band == "$180,000 - $220,000"
    # A hand-saved file with a Source line was not fetched by wingman.
    assert got.posting.fetched_at is None

    with Storage(workspace.db_path) as storage:
        invented = assess_job(
            job, workspace, storage, _with_posting({"comp_band": "$300,000"}), assess
        )
        again = storage.get_opportunity(invented.opportunity_id)
    assert again is not None and again.posting is not None
    assert again.posting.comp_band is None


def test_the_listing_shows_details_or_says_they_were_not_captured(workspace: Config) -> None:
    from wingman.application.opportunities import (
        list_opportunity_summaries,
        render_opportunity_listing,
    )

    _, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(
            FIXTURE / "job.md",
            workspace,
            storage,
            _with_posting({"company": "Acme Analytics", "comp_band": None}),
            assess,
        )
        listing = render_opportunity_listing(list_opportunity_summaries(storage, workspace))
        assert "@ Acme Analytics" in listing and "pay: not published" in listing
        old = storage.get_opportunity(report.opportunity_id)
        assert old is not None
        storage.save_opportunity(old.model_copy(update={"posting": None}))
        listing = render_opportunity_listing(list_opportunity_summaries(storage, workspace))
    assert "pay: not captured (assessed before #497)" in listing


def test_no_answer_about_pay_is_unknown_not_not_published(workspace: Config) -> None:
    """Codex on #734: a reply with no posting object, or no comp_band key, says
    nothing about pay, so it must not be recorded as 'not published'."""
    _, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        bare = assess_job(FIXTURE / "job.md", workspace, storage, _providers()[0], assess)
        first = storage.get_opportunity(bare.opportunity_id)
        assert first is not None and first.posting is not None
        assert first.posting.comp_band is None
        keyless = assess_job(
            FIXTURE / "job.md", workspace, storage, _with_posting({"company": "Acme"}), assess
        )
        second = storage.get_opportunity(keyless.opportunity_id)
    assert second is not None and second.posting is not None
    assert second.posting.comp_band is None


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_pay_answer_is_unknown_not_not_published(workspace: Config, blank: str) -> None:
    """Codex on #734: an empty comp_band string is no answer, unlike an
    explicit null, so it must not be recorded as 'not published'."""
    _, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(
            FIXTURE / "job.md", workspace, storage, _with_posting({"comp_band": blank}), assess
        )
        got = storage.get_opportunity(report.opportunity_id)
    assert got is not None and got.posting is not None
    assert got.posting.comp_band is None


def test_a_refetch_records_its_own_fetch_time(workspace: Config) -> None:
    """Codex on #734: a re-fetch of an unchanged page reuses the first source
    record, so fetched_at must come from this fetch, not the record."""
    from datetime import datetime

    from wingman.application.assess import fetch_job_posting

    lines = (FIXTURE / "job.md").read_text(encoding="utf-8").splitlines()
    page = "<html><body>" + "".join(f"<p>{line}</p>" for line in lines if line) + "</body></html>"
    url = "https://jobs.example.com/acme/1"
    _, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        first_path = fetch_job_posting(url, workspace, fetcher=lambda u: page.encode())
        first = assess_job(first_path, workspace, storage, _with_posting({}), assess)
        got_first = storage.get_opportunity(first.opportunity_id)
        second_path = fetch_job_posting(url, workspace, fetcher=lambda u: page.encode())
        second = assess_job(second_path, workspace, storage, _with_posting({}), assess)
        got_second = storage.get_opportunity(second.opportunity_id)
    assert second.source_reused is True  # same page, same source record
    assert got_first is not None and got_first.posting is not None
    assert got_second is not None and got_second.posting is not None
    stamp = second_path.name.split("-", 1)[0]
    expected = datetime.strptime(stamp + "+0000", "%Y%m%dT%H%M%S%f%z")
    assert got_second.posting.fetched_at == expected
    assert got_first.posting.fetched_at is not None
    assert got_second.posting.fetched_at > got_first.posting.fetched_at


# --- #500: the hard filters, checked before scoring ------------------------

_CRITERIA = (
    "## Hard filters\n- Remote only — no on-site roles, regardless of the work.\n\n"
    "## Role families\n- Data platform engineering.\n"
)


class _JudgeThenTemplate:
    """Answers the hard-filter judge with `judgment`, anything else as recorded."""

    def __init__(self, recorded: TemplatedRecordedProvider, judgment: dict[str, object]) -> None:
        self._recorded = recorded
        self._judgment = judgment
        self.judge_calls = 0
        self.other_calls = 0

    def complete(self, request: ModelRequest) -> ModelResponse:
        from wingman.application.job_scoring import JUDGE_SYSTEM_PROMPT

        if request.system == JUDGE_SYSTEM_PROMPT:
            self.judge_calls += 1
            return ModelResponse(
                text=json.dumps(self._judgment), provider="recorded", model="judge", latency_ms=0
            )
        self.other_calls += 1
        return self._recorded.complete(request)


def _judgment(hard_filter: str = "", quote: str = "") -> dict[str, object]:
    return {
        "title": "Senior Data Engineer",
        "score": 0 if hard_filter else 80,
        "wants_score": 80,
        "hard_filter_failed": hard_filter,
        "hard_filter_quote": quote,
        "hard_filter_pay": None,
        "reasons": ["Role families: data platform work"],
        "quotes": [],
    }


def _onsite_job(tmp_path: Path) -> Path:
    job = tmp_path / "onsite.md"
    job.write_text(
        (FIXTURE / "job.md").read_text(encoding="utf-8")
        + "\nThis role is on-site five days a week in our Denver office.\n",
        encoding="utf-8",
    )
    return job


def test_a_posting_that_fails_a_hard_filter_is_recorded_not_scored(
    workspace: Config, tmp_path: Path
) -> None:
    from wingman.application.assess import render_assess_result
    from wingman.application.job_scoring import save_criteria
    from wingman.application.opportunities import (
        list_opportunity_summaries,
        render_opportunity_listing,
    )

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(
        recorded,
        _judgment(
            "Remote only — no on-site roles",
            "This role is on-site five days a week in our Denver office.",
        ),
    )
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(_onsite_job(tmp_path), workspace, storage, extract, assess)
        listing = render_opportunity_listing(list_opportunity_summaries(storage, workspace))
        saved = storage.get_opportunity(report.opportunity_id)

    # One judge call and nothing else: no extraction, no assessment.
    assert assess.judge_calls == 1 and assess.other_calls == 0
    assert report.filtered is not None
    assert report.filtered.clause == "Remote only — no on-site roles"
    assert "on-site five days a week" in report.filtered.quote
    assert report.requirements == 0 and report.brief_md_path is None
    assert saved is not None and saved.filtered is not None and saved.assessments == []
    assert "FILTERED: Remote only — no on-site roles" in listing
    assert "1 opportunities (1 filtered by a hard filter)." in listing
    text = render_assess_result(report)
    assert text.startswith("Not assessed: ")
    assert "force=true" in text


def test_force_assesses_in_full_and_skips_the_check(workspace: Config, tmp_path: Path) -> None:
    from wingman.application.job_scoring import save_criteria

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(recorded, _judgment("Remote only", "on-site five days a week"))
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        first = assess_job(_onsite_job(tmp_path), workspace, storage, extract, assess)
        forced = assess_job(_onsite_job(tmp_path), workspace, storage, extract, assess, force=True)
        saved = storage.get_opportunity(forced.opportunity_id)

    assert first.filtered is not None
    # The same opportunity, now scored, and the forced run made no judge call.
    assert forced.opportunity_id == first.opportunity_id
    assert assess.judge_calls == 1
    assert forced.filtered is None and forced.requirements == 4
    assert "a full assessment was asked for" in forced.filter_note
    assert saved is not None and saved.filtered is None


def test_a_posting_that_passes_is_assessed_as_before(workspace: Config) -> None:
    from wingman.application.job_scoring import save_criteria

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(recorded, _judgment())
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
    assert assess.judge_calls == 1
    assert report.filtered is None and report.requirements == 4
    assert report.filter_note == ""


def test_a_filter_the_posting_does_not_state_is_overturned_and_scored(
    workspace: Config,
) -> None:
    """The judge's filter must rest on the posting's words (#544): a quote
    that isn't in the posting overturns it, and the role is assessed."""
    from wingman.application.job_scoring import save_criteria

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(recorded, _judgment("Remote only", "on-site in Denver"))
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
    assert report.filtered is None
    assert report.requirements == 4


def test_without_saved_criteria_nothing_is_checked_and_the_report_says_so(
    workspace: Config,
) -> None:
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
    assert report.filtered is None
    assert "no job criteria are saved yet" in report.filter_note


def test_a_filtered_role_cannot_be_packed(workspace: Config, tmp_path: Path) -> None:
    from wingman.application.job_scoring import save_criteria
    from wingman.application.pack import build_application_pack

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(
        recorded, _judgment("Remote only", "on-site five days a week in our Denver office")
    )
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        assess_job(_onsite_job(tmp_path), workspace, storage, extract, assess)
        with pytest.raises(IngestError, match="stopped by your hard filter"):
            build_application_pack("Senior Data Engineer", workspace, storage)


def test_a_filtered_role_is_not_a_positive_anchor_for_scoring(
    workspace: Config, tmp_path: Path
) -> None:
    from wingman.application.job_scoring import _positive_anchors, save_criteria

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(
        recorded, _judgment("Remote only", "on-site five days a week in our Denver office")
    )
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        assess_job(_onsite_job(tmp_path), workspace, storage, extract, assess)
        assert _positive_anchors(storage) == []


# --- #499: lineage and assessment_diff -------------------------------------


def _worse_assess() -> TemplatedRecordedProvider:
    """The same requirements, judged worse: what the issue saw on one posting."""
    text = (FIXTURE / "assessment_response.json").read_text(encoding="utf-8")
    text = (
        text.replace('"verdict": "met"', '"verdict": "unknown"')
        .replace('"evidence_item_ids": ["item-kafka"]', '"evidence_item_ids": []')
        .replace('"evidence_item_ids": ["item-migration"]', '"evidence_item_ids": []')
    )
    return TemplatedRecordedProvider(text)


def _fetched(tmp_path: Path, name: str, url: str, extra: str = "") -> Path:
    path = tmp_path / name
    body = (FIXTURE / "job.md").read_text(encoding="utf-8")
    path.write_text(f"Source: {url}\n\n{body}{extra}\n", encoding="utf-8")
    return path


def test_reassessing_supersedes_and_keeps_every_run(workspace: Config) -> None:
    from wingman.application.opportunities import (
        list_opportunity_summaries,
        render_opportunity_listing,
    )

    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        first = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        second = assess_job(FIXTURE / "job.md", workspace, storage, extract, _worse_assess())
        runs = storage.list_assessment_runs(first.opportunity_id)
        listing = render_opportunity_listing(list_opportunity_summaries(storage, workspace))
        current = storage.get_opportunity(first.opportunity_id)

    assert second.opportunity_id == first.opportunity_id
    assert [run.superseded_by for run in runs] == [runs[1].run_id, None]
    assert runs[0].assessments != runs[1].assessments
    assert current is not None and current.assessed_at is not None
    assert current.assessments == runs[1].assessments
    assert "assessed 2 times" in listing
    assert "1 opportunities." in listing


def test_a_refetch_with_changed_text_is_the_same_opportunity(
    workspace: Config, tmp_path: Path
) -> None:
    url = "https://job-boards.greenhouse.io/acme/jobs/5116927008"
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        first = assess_job(_fetched(tmp_path, "a.md", url), workspace, storage, extract, assess)
        again = assess_job(
            _fetched(tmp_path, "b.md", url + "/?utm_source=x#apply", extra="\nApply by Friday."),
            workspace,
            storage,
            extract,
            assess,
        )
        assert storage.count_opportunities() == 1
        saved = storage.get_opportunity(first.opportunity_id)
    assert again.opportunity_id == first.opportunity_id
    # A new source record (the text changed), the same posting.
    assert again.source_record_id != first.source_record_id
    assert saved is not None and saved.posting_key == url


def test_the_diff_reports_a_regression_on_unchanged_inputs(workspace: Config) -> None:
    from wingman.application.assessment_diff import assessment_diff, render_assessment_diff

    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        assess_job(FIXTURE / "job.md", workspace, storage, extract, _worse_assess())
        diff = assessment_diff(report.opportunity_id[:8], storage)

    assert diff.inputs_unchanged
    assert {(t.before.value, t.after.value) for t in diff.changed} == {("met", "unknown")}
    assert all(t.regressed for t in diff.changed)
    text = render_assessment_diff(diff)
    assert text.startswith("Changed on unchanged inputs: ")
    assert "2 requirement(s) regressed." in text
    assert "met → unknown (down)" in text


def test_a_changed_profile_is_not_called_an_assessor_fault(workspace: Config) -> None:
    from wingman.application.assessment_diff import assessment_diff, render_assessment_diff
    from wingman.domain.profile import ItemStatus

    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        kafka = next(i for i in storage.list_profile_items() if i.item_id == "item-kafka")
        storage.update_profile_item(kafka.model_copy(update={"status": ItemStatus.SUPERSEDED}))
        assess_job(FIXTURE / "job.md", workspace, storage, extract, _worse_assess())
        diff = assessment_diff(report.opportunity_id, storage)
    assert diff.profile_changed is True
    assert not diff.inputs_unchanged
    assert not render_assessment_diff(diff).startswith("Changed on unchanged inputs")


def test_one_run_has_nothing_to_compare(workspace: Config) -> None:
    from wingman.application.assessment_diff import assessment_diff, render_assessment_diff

    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        text = render_assessment_diff(assessment_diff(report.opportunity_id, storage))
    assert "assessed once" in text and "nothing to compare" in text


def test_a_row_from_before_lineage_is_backfilled_and_cannot_vouch_for_inputs(
    workspace: Config,
) -> None:
    from wingman.application.assessment_diff import assessment_diff, render_assessment_diff

    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        # Simulate a database from before #499: the row, but no runs.
        storage._conn.execute("DELETE FROM assessment_runs")
        storage._conn.commit()
        assess_job(FIXTURE / "job.md", workspace, storage, extract, _worse_assess())
        runs = storage.list_assessment_runs(report.opportunity_id)
        diff = assessment_diff(report.opportunity_id, storage)
    assert [run.backfilled for run in runs] == [True, False]
    assert diff.posting_changed is None
    text = render_assessment_diff(diff)
    assert "Inputs: unknown" in text
    assert "met → unknown" in text


def test_posting_key_keeps_the_job_and_drops_the_noise() -> None:
    from wingman.application.assess import posting_key

    assert posting_key("pasted text, no source") == ""
    assert (
        posting_key("Source: https://Jobs.Lever.co/acme/123/?utm_medium=x&lever-source=li#top\n")
        == "https://jobs.lever.co/acme/123"
    )
    assert (
        posting_key("Source: https://boards.example.com/jobs?gh_jid=42&utm_source=y\n")
        == "https://boards.example.com/jobs?gh_jid=42"
    )


def test_a_filtered_verdict_records_which_model_and_prompt_judged_it(
    workspace: Config, tmp_path: Path
) -> None:
    from wingman.application.job_scoring import JUDGE_PROMPT_VERSION, save_criteria

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(
        recorded, _judgment("Remote only", "on-site five days a week in our Denver office")
    )
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(_onsite_job(tmp_path), workspace, storage, extract, assess)
        saved = storage.get_opportunity(report.opportunity_id)
    assert saved is not None and saved.filtered is not None
    assert saved.filtered.judged_by == "recorded/judge"
    assert saved.filtered.prompt_version == JUDGE_PROMPT_VERSION
    assert report.models == {
        "synthesize_balanced": "recorded/judge",
        "prompts": JUDGE_PROMPT_VERSION,
    }


def test_force_does_not_need_a_readable_criteria_file(workspace: Config) -> None:
    from wingman.application.job_scoring import criteria_path

    path = criteria_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xfe not utf-8")
    extract, assess = _providers()
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        with pytest.raises(IngestError, match="criteria file could not be read"):
            assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        forced = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess, force=True)
    assert forced.requirements == 4


def _run(requirements: list[tuple[str, str]], **extra: object) -> object:
    from wingman.domain.opportunity import (
        AssessmentRun,
        FitVerdict,
        Requirement,
        RequirementAssessment,
        RequirementKind,
    )
    from wingman.domain.profile import EvidenceSpan

    reqs, assessments = [], []
    for name, verdict in requirements:
        req = Requirement(
            name=name,
            kind=next(iter(RequirementKind)),
            evidence=[EvidenceSpan(source_record_id="s", quote=name)],
        )
        reqs.append(req)
        assessments.append(
            RequirementAssessment(
                requirement_id=req.requirement_id,
                verdict=FitVerdict(verdict),
                rationale="r",
                confidence=0.5,
            )
        )
    fields: dict[str, object] = {
        "opportunity_id": "o",
        "source_record_id": "s",
        "requirements": reqs,
        "assessments": assessments,
        "posting_hash": "p",
        "profile_fingerprint": "f",
        "criteria_hash": "c",
    }
    fields.update(extra)
    return AssessmentRun.model_validate(fields)


def test_same_named_requirements_are_each_compared() -> None:
    from wingman.application.assessment_diff import diff_runs

    before = _run([("Python", "met"), ("Python", "met")])
    after = _run([("Python", "met"), ("Python", "gap")])
    diff = diff_runs(before, after)  # type: ignore[arg-type]
    assert [(t.requirement, t.before.value, t.after.value) for t in diff.changed] == [
        ("Python #2", "met", "gap")
    ]
    assert diff.unchanged == 1


def test_a_changed_filter_reason_is_a_change() -> None:
    from wingman.application.assessment_diff import diff_runs, render_assessment_diff
    from wingman.domain.opportunity import HardFilterVerdict

    before = _run([], filtered=HardFilterVerdict(clause="Remote only"))
    after = _run([], filtered=HardFilterVerdict(clause="Base salary at least $225k"))
    diff = diff_runs(before, after)  # type: ignore[arg-type]
    diff.title = "Role"
    assert diff.verdicts_moved
    assert "filtered by a different clause: Remote only → Base salary" in (
        render_assessment_diff(diff)
    )


def test_changed_criteria_or_a_forced_run_is_not_an_assessor_fault() -> None:
    from wingman.application.assessment_diff import diff_runs, render_assessment_diff

    before = _run([("Kafka", "met")])
    for after in (
        _run([("Kafka", "gap")], criteria_hash="c2"),
        _run([("Kafka", "gap")], forced=True),
    ):
        diff = diff_runs(before, after)  # type: ignore[arg-type]
        diff.title = "Role"
        assert not diff.inputs_unchanged
        assert not render_assessment_diff(diff).startswith("Changed on unchanged inputs")


def test_a_run_records_the_criteria_it_read_and_whether_it_was_forced(
    workspace: Config,
) -> None:
    from wingman.application.job_scoring import save_criteria

    save_criteria(workspace, _CRITERIA)
    extract, recorded = _providers()
    assess = _JudgeThenTemplate(recorded, _judgment())
    with Storage(workspace.db_path) as storage:
        _seed_profile(storage)
        report = assess_job(FIXTURE / "job.md", workspace, storage, extract, assess)
        assess_job(FIXTURE / "job.md", workspace, storage, extract, assess, force=True)
        runs = storage.list_assessment_runs(report.opportunity_id)
    assert runs[0].criteria_hash and not runs[0].forced
    assert runs[1].criteria_hash == "" and runs[1].forced
