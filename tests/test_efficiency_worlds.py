"""Efficiency tier: K worlds that share one history (scenarios/efficiency.py).

Groups here use ratio_budget 50, so a history is about 1,000 tokens.
"""

from __future__ import annotations

import hashlib
import json
from functools import cache
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.scenarios.efficiency import (
    MAX_GROUP_SIZE,
    compose_history_group,
    efficiency_groups,
    history_sha256,
    name_tokens,
    sweep_budgets,
)
from cogmembench.scenarios.generators.bitemporal import generate_bitemporal_belief_revision
from cogmembench.scenarios.generators.decision_lineage import generate_decision_lineage
from cogmembench.scenarios.history import (
    ALIAS_FIRST,
    ALIAS_SECOND,
    add_subject_alias,
    observed_tokens,
)
from cogmembench.scenarios.schema import Scenario, load_jsonl
from cogmembench.scenarios.transforms import (
    dilate_clock,
    recipe_label,
    relabel_clock,
    shift_clock,
    stratum_of,
    world_recipe,
)
from cogmembench.validation.cognitive_v2 import validate_cognitive_v2_scenarios
from cogmembench.validation.efficiency import (
    check_group,
    efficiency_report,
    k_for_budget,
    window_report,
)
from cogmembench.validation.world_transforms import reference_overlap_report

SEED = 20261112
SMALL = {"seed": SEED, "groups": 1, "group_size": 3, "ratio": 20, "ratio_budget": 50}
FAMILIES = ("decision_lineage", "bitemporal_belief_revision")


@cache
def _group(family: str, references: str) -> tuple[Scenario, ...]:
    return tuple(efficiency_groups(family, references=references, **SMALL))


def _bytes(worlds: list[Scenario] | tuple[Scenario, ...]) -> str:
    return json.dumps([world.to_dict() for world in worlds], sort_keys=True)


def _history(world: Scenario) -> list:
    return [event for event in world.public.events if not event.evaluate]


def test_same_seed_gives_the_same_bytes() -> None:
    first = efficiency_groups("decision_lineage", references="alias", **SMALL)
    second = efficiency_groups("decision_lineage", references="alias", **SMALL)
    assert _bytes(first) == _bytes(second)
    other = efficiency_groups("decision_lineage", references="alias", **{**SMALL, "seed": 7})
    assert _bytes(first) != _bytes(other)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("references", ["alias", "disjoint"])
def test_every_member_opens_with_the_same_history(family: str, references: str) -> None:
    worlds = _group(family, references)
    assert len(worlds) == 3
    histories = {json.dumps([e.to_dict(2) for e in _history(w)]) for w in worlds}
    assert len(histories) == 1
    records = [world.hidden_world["efficiency_history"] for world in worlds]
    assert {record["history_sha256"] for record in records} == {history_sha256(_history(worlds[0]))}
    assert [record["member_index"] for record in records] == [0, 1, 2]
    assert records[0]["members"] == [world.public.scenario_id for world in worlds]
    checkpoints = sum(1 for world in worlds for event in world.public.events if event.evaluate)
    assert {record["checkpoints_per_history"] for record in records} == {checkpoints}
    # Each world asks only its own questions, after the whole history.
    end = max(int(event.report_time or 0) for event in _history(worlds[0]))
    for world in worlds:
        asked = [event for event in world.public.events if event.evaluate]
        assert asked and all(int(event.report_time or 0) > end for event in asked)
        assert all(str(event.event_id).startswith(world.public.scenario_id) for event in asked)
    # Sessions never collide across members and fillers.
    sessions = {event.session_id for event in _history(worlds[0])}
    assert all(s.startswith(("m00-", "m01-", "m02-", "bg")) for s in sessions)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("references", ["alias", "disjoint"])
def test_ratio_window_oracle_and_group_checks_pass(family: str, references: str) -> None:
    worlds = list(_group(family, references))
    for world in worlds:
        assert observed_tokens(world) >= 20 * 50
        assert world.hidden_world["efficiency_history"]["distance_tokens"] >= 50
    assert check_group(worlds, budgets=sweep_budgets(50)) == []
    report = efficiency_report(worlds, [6, 12, 25, 50])
    assert report["failures"] == []
    assert report["passed"] and report["gold_ceiling_passed"]
    assert report["generator_validity_passed"]
    assert {row["transcript_containment"] for row in report["worlds"]} == {1.0}
    for row in report["worlds"]:
        assert all(not window["own_events"] for window in row["windows"])


