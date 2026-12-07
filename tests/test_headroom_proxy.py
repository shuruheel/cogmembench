from __future__ import annotations

import json
import socket
from dataclasses import replace
from pathlib import Path

import pytest

from cogmembench import cli
from cogmembench.agents.cognitive_agent_v2 import CognitiveAgentTrialExecutor
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.equivalence import states_value
from cogmembench.providers.openai_compatible import OpenAICompatibleProvider
from cogmembench.scenarios.schema import load_jsonl
from cogmembench.substrate import ContentSearchAdapter
from cogmembench.substrate.conditions import COGNITIVE_V2_CONDITIONS
from cogmembench.validation import headroom_proxy as proxy
from cogmembench.validation.headroom import MAX_CONTROL

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
NICKNAME = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112-nickname"


def _worlds(directory: Path, prefix: str = "") -> list:
    return [
        scenario
        for path in sorted(directory.glob(f"{prefix}*.jsonl"))
        for scenario in load_jsonl(path)
    ]


@pytest.fixture(scope="module")
def bank_report() -> dict:
    return proxy.headroom_proxy_report(_worlds(BANK))


@pytest.fixture(scope="module")
def nickname_report() -> dict:
    return proxy.headroom_proxy_report(_worlds(NICKNAME))


def _gold_trial(scenario) -> dict:
    """A real passive-control trial whose every answer is the proxy's gold JSON."""
    return CognitiveAgentTrialExecutor(
        proxy._ProxyProvider(scenario, proxy.gold_fields(scenario)),
        COGNITIVE_V2_CONDITIONS["automatic-passive"],
        proxy._NullTrace(),
        adapter=ContentSearchAdapter(),
        observation_turns="silent",
    ).run(scenario)


@pytest.mark.parametrize("scenario", _worlds(BANK), ids=lambda s: s.public.scenario_id)
def test_gold_fields_score_full_marks(scenario) -> None:
    metrics = evaluate_outcome_v2(_gold_trial(scenario), scenario)["metrics"]
    assert metrics["answer_accuracy"] == 1.0


@pytest.mark.parametrize("scenario", _worlds(BANK, "decision"), ids=lambda s: s.public.scenario_id)
def test_decision_fields_are_the_scorer_references(scenario) -> None:
    # Every field answered with unrelated words is put to the judge with its reference.
    seen: dict[str, str] = {}

    def judge(field, expected, actual, rivals):
        seen[field] = expected
        return False

    fields = proxy.gold_fields(scenario)["audit"]
    answer = json.dumps({name: "zebra quartz" for name in fields})
    evaluate_outcome_v2({"answers": {"audit": answer}}, scenario, judge, scoring_version="natural-v2")
    assert seen == fields


def test_containment_uses_natural_v1_tokens() -> None:
    assert proxy.states_in_text("Ops reviewed the Audit Logs today.", "audit log")
    assert proxy.states_in_text("the launch moves to may 7", "May 7")
    assert not proxy.states_in_text("7 May", "May 7")
    spread = "alpha " + "filler " * 30 + "beta"
    assert not proxy.states_in_text(spread, "alpha beta")
    near = "alpha " + "filler " * 5 + "beta"
    assert proxy.states_in_text(near, "alpha beta")
    # A later start is tried when an earlier first token is too far away.
    assert proxy.states_in_text("alpha " + "filler " * 30 + "alpha beta", "alpha beta")
    # Phrase variants count, as the scorer's equivalences do.
    assert proxy.states_in_text("we will recycle consumer-62", "restart consumer-62")


def test_outcome_alternative_matches_the_scorer() -> None:
    family, gold = "decision_lineage", "Incident resolved and service health recovered"
    stated = "service health recovered and the incident fixed"
    assert proxy.states_in_text(stated, gold, family=family, field="outcome")
    assert not proxy.states_in_text("the incident resolved", gold, family=family, field="outcome")
    # The alternative is the decision-lineage outcome rule only.
    assert not proxy.states_in_text(stated, gold, family=family, field="evidence")
    scenario = _worlds(BANK, "decision")[0]
    for text, credited in ((stated, True), ("the incident resolved", False)):
        answer = json.dumps({"outcome": text})
        checks = evaluate_outcome_v2({"answers": {"audit": answer}}, scenario)["checks"]
        assert checks["outcome"] is credited


