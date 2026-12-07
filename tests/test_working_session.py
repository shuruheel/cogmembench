from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from cogmembench.agents import CognitiveAgentTrialExecutor
from cogmembench.agents.cognitive_agent_v2 import conversation_query
from cogmembench.cli import main
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.providers import ProviderResponse
from cogmembench.savedgraph.replay import parse_arm
from cogmembench.scenarios.generators import generate_working_session
from cogmembench.scenarios.generators.working_session import (
    SESSION_ID,
    SWITCH_TURN_KINDS,
    TURN_KINDS,
)
from cogmembench.scenarios.schema import Scenario, load_jsonl
from cogmembench.substrate import (
    COGNITIVE_V2_CONDITIONS,
    DIAGNOSTIC_CONDITIONS,
    ReferenceSubstrateAdapter,
)
from cogmembench.telemetry import EventLog


def world(variant: int = 0, **kwargs: Any) -> Scenario:
    return generate_working_session(7, variants=variant + 1, **kwargs)[variant]


def history_text(scenario: Scenario) -> str:
    return "\n".join(e.content for e in scenario.public.events if e.session_id != SESSION_ID)


class Oracle:
    """Answers every turn with the expected answer; records what it was sent."""

    model_id = "oracle"

    def __init__(self, scenario: Scenario, overrides: dict[str, dict[str, str]] | None = None):
        self.by_text = {
            e.content: (overrides or {}).get(
                e.checkpoint_id, scenario.evaluator.expected_answers[e.checkpoint_id]
            )
            for e in scenario.public.events
            if e.evaluate
        }
        self.requests: list[list[dict[str, Any]]] = []

    def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
        self.requests.append([dict(m) for m in messages])
        return ProviderResponse(content=json.dumps(self.by_text[messages[-1]["content"]]),
                                model=self.model_id)


def run(scenario: Scenario, provider: Any, tmp_path: Path, condition: str = "automatic-passive",
        **kwargs: Any) -> dict[str, Any]:
    conditions = {**COGNITIVE_V2_CONDITIONS, **DIAGNOSTIC_CONDITIONS}
    cell = conditions[condition]
    return CognitiveAgentTrialExecutor(
        provider, cell, EventLog(tmp_path / "trace.jsonl"),
        adapter=ReferenceSubstrateAdapter() if cell.persistent else None,
        observation_turns="silent", **kwargs,
    ).run(scenario)


def test_a_world_is_one_long_session_over_single_event_history() -> None:
    scenario = world()
    events = scenario.public.events
    session = [e for e in events if e.session_id == SESSION_ID]
    history = [e for e in events if e.session_id != SESSION_ID]
    assert len({e.session_id for e in history}) == len(history)
    assert [e.checkpoint_id for e in session if e.evaluate] == list(TURN_KINDS)
    assert sum(not e.evaluate for e in session) == 1  # the in-session correction
    assert events.index(session[0]) == len(history)  # the session comes last, unbroken
    assert scenario.public.family == "working_session"
    assert set(scenario.hidden_world["checkpoint_read_budgets"]) == set(TURN_KINDS)
    # Deterministic, and different across variants.
    assert world().public_hash() == scenario.public_hash()
    assert world(1).public_hash() != scenario.public_hash()


@pytest.mark.parametrize("variant", range(6))
def test_every_answer_is_in_the_record_and_only_the_first_turn_names_the_subject(
    variant: int,
) -> None:
    scenario = world(variant)
    hidden = scenario.hidden_world
    record = history_text(scenario)
    turns = {e.checkpoint_id: e.content for e in scenario.public.events if e.evaluate}
    for turn, values in hidden["turn_evidence"].items():
        for value in values:
            assert value in record, (turn, value)
    # Later turns never name the subject, the dependency or the sibling.
    for turn, text in turns.items():
        if turn == "t01":
            assert hidden["subject"] in text
            continue
        for name in (hidden["subject"], hidden["dependency"], hidden["sibling"]):
            assert name not in text, (turn, name)
    # The dependency has no recorded outcome; every other service has one.
    assert f"Outcome of the incident on service {hidden['dependency']}" not in record
    assert record.count("Outcome of the incident on service") == hidden["services"] - 1
    # The corrected owner appears nowhere in the history: only the session states it.
    corrected = scenario.evaluator.expected_answers["t08"]["action_owner"]
    assert corrected not in record
    # Exactly one service has both the dependency's owner and the dependency.
    owner = scenario.evaluator.expected_answers["t04"]["dependency_owner"]
    owned = {line.split()[3] for line in record.splitlines()
             if line.endswith(f"owned by {owner}.") and line.startswith("Ownership change")}
    dependent = {line.split()[1] for line in record.splitlines()
                 if line.endswith(f"depends on service {hidden['dependency']}.")}
    assert owned & dependent == {hidden["sibling"]}
    assert len(owned) == 2 and len(dependent) == 3


