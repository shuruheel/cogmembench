"""World transforms (p1-worlds c): token-disjoint references and their overlap validator.

Everything here is offline: worlds are the committed bank worlds or generated in memory, and
no model, embedding or memory service is called.
"""

from __future__ import annotations

import argparse
import json
import re
from functools import cache
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.scenarios.history import add_subject_alias, subject_of
from cogmembench.scenarios.schema import Scenario, load_jsonl
from cogmembench.scenarios.transforms import (
    REFERENCE_STYLES,
    WorldTransformOptions,
    add_disjoint_references,
    apply_world_transforms,
    options_from_args,
    pronoun_forms,
    recipe_label,
    stratum_of,
    text_tokens,
)
from cogmembench.validation.cognitive_v2 import validate_cognitive_v2_scenarios
from cogmembench.validation.generator_validity import validate_scenario_leakage
from cogmembench.validation.headroom_proxy import (
    headroom_proxy_report,
    render_headroom_proxy_markdown,
)
from cogmembench.validation.world_transforms import (
    STOPWORDS,
    reference_overlap_report,
    reference_overlap_summary,
)

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
NICKNAME = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112-nickname"
FAMILIES = {
    "bitemporal": "bitemporal_belief_revision",
    "decision-lineage": "decision_lineage",
    "recursive": "recursive_investigation",
}
BANK_RECIPE = [
    "generate", "--generator-version", "cognitive-v2", "--scale", "smoke", "--seed", "20261112",
    "--v2-variants", "7", "--history-pressure", "tiered",
]  # fmt: skip


def _bank(directory: Path = BANK) -> list[Scenario]:
    return [load_jsonl(path)[0] for path in sorted(directory.glob("*.jsonl"))]


@cache
def _generated(*extra: str) -> tuple[Scenario, ...]:
    """The bank recipe (21 worlds, seed 20261112) generated in memory with extra options."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "worlds.jsonl"
        assert main([*BANK_RECIPE, *extra, "--output", str(path)]) == 0
        return tuple(load_jsonl(path))


def _disjoint(family: str) -> list[Scenario]:
    return [row for row in _generated("--subject-references", "disjoint")
            if row.public.family == FAMILIES[family]]  # fmt: skip


def _own(scenario: Scenario):
    return [
        event
        for event in scenario.public.events
        if not event.evaluate and ":background:" not in (event.event_id or "")
    ]


# ── defaults stay byte-identical ─────────────────────────────────────────────


def test_default_options_are_identity() -> None:
    rows = _bank()
    options = WorldTransformOptions()

    assert options.active is False
    assert apply_world_transforms(rows, options) is rows


def _generate_lines(tmp_path: Path, *extra: str) -> dict[str, str]:
    path = tmp_path / "worlds.jsonl"
    assert main([*BANK_RECIPE, *extra, "--output", str(path)]) == 0
    return {
        json.loads(line)["public"]["scenario_id"]: line for line in path.read_text().splitlines()
    }


def test_alias_references_reproduce_the_committed_nickname_worlds(tmp_path: Path) -> None:
    """The defaults' byte identity is a ``DEFAULT_FLAG_ROWS`` row in test_default_generation."""
    lines = _generate_lines(tmp_path, "--subject-references", "alias")

    files = sorted(NICKNAME.glob("*.jsonl"))
    assert len(files) == 9
    for path in files:
        text = path.read_text()
        assert text == lines[json.loads(text)["public"]["scenario_id"]] + "\n", path.name


