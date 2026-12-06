"""p0 shared contracts: the scoring-version keyword and the one cognitive-v2 adapter list."""

from __future__ import annotations

import argparse

import pytest

from cogmembench.cli import build_parser
from cogmembench.evaluators import evaluate_outcome_v2
from cogmembench.evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS
from cogmembench.runners import CognitiveV2Runner
from cogmembench.runners.cognitive_v2 import COGNITIVE_V2_ADAPTERS
from cogmembench.scenarios.generators import generate_recursive_investigation


def test_the_default_scoring_version_is_natural_v2() -> None:
    # Owner ruling 2026-11-18; natural-v1 stays selectable and frozen. natural-v3 (2026-12-06)
    # is selectable; moving the default to it is an owner ruling.
    assert SCORING_VERSION == "natural-v2"
    assert SCORING_VERSIONS == ("natural-v1", "natural-v2", "natural-v3")


def test_an_explicit_known_version_scores_like_the_default() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    trial = {"answers": {}, "metrics": {}}

    explicit = evaluate_outcome_v2(trial, scenario, scoring_version="natural-v2")
    assert explicit == evaluate_outcome_v2(trial, scenario)
    assert explicit["scoring_version"] == "natural-v2"
    assert evaluate_outcome_v2(trial, scenario, scoring_version="natural-v1")[
        "scoring_version"
    ] == "natural-v1"


def test_an_unknown_scoring_version_raises() -> None:
    scenario = generate_recursive_investigation(42, variants=1)[0]
    with pytest.raises(ValueError, match="unknown scoring version 'natural-v0'"):
        evaluate_outcome_v2({"answers": {}, "metrics": {}}, scenario, scoring_version="natural-v0")


def test_the_adapter_list_keeps_todays_thirteen_names_in_order() -> None:
    assert COGNITIVE_V2_ADAPTERS == (
        "reference",
        "flat",
        "bm25-content",
        "dense-content",
        "summary",
        "vector",
        "hybrid",
        "mindgraph-v2",
        "mindgraph-native-v2",
        "mindgraph-natural",
        "supermemory-natural",
        "mem0-natural",
        "zep-natural",
        "mem0-oss",
        "zep-cloud",
        "cognee",
    )


def _choices(command: str, option: str) -> list[str]:
    parser = build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    action = next(a for a in sub.choices[command]._actions if option in a.option_strings)
    return list(action.choices)


def test_run_cognitive_v2_offers_exactly_the_runner_adapters() -> None:
    assert _choices("run-cognitive-v2", "--adapter") == list(COGNITIVE_V2_ADAPTERS)


def test_validate_adapter_v2_keeps_its_own_list() -> None:
    choices = _choices("validate-adapter-v2", "--adapter")
    assert "mindgraph-natural" not in choices
    assert set(choices) < set(COGNITIVE_V2_ADAPTERS)


def test_the_runner_refuses_an_adapter_outside_the_list(tmp_path) -> None:
    with pytest.raises(ValueError, match="unknown cognitive-v2 adapter: nope"):
        CognitiveV2Runner(run_id="t", results_root=tmp_path, adapter="nope")