def test_expected_answers_score_one_and_the_kinds_are_reported(tmp_path: Path) -> None:
    scenario = world()
    trial = run(scenario, Oracle(scenario), tmp_path)
    metrics = evaluate_outcome_v2(trial, scenario)["metrics"]
    assert metrics["answer_accuracy"] == 1.0 and metrics["answer_accuracy_strict"] == 1.0
    assert metrics["session_turns_scored"] == 9
    for name in ("anchor_accuracy", "followup_accuracy", "hop_accuracy", "unanswerable_accuracy",
                 "return_after_correction_accuracy", "two_cue_accuracy", "history_accuracy"):
        assert metrics[name] == 1.0, name
    assert metrics["stale_value_use_rate"] == 0.0
    # Recorded per turn by the executor, not assumed.
    assert all(record["model_calls"] == 1 for record in trial["retrievals"].values())
    assert metrics["model_calls_per_turn"] == 1.0
    # A cell with a memory records what each turn's predecessor was given; the first turn of
    # the session has no predecessor.
    turns = list(trial["retrievals"])
    assert "anticipated_context" not in trial["retrievals"][turns[0]]
    for before, turn in itertools.pairwise(turns):
        assert trial["retrievals"][turn]["anticipated_context"] == (
            trial["retrievals"][before]["context"]
        )
    assert 0.0 <= metrics["anticipation_rate"] <= 1.0
    stateless = run(scenario, Oracle(scenario), tmp_path / "stateless", condition="stateless")
    assert not any("anticipated_context" in r for r in stateless["retrievals"].values())
    assert evaluate_outcome_v2(stateless, scenario)["metrics"]["anticipation_rate"] is None
    # A trial that records no per-turn count reports none.
    for record in trial["retrievals"].values():
        del record["model_calls"]
    assert evaluate_outcome_v2(trial, scenario)["metrics"]["model_calls_per_turn"] is None


def test_a_hedged_answer_is_wrong(tmp_path: Path) -> None:
    scenario = world()
    hidden = scenario.hidden_world
    expected = scenario.evaluator.expected_answers
    decoy = hidden["turn_competitors"]["t09"]["sibling_service"][0]
    current_pool = hidden["turn_competitors"]["t10"]["previous_pool_size"][0]
    other_outcome = hidden["turn_competitors"]["t06"]["dependency_outcome"][0]
    old_owner = hidden["turn_competitors"]["t01"]["owner"][0]
    overrides = {
        "t01": {"owner": f"{expected['t01']['owner']} (previously {old_owner})",
                "pool_size": expected["t01"]["pool_size"]},
        "t06": {"dependency_outcome": f"unknown; {other_outcome}"},
        "t09": {"sibling_service": f"{expected['t09']['sibling_service']}, {decoy}"},
        "t10": {"previous_pool_size":
                f"{expected['t10']['previous_pool_size']}, current {current_pool}"},
    }
    trial = run(scenario, Oracle(scenario, overrides), tmp_path)
    metrics = evaluate_outcome_v2(trial, scenario)["metrics"]
    assert metrics["two_cue_accuracy"] == 0.0
    assert metrics["history_accuracy"] == 0.0
    assert metrics["unanswerable_accuracy"] == 0.0
    assert metrics["anchor_accuracy"] == 0.5