# ── the transform ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_disjoint_references_share_no_identifier(family: str) -> None:
    worlds = _disjoint(family)
    assert len(worlds) == 7
    for world in worlds:
        report = reference_overlap_report(world)
        assert report["passed"], report["top_pairs"]
        assert report["pairs"] > 0 and report["pairs_sharing_identifier"] == 0
        record = world.hidden_world["subject_references"]
        entity, question = record["entity"], record["question_alias"]
        bridge = next(e for e in world.public.events if e.event_id == record["bridge_event_id"])
        own = _own(world)
        # The identifier stays only in the bridge.
        assert [e.event_id for e in own if entity in e.content] == [bridge.event_id]
        assert all(entity not in e.content for e in world.public.events if e.evaluate)
        # The question nickname is in the bridge and the questions, nowhere else.
        holders = [e for e in world.public.events if question in e.content]
        assert {e.event_id for e in holders if not e.evaluate} == {bridge.event_id}
        assert all(f'"{question}"' in e.content for e in world.public.events if e.evaluate)
        # Every handle is introduced once in the bridge and used by exactly one session.
        for event_id, reference in record["references"].items():
            if reference["style"] == "pronoun":
                continue
            assert bridge.content.count(reference["text"]) == 1
            users = [e.event_id for e in own if reference["text"] in e.content]
            assert set(users) == {bridge.event_id, event_id}


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_disjoint_references_keep_gold_and_time(family: str) -> None:
    worlds = _disjoint(family)
    plain = {row.public.scenario_id: row for row in _generated()}
    for world in worlds:
        before = plain[world.public.scenario_id]
        assert [(e.event_id, e.report_time, e.session_id) for e in before.public.events] == [
            (e.event_id, e.report_time, e.session_id) for e in world.public.events
        ]
        assert world.evaluator == before.evaluator
        assert {k: v for k, v in world.hidden_world.items() if k != "subject_references"} == (
            before.hidden_world
        )
        # Only the subject's sessions and the questions change; background is untouched.
        changed = {
            e.event_id
            for e, f in zip(before.public.events, world.public.events, strict=True)
            if e.content != f.content
        }
        record = world.hidden_world["subject_references"]
        questions = {e.event_id for e in world.public.events if e.evaluate}
        assert changed == {record["bridge_event_id"], *record["references"], *questions}
        assert validate_scenario_leakage(world)["passed"]
    assert validate_cognitive_v2_scenarios(worlds)["passed"]


def test_gold_stays_answerable_from_the_full_transcript() -> None:
    worlds = [row for row in _generated("--subject-references", "disjoint")
              if row.public.variant in {0, 3, 6}]  # fmt: skip
    report = headroom_proxy_report(worlds)

    assert {row["transcript_containment"] for row in report["families"].values()} == {1.0}
    # The screen on the nine bank worlds under disjoint references (pinned; see HEADROOM.md).
    control = {name: row["control_given_transcript"] for name, row in report["families"].items()}
    assert control == {
        "bitemporal_belief_revision": 0.6667,
        "decision_lineage": 0.4,
        "recursive_investigation": 0.7692,
    }
    assert set(report["strata"]) == {
        "bitemporal_belief_revision/easy/v2+background+disjoint",
        "decision_lineage/easy/v2+background+disjoint",
        "recursive_investigation/easy/v3+background+disjoint",
    }
    assert all(row["passed"] for row in report["reference_overlap"].values())
    markdown = render_headroom_proxy_markdown(report)
    assert "## Identifier overlap between sessions" in markdown
    assert "| decision_lineage | 3 of 3 |" in markdown


def test_identifier_and_nickname_worlds_fail_the_overlap_check() -> None:
    for world in _bank() + _bank(NICKNAME):
        report = reference_overlap_report(world)
        assert report["pairs_sharing_identifier"] > 0, world.public.scenario_id
        assert report["passed"] is False
    # Identifier worlds also fail on the questions; nickname questions reach only the bridge.
    for world in _bank():
        found = reference_overlap_report(world)["question_identifier_sessions"]
        assert all(len(sessions) > 1 for sessions in found.values())
    for world in _bank(NICKNAME):
        report = reference_overlap_report(world)
        assert all(
            sessions == [report["bridge_session"]]
            for sessions in report["question_identifier_sessions"].values()
        )
    summary = reference_overlap_summary(_bank())
    assert {row["worlds_passed"] for row in summary.values()} == {0}
    assert summary["recursive_investigation"]["pairs_sharing_identifier"] == 63
    assert sum(row["pairs_sharing_identifier"] for row in summary.values()) == 96
    disjoint = reference_overlap_summary(list(_generated("--subject-references", "disjoint")))
    assert sum(row["worlds_passed"] for row in disjoint.values()) == 21
    assert sum(row["pairs"] for row in disjoint.values()) == 282
    # Only the subject's names are made disjoint: sessions still share world-unique tokens
    # (service hash suffixes, ids), reported but not gated.
    assert sum(row["pairs_sharing_world_unique"] for row in disjoint.values()) > 0


def test_pronoun_only_after_a_subject_session() -> None:
    pronouns = 0
    for world in _generated("--subject-references", "disjoint"):
        record = world.hidden_world["subject_references"]
        entity = record["entity"]
        events = list(world.public.events)
        subject_ids = {record["bridge_event_id"], *record["references"]}
        for index, event in enumerate(events):
            reference = record["references"].get(event.event_id)
            if reference is None or reference["style"] != "pronoun":
                continue
            pronouns += 1
            assert events[index - 1].event_id in subject_ids
            assert reference["text"] == pronoun_forms(entity)[0]
        if world.public.family == "recursive_investigation":
            correction = next(e for e in events if e.event_id.endswith(":event:invalidate"))
            assert record["references"][correction.event_id]["style"] != "pronoun"
    assert pronouns > 0


