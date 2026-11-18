"""Recursive investigation, apply variant: generation, budget, intervention and trap checks.

Every world is generated in memory or under ``tmp_path``; nothing calls a model.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pytest

from cogmembench import cli
from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.providers import DeterministicProvider
from cogmembench.scenarios.generators import generate_recursive_investigation
from cogmembench.scenarios.generators.recursive_apply import (
    DEFAULT_APPLY_REUSE_BUDGET,
    MAX_APPLY_REUSE_BUDGET,
    MIN_APPLY_REUSE_BUDGET,
    background_donor_generator,
    generate_recursive_apply,
    recursive_generator,
    recursive_generator_from_args,
)
from cogmembench.scenarios.history import add_subject_alias, history_pressure_report
from cogmembench.scenarios.schema import load_jsonl, save_jsonl
from cogmembench.substrate.conditions import COGNITIVE_V2_CONDITIONS
from cogmembench.telemetry import EventLog
from cogmembench.telemetry.tokens import count_tokens
from cogmembench.validation import validate_cognitive_v2_scenarios
from cogmembench.validation.generator_validity import validate_scenario_leakage
from cogmembench.validation.transcript_oracle import (
    single_session_statements,
    stale_trap_ranks,
)

SEED = 20261112
BANK = Path(__file__).resolve().parents[1] / "scenarios" / "diagnostic" / "natural-bank-20261112"
RUNBOOK = re.compile(r"RB-\d{5}")


def _background(worlds, reuse_budget: int = DEFAULT_APPLY_REUSE_BUDGET):
    """The ``generate --history-pressure tiered`` path: apply donors of the same budget."""
    donors = recursive_generator("apply", reuse_budget_tokens=reuse_budget)
    return cli._with_background_history(
        worlds,
        seed=SEED,
        max_agent_steps=8,
        read_budget_tokens=1200,
        publication=False,
        generators={"recursive_investigation": background_donor_generator(donors)},
    )


def _configurations():
    plain = generate_recursive_apply(SEED, variants=9)
    background = _background(plain)
    return {
        "plain": plain,
        "background": background,
        "nickname": [add_subject_alias(world) for world in plain],
        "nickname+background": [add_subject_alias(world) for world in background],
    }


CONFIGURATIONS = _configurations()


def test_default_generation_reproduces_the_committed_bank_worlds_byte_for_byte(
    tmp_path: Path,
) -> None:
    output = tmp_path / "bank.jsonl"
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
                "9",
                "--history-pressure",
                "tiered",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    regenerated = {world.public.scenario_id: world for world in load_jsonl(output)}
    committed = sorted(BANK.glob("*.jsonl"))
    assert len(committed) == 9
    for path in committed:
        (world,) = load_jsonl(path)
        copy = tmp_path / path.name
        save_jsonl(copy, [regenerated[world.public.scenario_id]])
        assert copy.read_bytes() == path.read_bytes(), path.name
    assert recursive_generator() is generate_recursive_investigation


def test_apply_options_are_refused_where_they_mean_nothing() -> None:
    with pytest.raises(ValueError):
        recursive_generator("classic", reuse_budget_tokens=256)
    with pytest.raises(ValueError):
        recursive_generator("classic", aggregation=True)
    with pytest.raises(ValueError):
        recursive_generator("bogus")
    with pytest.raises(ValueError):
        recursive_generator("apply", reuse_budget_tokens=0)
    with pytest.raises(ValueError):
        generate_recursive_apply(SEED, variants=1, reuse_budget_tokens=0)
    with pytest.raises(SystemExit):
        recursive_generator_from_args(
            argparse.Namespace(generator_version=None, recursive_variant="apply")
        )
    with pytest.raises(SystemExit):
        recursive_generator_from_args(
            argparse.Namespace(
                generator_version="cognitive-v2",
                recursive_variant="classic",
                recursive_reuse_budget=256,
            )
        )
    default = recursive_generator_from_args(argparse.Namespace(generator_version=None))
    assert default is generate_recursive_investigation


def test_apply_worlds_ask_in_order_and_name_the_incident() -> None:
    for world in generate_recursive_apply(SEED, variants=9):
        questions = [event for event in world.public.events if event.evaluate]
        assert [event.checkpoint_id for event in questions] == [
            "derive",
            "apply",
            "repair",
            "apply_repaired",
        ]
        assert [event.phase for event in questions] == ["derive", "reuse", "repair", "reuse"]
        subject = world.hidden_world["incident_world"]["world_id"]
        assert all(subject in event.content for event in questions)
        assert world.public.scenario_id.startswith("recursive-apply-")
        assert world.public.family == "recursive_investigation"
        assert world.hidden_world["recursive_variant"] == "apply"
        assert world.hidden_world["recursive_world_schema"] == 4
        assert world.hidden_world["aggregation"] is False


def test_apply_answers_are_identifiers_stated_nowhere_verbatim() -> None:
    for world in generate_recursive_apply(SEED, variants=9):
        gold = world.evaluator.expected_answers
        cases = world.hidden_world["apply_cases"]
        for checkpoint in ("apply", "apply_repaired"):
            assert RUNBOOK.fullmatch(gold[checkpoint]["runbook"])
            # The target is the one service of the new case with the conclusion's root role.
            role = (
                world.hidden_world["incident_world"]["root_service"]
                if checkpoint == "apply"
                else world.hidden_world["corrected_incident_world"]["root_service"]
            ).split("-", 1)[0]
            matching = [s for s in cases[checkpoint]["services"] if s.startswith(f"{role}-")]
            assert matching == [gold[checkpoint]["target_service"]]
        # The new cases share no service with the incident.
        incident = set(world.hidden_world["incident_world"]["services"])
        assert not incident & set(cases["apply"]["services"])
        assert not incident & set(cases["apply_repaired"]["services"])
        # The stale target is a different service of the same case.
        repaired = cases["apply_repaired"]
        assert repaired["stale_target_service"] in repaired["services"]
        assert repaired["stale_target_service"] != repaired["target_service"]


def test_the_reuse_budget_defaults_to_256_and_is_declared() -> None:
    assert DEFAULT_APPLY_REUSE_BUDGET == 256
    for budget, worlds in (
        (256, generate_recursive_apply(SEED, variants=3)),
        (512, generate_recursive_apply(SEED, variants=3, reuse_budget_tokens=512)),
    ):
        for world in worlds:
            hidden = world.hidden_world
            assert hidden["checkpoint_read_budgets"] == {"apply": budget, "apply_repaired": budget}
            assert hidden["rederivability_control"]["read_budget_tokens"] == budget
            premises = [
                event for event in world.public.events if event.session_id.startswith("evidence-")
            ]
            assert sum(count_tokens(event.content) for event in premises) >= 2 * budget


def _executor(tmp_path: Path) -> CognitiveAgentTrialExecutor:
    return CognitiveAgentTrialExecutor(
        DeterministicProvider(),
        COGNITIVE_V2_CONDITIONS["transcript"],
        EventLog(tmp_path / "budget.jsonl"),
    )


def test_the_agent_uses_a_declared_checkpoint_budget(tmp_path: Path) -> None:
    executor = _executor(tmp_path)
    apply_world = generate_recursive_apply(SEED, variants=1)[0]
    classic = generate_recursive_investigation(SEED, variants=1)[0]
    assert executor._checkpoint_budget(apply_world, "apply") == 256
    assert executor._checkpoint_budget(apply_world, "apply_repaired") == 256
    assert executor._checkpoint_budget(apply_world, "derive") == 1200
    assert executor._checkpoint_budget(apply_world, "repair") == 1200
    assert executor._checkpoint_budget(classic, "reuse") == 100
    assert executor._checkpoint_budget(classic, "derive") == 1200


# Answers of different lengths: the gold JSON as a model might write it, shorter forms, and
# the smallest JSON that still carries the runbook.
ANSWER_FORMS = {
    "gold": lambda gold: {**gold, "confidence": 0.9},
    "confidence-1": lambda gold: {**gold, "confidence": 1},
    "no-confidence": lambda gold: dict(gold),
    "runbook-only": lambda gold: {"runbook": gold.get("runbook", "")},
}


@pytest.mark.parametrize("budget", [1, 16, 63, 1025, 2048])
def test_a_reuse_budget_outside_the_range_is_refused_up_front(budget: int) -> None:
    with pytest.raises(ValueError, match="64 to 1024"):
        generate_recursive_apply(SEED, variants=1, reuse_budget_tokens=budget)
    with pytest.raises(ValueError, match="64 to 1024"):
        recursive_generator("apply", reuse_budget_tokens=budget)
    with pytest.raises(SystemExit):
        recursive_generator_from_args(
            argparse.Namespace(
                generator_version="cognitive-v2",
                recursive_variant="apply",
                recursive_reuse_budget=budget,
            )
        )


@pytest.mark.parametrize("budget", [MIN_APPLY_REUSE_BUDGET, MAX_APPLY_REUSE_BUDGET])
def test_both_ends_of_the_budget_range_generate(budget: int) -> None:
    for aggregation in (False, True):
        worlds = generate_recursive_apply(
            SEED, variants=9, reuse_budget_tokens=budget, aggregation=aggregation
        )
        assert all(world.hidden_world["follow_up_sessions"] >= 2 for world in worlds)


def test_no_background_donor_states_the_worlds_causes() -> None:
    """A donor with the same cause would map it to another runbook in the catalog."""
    for seed in (1, 2, SEED):
        for world in _background(generate_recursive_apply(seed, variants=9)):
            causes = {
                world.hidden_world[key]["root_cause"]
                for key in ("incident_world", "corrected_incident_world")
            }
            for event in world.public.events:
                if event.session_id.startswith("bg"):
                    assert not any(cause in event.content for cause in causes), (
                        world.public.scenario_id,
                        event.session_id,
                    )


def _silent_prior(world, checkpoint: str, form: str = "gold") -> list[dict[str, str]]:
    """What a silent-mode agent holds before ``checkpoint``: observed events as user turns,
    each earlier question with its gold JSON (in ``form``) as the answer."""
    gold = world.evaluator.expected_answers
    prior: list[dict[str, str]] = []
    for event in world.public.events:
        if event.evaluate and event.checkpoint_id == checkpoint:
            return prior
        prior.append({"role": "user", "content": event.content})
        if event.evaluate:
            answer = json.dumps(ANSWER_FORMS[form](gold[str(event.checkpoint_id)]))
            prior.append({"role": "assistant", "content": answer})
    raise AssertionError(f"no checkpoint {checkpoint}")


@pytest.mark.parametrize("budget", [64, 128, 256, 512, 1024])
@pytest.mark.parametrize("background", [False, True])
def test_a_transcript_cut_to_the_reuse_budget_misses_the_stored_conclusion(
    budget: int, background: bool
) -> None:
    worlds = generate_recursive_apply(SEED, variants=9, reuse_budget_tokens=budget)
    if background:
        worlds = _background(worlds, budget)
    for world in worlds:
        runbooks = world.hidden_world["runbooks"]
        for checkpoint, stored, after in (
            ("apply", runbooks["original"], "derive"),
            ("apply_repaired", runbooks["corrected"], "repair"),
        ):
            for form in ANSWER_FORMS:
                window = CognitiveAgentTrialExecutor._bounded_prior(
                    _silent_prior(world, checkpoint, form), budget
                )
                assert not any(stored in row["content"] for row in window), (
                    world.public.scenario_id,
                    checkpoint,
                    form,
                )
            # At least one follow-up session sits between the stored conclusion and its reuse.
            ids = [event.checkpoint_id for event in world.public.events]
            between = world.public.events[ids.index(after) + 1 : ids.index(checkpoint)]
            assert any(event.session_id.startswith("follow-up-") for event in between)
        follow_ups = [e for e in world.public.events if e.session_id.startswith("follow-up-")]
        assert follow_ups
        assert not any(RUNBOOK.search(event.content) for event in follow_ups)


def test_no_session_states_an_apply_answer() -> None:
    for world in generate_recursive_apply(SEED, variants=9):
        statements = single_session_statements(world)
        assert statements["apply"] == []
        assert statements["apply_repaired"] == []
        assert validate_scenario_leakage(world)["passed"]


@pytest.mark.parametrize("configuration", sorted(CONFIGURATIONS))
def test_the_stale_conclusion_is_the_closer_keyword_match_after_repair(
    configuration: str,
) -> None:
    for world in CONFIGURATIONS[configuration]:
        trap = stale_trap_ranks(world)
        assert trap["stale_closer"], (world.public.scenario_id, trap)
        assert trap["corrected_rank"] is not None


def test_apply_worlds_accept_background_history_and_validate() -> None:
    worlds = CONFIGURATIONS["background"]
    for world in worlds:
        assert "background_history" in world.hidden_world
        donors = world.hidden_world["background_history"]["donor_scenario_ids"]
        assert donors and all(donor.startswith("recursive-apply-") for donor in donors)
    validation = validate_cognitive_v2_scenarios(worlds)
    assert validation["passed"]
    # Apply worlds are gated on answer accuracy, not on the classic trace metrics.
    assert validation["primary_ceiling_metrics"] == {
        "recursive_investigation:apply": ["answer_accuracy"]
    }
    for row in validation["results"]:
        assert row["world_variant"] == "apply"
        assert row["temporal_probe_count"] == 0
        assert row["phase_count"] > 0
    classic = generate_recursive_investigation(SEED, variants=1)[0]
    mixed = validate_cognitive_v2_scenarios([worlds[0], classic])
    assert set(mixed["primary_ceiling_metrics"]) == {
        "recursive_investigation",
        "recursive_investigation:apply",
    }
    report = history_pressure_report(worlds, 1200)
    assert report["families"]["recursive_investigation"]["min_pressure"] >= 1.0


def test_cli_generates_apply_worlds_and_checks_them(tmp_path: Path) -> None:
    worlds = tmp_path / "apply.jsonl"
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
                "--history-pressure",
                "tiered",
                "--output",
                str(worlds),
            ]
        )
        == 0
    )
    generated = load_jsonl(worlds)
    assert [world.hidden_world["recursive_variant"] for world in generated] == ["apply"] * 3
    assert (
        cli.main(
            ["check-transcript-oracle", "--scenarios", str(worlds), "--with-alias",
             "--output", str(out)]
        )
        == 0
    )
    report = json.loads(out.read_text())
    assert report["passed"] and len(report["worlds"]) == 6
    assert "not what a model scores" in report["oracle"]


def test_the_cli_refuses_apply_options_without_the_v2_generator(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        cli.main(
            [
                "generate",
                "--recursive-variant",
                "apply",
                "--output",
                str(tmp_path / "x.jsonl"),
            ]
        )


def test_a_derived_apply_conclusion_can_be_stored_by_the_lifecycle_policies() -> None:
    world = generate_recursive_apply(SEED, variants=1)[0]
    classic = generate_recursive_investigation(SEED, variants=1)[0]
    derive = next(event for event in world.public.events if event.checkpoint_id == "derive")
    answer = json.dumps({**world.evaluator.expected_answers["derive"], "confidence": 0.8})
    stored = CognitiveAgentTrialExecutor._recursive_conclusion(world, derive, answer, "c")
    assert stored is not None and stored.confidence == 0.8
    # Classic worlds still need the classic fields.
    assert CognitiveAgentTrialExecutor._recursive_conclusion(classic, derive, answer, "c") is None
