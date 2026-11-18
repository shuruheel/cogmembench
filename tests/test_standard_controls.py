from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.reports.comparison import (
    ComparisonError,
    ComparisonInput,
    build_comparison_report,
    comparison_arm,
    load_bundle,
    render_comparison_markdown,
)
from cogmembench.runners.controls import (
    BUNDLE_KIND,
    CONTROL_ARMS,
    ControlsRefused,
    ControlsSpec,
    cap_shares,
    check_controls_estimate,
    run_standard_controls,
)
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
    generate_recursive_investigation,
)
from cogmembench.scenarios.schema import save_jsonl
from cogmembench.substrate.dense_content import HASH_NOTE


@pytest.fixture(scope="module")
def bundle(tmp_path_factory) -> tuple[Path, dict]:
    root = tmp_path_factory.mktemp("controls")
    suite = root / "suite.jsonl"
    save_jsonl(
        suite,
        [
            generate_bitemporal_belief_revision(42, variants=1)[0],
            generate_recursive_investigation(42, variants=1)[0],
            generate_decision_lineage(42, variants=1)[0],
        ],
    )
    document = run_standard_controls(
        ControlsSpec(scenarios=suite, bundle_id="b1", results_root=root / "results")
    )
    return root / "results", document


def _rows(results: Path, run_id: str) -> list[dict]:
    path = results / "evaluated" / f"{run_id}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_the_bundle_runs_all_four_controls_on_the_same_worlds(bundle) -> None:
    results, document = bundle
    assert document["kind"] == BUNDLE_KIND
    assert document["arms"] == list(CONTROL_ARMS)
    assert document["runs"] == {"bm25-content": "b1-bm25-content", "dense-content": "b1-dense-content"}
    assert document["invalid_trials"] == 0
    assert document["operating_mode"] == "natural"
    assert (results / "raw" / "b1.controls.json").is_file()

    keyword = _rows(results, "b1-bm25-content")
    dense = _rows(results, "b1-dense-content")
    assert sorted({comparison_arm(row) for row in keyword}) == [
        "bm25-content",
        "stateless",
        "transcript-full",
    ]
    assert {comparison_arm(row) for row in dense} == {"dense-content"}
    worlds = {row["scenario_public_hash"] for row in keyword}
    assert {row["scenario_public_hash"] for row in dense} == worlds
    assert len(worlds) == 3


def test_the_hash_embedder_is_labelled_in_rows_manifest_and_bundle(bundle) -> None:
    results, document = bundle
    assert document["dense_embedding"]["scientific_evidence"] is False
    assert document["dense_embedding"]["provider"] == "deterministic-feature-hash"
    for row in _rows(results, "b1-dense-content"):
        assert row["usage"]["metadata"]["scientific_evidence"] is False
        assert row["usage"]["metadata"]["embedding"]["scientific_evidence"] is False
    manifest = json.loads((results / "raw" / "b1-dense-content.manifest.json").read_text())
    assert HASH_NOTE in manifest["adapter_manifest"]["notes"]


def test_a_real_model_without_an_embedding_key_fails_before_any_run(tmp_path: Path) -> None:
    suite = tmp_path / "suite.jsonl"
    save_jsonl(suite, generate_decision_lineage(42, variants=1)[:1])

    def refuse(**_kwargs):
        raise AssertionError("a runner was built before the key check")

    with pytest.raises(RuntimeError, match="embedding key"):
        run_standard_controls(
            ControlsSpec(scenarios=suite, model="sonnet", results_root=tmp_path),
            runner_factory=refuse,
            env={},
        )


