"""World transforms (p1-worlds d): bitemporal lexical traps and their rank report.

Everything here is offline: worlds are the committed bank worlds or generated in memory, and
no model, embedding or memory service is called.
"""

from __future__ import annotations

import argparse
import tempfile
from dataclasses import replace
from functools import cache
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.scenarios.history import add_subject_alias
from cogmembench.scenarios.schema import Scenario, load_jsonl
from cogmembench.scenarios.transforms import (
    WorldTransformOptions,
    apply_lexical_trap,
    lexical_trap_donors,
    lexical_trap_pool_key,
    options_from_args,
    recipe_label,
    stratum_of,
    text_tokens,
)
from cogmembench.substrate import ContentSearchAdapter
from cogmembench.substrate.adapter import RetrievalBudget
from cogmembench.validation.cognitive_v2 import validate_cognitive_v2_scenarios
from cogmembench.validation.generator_validity import validate_scenario_leakage
from cogmembench.validation.headroom_proxy import (
    checkpoint_containment,
    headroom_proxy_report,
    render_headroom_proxy_markdown,
)
from cogmembench.validation.world_transforms import keyword_ranks, lexical_trap_report

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
NICKNAME = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112-nickname"
BITEMPORAL = "bitemporal_belief_revision"
RECIPE = [
    "generate", "--generator-version", "cognitive-v2", "--scale", "smoke", "--seed", "20261112",
    "--v2-variants", "7", "--history-pressure", "tiered",
]  # fmt: skip


@cache
def _generated(*extra: str) -> tuple[Scenario, ...]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "worlds.jsonl"
        assert main([*RECIPE, *extra, "--output", str(path)]) == 0
        return tuple(load_jsonl(path))


def _bitemporal(*extra: str) -> list[Scenario]:
    return list(_generated("--family", BITEMPORAL, *extra))


def _bank(directory: Path = BANK) -> list[Scenario]:
    rows = [load_jsonl(path)[0] for path in sorted(directory.glob("*.jsonl"))]
    return [row for row in rows if row.public.family == BITEMPORAL]


def _correction_ranks(worlds: list[Scenario]) -> list[int | None]:
    return [lexical_trap_report(world)["correction_rank"] for world in worlds]


# ── the transform ────────────────────────────────────────────────────────────


def test_trap_rewrites_only_the_correction() -> None:
    for world in _bank():
        trapped = apply_lexical_trap(world)
        record = trapped.hidden_world["lexical_trap"]
        correction = record["correction_event_id"]
        changed = [
            before.event_id
            for before, after in zip(world.public.events, trapped.public.events, strict=True)
            if before != after
        ]
        assert changed == [correction]
        assert trapped.evaluator == world.evaluator
        assert {k: v for k, v in trapped.hidden_world.items() if k != "lexical_trap"} == (
            world.hidden_world
        )
        text = next(e.content for e in trapped.public.events if e.event_id == correction)
        # Gold stays answerable: the correction names the subject, the source it overrides
        # and the new value. It drops the attribute and scope; their words remain only where
        # a source's name carries them ("provisional launch calendar").
        entity, subject, scope = world.hidden_world["temporal_probes"][0]["subject_key"].split("::")
        current = world.evaluator.expected_answers["current"]["value"]
        assert entity in text and current in text and "since logical time 5" in text
        assert subject not in text and scope not in text
        old = next(e.content for e in world.public.events if e.event_id.endswith(":event:old"))
        sources = set(text_tokens(text.split(": ", 1)[0])) | set(text_tokens(old))
        assert not (set(record["attribute_terms"]) & set(text_tokens(text))) - sources
        assert record["attribute_terms"] == [
            token
            for token in dict.fromkeys(text_tokens(f"{subject} {scope}"))
            if token not in {"for", "the", "of"}
        ]
        assert validate_scenario_leakage(trapped)["passed"]
        assert recipe_label(trapped) == "v2+background+traps"
    assert apply_lexical_trap(_bank()[0]) == apply_lexical_trap(_bank()[0])


def test_trap_refusals() -> None:
    world = _bank()[0]
    with pytest.raises(ValueError, match="already has a lexical trap"):
        apply_lexical_trap(apply_lexical_trap(world))
    with pytest.raises(ValueError, match="before subject references"):
        apply_lexical_trap(add_subject_alias(world))
    events = tuple(
        replace(event, content=event.content + " Edited.")
        if (event.event_id or "").endswith(":event:correction")
        else event
        for event in world.public.events
    )
    edited = replace(world, public=replace(world.public, events=events))
    with pytest.raises(ValueError, match="not the text the bitemporal generator writes"):
        apply_lexical_trap(edited)
    other = next(load_jsonl(path)[0] for path in sorted(BANK.glob("decision-lineage-*.jsonl")))
    assert apply_lexical_trap(other) is other
    with pytest.raises(ValueError, match="only for bitemporal"):
        lexical_trap_donors(other, seed=1, max_agent_steps=8, count=2, publication=False)


