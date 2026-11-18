"""World transforms (p1-worlds e): longer multi-turn sessions and the relabelled clock.

Everything here is offline: worlds are the committed bank worlds or generated in memory, and
no model, embedding or memory service is called.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from dataclasses import replace
from functools import cache
from pathlib import Path

import pytest

from cogmembench.agents import DecisionLineageOracleExecutor
from cogmembench.cli import main
from cogmembench.scenarios.history import history_pressure_report, observed_tokens
from cogmembench.scenarios.realization import apply_publication_holdout_v1
from cogmembench.scenarios.schema import Scenario, load_jsonl
from cogmembench.scenarios.transforms import (
    FILLER_TURNS,
    UNDILATED_KEYS,
    WorldTransformOptions,
    add_session_turns,
    apply_world_transforms,
    default_fact_turn,
    dilate_clock,
    options_from_args,
    recipe_label,
    stratum_of,
    text_tokens,
)
from cogmembench.validation.cognitive_v2 import validate_cognitive_v2_scenarios
from cogmembench.validation.generator_validity import (
    validate_generator_validity,
    validate_scenario_leakage,
)
from cogmembench.validation.headroom_proxy import headroom_proxy_report
from cogmembench.validation.world_transforms import STOPWORDS, reference_overlap_report

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
FAMILIES = ("bitemporal_belief_revision", "decision_lineage", "recursive_investigation")
RECIPE = [
    "generate", "--generator-version", "cognitive-v2", "--scale", "smoke", "--seed", "20261112",
    "--history-pressure", "tiered",
]  # fmt: skip
COMPOSED = ("--subject-references", "disjoint", "--lexical-traps", "--session-turns", "5")
TIME_PHRASE = re.compile(r"\btime\s+(\d+)\b")
KNOWN_AT = re.compile(r"knowledge available at time\s+(\d+)")


@cache
def _generated(variants: int, *extra: str) -> tuple[Scenario, ...]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "worlds.jsonl"
        assert main([*RECIPE, "--v2-variants", str(variants), *extra, "--output", str(path)]) == 0
        return tuple(load_jsonl(path))


def _pairs(family: str, *extra: str) -> list[tuple[Scenario, Scenario]]:
    """(world, the same world with five-turn sessions), keyed by scenario id."""
    plain = {row.public.scenario_id: row for row in _generated(7, *extra)}
    turned = _generated(7, *extra, "--session-turns", "5")
    return [(plain[row.public.scenario_id], row) for row in turned if row.public.family == family]


def _clock(world: Scenario):
    record = world.hidden_world["session_turns"]["clock"]
    return lambda value: value * record["factor"] + record["offset"]


def _filler(event_id: str | None) -> bool:
    return ":turn-" in (event_id or "")


def _gold_tokens(world: Scenario) -> set[str]:
    evaluator = world.evaluator
    gold = json.dumps([evaluator.expected_answer, evaluator.expected_answers])
    return set(text_tokens(gold)) - {"value", "scope", "knowledge", "state"} - STOPWORDS


def _vocabulary(worlds) -> set[str]:
    words: set[str] = set()
    for world in worlds:
        for event in world.public.events:
            if not _filler(event.event_id):
                words |= set(text_tokens(event.content))
    return words


# ── the transform ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("family", FAMILIES)
def test_session_turns_bury_the_fact(family: str) -> None:
    for plain, world in _pairs(family):
        clock = _clock(world)
        by_id = {event.event_id: event for event in world.public.events}
        assert world.hidden_world["session_turns"]["turns"] == 5
        assert world.hidden_world["session_turns"]["fact_turn"] == 3
        expanded = 0
        for original in plain.public.events:
            moved = by_id[original.event_id]
            assert moved.report_time == clock(original.report_time)
            assert moved.event_time == clock(original.event_time)
            assert (moved.role, moved.phase, moved.evaluate) == (
                original.role,
                original.phase,
                original.evaluate,
            )
            if original.evaluate or original.role not in ("user", "assistant"):
                assert moved.content == original.content or TIME_PHRASE.search(original.content)
                continue
            expanded += 1
            assert moved.content == TIME_PHRASE.sub(
                lambda m, clock=clock: f"time {clock(int(m.group(1)))}", original.content
            )
            session = [
                event
                for event in world.public.events
                if event.event_id == original.event_id
                or (event.event_id or "").startswith(f"{original.event_id}:turn-")
            ]
            assert [event.turn_id for event in session] == [1, 2, 3, 4, 5]
            assert [event.event_id for event in session].index(original.event_id) == 2
            assert {event.session_id for event in session} == {original.session_id}
            assert [event.report_time for event in session] == list(
                range(original.report_time * 5, original.report_time * 5 + 5)
            )
            roles = [event.role for event in session]
            other = "assistant" if original.role == "user" else "user"
            assert roles == [original.role, other, original.role, other, original.role]
        fillers = [event for event in world.public.events if _filler(event.event_id)]
        assert len(fillers) == 4 * expanded == world.hidden_world["session_turns"]["filler_events"]
        assert len(world.public.events) == len(plain.public.events) + len(fillers)
        assert sum(event.evaluate for event in world.public.events) == sum(
            event.evaluate for event in plain.public.events
        )
        gold = _gold_tokens(plain)
        for event in fillers:
            assert not re.search(r"\d", event.content)
            assert "time" not in text_tokens(event.content)
            assert not set(text_tokens(event.content)) & gold
        assert world.hidden_world["session_turns"]["observed_tokens"] == observed_tokens(world)
        assert observed_tokens(world) > observed_tokens(plain)


def test_filler_lines_avoid_the_generator_vocabulary() -> None:
    words = _vocabulary(_generated(7)) | _vocabulary(_generated(7, *COMPOSED))
    for role, lines in FILLER_TURNS.items():
        assert len(lines) == len(set(lines)) >= 12, role
        for line in lines:
            assert not re.search(r"\d", line)
            assert set(text_tokens(line)) & words <= STOPWORDS, line


@pytest.mark.parametrize("family", FAMILIES)
def test_session_turns_keep_the_gold_ceiling(family: str) -> None:
    pairs = _pairs(family)
    worlds = [world for _, world in pairs]
    result = validate_cognitive_v2_scenarios(worlds)
    assert result["passed"], result["failures"]
    for plain, world in pairs:
        assert world.evaluator == plain.evaluator
        assert validate_scenario_leakage(world)["passed"]
        for key in UNDILATED_KEYS & set(plain.hidden_world):
            assert world.hidden_world[key] == plain.hidden_world[key]


def test_clock_dilation_keeps_what_each_checkpoint_knows() -> None:
    def known(world: Scenario) -> dict[str, set[str]]:
        result = {}
        for question in world.public.events:
            if not question.evaluate:
                continue
            found = KNOWN_AT.search(question.content)
            at = int(found.group(1)) if found else question.report_time
            result[question.checkpoint_id] = {
                event.event_id
                for event in world.public.events
                if event.report_time <= at and not _filler(event.event_id)
            }
        return result

    for family in FAMILIES:
        for plain, world in _pairs(family):
            assert known(world) == known(plain)


def test_time_literals_follow_the_clock() -> None:
    for plain, world in _pairs("bitemporal_belief_revision"):
        clock = _clock(world)
        before, after = plain.hidden_world, world.hidden_world
        for old, new in zip(before["temporal_probes"], after["temporal_probes"], strict=True):
            assert (new["valid_at"], new["known_at"]) == (
                clock(old["valid_at"]),
                clock(old["known_at"]),
            )
        assert after["repair_probe"]["known_at"] == clock(before["repair_probe"]["known_at"])
        for old, new in zip(
            before["world_ledger"]["entries"], after["world_ledger"]["entries"], strict=True
        ):
            assert new["logical_time"] == clock(old["logical_time"])
            if old.get("artifact"):
                start = old["artifact"]["valid_time"]["start"]
                assert new["artifact"]["valid_time"]["start"] == clock(start)
        current = next(e for e in world.public.events if e.checkpoint_id == "current")
        probe = after["temporal_probes"][0]
        assert f"valid time {probe['valid_at']}" in current.content
        assert f"knowledge available at time {probe['known_at']}" in current.content
    for plain, world in _pairs("decision_lineage"):
        clock = _clock(world)
        assert world.hidden_world["decision_time"] == clock(plain.hidden_world["decision_time"])
        late = next(e for e in world.public.events if e.event_id.endswith(":event:late"))
        assert f"at time {late.report_time}" in late.content


def test_decision_oracle_retrieves_just_before_the_decision() -> None:
    world = load_jsonl(BANK / "decision-lineage-20261112-00.jsonl")[0]
    trace = DecisionLineageOracleExecutor().run(world)["decision_trace"]
    assert (trace["decision_time"], trace["retrieval_time"]) == (12, 11)
    turned = add_session_turns(world, turns=5)
    trace = DecisionLineageOracleExecutor().run(turned)["decision_trace"]
    assert (trace["decision_time"], trace["retrieval_time"]) == (62, 61)
    assert trace["retrieved_artifact_ids"]


def test_recursive_oracle_commits_the_premise_events_under_turns() -> None:
    from cogmembench.agents.recursive_v2 import RecursiveInvestigationOracleExecutor
    from cogmembench.substrate import ReferenceSubstrateAdapter

    class Recording(ReferenceSubstrateAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.premises: list[tuple[str, str, tuple[str, ...]]] = []

        def commit(self, artifact, *args, **kwargs):  # type: ignore[no-untyped-def]
            if ":premise-" in artifact.artifact_id:
                self.premises.append(
                    (artifact.artifact_id, artifact.content, artifact.provenance_event_ids)
                )
            return super().commit(artifact, *args, **kwargs)

    world = load_jsonl(BANK / "recursive-20261112-00.jsonl")[0]
    plain, turned = Recording(), Recording()
    RecursiveInvestigationOracleExecutor(plain).run(world)
    RecursiveInvestigationOracleExecutor(turned).run(add_session_turns(world, turns=5))
    assert plain.premises
    assert [row[0] for row in turned.premises] == [row[0] for row in plain.premises]
    assert [row[1] for row in turned.premises] == [row[1] for row in plain.premises]
    for artifact_id, _, provenance in turned.premises:
        assert not any(":turn-" in event_id for event_id in provenance)
        if artifact_id.split(":")[-1][len("premise-"):].isdigit():
            assert provenance == (artifact_id.replace(":premise-", ":event:premise-"),)


def test_dilation_refuses_unknown_time_fields_and_phrases() -> None:
    world = load_jsonl(BANK / "bitemporal-20261112-00.jsonl")[0]
    for hidden in ({"foo_time": 3}, {"nested": {"seen_at": 4}}, {"logical_time": {"tick": 1}}):
        odd = replace(world, hidden_world={**world.hidden_world, **hidden})
        with pytest.raises(ValueError, match="unknown"):
            dilate_clock(odd, factor=5, offset=2)
    first = world.public.events[0]
    odd_event = replace(first, content=first.content + " Response time 200 ms.")
    odd = replace(world, public=replace(world.public, events=(odd_event, *world.public.events[1:])))
    with pytest.raises(ValueError, match="unexpected time phrase"):
        dilate_clock(odd, factor=5, offset=2)
    for factor, offset in ((0, 0), (5, 5), (5, -1)):
        with pytest.raises(ValueError, match="clock"):
            dilate_clock(world, factor=factor, offset=offset)
    # Build records keep their numbers; a world that is not a time field is untouched.
    same = dilate_clock(world, factor=1, offset=0)
    assert same.public == world.public and same.hidden_world == world.hidden_world


def test_add_session_turns_refusals_and_determinism() -> None:
    world = load_jsonl(BANK / "recursive-20261112-03.jsonl")[0]
    assert add_session_turns(world, turns=5) == add_session_turns(world, turns=5)
    assert default_fact_turn(5) == 3 and default_fact_turn(2) == 2 and default_fact_turn(3) == 2
    for turns, fact_turn in ((1, None), (0, None), (5, 0), (5, 6)):
        with pytest.raises(ValueError):
            add_session_turns(world, turns=turns, fact_turn=fact_turn)
    with pytest.raises(ValueError, match="already has session turns"):
        add_session_turns(add_session_turns(world, turns=3), turns=3)
    v1 = replace(world, public=replace(world.public, schema_version=1))
    with pytest.raises(ValueError, match="schema-v2"):
        add_session_turns(v1, turns=5)
    first = add_session_turns(world, turns=4, fact_turn=1)
    original = next(e for e in first.public.events if e.event_id.endswith(":event:alert"))
    assert original.turn_id == 1 and original.report_time == 40


def test_the_holdout_preface_and_checkpoints_stay_single() -> None:
    world = apply_publication_holdout_v1(load_jsonl(BANK / "bitemporal-20261112-00.jsonl")[0])
    turned = add_session_turns(world, turns=5)
    preface = [e for e in turned.public.events if e.session_id == "holdout-preface"]
    assert [(e.role, e.report_time, e.turn_id) for e in preface] == [("system", 2, 0)]
    checkpoints = [e for e in turned.public.events if e.evaluate]
    assert all(e.turn_id == 1 for e in checkpoints)
    assert not any(
        e.session_id in {c.session_id for c in checkpoints} and not e.evaluate
        for e in turned.public.events
    )
    assert validate_cognitive_v2_scenarios([turned])["passed"]


# ── composition, options and labels ──────────────────────────────────────────


@pytest.mark.parametrize("family", FAMILIES)
def test_all_transforms_compose(family: str) -> None:
    every = list(_generated(9, *COMPOSED))
    worlds = [row for row in every if row.public.family == family]
    traps = "+traps" if family == "bitemporal_belief_revision" else ""
    assert worlds
    assert {recipe_label(row).split("+", 1)[1] for row in worlds} == {
        f"background+disjoint{traps}+turns5"
    }
    result = validate_cognitive_v2_scenarios(worlds)
    assert result["passed"], result["failures"]
    for world in worlds:
        assert validate_scenario_leakage(world)["passed"]
        assert reference_overlap_report(world)["passed"]
        assert ("lexical_trap" in world.hidden_world) == (family == "bitemporal_belief_revision")
    assert history_pressure_report(worlds, 1200)["passed"]
    validity = validate_generator_validity(every, min_scenarios_per_family=6)
    assert validity["passed"], validity["failures"]


def test_the_proxy_on_turn_worlds() -> None:
    def numbers(*extra: str) -> dict[str, tuple[float, float]]:
        worlds = [row for row in _generated(7, *extra) if row.public.variant in (0, 3, 6)]
        families = headroom_proxy_report(worlds)["families"]
        return {
            name: (row["transcript_containment"], row["control_given_transcript"])
            for name, row in families.items()
        }

    assert numbers("--session-turns", "5") == {
        "bitemporal_belief_revision": (1.0, 1.0),
        "decision_lineage": (1.0, 0.5333),
        "recursive_investigation": (1.0, 0.7179),
    }
    assert numbers(*COMPOSED) == {
        "bitemporal_belief_revision": (1.0, 0.6111),
        "decision_lineage": (1.0, 0.4667),
        "recursive_investigation": (1.0, 0.6923),
    }


def test_one_turn_reproduces_the_committed_bank_worlds(tmp_path: Path) -> None:
    path = tmp_path / "worlds.jsonl"
    assert main([*RECIPE, "--v2-variants", "7", "--session-turns", "1", "--output", str(path)]) == 0
    lines = {
        json.loads(line)["public"]["scenario_id"]: line for line in path.read_text().splitlines()
    }
    for committed in sorted(BANK.glob("*.jsonl")):
        row = committed.read_text().strip()
        assert lines[json.loads(row)["public"]["scenario_id"]] == row


def _args(**overrides) -> argparse.Namespace:
    values = {"generator_version": "cognitive-v2", "history_pressure": "none",
              "subject_references": "identifier", "reference_styles": None}  # fmt: skip
    values.update(overrides)
    return argparse.Namespace(**values)


def test_session_turn_options() -> None:
    assert options_from_args(_args()) == WorldTransformOptions()
    assert options_from_args(_args(session_turns=1)) == WorldTransformOptions()
    options = options_from_args(_args(session_turns=5))
    assert options.active and options.session_turns == 5
    for bad in (0, -2):
        with pytest.raises(SystemExit, match="session-turns"):
            options_from_args(_args(session_turns=bad))
    with pytest.raises(SystemExit, match="cognitive-v2"):
        options_from_args(_args(session_turns=5, generator_version=None))
    with pytest.raises(SystemExit, match="history-pressure tiered"):
        options_from_args(_args(session_turns=5, lexical_traps=True))
    world = load_jsonl(BANK / "decision-lineage-20261112-03.jsonl")[0]
    (turned,) = apply_world_transforms([world], options)
    assert turned == add_session_turns(world, turns=5)
    assert stratum_of(turned) == "decision_lineage/" + stratum_of(world).split("/", 1)[1] + (
        "+turns5"
    )


def test_session_turns_without_background_history(tmp_path: Path) -> None:
    path = tmp_path / "worlds.jsonl"
    argv = ["generate", "--generator-version", "cognitive-v2", "--scale", "smoke", "--seed",
            "20261112", "--v2-variants", "3", "--session-turns", "3", "--output", str(path)]  # fmt: skip
    assert main(argv) == 0
    worlds = load_jsonl(path)
    labels = {row.public.family: recipe_label(row) for row in worlds}
    assert labels == {
        "bitemporal_belief_revision": "v2+turns3",
        "decision_lineage": "v2+turns3",
        "recursive_investigation": "v3+turns3",
    }
    assert validate_cognitive_v2_scenarios(worlds)["passed"]