def test_handles_avoid_world_vocabulary() -> None:
    for world in _generated("--subject-references", "disjoint"):
        record = world.hidden_world["subject_references"]
        handles = {record["question_alias"]: None} | {
            reference["text"]: event_id
            for event_id, reference in record["references"].items()
            if reference["style"] != "pronoun"
        }
        for handle, owner in handles.items():
            tokens = set(text_tokens(handle)) - STOPWORDS
            assert tokens
            for event in world.public.events:
                if event.evaluate or event.event_id in {record["bridge_event_id"], owner}:
                    continue
                assert not tokens & set(text_tokens(event.content)), (handle, event.event_id)


def test_disjoint_references_are_deterministic() -> None:
    world = _bank()[0]
    once, twice = add_disjoint_references(world), add_disjoint_references(world)

    assert once == twice
    questions = [
        add_disjoint_references(row).hidden_world["subject_references"]["question_alias"]
        for row in _bank()
    ]
    assert len(set(questions)) == len(questions)


def test_reference_styles_can_be_narrowed() -> None:
    world = load_jsonl(BANK / "recursive-20261112-00.jsonl")[0]

    roles = add_disjoint_references(world, styles=("role",))
    record = roles.hidden_world["subject_references"]
    assert {ref["style"] for ref in record["references"].values()} == {"role"}
    assert all(ref["text"].startswith("the ") for ref in record["references"].values())
    bridge = next(e for e in roles.public.events if e.event_id == record["bridge_event_id"])
    assert "; on-call calls it the " in bridge.content and "also logged" not in bridge.content
    assert reference_overlap_report(roles)["passed"]

    # Pronoun alone falls back to a nickname wherever the previous event is not the subject's.
    pronouns = add_disjoint_references(world, styles=("pronoun",))
    styles = [
        ref["style"] for ref in pronouns.hidden_world["subject_references"]["references"].values()
    ]
    assert styles.count("pronoun") == len(styles) - 1 and styles[-1] == "nickname"
    assert reference_overlap_report(pronouns)["passed"]


def test_the_bridge_names_every_handle_once() -> None:
    world = load_jsonl(BANK / "bitemporal-20261112-00.jsonl")[0]
    entity = subject_of(world)

    result = add_disjoint_references(world)

    record = result.hidden_world["subject_references"]
    bridge = next(e for e in result.public.events if e.event_id == record["bridge_event_id"])
    original = next(e for e in world.public.events if e.event_id == record["bridge_event_id"])
    assert bridge.content.startswith(original.content + f' The team refers to {entity} as "')
    assert bridge.content.endswith(".")
    for reference in record["references"].values():
        assert reference["text"] in bridge.content
    assert all(entity not in e.content for e in _own(result) if e.event_id != bridge.event_id)


def test_refusals() -> None:
    world = load_jsonl(BANK / "bitemporal-20261112-03.jsonl")[0]
    with pytest.raises(ValueError, match="already refers"):
        add_disjoint_references(add_subject_alias(world))
    with pytest.raises(ValueError, match="reference styles"):
        add_disjoint_references(world, styles=("moniker",))
    with pytest.raises(ValueError, match="reference styles"):
        add_disjoint_references(world, styles=())
    from dataclasses import replace

    from cogmembench.scenarios.schema import PublicScenario

    public = world.public
    entity = subject_of(world)
    events = tuple(
        replace(e, content=e.content.replace(entity, "it")) if e.evaluate else e
        for e in public.events
    )
    anonymous = Scenario(
        PublicScenario(public.scenario_id, public.family, public.seed, public.variant, events,
                       public.max_agent_steps, schema_version=public.schema_version),
        world.evaluator,
        world.hidden_world,
    )  # fmt: skip
    with pytest.raises(ValueError, match="does not name its subject"):
        add_disjoint_references(anonymous)


# ── options ───────────────────────────────────────────────────────────────────


def _args(**overrides) -> argparse.Namespace:
    values = {"generator_version": "cognitive-v2", "history_pressure": "tiered",
              "subject_references": "identifier", "reference_styles": None}  # fmt: skip
    values.update(overrides)
    return argparse.Namespace(**values)


