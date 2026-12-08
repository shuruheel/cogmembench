"""Comparison report: views by read budget, capture latency and cost per world."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cogmembench.cli import main
from cogmembench.evaluators.trial_io import HashMismatch, world_set_sha256
from cogmembench.reports.capture_cost import (
    arm_capture,
    arm_cost,
    format_usd,
    load_prices,
    trial_memory_cost,
)
from cogmembench.reports.comparison import (
    ComparisonError,
    ComparisonInput,
    build_comparison_report,
    checkpoint_budget,
    checkpoint_scores,
    load_raw_and_score,
    render_comparison_markdown,
)

ROOT = Path(__file__).resolve().parents[1]
WORLDS = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
BANK = ROOT / "results" / "raw" / "natural-bank-20261112"
BANK_COMPARISON = ROOT / "results" / "raw" / "natural-bank-20261112-comparison"


@pytest.fixture(scope="module")
def bank() -> list[ComparisonInput]:
    controls = load_raw_and_score(
        [BANK, *sorted(BANK_COMPARISON.glob("bm25content-*.jsonl"))], WORLDS, "controls"
    )
    systems = load_raw_and_score(
        [
            *sorted(BANK_COMPARISON.glob("supermemory-*.jsonl")),
            *sorted(BANK_COMPARISON.glob("mindgraph-fourth-*.jsonl")),
        ],
        WORLDS,
        "system",
    )
    return controls + systems


@pytest.fixture(scope="module")
def bank_report(bank) -> dict[str, Any]:
    return build_comparison_report(bank, require_controls=False)


def test_budget_breakdown_on_the_bank(bank_report) -> None:
    bm25 = bank_report["by_budget"]["bm25-content"]
    assert set(bm25) == {"100", "1200"}
    # Recursive reuse and reuse_repaired read at 100 tokens: two checkpoints on three worlds.
    assert bm25["100"]["checkpoints"] == 6
    # Bitemporal 3, recursive 2 and decision lineage 1 checkpoint at 1,200 tokens, three worlds.
    assert bm25["1200"]["checkpoints"] == 18
    recursive = bank_report["by_family_budget"]["bm25-content"]["recursive_investigation"]
    assert set(recursive) == {"100", "1200"}
    assert bank_report["not_broken_down"]["bm25-content"] == 0
    # The by-family means are those of the evidence record.
    assert round(bank_report["by_family"]["bm25-content"]["all"]["mean"], 2) == 0.79
    assert round(bank_report["by_family"]["supermemory-natural"]["all"]["mean"], 2) == 0.72
    assert round(bank_report["by_family"]["transcript-full"]["all"]["mean"], 2) == 0.95


def _capture_row(markdown: str, label: str) -> str:
    section = markdown.split("## Capture and cost", 1)[1]
    return next(line for line in section.splitlines() if line.startswith(f"| {label} |"))


def test_unknown_cost_is_unknown_not_zero(bank_report) -> None:
    mindgraph = bank_report["cost"]["mindgraph-natural"]
    assert mindgraph["memory_cost_status"] == "unknown"
    assert mindgraph["memory_usd_per_world"] is None
    markdown = render_comparison_markdown(bank_report)
    row = _capture_row(markdown, "mindgraph-natural")
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[5] == "unknown"
    # The bank predates capture timing.
    assert cells[1] == "not recorded"
    assert bank_report["capture"]["mindgraph-natural"]["status"] == "not recorded"


def test_supermemory_cost_is_a_lower_bound_and_controls_are_labelled(bank_report) -> None:
    supermemory = bank_report["cost"]["supermemory-natural"]
    assert supermemory["memory_cost_status"] == "lower_bound"
    assert supermemory["memory_usd_per_world"] > 0
    assert bank_report["cost"]["bm25-content"]["memory_cost_status"] == "local"
    assert bank_report["cost"]["stateless"]["memory_cost_status"] == "none"
    assert bank_report["capture"]["bm25-content"]["status"] == "immediate"
    assert bank_report["capture"]["stateless"]["status"] == "n/a"
    markdown = render_comparison_markdown(bank_report)
    assert "| supermemory-natural |" in markdown
    assert ">= $" in markdown
    assert "## By read budget" in markdown
    assert "### Recursive by read budget" in markdown
    assert "### Bitemporal by read budget" not in markdown  # one budget only


def test_filled_extraction_prices_make_mindgraph_cost_known(bank) -> None:
    prices = load_prices()
    models: set[str] = set()
    for item in bank:
        for row in item.rows:
            if row.get("backend") == "mindgraph-natural":
                models |= set(row["usage"]["metadata"]["extraction_by_model"])
    prices["adapters"]["mindgraph-natural"]["models"] = {
        model: {"prompt_per_million": 1.0, "completion_per_million": 5.0} for model in models
    }

    report = build_comparison_report(bank, prices=prices, require_controls=False)

    cost = report["cost"]["mindgraph-natural"]
    assert cost["memory_cost_status"] == "known"
    assert cost["memory_usd_per_world"] > 0


def _row(world: str, backend: str, condition: str = "automatic-passive", **extra) -> dict:
    row = {
        "scenario_id": world,
        "scenario_public_hash": world,
        "family": "decision_lineage",
        "condition": condition,
        "backend": backend,
        "valid": True,
        "retrievals": {"audit": {"budget_tokens": 1200}},
        "metrics": {"estimated_inference_cost_usd": 0.01},
        "evaluation": {"metrics": {"answer_accuracy": 1.0}, "scoring_version": "natural-v1"},
    }
    row.update(extra)
    return row


def _timing(measured: list[float], censored: list[float], wait: float | None) -> dict:
    return {
        "capture_timing": {
            "measured_values": measured,
            "censored_values": censored,
            "server_values": [],
            "read_wait_seconds": wait,
        }
    }


def test_capture_latency_pools_measured_and_keeps_censored_apart() -> None:
    asynchronous = {"asynchronous_ingestion": True}
    rows = [
        _row("w1", "x", capabilities=asynchronous, usage={"metadata": _timing([10, 20], [90], 4)}),
        _row("w2", "x", capabilities=asynchronous, usage={"metadata": _timing([30], [], 8)}),
    ]

    capture = arm_capture(rows)

    assert capture["status"] == "ok"
    assert (capture["measured"], capture["censored"]) == (3, 1)
    assert capture["ready_p50_s"] == 20.0
    assert capture["ready_p90_s"] == 30.0
    assert capture["ready_p50_upper_bound_s"] == 20.0
    assert capture["read_wait_s_per_world"] == 6.0
    assert capture["server_p50_s"] is None


def test_capture_status_for_partial_and_censored_only_rows() -> None:
    asynchronous = {"asynchronous_ingestion": True}
    rows = [
        _row("w1", "x", capabilities=asynchronous, usage={"metadata": _timing([], [12], None)}),
        _row("w2", "x", capabilities=asynchronous, usage={"metadata": {}}),
    ]
    capture = arm_capture(rows)
    assert capture["status"] == "partial"
    assert capture["ready_p50_s"] is None
    assert capture["read_wait_s_per_world"] is None

    controls = [
        _row(world, "none", condition)
        for world in ("w1", "w2")
        for condition in ("stateless", "transcript-full")
    ] + [
        _row(world, backend, capabilities={"asynchronous_ingestion": False})
        for world in ("w1", "w2")
        for backend in ("bm25-content", "dense-content")
    ]
    report = build_comparison_report(
        [ComparisonInput(controls, "c", "controls"), ComparisonInput(rows, "s", "system")]
    )
    assert any("capture timing recorded on 1 of 2 trials" in item for item in report["warnings"])
    markdown = render_comparison_markdown(report)
    row = _capture_row(markdown, "x")
    assert "<= 12.0" in row
    assert "0 / 1" in row


def test_cost_cells_never_print_zero_for_unknown() -> None:
    prices = load_prices()
    no_agent_cost = _row("w1", "mem0-natural", metrics={})
    cost = arm_cost([no_agent_cost], prices)
    assert cost["agent_cost_status"] == "unknown"
    assert cost["agent_usd_per_world"] is None
    assert cost["memory_cost_status"] == "unknown"
    assert format_usd(None, "unknown") == "unknown"
    assert format_usd(0.0123, "lower_bound") == ">= $0.0123"
    assert trial_memory_cost(_row("w1", "never-priced"), prices).status == "unknown"
    # One unknown trial makes the arm unknown even when the others are known.
    known = _row("w2", "supermemory-natural", usage={"metadata": {"submitted_content_tokens": 0}})
    missing = _row("w3", "supermemory-natural", usage={"metadata": {}})
    assert arm_cost([known, missing], prices)["memory_cost_status"] == "unknown"


def test_the_hash_embedder_cost_is_not_evidence() -> None:
    prices = load_prices()
    hashed = _row(
        "w1",
        "dense-content",
        usage={"metadata": {"embedding": {"scientific_evidence": False}}},
    )
    priced = _row(
        "w1",
        "dense-content",
        usage={"metadata": {"embedding": {"estimated_embedding_cost_usd": 0.0004}}},
    )
    assert trial_memory_cost(hashed, prices).status == "non_scientific"
    assert format_usd(None, "non_scientific") == "not evidence"
    assert trial_memory_cost(priced, prices).usd == 0.0004


def test_checkpoint_scores_read_the_stated_checks() -> None:
    bitemporal = {
        "evaluation": {
            "metrics": {"answer_accuracy": 0.5},
            "stated_checks": {"current": {"a": True, "b": False}, "repair": {}},
        }
    }
    recursive = {
        "evaluation": {
            "metrics": {"answer_accuracy": 0.5},
            "checks": {"stated": {"derive": {"a": True}, "reuse": {"a": False}}},
        }
    }
    single = {"retrievals": {"audit": {}}, "evaluation": {"metrics": {"answer_accuracy": 0.4}}}

    assert checkpoint_scores(bitemporal) == {"current": 0.5, "repair": 0.0}
    assert checkpoint_scores(recursive) == {"derive": 1.0, "reuse": 0.0}
    assert checkpoint_scores(single) == {"audit": 0.4}
    # Judged scores are not recorded per checkpoint; one checkpoint takes the trial score.
    judged = {"evaluation": {"metrics": {"answer_accuracy_judged": 0.7}}}
    assert checkpoint_scores({**recursive, **judged}, "answer_accuracy_judged") is None
    assert checkpoint_scores({**single, **judged}, "answer_accuracy_judged") == {"audit": 0.7}


def test_scores_average_over_agent_trials() -> None:
    from cogmembench.reports.comparison import row_metric, trial_evaluations

    recursive = {
        "evaluation": {
            "metrics": {"answer_accuracy": 0.5},
            "checks": {"stated": {"derive": {"a": True}, "reuse": {"a": False}}},
        },
        "evaluation_replicates": [
            {
                "metrics": {"answer_accuracy": 1.0},
                "checks": {"stated": {"derive": {"a": True}, "reuse": {"a": True}}},
            },
            {
                "metrics": {"answer_accuracy": 0.0},
                "checks": {"stated": {"derive": {"a": False}, "reuse": {"a": False}}},
            },
        ],
    }
    assert len(trial_evaluations(recursive)) == 3
    assert row_metric(recursive) == pytest.approx(0.5)
    assert checkpoint_scores(recursive) == {
        "derive": pytest.approx(2 / 3),
        "reuse": pytest.approx(1 / 3),
    }
    single = {
        "retrievals": {"audit": {}},
        "evaluation": {"metrics": {"answer_accuracy": 0.4}},
        "evaluation_replicates": [{"metrics": {"answer_accuracy": 1.0}}],
    }
    assert checkpoint_scores(single) == {"audit": pytest.approx(0.7)}
    assert row_metric(single) == pytest.approx(0.7)
    # One trial: exactly the primary evaluation, and no metric means no score.
    assert row_metric({"evaluation": {"metrics": {"answer_accuracy": 0.4}}}) == 0.4
    assert row_metric({"evaluation": {"metrics": {}}}) is None


def test_checkpoint_budget_reads_the_row_else_the_default() -> None:
    row = {"retrievals": {"derive": {"budget_tokens": 1200}, "reuse": {}}}
    assert checkpoint_budget(row, "derive") == 1200
    assert checkpoint_budget(row, "reuse") is None
    assert checkpoint_budget(row, "reuse", 256) == 256


def test_a_row_without_budgets_is_grouped_as_unrecorded_and_judged_rows_are_counted() -> None:
    rows = [
        _row(world, backend, condition, retrievals={"audit": {}})
        for world in ("w1",)
        for backend, condition in (
            ("none", "stateless"),
            ("none", "transcript-full"),
            ("bm25-content", "automatic-passive"),
            ("dense-content", "automatic-passive"),
        )
    ]
    report = build_comparison_report([ComparisonInput(rows, "c", "controls")])
    assert set(report["by_budget"]["stateless"]) == {"unrecorded"}
    assert "Budget unrecorded" in render_comparison_markdown(report)

    multi = {
        "retrievals": {"derive": {"budget_tokens": 1200}, "reuse": {"budget_tokens": 100}},
        "evaluation": {
            "metrics": {"answer_accuracy": 1.0, "answer_accuracy_judged": 1.0},
            "scoring_version": "natural-v1",
        },
    }
    judged_rows = [{**row, **multi} for row in rows]
    report = build_comparison_report(
        [ComparisonInput(judged_rows, "c", "controls")], metric="answer_accuracy_judged"
    )
    assert report["not_broken_down"]["stateless"] == 1
    assert "per-checkpoint answer_accuracy_judged not recorded" in render_comparison_markdown(
        report
    )


def test_compare_v2_scores_raw_rows_against_their_worlds(tmp_path: Path, capsys) -> None:
    output = tmp_path / "comparison.json"
    code = main(
        [
            "compare-v2",
            "--raw-controls",
            str(BANK),
            "--raw-controls",
            str(BANK_COMPARISON / "bm25content-recursive-20261112-00.jsonl"),
            "--raw-system",
            str(BANK_COMPARISON / "supermemory-recursive-20261112-00.jsonl"),
            "--worlds",
            str(WORLDS),
            "--allow-missing-controls",
            "--output-json",
            str(output),
        ]
    )
    assert code == 0
    document = json.loads(output.read_text())
    assert document["worlds"] == 1
    assert set(document["by_budget"]["supermemory-natural"]) == {"100", "1200"}
    assert "## Capture and cost" in capsys.readouterr().out


def test_compare_v2_refuses_raw_rows_without_worlds() -> None:
    with pytest.raises(SystemExit, match="need --worlds"):
        main(["compare-v2", "--raw-system", str(BANK)])


def test_the_price_file_loads_and_rejects_unknown_rules(tmp_path: Path) -> None:
    prices = load_prices()
    assert prices["adapters"]["supermemory-natural"]["usd"] == 0.005
    assert prices["adapters"]["mindgraph-natural"]["models"] == {}
    bad = tmp_path / "prices.json"
    bad.write_text(json.dumps({"schema_version": 1, "adapters": {"x": {"kind": "free"}}}))
    with pytest.raises(ValueError, match="unknown cost rule"):
        load_prices(bad)


def _controls(worlds=("w1", "w2"), **extra) -> list[dict]:
    rows = [
        _row(world, "none", condition, **extra)
        for world in worlds
        for condition in ("stateless", "transcript-full")
    ]
    return rows + [
        _row(world, backend, capabilities={"asynchronous_ingestion": False}, **extra)
        for world in worlds
        for backend in ("bm25-content", "dense-content")
    ]


def test_a_system_at_another_read_budget_or_model_is_refused_unless_allowed() -> None:
    controls = ComparisonInput(_controls(model="strong-model"), "c", "controls")
    system = ComparisonInput(
        [
            _row(world, "summary", retrievals={"audit": {"budget_tokens": 300}}, model="strong-model")
            for world in ("w1", "w2")
        ],
        "s",
        "system",
    )
    with pytest.raises(ComparisonError, match="read budget differs at 1 checkpoint"):
        build_comparison_report([controls, system])

    report = build_comparison_report([controls, system], allow_mismatched_conditions=True)
    assert report["conditions"]["matched"] is False
    assert any("not comparable" in item for item in report["warnings"])

    other_model = ComparisonInput(
        [_row(world, "summary", model="deterministic-v1") for world in ("w1", "w2")], "s", "system"
    )
    with pytest.raises(ComparisonError, match="model differs"):
        build_comparison_report([controls, other_model])
    same = ComparisonInput(
        [_row(world, "summary", model="strong-model") for world in ("w1", "w2")], "s", "system"
    )
    assert build_comparison_report([controls, same])["conditions"]["matched"] is True


def test_an_invalid_system_trial_is_warned_shown_and_paired(bank) -> None:
    rows = []
    for item in bank:
        if item.role == "system":
            rows += [row for row in item.rows if row["backend"] == "supermemory-natural"]
    worst = min(rows, key=lambda row: row["evaluation"]["metrics"]["answer_accuracy"])
    changed = [
        ComparisonInput(
            [{**row, "valid": False} if row is worst else row for row in item.rows],
            item.source,
            item.role,
        )
        for item in bank
    ]

    report = build_comparison_report(changed, require_controls=False)

    assert report["by_family"]["supermemory-natural"]["all"]["worlds"] == 8
    assert any(
        item.startswith("supermemory-natural: no valid trial on 1 world") for item in report["warnings"]
    )
    paired = report["paired"]["supermemory-natural"]
    assert paired["worlds"] == 8
    assert paired["means"]["bm25-content"]["worlds"] == 8
    markdown = render_comparison_markdown(report)
    assert "Invalid trials, left out of the means: supermemory-natural 1" in markdown
    assert "## On each system's scored worlds" in markdown


def test_an_arm_with_only_absent_rows_is_absent_in_capture_and_cost() -> None:
    controls = ComparisonInput(_controls(), "c", "controls")
    absent = ComparisonInput(
        [
            _row(world, "mem0-natural", "agent-directed", valid=False, capability_absent=True)
            for world in ("w1", "w2")
        ],
        "s",
        "system",
    )

    report = build_comparison_report([controls, absent])

    assert report["by_family"]["mem0-natural/agent-directed"]["all"]["status"] == "absent"
    assert report["capture"]["mem0-natural/agent-directed"] == {"status": "absent"}
    assert report["cost"]["mem0-natural/agent-directed"]["memory_cost_status"] == "absent"
    assert report["invalid_trials"]["mem0-natural/agent-directed"] == 0
    row = _capture_row(render_comparison_markdown(report), "mem0-natural/agent-directed")
    assert "not run" not in row
    assert row.count("absent") == 6


def test_raw_rows_on_another_world_with_the_same_id_are_refused(tmp_path: Path) -> None:
    rows = [json.loads(line) for line in (BANK / "bank-recursive-20261112-00.jsonl").open()]
    trial = next(row for row in rows if row.get("trial_id"))
    raw = tmp_path / "raw.jsonl"
    raw.write_text(json.dumps({**trial, "scenario_public_hash": "another-world"}) + "\n")
    with pytest.raises(HashMismatch, match="raw.jsonl"):
        load_raw_and_score([raw], WORLDS, "system")
    with pytest.raises(SystemExit, match="compare-v2: .*raw.jsonl"):
        main(["compare-v2", "--raw-system", str(raw), "--worlds", str(WORLDS)])


def test_raw_rows_naming_no_world_are_refused(tmp_path: Path) -> None:
    raw = tmp_path / "raw.jsonl"
    raw.write_text(json.dumps({"trial_id": "t", "scenario_id": "nowhere", "condition": "x"}) + "\n")
    with pytest.raises(ComparisonError, match="raw.jsonl"):
        load_raw_and_score([raw], WORLDS, "system")


def test_each_arm_carries_the_hash_of_its_world_set(bank, bank_report) -> None:
    worlds = {
        str(row["scenario_public_hash"])
        for item in bank
        if item.role == "system"
        for row in item.rows
    }
    arms = {doc["arm"]: doc for doc in bank_report["arms"]}
    bm25 = arms["bm25-content"]["world_set_sha256"]
    assert bm25 == world_set_sha256(worlds)
    assert arms["stateless"]["world_set_sha256"] == bm25
    assert arms["dense-content"]["world_set_sha256"] is None  # not run on the bank


def test_the_judged_metric_is_refused_over_incomplete_judged_rows() -> None:
    controls = ComparisonInput(_controls(), "c", "controls")
    system = ComparisonInput([_row(world, "summary") for world in ("w1", "w2")], "s", "system")
    with pytest.raises(ComparisonError, match="no complete judged score"):
        build_comparison_report([controls, system], metric="answer_accuracy_judged")


def test_with_worlds_the_report_has_strata_headroom_and_world_inference(bank) -> None:
    from cogmembench.evaluators import trial_io

    worlds = trial_io.load_scenarios([WORLDS])
    report = build_comparison_report(bank, require_controls=False, scenarios=worlds)
    assert report["headroom"]["status"] == "measured"
    assert report["headroom"]["source"] == "these control rows"
    # The committed bank does not pass: no dense-content rows, so no stratum is measured.
    assert report["headroom"]["passed"] is False
    assert any(w.startswith("headroom gate: stratum") for w in report["warnings"])
    for cell in report["headroom"]["strata"].values():
        assert cell["verdict"] == "not measured: dense-content not run on 3 of 3 worlds"
        assert cell["keyword"] is not None and cell["dense"] is None
        assert cell["control_arm"] is None
    strata = set(report["headroom"]["strata"])
    some_arm = next(iter(report["by_stratum"]))
    assert set(report["by_stratum"][some_arm]) - {"all"} <= strata
    for cell in report["system_minus_best_control"].values():
        assert cell["control"] in {"stateless", "bm25-content", "dense-content", "transcript-full"}
        assert cell["worlds"] > 0 and cell["ci95"] is not None
        assert 0 < cell["sign_flip_p"] <= 1
    markdown = render_comparison_markdown(report)
    assert "## Headroom gate" in markdown and "## System minus the best control" in markdown
    assert "## By stratum" in markdown


def test_without_worlds_headroom_is_not_checked_and_proxies_are_refused(bank) -> None:
    from cogmembench.evaluators import trial_io

    report = build_comparison_report(bank, require_controls=False)
    assert report["headroom"]["status"] == "not checked"
    assert any("worlds not given" in w for w in report["warnings"])
    worlds = trial_io.load_scenarios([WORLDS])
    with pytest.raises(ComparisonError, match="proxy"):
        build_comparison_report(
            bank, require_controls=False, scenarios=worlds,
            headroom_report={"kind": "headroom-proxy"},
        )


def test_rows_without_a_public_hash_need_the_worlds() -> None:
    row = {
        "scenario_id": "w1",
        "family": "decision_lineage",
        "condition": "stateless",
        "valid": True,
        "evaluation": {"metrics": {"answer_accuracy": 1.0}, "scoring_version": "natural-v1"},
    }
    with pytest.raises(ComparisonError, match="scenario_public_hash"):
        build_comparison_report(
            [ComparisonInput([row], "old.jsonl", "controls")], require_controls=False
        )


def test_a_family_mixing_recipes_is_split_by_stratum(monkeypatch, bank) -> None:
    from cogmembench.evaluators import trial_io
    from cogmembench.reports import comparison

    worlds = trial_io.load_scenarios([WORLDS])
    # Alternate classic and apply worlds within each family.
    seen: dict[str, list[str]] = {}
    recipe = {}
    for world in worlds:
        members = seen.setdefault(world.public.family, [])
        members.append(world.public_hash())
        recipe[world.public_hash()] = "apply" if len(members) % 2 else "classic"

    def fake_stratum(scenario):
        return f"{scenario.public.family}/t/{recipe[scenario.public_hash()]}"

    monkeypatch.setattr(comparison, "stratum_of", fake_stratum)
    report = build_comparison_report(bank, require_controls=False, scenarios=worlds)
    assert any("recipe strata" in w for w in report["warnings"])
    assert all("/" in family for family in report["families"])