def test_stale_and_wrong_subject_answers_are_counted(tmp_path: Path) -> None:
    scenario = world()
    hidden = scenario.hidden_world
    overrides = {
        # the owner before the recorded change
        "t01": {"owner": hidden["turn_obsolete"]["t01"][0],
                "pool_size": scenario.evaluator.expected_answers["t01"]["pool_size"]},
        # an outcome that belongs to another service
        "t06": {"dependency_outcome": hidden["turn_obsolete"]["t06"][0]},
        # the owner before the in-session correction
        "t08": {"action_owner": hidden["turn_obsolete"]["t08"][1],
                "action": scenario.evaluator.expected_answers["t08"]["action"]},
    }
    trial = run(scenario, Oracle(scenario, overrides), tmp_path)
    result = evaluate_outcome_v2(trial, scenario)
    metrics = result["metrics"]
    assert metrics["unanswerable_accuracy"] == 0.0
    assert metrics["anchor_accuracy"] == 0.5 and metrics["return_after_correction_accuracy"] == 0.5
    # Six turns have values that would be stale or foreign; three of them were used.
    assert metrics["stale_value_use_rate"] == pytest.approx(3 / 6)
    assert result["turns"]["t06"]["stale_values_used"] == [hidden["turn_obsolete"]["t06"][0]]
    assert 0.0 < metrics["answer_accuracy"] < 1.0


def test_the_agent_sees_the_sessions_own_turns_and_nothing_of_the_history(tmp_path: Path) -> None:
    scenario = world()
    provider = Oracle(scenario)
    run(scenario, provider, tmp_path, condition="stateless")
    turns = [e for e in scenario.public.events if e.session_id == SESSION_ID]
    last = provider.requests[-1]
    conversation = [m for m in last if m["role"] in {"user", "assistant"}]
    # Nine earlier session events (eight scored, one correction), eight answers, the question.
    assert [m["content"] for m in conversation if m["role"] == "user"] == [e.content for e in turns]
    assert sum(m["role"] == "assistant" for m in conversation) == 8
    # The first turn of the session carries no earlier turn.
    first = provider.requests[0]
    assert [m["role"] for m in first] == ["system", "user"]


def test_memory_holds_the_history_and_never_the_session(tmp_path: Path) -> None:
    scenario = world()
    session_texts = {e.content for e in scenario.public.events if e.session_id == SESSION_ID}
    provider = Oracle(scenario)
    trial = run(scenario, provider, tmp_path)
    stored = {row["content"] for row in trial["snapshot"]["artifacts"]}
    answers = set(trial["answers"].values())
    # Neither the session's turns, nor the correction, nor the agent's answers were captured.
    assert not stored & session_texts and not stored & answers
    assert len(stored) == sum(e.session_id != SESSION_ID for e in scenario.public.events)
    for record in trial["retrievals"].values():
        assert all(row["content"] not in session_texts for row in record["items"])
    # In every request the retrieved context sits right before the turn it is for.
    last = provider.requests[-1]
    assert last[-2]["role"] == "system"
    assert last[-2]["content"].startswith("Retrieved cognitive context:")
    assert [m["role"] for m in last[1:-2]] == ["user", "assistant"] * 6 + ["user"] + [
        "user", "assistant"] * 2


def test_the_transcript_budget_bounds_history_and_not_the_session(tmp_path: Path) -> None:
    scenario = world()
    session_texts = [e.content for e in scenario.public.events if e.session_id == SESSION_ID]
    provider = Oracle(scenario)
    trial = run(scenario, provider, tmp_path, condition="transcript")
    history_counts = []
    for request in provider.requests:
        users = [m["content"] for m in request if m["role"] == "user"]
        history_counts.append(sum(text not in session_texts for text in users))
    # The same share of history is replayed on every turn: the session does not eat it.
    assert len(set(history_counts)) == 1 and history_counts[0] > 0
    for record in trial["retrievals"].values():
        assert 0 < record["historical_context_tokens"] <= 400
        assert not any(text in record["historical_context"] for text in session_texts)
    metrics = evaluate_outcome_v2(trial, scenario)["metrics"]
    assert 0 < metrics["read_tokens_per_turn"] <= 400
    assert metrics["evidence_in_context_rate"] is not None


