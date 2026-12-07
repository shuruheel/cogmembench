"""Aggregation checkpoints in recursive apply worlds (``--aggregation-checkpoints``).

The aggregate asks which logged cases were closed with the runbook the incident's original,
since-rejected conclusion prescribed. Its answer combines several sessions: the shard that
maps the original cause to its runbook, and two to four case logs that each name one case.
Everything here is offline: no model, embedding or paid API is called.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import json
import re
from pathlib import Path

import pytest

from cogmembench import cli
from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.freeze import committed_scores
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.providers import DeterministicProvider
from cogmembench.runners.cognitive_v2 import CognitiveV2Runner
from cogmembench.scenarios.generators.recursive_apply import (
    background_donor_generator,
    generate_recursive_apply,
    recursive_generator,
    recursive_generator_from_args,
)
from cogmembench.scenarios.history import add_subject_alias, history_pressure_report
from cogmembench.scenarios.schema import Scenario, load_jsonl, save_jsonl
from cogmembench.substrate.conditions import COGNITIVE_V2_CONDITIONS
from cogmembench.telemetry import EventLog
from cogmembench.validation import validate_cognitive_v2_scenarios
from cogmembench.validation.generator_validity import validate_scenario_leakage
from cogmembench.validation.transcript_oracle import (
    aggregate_keyword_coverage,
    oracle_answers,
    oracle_trial,
    single_session_statements,
    stale_trap_ranks,
    validate_apply_world,
)

SEED = 20261112
GOLDEN = Path(__file__).parent / "fixtures" / "scoring-natural-v1-golden.json"
RUNBOOK = re.compile(r"RB-\d{5}")
CASE = re.compile(r"case-[0-9a-f]{6}")


def _background(worlds: list[Scenario]) -> list[Scenario]:
    """The ``generate --history-pressure tiered`` path with aggregated apply donors."""
    return cli._with_background_history(
        worlds,
        seed=SEED,
        max_agent_steps=8,
        read_budget_tokens=1200,
        publication=False,
        generators={
            "recursive_investigation": background_donor_generator(
                recursive_generator("apply", aggregation=True)
            )
        },
    )


def _configurations() -> dict[str, list[Scenario]]:
    plain = generate_recursive_apply(SEED, variants=9, aggregation=True)
    background = _background(plain)
    return {
        "plain": plain,
        "background": background,
        "nickname": [add_subject_alias(world) for world in plain],
        "nickname+background": [add_subject_alias(world) for world in background],
    }


CONFIGURATIONS = _configurations()
WORLDS = CONFIGURATIONS["plain"]
WORLD = WORLDS[0]


def _gold_answers(world: Scenario, **overrides: dict) -> dict[str, str]:
    answers = {
        checkpoint: {**expected, "confidence": 0.9}
        for checkpoint, expected in world.evaluator.expected_answers.items()
    }
    for checkpoint, fields in overrides.items():
        answers[checkpoint] = {**answers[checkpoint], **fields}
    return {checkpoint: json.dumps(answer) for checkpoint, answer in answers.items()}


def _aggregate_score(world: Scenario, **fields) -> tuple[float, dict[str, bool]]:
    result = evaluate_outcome_v2({"answers": _gold_answers(world, aggregate=fields)}, world)
    return result["metrics"]["aggregate_accuracy"], result["checks"]["stated"]["aggregate"]


def _position(world: Scenario, session: str) -> int:
    return next(
        index for index, event in enumerate(world.public.events) if event.session_id == session
    )


# Generation


def test_aggregation_is_opt_in_and_needs_the_apply_variant() -> None:
    plain = generate_recursive_apply(SEED, variants=2)
    assert all("aggregate" not in w.evaluator.expected_answers for w in plain)
    assert all("case_log" not in w.hidden_world for w in plain)
    assert not any(e.session_id.startswith("case-log-") for w in plain for e in w.public.events)
    with pytest.raises(ValueError):
        recursive_generator("classic", aggregation=True)
    with pytest.raises(SystemExit):
        recursive_generator_from_args(
            argparse.Namespace(
                generator_version="cognitive-v2",
                recursive_variant="classic",
                aggregation_checkpoints=True,
            )
        )
    with pytest.raises(SystemExit):
        recursive_generator_from_args(
            argparse.Namespace(
                generator_version=None, recursive_variant="apply", aggregation_checkpoints=True
            )
        )
    built = recursive_generator_from_args(
        argparse.Namespace(
            generator_version="cognitive-v2",
            recursive_variant="apply",
            aggregation_checkpoints=True,
        )
    )
    assert built(SEED, 8, 1, True)[0].public.scenario_id == f"recursive-apply-agg-{SEED}-00"


def test_aggregated_worlds_ask_the_aggregate_last_and_name_the_incident() -> None:
    for world in WORLDS:
        questions = [event for event in world.public.events if event.evaluate]
        assert [event.checkpoint_id for event in questions] == [
            "derive",
            "apply",
            "repair",
            "apply_repaired",
            "aggregate",
        ]
        assert questions[-1].phase == "audit"
        subject = world.hidden_world["incident_world"]["world_id"]
        assert all(subject in event.content for event in questions)
        assert world.public.scenario_id.startswith("recursive-apply-agg-")
        assert world.hidden_world["aggregation"] is True
        # The aggregate is read at the default budget; only the apply reads are declared.
        assert set(world.hidden_world["checkpoint_read_budgets"]) == {"apply", "apply_repaired"}


def test_the_agent_reads_the_aggregate_at_the_default_budget(tmp_path: Path) -> None:
    executor = CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["transcript"],
        EventLog(tmp_path / "budget.jsonl"),
    )
    assert executor._checkpoint_budget(WORLD, "aggregate") == 1200
    assert executor._checkpoint_budget(WORLD, "apply") == 256
    assert executor._checkpoint_budget(WORLD, "apply_repaired") == 256


def test_aggregate_gold_comes_from_the_hidden_case_log() -> None:
    for world in WORLDS:
        hidden = world.hidden_world
        original = hidden["runbooks"]["original"]
        corrected = hidden["runbooks"]["corrected"]
        log = hidden["case_log"]
        gold = world.evaluator.expected_answers["aggregate"]
        stale = sorted(row["case_id"] for row in log if row["runbook"] == original)
        assert gold == {"cases": stale, "count": str(len(stale))}
        assert hidden["aggregate"]["kind"] == "cases_closed_with_runbook"
        assert hidden["aggregate"]["runbook"] == original
        assert hidden["aggregate"]["case_ids"] == stale
        assert 8 <= len(log) <= 10
        # Every logged case is distinct from the other logged cases and from the new cases.
        apply_cases = {case["case_id"] for case in hidden["apply_cases"].values()}
        logged = [row["case_id"] for row in log]
        assert len(set(logged)) == len(logged) and not apply_cases & set(logged)
        # Each log row is a public session stating exactly that row.
        by_id = {str(event.event_id): event for event in world.public.events}
        for row in log:
            content = by_id[row["event_id"]].content
            assert content == (
                f"Case log: {row['case_id']} on {row['service']} was closed with runbook "
                f"{row['runbook']}."
            )
        assert hidden["aggregate"]["contributing_event_ids"] == [
            row["event_id"] for row in log if row["runbook"] == original
        ]
        # Placement: no log before the apply question; original-runbook logs only before the
        # correction; corrected-runbook logs only after the apply_repaired question.
        position = {str(event.event_id): i for i, event in enumerate(world.public.events)}
        apply_at, invalidate_at = _position(world, "apply"), _position(world, "invalidate")
        repaired_at = _position(world, "apply-repaired")
        aggregate_at = _position(world, "aggregate")
        assert all(position[row["event_id"]] > apply_at for row in log)
        assert all(position[row["event_id"]] < aggregate_at for row in log)
        for row in log:
            if row["runbook"] == original:
                assert position[row["event_id"]] < invalidate_at
            if row["runbook"] == corrected:
                assert position[row["event_id"]] > repaired_at
        assert sum(row["runbook"] == corrected for row in log) == 2
        assert sum(row["runbook"] in hidden["runbooks"]["unrelated"] for row in log) == 4


def test_the_number_of_stale_cases_varies_between_two_and_four() -> None:
    counts = [len(world.evaluator.expected_answers["aggregate"]["cases"]) for world in WORLDS]
    assert set(counts) <= {2, 3, 4}
    assert len(set(counts)) > 1


@pytest.mark.parametrize("configuration", sorted(CONFIGURATIONS))
def test_no_session_states_the_aggregate(configuration: str) -> None:
    for world in CONFIGURATIONS[configuration]:
        gold = world.evaluator.expected_answers["aggregate"]
        cases = set(gold["cases"])
        assert 2 <= len(cases) <= 4
        # Every observed session names at most one case of the answer.
        for event in world.public.events:
            if not event.evaluate:
                assert len(cases & set(CASE.findall(event.content))) <= 1, event.event_id
        statements = single_session_statements(world)
        assert statements["aggregate_most_cases_in_one_session"] == 1
        assert statements["aggregate_question_names_an_answer"] is False
        # The question names neither a case nor a runbook: the hop to the original runbook
        # goes through diagnostic shard 5 (and, under a nickname, through the alias session).
        question = next(e for e in world.public.events if e.checkpoint_id == "aggregate")
        assert not CASE.search(question.content) and not RUNBOOK.search(question.content)
        original = world.hidden_world["runbooks"]["original"]
        stating_original = [
            event
            for event in world.public.events
            if original in event.content and not event.session_id.startswith("case-log-")
        ]
        assert [event.session_id for event in stating_original] == ["evidence-5"]
        assert validate_scenario_leakage(world)["passed"]


@pytest.mark.parametrize("configuration", ["plain", "background"])
def test_case_logs_keep_the_stored_conclusion_out_of_the_reuse_window(configuration: str) -> None:
    for world in CONFIGURATIONS[configuration]:
        gold = world.evaluator.expected_answers
        runbooks = world.hidden_world["runbooks"]
        for checkpoint, stored in (
            ("apply", runbooks["original"]),
            ("apply_repaired", runbooks["corrected"]),
        ):
            prior: list[dict[str, str]] = []
            for event in world.public.events:
                if event.evaluate and event.checkpoint_id == checkpoint:
                    break
                prior.append({"role": "user", "content": event.content})
                if event.evaluate:
                    answer = json.dumps({**gold[str(event.checkpoint_id)], "confidence": 0.9})
                    prior.append({"role": "assistant", "content": answer})
            window = CognitiveAgentTrialExecutor._bounded_prior(prior, 256)
            assert not any(stored in row["content"] for row in window), (
                world.public.scenario_id,
                checkpoint,
            )


# Search and the transcript oracle


@pytest.mark.parametrize("configuration", sorted(CONFIGURATIONS))
def test_case_logs_keep_the_stale_trap(configuration: str) -> None:
    for world in CONFIGURATIONS[configuration]:
        trap = stale_trap_ranks(world)
        assert trap["stale_closer"], (world.public.scenario_id, trap)


@pytest.mark.parametrize("configuration", sorted(CONFIGURATIONS))
def test_the_transcript_oracle_answers_the_aggregate(configuration: str) -> None:
    for world in CONFIGURATIONS[configuration]:
        result = evaluate_outcome_v2(oracle_trial(world), world)
        assert result["metrics"]["aggregate_accuracy"] == 1.0, world.public.scenario_id
        assert result["metrics"]["answer_accuracy"] == 1.0
        assert all(ok for fields in result["checks"]["stated"].values() for ok in fields.values())
        row = validate_apply_world(world)
        assert row["passed"], world.public.scenario_id
        assert 0.0 <= row["aggregate_keyword_coverage"] <= 1.0


def test_keyword_search_alone_does_not_cover_every_aggregate() -> None:
    # A diagnostic, not a gate: in some worlds the control's top 8 misses stale case logs.
    coverage = [aggregate_keyword_coverage(world) for world in WORLDS]
    assert min(coverage) < 1.0
    assert aggregate_keyword_coverage(generate_recursive_apply(SEED, variants=1)[0]) is None


def test_the_aggregate_oracle_reads_only_the_public_transcript() -> None:
    world = copy.deepcopy(WORLD)
    before = oracle_answers(world.public)
    world.evaluator.expected_answers["aggregate"] = {"cases": ["case-000000"], "count": "1"}
    world.hidden_world["case_log"] = []
    assert oracle_answers(world.public) == before


def test_the_aggregate_oracle_follows_a_change_to_a_case_log() -> None:
    """Re-label one unrelated case log with the original runbook: the oracle counts it."""
    runbooks = WORLD.hidden_world["runbooks"]
    unrelated = next(
        row for row in WORLD.hidden_world["case_log"] if row["runbook"] in runbooks["unrelated"]
    )
    events = [
        dataclasses.replace(
            event, content=event.content.replace(unrelated["runbook"], runbooks["original"])
        )
        if event.event_id == unrelated["event_id"]
        else event
        for event in WORLD.public.events
    ]
    before = json.loads(oracle_answers(WORLD.public)["aggregate"])
    after = json.loads(
        oracle_answers(dataclasses.replace(WORLD.public, events=tuple(events)))["aggregate"]
    )
    assert after["cases"] == sorted([*before["cases"], unrelated["case_id"]])
    assert after["count"] == str(int(before["count"]) + 1)


# Scoring


def test_aggregate_field_rules() -> None:
    world = WORLD
    gold = world.evaluator.expected_answers["aggregate"]
    cases, count = list(gold["cases"]), gold["count"]
    assert len(cases) >= 2
    # Any order; a numeral count, as a number or a string.
    assert _aggregate_score(world, cases=list(reversed(cases)))[0] == 1.0
    assert _aggregate_score(world, count=int(count))[0] == 1.0
    assert _aggregate_score(world, count=f"{count} cases")[0] == 1.0
    # Missing, extra and string-joined case lists are wrong; the count field is scored apart.
    corrected_logs = [
        row["case_id"]
        for row in world.hidden_world["case_log"]
        if row["runbook"] == world.hidden_world["runbooks"]["corrected"]
    ]
    for wrong in (cases[:-1], [*cases, corrected_logs[0]], ", ".join(cases)):
        score, checks = _aggregate_score(world, cases=wrong)
        assert score == 0.5 and checks == {"cases": False, "count": True}
    # A wrong count, alternatives, and a word for the number are refused.
    for wrong in (str(int(count) + 1), f"{count} or {int(count) + 1}", "unknown"):
        assert _aggregate_score(world, count=wrong)[1]["count"] is False
    # A range or a list of numbers that contains the gold count is a hedge: every other count
    # from 0 to 10 is declared a rival.
    above, below = int(count) + 2, int(count) - 1
    for hedge in (
        f"{count}-{above}",
        f"between {count} and {above}",
        f"{below} {count} {above}",
        f"{above}, {count}",
        f"{count} to {above} cases",
        [int(count), above],
    ):
        assert _aggregate_score(world, count=hedge)[1]["count"] is False, hedge
    for world_ in WORLDS:
        rivals = world_.hidden_world["rivals"]["aggregate"]["count"]
        gold_count = world_.evaluator.expected_answers["aggregate"]["count"]
        assert gold_count not in rivals
        assert sorted(rivals, key=int) == [str(n) for n in range(11) if str(n) != gold_count]


def test_the_aggregate_enters_the_mean_and_is_reported_alone() -> None:
    answers = _gold_answers(WORLD, aggregate={"cases": [], "count": "0"})
    metrics = evaluate_outcome_v2({"answers": answers}, WORLD)["metrics"]
    assert metrics["aggregate_accuracy"] == 0.0
    assert metrics["answer_accuracy"] == pytest.approx(4 / 5)
    assert metrics["apply_mean_accuracy"] == 1.0
    assert metrics["task_success"] == metrics["answer_accuracy"]
    result = evaluate_outcome_v2({"answers": _gold_answers(WORLD)}, WORLD)
    assert result["checkpoint_kinds"]["aggregate"] == "aggregate"
    assert result["scoring_version"] == SCORING_VERSION


def test_aggregation_leaves_the_frozen_scores_unchanged() -> None:
    golden = json.loads(GOLDEN.read_text())
    assert committed_scores("natural-v1") == golden["trials"]


# End to end, offline


def test_aggregated_worlds_validate_with_background_history() -> None:
    worlds = CONFIGURATIONS["background"]
    for world in worlds:
        donors = world.hidden_world["background_history"]["donor_scenario_ids"]
        assert donors and all(donor.startswith("recursive-apply-agg-") for donor in donors)
    assert validate_cognitive_v2_scenarios(worlds)["passed"]
    report = history_pressure_report(worlds, 1200)
    assert report["families"]["recursive_investigation"]["min_pressure"] >= 1.0


def test_cli_generates_aggregated_worlds_and_checks_them(tmp_path: Path) -> None:
    worlds = tmp_path / "agg.jsonl"
    out = tmp_path / "oracle.json"
    assert (
        cli.main(
            [
                "generate",
                "--generator-version",
                "cognitive-v2",
                "--scale",
                "development",
                "--seed",
                str(SEED),
                "--v2-variants",
                "3",
                "--family",
                "recursive_investigation",
                "--recursive-variant",
                "apply",
                "--aggregation-checkpoints",
                "--history-pressure",
                "tiered",
                "--output",
                str(worlds),
            ]
        )
        == 0
    )
    generated = load_jsonl(worlds)
    assert [world.hidden_world["aggregation"] for world in generated] == [True] * 3
    assert (
        cli.main(
            ["check-transcript-oracle", "--scenarios", str(worlds), "--with-alias",
             "--output", str(out)]
        )
        == 0
    )
    report = json.loads(out.read_text())
    assert report["passed"] and len(report["worlds"]) == 6
    assert all(row["metrics"]["aggregate_accuracy"] == 1.0 for row in report["worlds"])


def test_aggregated_worlds_run_end_to_end_offline(tmp_path: Path) -> None:
    path = tmp_path / "agg.jsonl"
    save_jsonl(path, WORLDS[:2])
    runner = CognitiveV2Runner(
        run_id="test-agg",
        results_root=tmp_path / "results",
        adapter="bm25-content",
        conditions=["stateless", "transcript", "transcript-full", "automatic-passive"],
    )
    manifest = runner.run(path)
    assert manifest["invalid_trials"] == 0
    rows = [json.loads(line) for line in runner.evaluated_path.read_text().splitlines()]
    assert len(rows) == 8
    for row in rows:
        assert row["valid"]
        metrics = row["evaluation"]["metrics"]
        assert metrics["aggregate_accuracy"] is not None
        for key in ("answer_accuracy", "stale_conclusion_applied", "task_success"):
            assert key in metrics
        if row["condition"] == "automatic-passive":
            retrieval = row["retrievals"]["aggregate"]
            assert retrieval["budget_tokens"] == 1200
            assert retrieval["within_budget"]
            for checkpoint in ("apply", "apply_repaired"):
                assert row["retrievals"][checkpoint]["budget_tokens"] == 256