def test_the_check_fails_a_world_whose_history_was_edited() -> None:
    worlds = list(_group("decision_lineage", "alias"))
    first = worlds[0]
    events = list(first.public.events)
    events[-2] = type(events[-2])(**{**events[-2].__dict__, "content": "edited"})
    edited = Scenario(
        type(first.public)(**{**first.public.__dict__, "events": tuple(events)}),
        first.evaluator,
        first.hidden_world,
    )
    failures = check_group([edited, *worlds[1:]], budgets=[50])
    assert any("does not match its hash" in failure for failure in failures)


def test_a_window_that_reaches_a_member_fails() -> None:
    world = _group("decision_lineage", "alias")[0]
    own_tokens = observed_tokens(world)
    # A budget the size of the whole history replays the member's own events.
    assert window_report(world, own_tokens)["own_events"]
    assert not window_report(world, own_tokens)["passed"]
    assert window_report(world, 50)["passed"]


def test_pinned_proxy_numbers_for_one_small_group() -> None:
    report = efficiency_report(list(_group("decision_lineage", "alias")), [25, 50])
    cells = next(iter(report["proxy"].values()))["budgets"]
    assert {budget: cell["control_given_transcript"] for budget, cell in cells.items()} == {
        "25": 0.1667,
        "50": 0.1667,
    }
    report = efficiency_report(list(_group("bitemporal_belief_revision", "alias")), [25, 50])
    cells = next(iter(report["proxy"].values()))["budgets"]
    assert {budget: cell["control_given_transcript"] for budget, cell in cells.items()} == {
        "25": 0.2778,
        "50": 0.5,
    }
    assert {cell["transcript_containment"] for cell in cells.values()} == {1.0}


def test_retrieval_depth_grows_with_the_budget() -> None:
    assert [k_for_budget(b) for b in (300, 600, 1200, 2400)] == [8, 16, 32, 64]
    assert sweep_budgets(2400) == [300, 600, 1200, 2400]


def test_the_proxy_reads_at_the_sweeps_depth() -> None:
    from cogmembench.runners import budget_sweep

    # One function: the sweep runs the depth the check reports, off the standard budgets too.
    assert budget_sweep.k_for_budget is k_for_budget
    assert [k_for_budget(b) for b in (100, 250, 500, 700)] == [3, 7, 14, 19]
    worlds = list(_group("decision_lineage", "alias"))
    report = efficiency_report(worlds, [25, 50])
    assert report["retrieval_k"] == {"25": 1, "50": 2}
    fixed = efficiency_report(worlds, [25, 50], k_policy="fixed", base_k=5)
    assert fixed["retrieval_k"] == {"25": 5, "50": 5}
    assert next(iter(fixed["proxy"].values()))["budgets"]["50"]["retrieval_k"] == 5


def test_members_share_no_name_and_aliases_avoid_the_group() -> None:
    for references in ("alias", "disjoint"):
        worlds = _group("decision_lineage", references)
        seen: set[str] = set()
        for world in worlds:
            words = name_tokens(world)
            assert words and not words & seen
            seen |= words
    worlds = efficiency_groups("bitemporal_belief_revision", references="alias", **{
        **SMALL, "group_size": 12
    })  # fmt: skip
    aliases = [world.hidden_world["subject_alias"]["alias"].split() for world in worlds]
    assert len({first for first, _ in aliases}) == len({second for _, second in aliases}) == 12


def test_alias_avoid_steps_past_used_words_and_keeps_the_default() -> None:
    world = generate_decision_lineage(SEED, 8, 1, True)[0]
    default = add_subject_alias(world)
    assert _bytes([add_subject_alias(world, avoid=frozenset())]) == _bytes([default])
    first, second = default.hidden_world["subject_alias"]["alias"].split()
    stepped = add_subject_alias(world, avoid=frozenset({first.lower()}))
    new_first, new_second = stepped.hidden_world["subject_alias"]["alias"].split()
    assert new_first != first and new_second == second
    everything = frozenset(word.lower() for word in ALIAS_FIRST)
    with pytest.raises(ValueError, match="every nickname"):
        add_subject_alias(world, avoid=everything)
    assert len(ALIAS_FIRST) == len(ALIAS_SECOND) == MAX_GROUP_SIZE