def test_the_matched_transcript_is_added_only_when_asked(tmp_path: Path) -> None:
    suite = tmp_path / "suite.jsonl"
    save_jsonl(suite, generate_decision_lineage(42, variants=1)[:1])
    calls: list[tuple[str, list[str]]] = []

    class FakeRunner:
        def __init__(self, *, adapter, conditions, run_id, results_root, **_kwargs) -> None:
            calls.append((adapter, conditions))
            self.manifest_path = results_root / "raw" / f"{run_id}.manifest.json"

        def run(self, _path):
            return {"invalid_trials": 1 if self.manifest_path.name.startswith("m-dense") else 0}

    document = run_standard_controls(
        ControlsSpec(
            scenarios=suite,
            bundle_id="m",
            results_root=tmp_path,
            include_matched_transcript=True,
        ),
        runner_factory=FakeRunner,
    )
    assert calls == [
        ("bm25-content", ["stateless", "transcript", "transcript-full", "automatic-passive"]),
        ("dense-content", ["automatic-passive"]),
    ]
    assert document["arms"] == [*CONTROL_ARMS, "transcript"]
    assert document["invalid_trials"] == 1


def test_the_comparison_table_includes_every_control(bundle) -> None:
    results, _document = bundle
    report = build_comparison_report(load_bundle(results / "raw" / "b1.controls.json"))
    assert [arm["arm"] for arm in report["arms"]] == list(CONTROL_ARMS)
    assert report["worlds"] == 3
    assert report["controls"]["complete"] is True
    assert report["controls"]["scientific"] is False
    assert report["controls"]["dense_embedding_model"] == "sha256-token-hash-v1"
    assert report["scoring_version"] == "natural-v2"
    dense = next(arm for arm in report["arms"] if arm["arm"] == "dense-content")
    assert dense["label"].endswith("[hash embedder, not evidence]")
    assert "dense-content uses the hash embedder: CI only, not evidence" in report["warnings"]
    assert report["by_family"]["transcript-full"]["all"]["mean"] == 1.0
    assert report["by_family"]["stateless"]["all"]["mean"] == 0.0

    markdown = render_comparison_markdown(report)
    for label in ("Stateless", "bm25-content", "dense-content", "Full transcript"):
        assert label in markdown
    assert "| Arm | Bitemporal | Recursive | Decision lineage | All | Worlds |" in markdown


def _row(world: str, family: str, condition: str, backend: str, score: float, **extra) -> dict:
    return {
        "scenario_id": world,
        "scenario_public_hash": f"hash-{world}",
        "family": family,
        "condition": condition,
        "backend": backend,
        "valid": True,
        "evaluation": {"metrics": {"answer_accuracy": score}, "scoring_version": "natural-v1"},
        **extra,
    }


def _controls(worlds: list[tuple[str, str]], skip: str | None = None) -> ComparisonInput:
    arms = {
        "stateless": ("stateless", "none"),
        "bm25-content": ("automatic-passive", "bm25-content"),
        "dense-content": ("automatic-passive", "dense-content"),
        "transcript-full": ("transcript-full", "none"),
    }
    rows = [
        _row(world, family, condition, backend, 0.5)
        for world, family in worlds
        for arm, (condition, backend) in arms.items()
        if arm != skip
    ]
    return ComparisonInput(rows, "controls", "controls")


WORLDS = [("w1", "decision_lineage"), ("w2", "decision_lineage"), ("w3", "recursive_investigation")]


def test_worlds_weigh_equally_and_all_is_the_mean_over_worlds() -> None:
    system = ComparisonInput(
        [
            _row("w1", "decision_lineage", "automatic-passive", "sys", 1.0),
            _row("w1", "decision_lineage", "automatic-passive", "sys", 1.0),
            _row("w1", "decision_lineage", "automatic-passive", "sys", 1.0),
            _row("w2", "decision_lineage", "automatic-passive", "sys", 0.0),
            _row("w3", "recursive_investigation", "automatic-passive", "sys", 0.0),
            _row("w3", "decision_lineage", "stateless", "none", 0.9),
        ],
        "system",
        "system",
    )
    report = build_comparison_report([_controls(WORLDS), system])
    cells = report["by_family"]["sys"]
    assert cells["decision_lineage"] == {"mean": 0.5, "worlds": 2, "trials": 4, "status": "ok"}
    assert cells["all"]["mean"] == pytest.approx(1 / 3)
    assert [arm["arm"] for arm in report["arms"]] == [*CONTROL_ARMS, "sys"]
    # A control arm in a system run is ignored unless asked for.
    assert report["by_family"]["stateless"]["all"]["mean"] == 0.5


