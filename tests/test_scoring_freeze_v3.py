"""natural-v3: the judge compares a decision-lineage ``decision`` with the remediation alone."""

from __future__ import annotations

import json
from pathlib import Path

from cogmembench.environments import IncidentWorld
from cogmembench.evaluators import freeze
from cogmembench.evaluators.freeze import committed_scores
from cogmembench.evaluators.judge_ledger import LedgerJudge
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION, evaluate_outcome_v2
from cogmembench.scenarios.generators import generate_decision_lineage

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN_V2 = FIXTURES / "scoring-natural-v2-golden.json"
GOLDEN_V3 = FIXTURES / "scoring-natural-v3-golden.json"


def test_the_committed_runs_score_exactly_as_pinned_under_natural_v3() -> None:
    golden = json.loads(GOLDEN_V3.read_text())
    assert golden["scoring_version"] == "natural-v3"
    scores = committed_scores("natural-v3")
    assert len(scores) == 54
    changed = [(now, then) for now, then in zip(scores, golden["trials"]) if now != then]
    assert not changed, (
        f"a natural-v3 score moved; regenerate only with a new version: {changed[:3]}"
    )


def test_natural_v3_moves_no_deterministic_score_and_guesses_no_verdict() -> None:
    v2 = json.loads(GOLDEN_V2.read_text())["trials"]
    v3 = json.loads(GOLDEN_V3.read_text())["trials"]
    assert [row["answer_accuracy"] for row in v2] == [row["answer_accuracy"] for row in v3]
    moved = [(old, new) for old, new in zip(v2, v3) if old != new]
    # Five MindGraph decision-lineage trials ask the judge about `decision` against the new
    # reference; nobody recorded those verdicts, so their judged score is withheld.
    assert len(moved) == 5
    for old, new in moved:
        assert new["answer_accuracy_judged"] is None
        assert [item["field"] for item in new["unjudged"]] == ["decision"]
        assert old["world"].startswith("decision-lineage-") and old["arm"] == "automatic-passive"


def test_the_freeze_command_writes_natural_v3(tmp_path: Path) -> None:
    target = tmp_path / "golden.json"
    assert freeze.main(["--scoring-version", "natural-v3", "--write", str(target)]) == 0
    assert target.read_text() == GOLDEN_V3.read_text()


def _decision(version: str, decision: str) -> tuple[list, dict]:
    """The judge's `decision` requests and the result, for an answer right in every other field."""
    world = generate_decision_lineage(20261206, variants=1, explicit_subjects=True)[0]
    incident = IncidentWorld.from_dict(world.hidden_world["incident_world"])
    answer = {
        "evidence": incident.root_signal,
        "constraint": "minimize user impact",
        "decision": decision,
        "action": f"{incident.correct_remediation} on {incident.root_service}",
        "outcome": world.evaluator.expected_answer["outcome"],
        "later_evidence_excluded": True,
        "confidence": 0.9,
    }
    judge = LedgerJudge({}, assume=False)
    trial = {"answers": {"audit": json.dumps(answer)}, "metrics": {}}
    result = evaluate_outcome_v2(trial, world, judge, scoring_version=version)
    return [request for request in judge.requests if request.field == "decision"], result


def _incident() -> tuple[IncidentWorld, str]:
    world = generate_decision_lineage(20261206, variants=1, explicit_subjects=True)[0]
    return IncidentWorld.from_dict(
        world.hidden_world["incident_world"]
    ), world.evaluator.expected_answer["decision"]


def test_natural_v3_judges_the_decision_against_the_remediation_alone() -> None:
    incident, expected = _incident()
    # The identifier moved to the front: no rule accepts it, so both versions ask the judge.
    words = incident.correct_remediation.split()
    reordered = f"{words[-1]}: {' '.join(words[:-1])}"
    (v2,), _ = _decision("natural-v2", reordered)
    (v3,), _ = _decision("natural-v3", reordered)
    assert v2.expected == expected and incident.root_service in v2.expected
    assert v3.expected == incident.correct_remediation
    # The rejected remediations stay listed as wrong values under both.
    assert v2.rivals == v3.rivals == tuple(incident.distractor_remediations)


def test_a_remediation_without_its_service_needs_no_judge_under_natural_v3() -> None:
    # Ladder v2, 2026-12-06: "Rotate the gateway certificate on edge-3230". The words of the
    # remediation in order, the service absent: natural-v2 asked the judge against a reference
    # naming the service (refused); natural-v3 accepts it by the in-order rule, no call.
    incident, _ = _incident()
    reworded = "Do the " + incident.correct_remediation.replace(" ", " the ", 1)
    asked_v2, result_v2 = _decision("natural-v2", reworded)
    asked_v3, result_v3 = _decision("natural-v3", reworded)
    assert len(asked_v2) == 1 and result_v2["metrics"]["answer_accuracy_judged"] == 0.8
    assert asked_v3 == [] and result_v3["metrics"]["answer_accuracy_judged"] == 1.0
    # The deterministic score is the same under both.
    assert result_v2["metrics"]["answer_accuracy"] == result_v3["metrics"]["answer_accuracy"] == 0.8


def test_the_default_scoring_version_is_unchanged() -> None:
    # Moving the default to natural-v3 is an owner ruling (docs/SCORING.md, "Changing a rule").
    assert SCORING_VERSION == "natural-v2"