def test_decision_accepts_the_bare_remediation() -> None:
    scenario = _worlds(BANK, "decision")[0]
    remediation = scenario.hidden_world["incident_world"]["correct_remediation"]
    alternatives = proxy._alternatives(scenario)["audit"]["decision"]
    gold = proxy.gold_fields(scenario)["audit"]["decision"]
    assert proxy.states_in_text(
        f"we chose to {remediation}",
        gold,
        family="decision_lineage",
        field="decision",
        alternatives=alternatives,
    )
    answer = json.dumps({"decision": f"we chose to {remediation}"})
    assert evaluate_outcome_v2({"answers": {"audit": answer}}, scenario)["checks"]["decision"]


def test_proxy_runs_the_control_code_path(monkeypatch) -> None:
    calls: list[tuple[str, int, int, int | None]] = []
    original = ContentSearchAdapter.retrieve

    def spy(self, query, budget, logical_time, valid_at=None, known_at=None):
        calls.append((query, logical_time, budget.max_items, budget.max_context_tokens))
        return original(self, query, budget, logical_time, valid_at, known_at)

    monkeypatch.setattr(ContentSearchAdapter, "retrieve", spy)
    scenario = _worlds(BANK, "recursive")[0]
    proxy.checkpoint_containment(scenario)
    questions = [event for event in scenario.public.events if event.evaluate]
    reuse_budget = int(scenario.hidden_world["rederivability_control"]["read_budget_tokens"])
    assert reuse_budget < 1200
    assert calls == [
        (
            event.content,
            event.report_time or 0,
            8,
            reuse_budget if event.checkpoint_id in {"reuse", "reuse_repaired"} else 1200,
        )
        for event in questions
    ]