def test_transform_options_need_tiered_history_and_cognitive_v2() -> None:
    assert options_from_args(_args(generator_version=None, history_pressure="none")) == (
        WorldTransformOptions()
    )
    assert options_from_args(_args(subject_references="disjoint")) == WorldTransformOptions(
        "disjoint", REFERENCE_STYLES
    )
    assert options_from_args(
        _args(subject_references="disjoint", reference_styles="role, nickname")
    ).reference_styles == ("role", "nickname")
    for refs in ("alias", "disjoint"):
        with pytest.raises(SystemExit, match="history-pressure tiered"):
            options_from_args(_args(subject_references=refs, history_pressure="none"))
        with pytest.raises(SystemExit, match="cognitive-v2"):
            options_from_args(_args(subject_references=refs, generator_version=None))
    with pytest.raises(SystemExit, match="unknown reference style"):
        options_from_args(_args(subject_references="disjoint", reference_styles="moniker"))
    with pytest.raises(SystemExit, match="only with --subject-references disjoint"):
        options_from_args(_args(subject_references="alias", reference_styles="role"))
    with pytest.raises(SystemExit, match="recursive-variant apply"):
        options_from_args(_args(subject_references="disjoint", recursive_variant="apply"))


def test_cli_refuses_disjoint_without_tiered_history(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="history-pressure tiered"):
        main(["generate", "--generator-version", "cognitive-v2", "--subject-references",
              "disjoint", "--output", str(tmp_path / "x.jsonl")])  # fmt: skip
    assert not (tmp_path / "x.jsonl").exists()


def test_cli_refuses_disjoint_references_on_apply_worlds(tmp_path: Path) -> None:
    """p1b's --recursive-variant reaches options_from_args through the real parser."""
    with pytest.raises(SystemExit, match="recursive-variant apply"):
        main([*BANK_RECIPE, "--subject-references", "disjoint", "--recursive-variant", "apply",
              "--output", str(tmp_path / "x.jsonl")])  # fmt: skip
    assert not (tmp_path / "x.jsonl").exists()


def test_recipe_labels() -> None:
    bank = {stratum_of(row) for row in _bank()}
    assert "decision_lineage/easy/v2+background" in bank
    assert {recipe_label(row) for row in _bank(NICKNAME)} >= {"v2+background+alias"}
    disjoint = {recipe_label(row) for row in _generated("--subject-references", "disjoint")}
    assert disjoint == {"v2+background+disjoint", "v3+background+disjoint"}
    assert all(re.search(r"\+disjoint$", label) for label in disjoint)


def test_possessives_and_the_self_check(monkeypatch: pytest.MonkeyPatch) -> None:
    world = load_jsonl(BANK / "bitemporal-20261112-00.jsonl")[0]
    result = add_disjoint_references(world)
    question = result.hidden_world["subject_references"]["question_alias"]
    assert all(f'"{question}"\'s US launch date' in e.content
               for e in result.public.events if e.evaluate)  # fmt: skip

    import cogmembench.validation.world_transforms as validator

    monkeypatch.setattr(
        validator, "reference_overlap_report", lambda scenario: {"passed": False, "top_pairs": []}
    )
    with pytest.raises(ValueError, match="still share identifier tokens"):
        add_disjoint_references(world)


def test_recipe_names_reference_styles_and_fact_turn() -> None:
    from cogmembench.scenarios.transforms import add_session_turns, world_recipe

    world = _bank()[0]
    default = add_disjoint_references(world)
    pronoun = add_disjoint_references(world, styles=("nickname", "pronoun"))
    assert world_recipe(default)["reference_styles"] == list(REFERENCE_STYLES)
    assert recipe_label(default).endswith("+disjoint")
    assert recipe_label(pronoun).endswith("+disjoint[nickname,pronoun]")
    assert stratum_of(default) != stratum_of(pronoun)
    middle = add_session_turns(world, turns=5)
    first = add_session_turns(world, turns=5, fact_turn=1)
    assert recipe_label(middle).endswith("+turns5")
    assert recipe_label(first).endswith("+turns5@1")
    assert world_recipe(world)["fact_turn"] is None


def test_role_handles_fit_the_subject() -> None:
    from cogmembench.scenarios.transforms import NEUTRAL_ROLE_NOUNS, ROLE_NOUNS, role_nouns

    assert role_nouns("incident-4-2") == ROLE_NOUNS
    assert role_nouns("Atlas 1CBC9") == NEUTRAL_ROLE_NOUNS
    incident_words = {"outage", "firefight", "escalation", "page", "postmortem", "triage"}
    assert not incident_words & set(NEUTRAL_ROLE_NOUNS)
    for world in _bank():
        if world.public.family != FAMILIES["bitemporal"]:
            continue
        rewritten = add_disjoint_references(world, styles=("role",))
        for reference in rewritten.hidden_world["subject_references"]["references"].values():
            assert not incident_words & set(text_tokens(reference["text"]))