def test_other_families_get_no_session_history(tmp_path: Path) -> None:
    from cogmembench.scenarios.generators import generate_bitemporal_belief_revision

    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]

    class Echo:
        model_id = "echo"

        def __init__(self) -> None:
            self.requests: list[list[dict[str, Any]]] = []

        def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
            self.requests.append(messages)
            return ProviderResponse(content="{}", model=self.model_id)

    provider = Echo()
    trial = run(scenario, provider, tmp_path)
    assert all(sum(m["role"] == "user" for m in request) == 1 for request in provider.requests)
    # Unchanged for other families: context before the question, the query is the turn's
    # text, the scored turn is captured, and no per-turn call count is added.
    assert all([m["role"] for m in request][-2:] in (["system", "user"],)
               for request in provider.requests)
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text().splitlines()]
    questions = {e.checkpoint_id: e.content for e in scenario.public.events if e.evaluate}
    for row in rows:
        if row["event_type"] == "cognitive_retrieval":
            assert row["payload"]["query"] == questions[row["payload"]["checkpoint_id"]]
    stored = {row["content"] for row in trial["snapshot"]["artifacts"]}
    assert set(questions.values()) <= stored
    assert all("model_calls" not in record for record in trial["retrievals"].values())


def test_a_query_window_puts_earlier_turns_in_front_of_the_passive_search(tmp_path: Path) -> None:
    scenario = world()
    turns = [e for e in scenario.public.events if e.session_id == SESSION_ID]

    plain = run(scenario, Oracle(scenario), tmp_path)
    assert "passive_query_window" not in plain
    windowed = run(scenario, Oracle(scenario), tmp_path, passive_query_window=2)
    assert windowed["passive_query_window"] == 2

    def queries(path: Path) -> dict[str, str]:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        return {row["payload"]["checkpoint_id"]: row["payload"]["query"]
                for row in rows if row["event_type"] == "cognitive_retrieval"}

    logged = queries(tmp_path / "trace.jsonl")
    # The trace holds both runs; the windowed one wrote last.
    assert logged["t01"] == turns[0].content
    assert logged["t03"] == "\n".join(e.content for e in turns[:3])
    # The window counts user turns, the correction included.
    assert logged["t08"].split("\n")[0].startswith("What was the outcome")
    assert "Correction, for the record" in logged["t08"]
    with pytest.raises(ValueError, match="non-negative integer"):
        run(scenario, Oracle(scenario), tmp_path, passive_query_window=-1)


def test_the_read_agent_cell_runs_a_working_session(tmp_path: Path) -> None:
    scenario = world()
    trial = run(scenario, Oracle(scenario), tmp_path, condition="automatic-active")
    metrics = evaluate_outcome_v2(trial, scenario)["metrics"]
    assert metrics["answer_accuracy"] == 1.0
    assert metrics["model_calls_per_turn"] == 1.0  # the oracle never reads
    assert metrics["read_tokens_per_turn"] == 0.0
    assert all(record["budget_tokens"] == 400 for record in trial["retrievals"].values())


def test_a_read_inside_a_session_keeps_the_messages_well_formed(tmp_path: Path) -> None:
    from cogmembench.providers.base import ToolCall

    scenario = world()
    expected = {e.content: scenario.evaluator.expected_answers[e.checkpoint_id]
                for e in scenario.public.events if e.evaluate}

    class Reader:
        """One search per turn with its own words, then the expected answer."""

        model_id = "reader"

        def __init__(self) -> None:
            self.requests: list[dict[str, Any]] = []

        def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
            self.requests.append({"messages": [dict(m) for m in messages], "tools": tools})
            question = next(m["content"] for m in reversed(messages) if m["role"] == "user")
            if tools and messages[-1]["role"] != "tool":
                return ProviderResponse(tool_calls=[
                    ToolCall(f"c{len(self.requests)}", "memory_search",
                             {"query": scenario.hidden_world["subject"], "max_tokens": 400})])
            return ProviderResponse(content=json.dumps(expected[question]), model=self.model_id)

    provider = Reader()
    trial = run(scenario, provider, tmp_path, condition="automatic-active")
    metrics = evaluate_outcome_v2(trial, scenario)["metrics"]
    assert metrics["answer_accuracy"] == 1.0 and metrics["model_calls_per_turn"] == 2.0
    assert 0 < metrics["read_tokens_per_turn"] <= 400
    for request in provider.requests:
        messages = request["messages"]
        for index, message in enumerate(messages):
            # Earlier turns carry only the final answers: no tool call is left without its
            # result, and no tool message without its call.
            if message["role"] == "tool":
                assert messages[index - 1]["role"] == "assistant"
                assert messages[index - 1]["tool_calls"][0]["id"] == message["tool_call_id"]
            if message.get("tool_calls"):
                assert messages[index + 1]["role"] == "tool"
        if request["tools"] is None:
            assert not any(m["role"] == "tool" or m.get("tool_calls") for m in messages)


