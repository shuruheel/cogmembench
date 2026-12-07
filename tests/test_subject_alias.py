from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from cogmembench.scenarios.history import add_subject_alias, subject_of
from cogmembench.scenarios.schema import PublicScenario, Scenario, load_jsonl

WORLDS = Path(__file__).resolve().parents[1] / "scenarios" / "diagnostic" / "natural-bank-20261112"


@pytest.mark.parametrize("family", ["bitemporal", "recursive", "decision-lineage"])
def test_the_questions_use_a_nickname_that_one_session_explains(family: str) -> None:
    world = load_jsonl(WORLDS / f"{family}-20261112-03.jsonl")[0]
    entity = subject_of(world)

    aliased = add_subject_alias(world)

    alias = aliased.hidden_world["subject_alias"]["alias"]
    before, after = world.public.events, aliased.public.events
    # Nothing is added and no time moves.
    assert [(e.event_id, e.report_time, e.session_id) for e in before] == [
        (e.event_id, e.report_time, e.session_id) for e in after
    ]
    questions = [event for event in after if event.evaluate]
    assert questions and all(f'"{alias}"' in q.content and entity not in q.content for q in questions)
    # One observed session says what the nickname means; it is the first that names the subject.
    explaining = [event for event in after if not event.evaluate and alias in event.content]
    assert len(explaining) == 1
    first_naming = next(e for e in before if not e.evaluate and entity in e.content)
    assert explaining[0].event_id == first_naming.event_id
    assert explaining[0].content == f'{first_naming.content} The team refers to {entity} as "{alias}".'
    # Every other session, and every gold answer, is untouched.
    changed = {e.event_id for e, f in zip(before, after) if e.content != f.content}
    assert changed == {explaining[0].event_id} | {q.event_id for q in questions}
    assert aliased.evaluator == world.evaluator
    assert alias.replace(" ", "").isalpha(), "a nickname is two plain words, not an identifier"


def test_nicknames_differ_between_worlds_and_repeat_for_one_world() -> None:
    worlds = [load_jsonl(path)[0] for path in sorted(WORLDS.glob("*.jsonl"))]
    aliases = [add_subject_alias(world).hidden_world["subject_alias"]["alias"] for world in worlds]

    assert len(set(aliases)) == len(worlds)
    assert aliases == [add_subject_alias(world).hidden_world["subject_alias"]["alias"] for world in worlds]


def test_a_question_that_does_not_name_the_subject_is_refused() -> None:
    world = load_jsonl(WORLDS / "bitemporal-20261112-03.jsonl")[0]
    entity = subject_of(world)
    events = tuple(
        replace(event, content=event.content.replace(entity, "it")) if event.evaluate else event
        for event in world.public.events
    )
    public = world.public
    anonymous = Scenario(
        PublicScenario(public.scenario_id, public.family, public.seed, public.variant, events,
                       public.max_agent_steps, schema_version=public.schema_version),
        world.evaluator,
        world.hidden_world,
    )

    with pytest.raises(ValueError, match="does not name its subject"):
        add_subject_alias(anonymous)