def test_trap_donors_share_the_attribute_and_avoid_gold(monkeypatch: pytest.MonkeyPatch) -> None:
    world = _bank()[0]
    donors = lexical_trap_donors(world, seed=7, max_agent_steps=8, count=12, publication=False)
    assert len(donors) == 12
    gold = [
        world.evaluator.expected_answers["current"]["value"],
        world.evaluator.expected_answers["historical"]["value"],
        world.evaluator.expected_answers["repair"]["invalidated"],
    ]
    for donor in donors:
        assert lexical_trap_pool_key(donor) == lexical_trap_pool_key(world)
        assert "lexical_trap" in donor.hidden_world
        assert not any(value in event.content for event in donor.public.events for value in gold)
    held_out = lexical_trap_donors(world, seed=7, max_agent_steps=8, count=12, publication=True)
    assert all(row.public.events[0].session_id == "holdout-preface" for row in held_out)
    from cogmembench.scenarios import transforms

    monkeypatch.setattr(transforms, "generate_bitemporal_belief_revision", lambda *a: [])
    with pytest.raises(ValueError, match="only 0 trap donors"):
        lexical_trap_donors(world, seed=7, max_agent_steps=8, count=12, publication=False)


# ── generated worlds ─────────────────────────────────────────────────────────


def test_lexical_trap_ranks_the_superseded_report_first() -> None:
    # Pinned BM25 ranks of the correction for the current-value question, seed 20261112.
    # Without a trap, references alone already push it down in some worlds.
    assert _correction_ranks(_bitemporal()) == [5, 8, 15, 5, 8, 15, 5]
    assert _correction_ranks(_bitemporal("--subject-references", "disjoint")) == (
        [8, 20, 14, 8, 14, 14, 11]
    )
    # The trap alone leaves the correction in the top 8 in four worlds of seven: the entity
    # token is rare and the question still carries it.
    alone = [lexical_trap_report(world) for world in _bitemporal("--lexical-traps")]
    assert [row["correction_rank"] for row in alone] == [18, 2, 4, 17, 2, 65, 2]
    assert all(row["passed"] for row in alone)
    # With references the question no longer carries it, and the correction leaves the top 8.
    for references in ("alias", "disjoint"):
        worlds = _bitemporal("--subject-references", references, "--lexical-traps")
        reports = [lexical_trap_report(world) for world in worlds]
        assert all(row["passed"] and row["trapped"] for row in reports)
        assert all(row["old_rank"] == 1 for row in reports)
        assert all(row["correction_outside_top_k"] for row in reports)
    assert _correction_ranks(worlds) == [32, 58, 66, 36, 62, 70, 30]


def test_lexical_trap_background_shares_the_attribute() -> None:
    plain = [
        lexical_trap_report(world) for world in _bitemporal("--subject-references", "disjoint")
    ]
    assert {row["attribute_background_share"] for row in plain} == {0.2}
    for world in _bitemporal("--subject-references", "disjoint", "--lexical-traps"):
        assert lexical_trap_report(world)["attribute_background_share"] == 1.0
        background = [e.content for e in world.public.events if ":background:" in e.event_id]
        assert background
        answers = world.evaluator.expected_answers
        for value in (answers["current"]["value"], answers["historical"]["value"],
                      answers["repair"]["invalidated"], answers["repair"]["preserved"]):  # fmt: skip
            assert not any(value in text for text in background)


def test_lexical_trap_keeps_gold_answerable() -> None:
    worlds = [row for row in _generated("--subject-references", "disjoint", "--lexical-traps")
              if row.public.variant in {0, 3, 6}]  # fmt: skip
    assert validate_cognitive_v2_scenarios(list(_generated("--lexical-traps")))["passed"]
    assert all(validate_scenario_leakage(world)["passed"] for world in worlds)
    report = headroom_proxy_report(worlds)
    assert {row["transcript_containment"] for row in report["families"].values()} == {1.0}
    # Pinned screen. The current value leaves the control's context in every world (the
    # superseded value is there instead). Donors no longer state the target's constraint, but
    # the target's own decision still ranks higher among same-template decisions, so the family
    # number does not fall (disjoint alone: 0.6667; before varied donor constraints: 0.7778).
    # This is why the transform is experimental and refused at release.
    assert report["families"][BITEMPORAL]["control_given_transcript"] == 0.7222
    current = [row for row in report["checkpoints"]
               if row["family"] == BITEMPORAL and row["checkpoint_id"] == "current"]  # fmt: skip
    assert [row["fields"]["value"]["control"] for row in current] == [False] * 3
    assert [row["fields"]["value"]["control_competitor"] for row in current] == [True] * 3
    stratum = "bitemporal_belief_revision/easy/v2+background+disjoint+traps"
    assert stratum in report["strata"]
    assert set(report["lexical_traps"]) == {
        world.public.scenario_id for world in worlds if world.public.family == BITEMPORAL
    }
    assert report["lexical_trap_summary"] == {
        stratum: {
            "worlds": 3,
            "worlds_passed": 3,
            "correction_outside_top_k": 3,
            "correction_ranks": [32, 36, 30],
            "old_ranks": [1, 1, 1],
            "median_correction_rank": 32,
        }
    }
    markdown = render_headroom_proxy_markdown(report)
    assert "## Superseded report against correction (bitemporal)" in markdown
    assert f"| {stratum} | 3 | 3 | 3 | 32, 36, 30 | 32 |" in markdown


