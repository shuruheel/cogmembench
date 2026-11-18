"""validate-judge: judge agreement with labelled pairs from recorded verdicts, no calls."""

from __future__ import annotations

import json

import pytest

from cogmembench.cli import build_parser, main
from cogmembench.evaluators.freeze import VERDICTS
from cogmembench.evaluators.judge_budget import load_judge_config
from cogmembench.evaluators.judge_ledger import load_verdicts
from cogmembench.validation.human_agreement import validate_recorded_judge

FIXTURE = VERDICTS.parents[2] / "tests" / "fixtures" / "judge_pairs.jsonl"


def _run(tmp_path, *extra: str) -> tuple[int, dict]:
    output = tmp_path / "report.json"
    code = main(
        ["validate-judge", "--verdicts", str(VERDICTS), "--output", str(output), *extra]
    )
    return code, json.loads(output.read_text())


def test_the_twenty_pair_validation_reproduces_from_records(tmp_path) -> None:
    code, report = _run(tmp_path, "--pairs", str(FIXTURE), "--min-pairs", "20")
    assert code == 0
    assert report["pairs"] == 20 and report["judged"] == 20 and report["agreed"] == 20
    assert report["false_accepts"] == 0 and report["false_rejects"] == 0
    assert report["human_negative"] == 11 and report["human_positive"] == 9
    assert report["judge"]["calls"] == 0 and report["judge"]["cost_usd"] == 0
    assert report["full_gate"] is False and report["passed"] is True
    # The upper bound is reported even where it is not checked.
    assert round(report["false_accept_ci95"][1], 3) == 0.259


def test_the_default_minimum_needs_two_hundred_pairs(tmp_path) -> None:
    code, report = _run(tmp_path, "--pairs", str(FIXTURE))
    assert code == 1
    assert report["sample_size_sufficient"] is False
    assert report["rates_within_thresholds"] is True
    assert report["upper95_within_threshold"] is False
    assert set(report["failed_checks"]) == {
        "min_pairs",
        "judge_false_accept_upper95_max",
        "min_reference_pairs_per_family",
    }


def test_a_pair_without_a_verdict_is_incomplete(tmp_path) -> None:
    pairs = tmp_path / "pairs.jsonl"
    extra = {"field": "decision", "expected": "x", "actual": "y", "rivals": [], "states": False}
    pairs.write_text(FIXTURE.read_text() + json.dumps(extra) + "\n")
    code, report = _run(tmp_path, "--pairs", str(pairs), "--min-pairs", "20")
    assert code == 1
    assert report["unjudged"] == 1 and report["judged"] == 20
    assert report["complete"] is False and "complete" in report["failed_checks"]


def test_false_accepts_count_against_the_point_rate() -> None:
    acceptance = load_judge_config()["acceptance"]
    pairs = [
        json.loads(line) for line in FIXTURE.read_text().splitlines() if line.strip()
    ]
    flipped = [
        {**pair, "states": False} if pair["states"] else pair for pair in pairs
    ]
    report = validate_recorded_judge(flipped, load_verdicts([VERDICTS]), acceptance, min_pairs=20)
    assert report["false_accepts"] == 9 and report["human_negative"] == 20
    assert report["false_accept_rate"] == pytest.approx(0.45)
    assert "judge_false_accept_rate_max" in report["failed_checks"]


def test_validate_judge_never_builds_a_provider(tmp_path, monkeypatch) -> None:
    from cogmembench.providers import openai_compatible

    def refuse(*args, **kwargs):
        raise AssertionError("validate-judge built a provider")

    monkeypatch.setattr(openai_compatible.OpenAICompatibleProvider, "__init__", refuse)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    code, report = _run(tmp_path, "--pairs", str(FIXTURE), "--min-pairs", "20")
    assert code == 0 and report["judge"]["calls"] == 0


def test_reference_written_by_agreement_validates(tmp_path) -> None:
    reference = tmp_path / "reference.jsonl"
    rows = [json.loads(line) for line in FIXTURE.read_text().splitlines() if line.strip()]
    reference.write_text(
        "".join(
            json.dumps(
                {
                    **row,
                    "source": "human-consensus",
                    "task_id": f"t{index}",
                    "family": "recursive_investigation",
                }
            )
            + "\n"
            for index, row in enumerate(rows)
        )
    )
    code, report = _run(tmp_path, "--pairs", str(reference), "--min-pairs", "20")
    assert code == 0
    assert set(report["by_family"]) == {"recursive_investigation"}


def test_new_commands_and_options_are_registered() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["validate-judge", "--pairs", "p.jsonl", "--min-pairs", "20", "--judge-config", "c"]
    )
    assert args.min_pairs == 20
    args = parser.parse_args(
        [
            "export-cognitive-v2-annotations",
            "--task-type",
            "answer-equivalence",
            "--scenarios",
            "s",
            "--trials",
            "t",
            "--annotators",
            "x,y",
            "--target-pairs",
            "10",
            "--exclude-key",
            "k.json",
            "--output",
            "o",
            "--answer-key",
            "k",
        ]
    )
    assert args.target_pairs == 10 and args.exclude_key == ["k.json"]
    args = parser.parse_args(
        [
            "agreement-cognitive-v2",
            "--task-type",
            "answer-equivalence",
            "--annotations",
            "a.csv,b.csv",
            "--packet-manifest",
            "m.json",
            "--adjudications",
            "adj.csv",
            "--write-reference",
            "r.jsonl",
        ]
    )
    assert args.adjudications == "adj.csv"
    default = parser.parse_args(
        ["export-cognitive-v2-annotations", "--scenarios", "s", "--output", "o", "--answer-key", "k"]
    )
    assert default.task_type == "relation-vocabulary"