def test_a_clashing_candidate_is_refused_by_the_composer() -> None:
    world = generate_decision_lineage(SEED, 8, 2, True)
    one = add_subject_alias(world[0])
    # Same alias on a second world: the composer refuses the pair.
    clash = add_subject_alias(world[1], avoid=frozenset())
    clash = Scenario(
        clash.public,
        clash.evaluator,
        {**clash.hidden_world, "subject_alias": one.hidden_world["subject_alias"]},
    )
    fillers = generate_decision_lineage(SEED + 1_000_003, 8, 60, True)
    with pytest.raises(ValueError, match="shares a name"):
        compose_history_group([one, clash], fillers, ratio=20, ratio_budget=50, group_id="g")


def test_refusals() -> None:
    with pytest.raises(ValueError, match="identifier references are refused"):
        efficiency_groups("decision_lineage", references="identifier", **SMALL)
    with pytest.raises(ValueError, match="recursive_investigation is refused"):
        efficiency_groups("recursive_investigation", references="alias", **SMALL)
    with pytest.raises(ValueError, match="between 1 and 24"):
        efficiency_groups("decision_lineage", references="alias", **{**SMALL, "group_size": 25})
    fillers = generate_decision_lineage(SEED + 1_000_003, 8, 60, True)
    plain = generate_decision_lineage(SEED, 8, 1, True)
    with pytest.raises(ValueError, match="identifier references are refused"):
        compose_history_group(plain, fillers, ratio=20, ratio_budget=50, group_id="g")
    # Disjoint decision-lineage worlds use three nicknames each: 24 words fit 8 members.
    with pytest.raises(ValueError, match="only 8 of 9 members fit"):
        efficiency_groups("decision_lineage", references="disjoint", **{**SMALL, "group_size": 9})


@pytest.mark.parametrize(
    "extra, message",
    [
        (["--subject-references", "identifier"], "identifier references are refused"),
        (["--family", "recursive_investigation"], "recursive_investigation is refused"),
        (["--lexical-traps"], "--lexical-traps is refused"),
        (["--session-turns", "3"], "--session-turns > 1 is refused"),
    ],
)
def test_cli_refusals(tmp_path: Path, extra: list[str], message: str) -> None:
    with pytest.raises(SystemExit, match=message):
        main(["generate-efficiency", "--ratio-budget", "50", "--group-size", "2",
              "--groups", "1", "--output", str(tmp_path / "w.jsonl"), *extra])  # fmt: skip
    assert not (tmp_path / "w.jsonl").exists()


def test_cli_generates_and_checks(tmp_path: Path) -> None:
    worlds = tmp_path / "w.jsonl"
    assert main(["generate-efficiency", "--family", "decision_lineage", "--groups", "1",
                 "--group-size", "2", "--ratio-budget", "50", "--output", str(worlds)]) == 0  # fmt: skip
    loaded = load_jsonl(worlds)
    assert len(loaded) == 2
    prefix = tmp_path / "check"
    assert main(["check-efficiency", "--scenarios", str(worlds), "--budgets", "25,50",
                 "--output", str(prefix)]) == 0  # fmt: skip
    report = json.loads((tmp_path / "check.json").read_text())
    assert report["passed"] and report["kind"] == "efficiency-check"
    markdown = (tmp_path / "check.md").read_text()
    assert "| 50 | 2 | 1.00 |" in markdown  # k at 50 tokens, as run-budget-sweep runs it
    # Two worlds hold one template half the time: a warning, not a failure.
    assert any("largest template share" in warning for warning in report["warnings"])
    assert "- warning: decision_lineage: largest template share" in markdown
    assert main(["check-efficiency", "--scenarios", str(worlds), "--budgets", "25,50",
                 "--k-policy", "fixed", "--output", str(prefix)]) == 0  # fmt: skip
    assert "| 50 | 8 | 1.00 |" in (tmp_path / "check.md").read_text()


def test_the_ratio_holds_at_every_checked_budget() -> None:
    worlds = list(_group("decision_lineage", "alias"))
    # Twice the ratio budget leaves the history under 20 x the budget.
    failures = check_group(worlds, budgets=[50, 100])
    assert any("ratio at 100" in failure for failure in failures)
    assert not any("ratio at 50" in failure for failure in failures)