def test_lexical_traps_leave_other_families_unchanged() -> None:
    for extra in ((), ("--subject-references", "disjoint")):
        plain = {row.public.scenario_id: row for row in _generated(*extra)}
        trapped = _generated(*extra, "--lexical-traps")
        assert len(trapped) == len(plain) == 21
        for world in trapped:
            if world.public.family == BITEMPORAL:
                assert "lexical_trap" in world.hidden_world
                assert stratum_of(world).endswith("+traps")
            else:
                assert world == plain[world.public.scenario_id]


def test_default_generation_has_no_trap() -> None:
    assert not any("lexical_trap" in world.hidden_world for world in _generated())
    assert all(not stratum_of(world).endswith("+traps") for world in _generated())


# ── the rank report ──────────────────────────────────────────────────────────


def test_keyword_ranks_match_the_control_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    original = ContentSearchAdapter.retrieve
    seen: dict[str, list[str]] = {}

    def spy(self, query, budget, logical_time, valid_at=None, known_at=None):  # type: ignore[no-untyped-def]
        full = original(self, query, RetrievalBudget(1000), logical_time, valid_at, known_at)
        seen[query] = [item.artifact.content for item in full.items]
        return original(self, query, budget, logical_time, valid_at, known_at)

    monkeypatch.setattr(ContentSearchAdapter, "retrieve", spy)
    for directory, expected in ((BANK, [5, 5, 5]), (NICKNAME, [8, 8, 11])):
        worlds = _bank(directory)
        assert _correction_ranks(worlds) == expected
        for world in worlds:
            seen.clear()
            checkpoint_containment(world)
            question = next(e.content for e in world.public.events if e.checkpoint_id == "current")
            content = {e.event_id: e.content for e in world.public.events}
            ranking, known_at = keyword_ranks(world, "current")
            assert known_at is not None
            assert [content[event_id] for event_id in ranking] == seen[question]


def test_lexical_trap_report_refuses_other_families() -> None:
    other = load_jsonl(min(BANK.glob("recursive-*.jsonl")))[0]
    with pytest.raises(ValueError, match="only for bitemporal"):
        lexical_trap_report(other)


# ── options ──────────────────────────────────────────────────────────────────


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "generator_version": "cognitive-v2",
        "history_pressure": "tiered",
        "subject_references": "identifier",
        "reference_styles": None,
        "lexical_traps": True,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_trap_options() -> None:
    options = options_from_args(_args())
    assert options == WorldTransformOptions(lexical_traps=True)
    assert options.active
    assert not WorldTransformOptions().active
    with pytest.raises(SystemExit, match="--lexical-traps needs --history-pressure tiered"):
        options_from_args(_args(history_pressure="none"))
    with pytest.raises(SystemExit, match="cognitive-v2"):
        options_from_args(_args(generator_version=None))


def test_cli_refuses_traps_without_tiered_history(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="history-pressure tiered"):
        main(["generate", "--generator-version", "cognitive-v2", "--lexical-traps",
              "--output", str(tmp_path / "x.jsonl")])  # fmt: skip
    assert not (tmp_path / "x.jsonl").exists()


# ── donor constraints and release ────────────────────────────────────────────


def test_donor_constraints_never_repeat_the_template_constraint() -> None:
    from cogmembench.scenarios.generators.bitemporal import BITEMPORAL_CASES
    from cogmembench.scenarios.transforms import DONOR_CONSTRAINTS

    assert set(DONOR_CONSTRAINTS) == {case["constraint"] for case in BITEMPORAL_CASES}
    for constraint, choices in DONOR_CONSTRAINTS.items():
        assert len(set(choices)) == len(choices)
        assert not any(constraint in choice for choice in choices)


def test_trap_donors_state_another_constraint() -> None:
    from cogmembench.scenarios.transforms import vary_donor_constraint

    world = _bank()[0]
    donors = lexical_trap_donors(
        world, seed=20261112, max_agent_steps=12, count=6, publication=False
    )
    preserved = world.evaluator.expected_answers["repair"]["preserved"]
    for donor in donors:
        assert not any(preserved in event.content for event in donor.public.events)
    with pytest.raises(ValueError, match="never states"):
        vary_donor_constraint(donors[0])


def test_release_refuses_trapped_strata() -> None:
    from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
    from cogmembench.validation.headroom import thresholds
    from cogmembench.validation.headroom_gate import GATE_KIND, release_headroom_check

    worlds = [row for row in _generated("--subject-references", "disjoint", "--lexical-traps")
              if row.public.family == BITEMPORAL]  # fmt: skip
    strata = {
        stratum_of(world): {"passed": True, "scenario_public_hashes": [world.public_hash()]}
        for world in worlds
    }
    report = {
        "kind": GATE_KIND,
        "thresholds": thresholds(),
        "scoring_version": SCORING_VERSION,
        "strata": strata,
    }
    check = release_headroom_check(worlds, report)
    assert check["releasable"] is False
    assert all("experimental" in row["refused"] for row in check["strata"].values())