def test_proxy_never_calls_a_model(monkeypatch) -> None:
    def refuse(*args, **kwargs):
        raise AssertionError("the proxy must not call a model or open a connection")

    monkeypatch.setattr(OpenAICompatibleProvider, "complete", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    for scenario in _worlds(BANK)[::3]:
        assert proxy.checkpoint_containment(scenario)


def test_prior_answers_none_lowers_recursive_reuse() -> None:
    worlds = _worlds(BANK, "recursive")
    gold = proxy.headroom_proxy_report(worlds, prior_answers="gold")
    none = proxy.headroom_proxy_report(worlds, prior_answers="none")
    family = "recursive_investigation"
    assert gold["settings"]["prior_answers"] == "gold"
    assert none["settings"]["prior_answers"] == "none"
    assert (
        none["families"][family]["by_checkpoint"]["reuse"]["control"]
        < gold["families"][family]["by_checkpoint"]["reuse"]["control"]
    )
    with pytest.raises(ValueError, match="prior answers"):
        proxy.checkpoint_containment(worlds[0], prior_answers="model")


# Pinned from the first implementation run, 2026-11-17 (k = 8, 1,200 tokens, gold prior answers):
# (control containment, control given transcript, screen).
PINNED = {
    "bank": {
        "bitemporal_belief_revision": (1.0, 1.0, "likely fails on the control"),
        "decision_lineage": (0.67, 0.67, "likely fails on the control"),
        "recursive_investigation": (0.77, 0.77, "likely fails on the control"),
    },
    "nickname": {
        "bitemporal_belief_revision": (0.67, 0.67, "likely fails on the control"),
        "decision_lineage": (0.27, 0.27, "worth measuring"),
        "recursive_investigation": (0.77, 0.77, "likely fails on the control"),
    },
}


def test_proxy_on_committed_worlds(bank_report, nickname_report) -> None:
    for name, report in (("bank", bank_report), ("nickname", nickname_report)):
        for family, (control, given, screen) in PINNED[name].items():
            row = report["families"][family]
            assert row["worlds"] == 3
            assert round(row["control_containment"], 2) == control, (name, family)
            assert round(row["control_given_transcript"], 2) == given, (name, family)
            assert row["screen"] == screen, (name, family)
    bank_lineage = bank_report["families"]["decision_lineage"]["control_given_transcript"]
    nickname_lineage = nickname_report["families"]["decision_lineage"]["control_given_transcript"]
    assert nickname_lineage <= MAX_CONTROL < bank_lineage


def test_transcript_states_every_stated_field(bank_report, nickname_report) -> None:
    for report in (bank_report, nickname_report):
        for row in report["families"].values():
            assert row["transcript_containment"] == 1.0
        for row in report["checkpoints"]:
            assert row["transcript_messages"] > 0
            assert row["control_items"] <= 8
            assert row["control_context_tokens"] <= row["budget_tokens"]


def test_inferred_fields_are_reported_but_not_counted(bank_report) -> None:
    bitemporal = bank_report["families"]["bitemporal_belief_revision"]
    # knowledge_state at current and historical, three worlds.
    assert bitemporal["inferred_fields"] == 6
    assert "knowledge_state" not in bitemporal["by_field"]
    cells = [
        cell
        for row in bank_report["checkpoints"]
        for name, cell in row["fields"].items()
        if name in {"knowledge_state", "basis"}
    ]
    assert cells and all(cell["inferred"] for cell in cells)


def test_aggregate_cases_are_one_field_per_id_and_count_is_inferred() -> None:
    scenario = _worlds(BANK, "recursive")[0]
    answers = dict(scenario.evaluator.expected_answers)
    answers["aggregate"] = {"cases": ["case-a", "case-b"], "count": "2"}
    widened = replace(scenario, evaluator=replace(scenario.evaluator, expected_answers=answers))
    fields = proxy.gold_fields(widened)["aggregate"]
    assert fields == {"cases:case-a": "case-a", "cases:case-b": "case-b", "count": "2"}
    assert "count" in proxy.INFERRED_FIELDS


def test_competitor_only_marks_a_superseded_value() -> None:
    scenario = _worlds(NICKNAME, "bitemporal")[0]
    rows = proxy.checkpoint_containment(scenario)
    for row in rows:
        for cell in row["fields"].values():
            assert not (cell["control"] and cell["control_competitor"])
    competitors = proxy._competitors(scenario)
    assert len(competitors["value"]) == 2


def test_proxy_is_labelled(bank_report) -> None:
    assert bank_report["kind"] == proxy.PROXY_KIND == "headroom-proxy"
    assert "Not a headroom result" in bank_report["label"]
    assert bank_report["settings"]["adapter"] == "bm25-content"
    assert bank_report["screen_line"]["max_control"] == MAX_CONTROL
    assert {row["scenario_id"] for row in bank_report["worlds"]} == {
        s.public.scenario_id for s in _worlds(BANK)
    }
    markdown = proxy.render_headroom_proxy_markdown(bank_report)
    assert markdown.startswith("# Offline headroom proxy — not a headroom result")
    assert "| decision_lineage |" in markdown
    with pytest.raises(ValueError, match="not a headroom proxy"):
        proxy.render_headroom_proxy_markdown({"kind": "headroom-gate"})


def test_proxy_cli_writes_json_and_markdown(tmp_path, capsys) -> None:
    prefix = tmp_path / "out" / "proxy"
    code = cli.main(
        [
            "headroom-proxy",
            "--scenarios",
            str(BANK / "decision-lineage-20261112-00.jsonl"),
            "--scenarios",
            str(NICKNAME),
            "--output",
            str(prefix),
            "--prior-answers",
            "none",
        ]
    )
    assert code == 0
    report = json.loads((tmp_path / "out" / "proxy.json").read_text())
    assert report["kind"] == "headroom-proxy"
    assert report["settings"]["prior_answers"] == "none"
    assert len(report["worlds"]) == 10
    assert (tmp_path / "out" / "proxy.md").read_text().startswith("# Offline headroom proxy")
    assert "not a headroom result" in capsys.readouterr().out


def test_states_value_and_proxy_agree_on_a_plain_sentence() -> None:
    # The same words credited in an answer are stated in evidence.
    gold = "queue consumer deadlock in consumer-25"
    sentence = "root cause: queue consumer deadlock in consumer-25 after the deploy"
    assert states_value(sentence, gold)
    assert proxy.states_in_text(sentence, gold)