def test_anticipation_is_scored_from_the_second_turn_when_a_trial_records_it(
    tmp_path: Path,
) -> None:
    scenario = world()
    trial = run(scenario, Oracle(scenario), tmp_path)
    needed = scenario.hidden_world["turn_evidence"]
    for turn, record in trial["retrievals"].items():
        record["anticipated_context"] = " ".join(needed["t02"]) if turn in {"t01", "t02"} else ""
    result = evaluate_outcome_v2(trial, scenario)
    # t01 is never counted; t02 was fully anticipated; the six later turns with evidence not.
    assert "anticipated" not in result["turns"]["t01"]
    assert result["turns"]["t02"]["anticipated"] == 1.0
    assert result["metrics"]["anticipation_rate"] == pytest.approx(1 / 7)


def test_generate_writes_the_family_only_when_named(tmp_path: Path, capsys) -> None:
    named = tmp_path / "ws.jsonl"
    main(["generate", "--scale", "smoke", "--generator-version", "cognitive-v2",
          "--family", "working_session", "--v2-variants", "2", "--output", str(named),
          "--working-session-services", "12", "--turn-read-budget", "300"])
    worlds = load_jsonl(named)
    assert [w.public.family for w in worlds] == ["working_session"] * 2
    assert worlds[0].hidden_world["services"] == 12
    assert set(worlds[0].hidden_world["checkpoint_read_budgets"].values()) == {300}
    assert not worlds[0].evaluator.obsolete_values
    everything = tmp_path / "all.jsonl"
    main(["generate", "--scale", "smoke", "--generator-version", "cognitive-v2",
          "--v2-variants", "1", "--output", str(everything)])
    assert "working_session" not in {w.public.family for w in load_jsonl(everything)}
    capsys.readouterr()


def test_replay_arms_accept_a_query_window_for_the_passive_cell_only() -> None:
    assert parse_arm('window={"passive_query_window": 3}').executor == {"passive_query_window": 3}
    with pytest.raises(ValueError, match="needs condition automatic-passive"):
        parse_arm('bad={"condition": "automatic-active", "passive_query_window": 3}')
    with pytest.raises(ValueError, match="non-negative integer"):
        parse_arm('bad={"passive_query_window": -1}')


# ── The switch script and the conversation query ─────────────────────────────────────────


def switch_world(variant: int = 0, **kwargs: Any) -> Scenario:
    return generate_working_session(7, variants=variant + 1, script="switch", **kwargs)[variant]


def test_the_switch_script_asks_other_turns_of_the_same_history() -> None:
    for variant in range(3):
        session, switch = world(variant), switch_world(variant)
        assert history_text(switch) == history_text(session)
        history = [e for e in session.public.events if e.session_id != SESSION_ID]
        assert [e for e in switch.public.events if e.session_id != SESSION_ID] == history
        assert switch.public.scenario_id == f"working-session-switch-7-{variant:02d}"
        assert switch.hidden_world["script"] == "switch"
        assert switch.hidden_world["turn_kinds"] == SWITCH_TURN_KINDS
        a, b, c = switch.hidden_world["subjects"]
        assert len({a, b, c}) == 3 and a == session.hidden_world["subject"]
        # Nothing but the session links the first subject and the second.
        assert b not in {session.hidden_world["dependency"], session.hidden_world["sibling"]}
        turns = {e.checkpoint_id: e.content for e in switch.public.events if e.evaluate}
        assert list(turns) == list(SWITCH_TURN_KINDS)
        # A turn names a service exactly when it changes the subject (or opens the session).
        names = {"t01": a, "t03": b, "t06": a, "t08": c}
        services = {text.split()[1] for text in history_text(switch).splitlines()
                    if text.startswith("Service ")}
        for turn, text in turns.items():
            named = {service for service in services if service in text}
            assert named == ({names[turn]} if turn in names else set()), turn
        # The values a turn needs are in the record, under the turn's own subject.
        record = history_text(switch)
        subject_of = {"t01": a, "t02": a, "t03": b, "t04": b, "t05": b, "t06": a, "t07": a,
                      "t08": c, "t09": c}
        for turn, values in switch.hidden_world["turn_evidence"].items():
            for value in values:
                assert any(value in line and subject_of[turn] in line
                           for line in record.splitlines()), (turn, value)
        # What an answer must not state is never the right answer.
        for turn, fields in switch.hidden_world["turn_competitors"].items():
            for field, rivals in fields.items():
                assert switch.evaluator.expected_answers[turn][field] not in rivals


