from __future__ import annotations

import json
from pathlib import Path

from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.equivalence import _stated, states_value
from cogmembench.evaluators.judged import EquivalenceJudge, validate
from cogmembench.providers.base import ProviderResponse
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
    generate_recursive_investigation,
)

PAIRS = Path(__file__).parent / "fixtures" / "judge_pairs.jsonl"
GOLD = "restart deadlocked queue consumer consumer-62"


class Recording:
    """A judge that says yes and remembers what it was asked."""

    def __init__(self, verdict: bool = True):
        self.verdict = verdict
        self.asked: list[tuple] = []

    def __call__(self, field, expected, actual, rivals) -> bool:
        self.asked.append((field, expected, actual, rivals))
        return self.verdict


def test_the_judge_is_asked_about_wording_and_its_verdict_decides() -> None:
    yes, no = Recording(True), Recording(False)

    assert not states_value("restart of consumer-62", GOLD)
    assert states_value("restart of consumer-62", GOLD, field="remediation", judge=yes)
    assert not states_value("restart of consumer-62", GOLD, field="remediation", judge=no)
    assert yes.asked == [("remediation", GOLD, "restart of consumer-62", ())]


def test_the_judge_is_never_asked_to_overturn_a_guard() -> None:
    judge = Recording(True)
    rivals = (GOLD, "promote healthy search replica for shard 9")
    for answer, why in [
        ("unknown", "abstention"),
        ("", "empty"),
        ("not " + GOLD, "negation"),
        ("restart consumer-62 or promote a replica", "alternatives"),
        ("promote healthy search replica for shard 9 after a restart", "states a rival"),
        ("restart of consumer-62 " + "and more detail " * 30, "long enough to be pasted context"),
    ]:
        assert not states_value(answer, GOLD, rivals, field="remediation", judge=judge), why
    assert not states_value("yes", True, judge=judge), "non-string gold keeps the strict rule"
    assert judge.asked == []


def test_an_answer_the_rule_already_accepts_costs_no_call() -> None:
    judge = Recording(False)

    assert states_value(GOLD + " now", GOLD, judge=judge)
    assert judge.asked == []


def _paraphrased(scenario) -> dict[str, str]:
    """Every gold string reworded so the deterministic rule rejects it."""
    return {
        checkpoint: json.dumps(
            {key: f"reworded: {' '.join(reversed(str(value).split()))}" for key, value in gold.items()}
        )
        for checkpoint, gold in scenario.evaluator.expected_answers.items()
    }


def test_judged_accuracy_is_reported_only_with_a_judge_and_beside_the_deterministic_score() -> None:
    for scenario in (
        generate_recursive_investigation(42, variants=1)[0],
        generate_bitemporal_belief_revision(42, variants=1)[0],
    ):
        trial = {"answers": _paraphrased(scenario), "metrics": {}}

        plain = evaluate_outcome_v2(trial, scenario)["metrics"]
        judged = evaluate_outcome_v2(trial, scenario, Recording(True))["metrics"]
        refused = evaluate_outcome_v2(trial, scenario, Recording(False))["metrics"]

        assert "answer_accuracy_judged" not in plain
        assert judged["answer_accuracy"] == plain["answer_accuracy"] < 1.0
        assert judged["answer_accuracy_judged"] > plain["answer_accuracy"]
        assert refused["answer_accuracy_judged"] == plain["answer_accuracy"]


def test_judged_decision_lineage_upgrades_wording_and_keeps_leakage_at_zero() -> None:
    scenario = generate_decision_lineage(42, variants=1)[0]
    world = scenario.hidden_world["incident_world"]
    answer = {
        "evidence": world["root_signal"],
        "constraint": "minimize user impact",
        "decision": "the fix the team picked, in other words",
        "action": "the same fix, carried out",
        "outcome": "service health recovered and the incident resolved",
        "later_evidence_excluded": True,
    }
    trial = {"answers": {"audit": json.dumps(answer)}, "metrics": {}}

    plain = evaluate_outcome_v2(trial, scenario)["metrics"]["answer_accuracy"]
    judged = evaluate_outcome_v2(trial, scenario, Recording(True))["metrics"]
    assert plain == 0.6 and judged["answer_accuracy_judged"] == 1.0

    answer["outcome"] += f" The root cause was {world['root_cause']}."
    leaked = {"answers": {"audit": json.dumps(answer)}, "metrics": {}}
    assert evaluate_outcome_v2(leaked, scenario, Recording(True))["metrics"]["answer_accuracy_judged"] == 0.0


class CountingProvider:
    model_id = "fake-judge"

    def __init__(self, content: str):
        self.content = content
        self.calls = 0

    def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
        self.calls += 1
        assert "Reference value: " + GOLD in messages[-1]["content"]
        return ProviderResponse(content=self.content, cost_usd=0.001)


def test_verdicts_are_cached_in_memory_and_on_disk(tmp_path) -> None:
    cache = tmp_path / "judged" / "verdicts.jsonl"
    provider = CountingProvider('Sure. {"states": true}')
    judge = EquivalenceJudge(provider, cache)

    assert judge("remediation", GOLD, "restart of consumer-62", ())
    assert judge("remediation", GOLD, "restart of consumer-62", ())
    assert (provider.calls, judge.calls, judge.cached) == (1, 1, 1)
    row = json.loads(cache.read_text().strip())
    assert row["states"] is True and row["model"] == "fake-judge" and row["actual"] == "restart of consumer-62"

    reloaded = EquivalenceJudge(CountingProvider("unused"), cache)
    assert reloaded("remediation", GOLD, "restart of consumer-62", ())
    assert reloaded.calls == 0
    # A different answer, field or rival list is a different question.
    assert not EquivalenceJudge(CountingProvider("no json here"), cache)(
        "remediation", GOLD, "restart of consumer-63", ()
    )


def test_anything_but_a_clear_true_is_a_rejection() -> None:
    for content in ("", "true", '{"states": "true"}', '{"states": false}', '{"verdict": true}', "{broken"):
        assert not EquivalenceJudge(CountingProvider(content))("remediation", GOLD, "restart it", ())


def test_the_labelled_pairs_are_ones_the_deterministic_rule_cannot_settle() -> None:
    pairs = [json.loads(line) for line in PAIRS.read_text().splitlines()]

    assert len(pairs) == 20 and sum(pair["states"] for pair in pairs) == 9
    for pair in pairs:
        stated, _ = _stated(pair["actual"], pair["expected"], tuple(pair["rivals"]))
        assert not stated, pair
    # A judge that agrees with every label, and one that accepts everything.
    by_text = {(pair["expected"], pair["actual"]): pair["states"] for pair in pairs}
    assert validate(lambda f, e, a, r: by_text[(e, a)], pairs)["agreed"] == 20
    lenient = validate(lambda f, e, a, r: True, pairs)
    assert (lenient["false_accepts"], lenient["false_rejects"]) == (11, 0)