def test_a_missing_control_is_refused_or_shown_as_not_run() -> None:
    system = ComparisonInput(
        [_row(world, family, "automatic-passive", "sys", 1.0) for world, family in WORLDS],
        "system",
        "system",
    )
    with pytest.raises(ComparisonError, match="dense-content on 3 world"):
        build_comparison_report([_controls(WORLDS, skip="dense-content"), system])

    report = build_comparison_report(
        [_controls(WORLDS, skip="dense-content"), system], require_controls=False
    )
    assert report["controls"]["complete"] is False
    assert report["by_family"]["dense-content"]["all"]["status"] == "not run"
    assert "dense-content not run on 3 world(s)" in report["warnings"]
    assert "not run" in render_comparison_markdown(report)


def test_a_system_world_outside_the_controls_is_refused() -> None:
    system = ComparisonInput(
        [_row("w9", "decision_lineage", "automatic-passive", "sys", 1.0)], "system", "system"
    )
    with pytest.raises(ComparisonError, match="standard controls missing"):
        build_comparison_report([_controls(WORLDS), system])


def test_mixed_scoring_versions_are_refused() -> None:
    other = _row("w1", "decision_lineage", "automatic-passive", "sys", 1.0)
    other["evaluation"]["scoring_version"] = "natural-v2"
    with pytest.raises(ComparisonError, match="scoring versions"):
        build_comparison_report([_controls(WORLDS), ComparisonInput([other], "s", "system")])


def test_system_run_controls_are_used_only_when_asked() -> None:
    system = ComparisonInput(
        [_row("w1", "decision_lineage", "stateless", "none", 1.0)], "system", "system"
    )
    report = build_comparison_report(
        [_controls(WORLDS), system], include_system_run_controls=True
    )
    assert report["by_family"]["stateless"]["decision_lineage"]["trials"] == 3