def test_later_checkpoints_are_checked_with_earlier_questions_and_answers() -> None:
    from cogmembench.agents.cognitive_agent_v2 import CognitiveAgentTrialExecutor
    from cogmembench.scenarios.efficiency import checkpoint_leaks, window_leaks
    from cogmembench.scenarios.schema import Event

    def event(eid: str, words: int) -> Event:
        return Event("s", 0, "user", " ".join(["w"] * words), event_id=eid)

    # A short member event far back, behind longer filler: only a leftover of 5 reaches it.
    history = [event("m-1:own", 5), *(event(f"g:background:{i}", 9) for i in range(10))]
    leaks = dict(window_leaks(history, {"m-1"}, 40))
    prior = [{"content": e.content, "event_id": e.event_id} for e in history]
    for leftover in range(1, 41):
        window = CognitiveAgentTrialExecutor._bounded_prior(prior, leftover)
        reached = any(str(m["event_id"]).startswith("m-1:") for m in window)
        assert reached == (leftover in leaks)  # the same rule as the agent's window
    assert 5 in leaks
    # First checkpoint at 40: the window fills with filler. The second, after a 20-token
    # question and a 15-token answer, leaves the history 5 tokens.
    assert checkpoint_leaks(leaks, [[20]], [40], answer_tokens=[15]) == []
    found = checkpoint_leaks(leaks, [[20, 20]], [40], answer_tokens=[15])
    assert [(row["checkpoint"], row["leftover"]) for row in found] == [(1, 5)]


@pytest.mark.parametrize(
    "generator", [generate_decision_lineage, generate_bitemporal_belief_revision]
)
def test_shift_clock_keeps_every_as_of_answer(generator) -> None:
    world = generator(SEED, 8, 1, True)[0]
    shifted = shift_clock(world, 1000)
    assert validate_cognitive_v2_scenarios([shifted])["passed"]
    pairs = zip(world.public.events, shifted.public.events, strict=True)
    for before, after in pairs:
        assert after.report_time == int(before.report_time or 0) + 1000
    with pytest.raises(ValueError):
        shift_clock(world, -1)


def test_dilate_clock_bytes_are_unchanged() -> None:
    # Hashes of dilate_clock's output before it was split into relabel_clock (origin/main 9d2b531).
    pinned = {
        generate_bitemporal_belief_revision: (
            "3242a01c5e9af215f96120d69759888513d6fd11197eded1d4ad3dfdbf48a1ab"
        ),
        generate_decision_lineage: (
            "da23c6679ccb422e5f3da7292fd74a4dad3e5945ceae4c77d1efe28c4dd8ae5f"
        ),
    }
    for generator, digest in pinned.items():
        world = generator(42, 8, 1, True)[0]
        dilated = dilate_clock(world, factor=3, offset=1)
        payload = json.dumps(dilated.to_dict(), sort_keys=True).encode()
        assert hashlib.sha256(payload).hexdigest() == digest
        same = relabel_clock(world, lambda value: value * 3 + 1)
        assert _bytes([same]) == _bytes([dilated])


def test_recipe_label_names_the_efficiency_tier() -> None:
    world = _group("decision_lineage", "alias")[0]
    assert recipe_label(world).endswith("+background+alias+eff20k3")
    assert world_recipe(world)["efficiency"] == {"ratio": 20, "group_size": 3}
    assert stratum_of(world).endswith("+eff20k3")
    plain = generate_decision_lineage(SEED, 8, 1, True)[0]
    assert "efficiency" not in world_recipe(plain)
    assert "eff" not in recipe_label(plain)


def test_present_probes_move_after_the_history_and_past_probes_stay() -> None:
    worlds = _group("bitemporal_belief_revision", "alias")
    end = max(int(event.report_time or 0) for event in _history(worlds[0]))
    for world in worlds:
        record = world.hidden_world["efficiency_history"]
        probes = world.hidden_world["temporal_probes"]
        moved = [probe for probe in probes if probe["known_at"] > end]
        stayed = [probe for probe in probes if probe["known_at"] <= end]
        assert moved and stayed
        assert record["present_known_at_moved"]
        for probe in stayed:
            assert probe["known_at"] >= record["clock_shift"]
        texts = " ".join(event.content for event in world.public.events if event.evaluate)
        for probe in moved:
            assert f"knowledge available at time {probe['known_at']}" in texts


def test_disjoint_overlap_counts_other_members_as_background() -> None:
    world = _group("decision_lineage", "disjoint")[1]
    report = reference_overlap_report(world)
    assert report["passed"]
    own_sessions = {
        event.session_id
        for event in _history(world)
        if str(event.event_id).startswith(f"{world.public.scenario_id}:")
    }
    assert report["own_sessions"] == len(own_sessions)