def test_the_switch_script_scores_by_kind_and_refuses_what_it_cannot_do(tmp_path: Path) -> None:
    scenario = switch_world()
    trial = run(scenario, Oracle(scenario), tmp_path)
    metrics = evaluate_outcome_v2(trial, scenario)["metrics"]
    assert metrics["answer_accuracy"] == 1.0 and metrics["session_turns_scored"] == 9
    for name in ("anchor_accuracy", "followup_accuracy", "switch_accuracy",
                 "after_switch_accuracy", "return_accuracy", "after_return_accuracy",
                 "subject_change_accuracy", "after_change_accuracy"):
        assert metrics[name] == 1.0, name
    assert metrics["hop_accuracy"] is None and metrics["stale_value_use_rate"] == 0.0
    # Answering a follow-up about the subject the session has left is wrong, and counted.
    stale = dict(scenario.evaluator.expected_answers)
    left = scenario.hidden_world["turn_competitors"]["t04"]["cause"][0]
    wrong = run(scenario, Oracle(scenario, {"t04": {"cause": left}}), tmp_path / "wrong")
    scored = evaluate_outcome_v2(wrong, scenario)
    assert scored["turns"]["t04"]["accuracy"] == 0.0
    assert scored["turns"]["t04"]["stale_values_used"] == [left]
    assert scored["metrics"]["after_switch_accuracy"] == pytest.approx(2 / 3)
    assert scored["metrics"]["subject_change_accuracy"] == 1.0
    assert stale["t04"]["cause"] != left
    # The session script reports none of the switch kinds.
    plain = evaluate_outcome_v2(run(world(), Oracle(world()), tmp_path / "plain"), world())
    assert plain["metrics"]["switch_accuracy"] is None
    assert plain["metrics"]["subject_change_accuracy"] is None
    with pytest.raises(ValueError, match="at least 7 services"):
        generate_working_session(7, variants=1, script="switch", services=6)
    with pytest.raises(ValueError, match="switch script only"):
        generate_working_session(7, variants=1, long_turns=True)
    with pytest.raises(ValueError, match="script must be one of"):
        generate_working_session(7, variants=1, script="other")


def test_long_turns_pad_only_the_turns_that_name_a_subject() -> None:
    short, long = switch_world(), switch_world(long_turns=True)
    assert history_text(long) == history_text(short)
    assert long.public.scenario_id == "working-session-switch-long-7-00"
    assert long.evaluator.expected_answers == short.evaluator.expected_answers

    def texts(scenario: Scenario) -> dict[str, str]:
        return {e.checkpoint_id: e.content for e in scenario.public.events if e.evaluate}

    for turn, text in texts(long).items():
        before = texts(short)[turn]
        if SWITCH_TURN_KINDS[turn] in {"anchor", "switch", "return"}:
            assert text.startswith(before) and len(text) - len(before) > 300
            assert 450 < len(text) < 620
        else:
            assert text == before and len(text) < 120


def test_the_conversation_query_follows_the_doors_rule() -> None:
    # The cases of mindgraph-tools packages/core/src/core.test.ts, so the two stay alike.
    turns = ["who owns checkout?", "what is its pool size?", "what caused its last incident?"]
    assert conversation_query(turns, 500) == "\n".join(turns)
    assert conversation_query(turns[-1:], 500) == turns[-1]
    long = ["a" * 400, "b" * 400, "the question"]
    query = conversation_query(long, 500)
    assert query == "a" * 86 + "\n" + "b" * 400 + "\nthe question" and len(query) == 500
    assert conversation_query(["a" * 400, "b" * 600, "the question"], 500) == (
        "b" * 487 + "\nthe question"
    )
    # A latest turn at the cap leaves no room and is not displaced.
    assert conversation_query(["earlier", "q" * 900], 500) == "q" * 500
    assert conversation_query(["earlier", "   "], 500) == ""
    assert conversation_query(["one", "  ", "three"], 500) == "one\nthree"
    assert conversation_query([], 500) == ""