def test_the_cli_runs_the_bundle_and_prints_the_table(tmp_path: Path, capsys) -> None:
    suite = tmp_path / "suite.jsonl"
    save_jsonl(suite, generate_decision_lineage(42, variants=1)[:1])
    results = tmp_path / "results"
    assert (
        main(
            [
                "run-controls-v2",
                "--scenarios",
                str(suite),
                "--bundle-id",
                "cli",
                "--results-root",
                str(results),
            ]
        )
        == 0
    )
    assert "hash embedder: CI only, not evidence" in capsys.readouterr().out

    output = tmp_path / "comparison.json"
    assert (
        main(
            [
                "compare-v2",
                "--bundle",
                str(results / "raw" / "cli.controls.json"),
                "--output-json",
                str(output),
            ]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert "Keyword search over session text (bm25-content)" in printed
    assert "Full transcript" in printed
    assert json.loads(output.read_text())["kind"] == "cogmembench-comparison"


PAID_RATES = {
    "schema_version": 1,
    "agent": {"paid-model": {"usd_per_call": {"default": 0.01}}},
    "free_models": ["deterministic-v1"],
}


def _recording_runner(calls: list[dict]):
    class FakeRunner:
        def __init__(self, *, adapter, conditions, run_id, results_root, **kwargs) -> None:
            calls.append({"adapter": adapter, **kwargs})
            self.manifest_path = results_root / "raw" / f"{run_id}.manifest.json"

        def run(self, _path):
            return {"invalid_trials": 0}

    return FakeRunner


def test_a_paid_model_needs_a_cap_covering_the_estimate(tmp_path: Path, capsys) -> None:
    suite = tmp_path / "suite.jsonl"
    save_jsonl(suite, generate_decision_lineage(42, variants=1)[:1])
    calls: list[dict] = []
    env = {"OPENAI_API_KEY": "test-key"}

    def spec(cap):
        return ControlsSpec(
            scenarios=suite, model="paid-model", results_root=tmp_path, max_inference_cost_usd=cap
        )

    for cap in (None, 0.0001):
        with pytest.raises(ControlsRefused, match="Nothing was run"):
            run_standard_controls(
                spec(cap), runner_factory=_recording_runner(calls), env=env, rates=PAID_RATES
            )
    assert calls == []
    assert "Estimate: $" in capsys.readouterr().out

    document = run_standard_controls(
        spec(100.0), runner_factory=_recording_runner(calls), env=env, rates=PAID_RATES
    )
    estimate = document["estimate"]
    assert estimate["fidelity"] == "measured"
    assert estimate["agent_calls"] > 0 and estimate["embedding_tokens"] > 0
    assert estimate["usd"] == pytest.approx(estimate["agent_usd"] + estimate["embedding_usd"])
    assert [call["adapter"] for call in calls] == ["bm25-content", "dense-content"]
    assert {call["scoring_version"] for call in calls} == {"natural-v2"}
    assert {call["reader_qualification"] for call in calls} == {"warn"}
    # The cap is the bundle's total: the two runs' shares plus the embedding reserve sum to it.
    shares = [call["max_inference_cost_usd"] for call in calls]
    assert sum(shares) + estimate["embedding_usd"] == pytest.approx(100.0)
    by_adapter = estimate["agent_usd_by_adapter"]
    for call in calls:
        assert call["max_inference_cost_usd"] >= by_adapter[call["adapter"]]


def test_cap_shares_split_the_total_and_cover_the_priced_part() -> None:
    estimate = {"usd": 3.0, "embedding_usd": 1.0, "fidelity": "unknown",
                "agent_usd_by_adapter": {"bm25-content": 1.5, "dense-content": 0.5}}
    shares = cap_shares(5.0, estimate, ["bm25-content", "dense-content"])
    assert shares == {"bm25-content": pytest.approx(3.0), "dense-content": pytest.approx(1.0)}
    assert cap_shares(None, estimate, ["bm25-content"]) == {"bm25-content": None}
    assert cap_shares(2.0, None, ["a", "b"]) == {"a": 1.0, "b": 1.0}
    with pytest.raises(ControlsRefused, match="priced part"):
        check_controls_estimate(estimate, 2.0)
    check_controls_estimate(estimate, 3.0)
    with pytest.raises(ControlsRefused, match="embedding"):
        cap_shares(1.0, estimate, ["bm25-content"])


def test_an_unpriced_model_runs_only_with_a_cap(tmp_path: Path) -> None:
    suite = tmp_path / "suite.jsonl"
    save_jsonl(suite, generate_decision_lineage(42, variants=1)[:1])
    env = {"OPENAI_API_KEY": "test-key"}
    with pytest.raises(ControlsRefused, match="unknown"):
        run_standard_controls(
            ControlsSpec(scenarios=suite, model="other-model", results_root=tmp_path),
            runner_factory=_recording_runner([]),
            env=env,
            rates=PAID_RATES,
        )
    document = run_standard_controls(
        ControlsSpec(
            scenarios=suite, model="other-model", results_root=tmp_path, max_inference_cost_usd=1.0
        ),
        runner_factory=_recording_runner([]),
        env=env,
        rates=PAID_RATES,
    )
    assert document["estimate"]["fidelity"] == "unknown"


def test_the_deterministic_model_has_no_estimate(bundle) -> None:
    _results, document = bundle
    assert document["estimate"] is None
    assert document["scoring_version"] == "natural-v2"


def test_run_controls_v2_exits_2_when_refused(tmp_path: Path, monkeypatch, capsys) -> None:
    suite = tmp_path / "suite.jsonl"
    save_jsonl(suite, generate_decision_lineage(42, variants=1)[:1])
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    code = main(
        [
            "run-controls-v2",
            "--scenarios",
            str(suite),
            "--model",
            "unpriced-model",
            "--results-root",
            str(tmp_path),
            "--reader-qualification",
            "off",
        ]
    )
    assert code == 2
    assert "Nothing was run" in capsys.readouterr().err
    assert not (tmp_path / "raw").exists()