class Recording(ReferenceSubstrateAdapter):
    """Records each read's query; says it can fuse a second search when told to."""

    def __init__(self, fuses: bool) -> None:
        super().__init__()
        self.supports_also_search = fuses
        self.reads: list[tuple[str, str | None]] = []

    def retrieve(self, query, budget, logical_time, valid_at=None, known_at=None,
                 also_search=None):
        self.reads.append((query, also_search))
        return super().retrieve(query, budget, logical_time, valid_at=valid_at, known_at=known_at)


def read_queries(scenario: Scenario, tmp_path: Path, fuses: bool = True, **kwargs: Any):
    adapter = Recording(fuses)
    CognitiveAgentTrialExecutor(
        Oracle(scenario), COGNITIVE_V2_CONDITIONS["automatic-passive"],
        EventLog(tmp_path / "trace.jsonl"), adapter=adapter, observation_turns="silent", **kwargs,
    ).run(scenario)
    return adapter.reads


def test_the_query_arms_send_what_a_door_would_send(tmp_path: Path) -> None:
    scenario = switch_world(long_turns=True)
    turns = [e.content for e in scenario.public.events if e.evaluate]
    latest_only = read_queries(scenario, tmp_path / "l", passive_query_cap=500)
    assert [query for query, _ in latest_only] == [text.strip()[:500] for text in turns]
    assert all(also is None for _, also in latest_only)

    window = read_queries(scenario, tmp_path / "w", passive_query_window=3, passive_query_cap=500)
    for index, (query, also) in enumerate(window):
        assert also is None and len(query) <= 500
        # The latest turn is whole (up to the cap) and last.
        assert query.endswith(turns[index].strip()[:500])
        assert query == conversation_query(turns[max(0, index - 3): index + 1], 500)
    # After a long turn that names a subject, a short follow-up still carries that name.
    assert scenario.hidden_world["subjects"][1] in window[3][0]

    merged = read_queries(scenario, tmp_path / "m", passive_query_window=3,
                          passive_query_cap=500, passive_query_merge=True)
    assert [query for query, _ in merged] == [query for query, _ in latest_only]
    assert [also for _, also in merged] == [query for query, _ in window]

    with pytest.raises(ValueError, match="fuse a second search"):
        read_queries(scenario, tmp_path / "n", fuses=False, passive_query_window=3,
                     passive_query_merge=True)
    with pytest.raises(ValueError, match="needs a passive_query_window"):
        read_queries(scenario, tmp_path / "o", passive_query_merge=True)
    # Without a cap the window arm is what it was before these settings existed.
    plain = read_queries(scenario, tmp_path / "p", passive_query_window=3)
    assert plain[1][0] == "\n".join(turns[:2])


def test_an_arm_names_the_query_settings() -> None:
    arm = parse_arm('b4={"passive_query_window": 3, "passive_query_cap": 500, '
                    '"passive_query_merge": true, "graph_expansion_limit": 9}')
    assert arm.executor == {"passive_query_window": 3, "passive_query_cap": 500,
                            "passive_query_merge": True}
    assert arm.settings == {"graph_expansion_limit": 9}
    for bad in ('x={"passive_query_merge": true}', 'x={"passive_query_cap": -1}',
                'x={"passive_query_merge": "yes", "passive_query_window": 3}',
                'x={"passive_query_cap": 500, "condition": "automatic-active"}'):
        with pytest.raises(ValueError):
            parse_arm(bad)


def test_the_cli_generates_the_switch_script(tmp_path: Path) -> None:
    out = tmp_path / "switch.jsonl"
    assert main(["generate", "--generator-version", "cognitive-v2", "--family",
                 "working_session", "--seed", "7", "--generator-seeds", "7", "--v2-variants", "2",
                 "--working-session-script", "switch", "--working-session-long-turns",
                 "--output", str(out)]) == 0
    rows = load_jsonl(out)
    assert [row.public.scenario_id for row in rows] == [
        "working-session-switch-long-7-00", "working-session-switch-long-7-01"]
