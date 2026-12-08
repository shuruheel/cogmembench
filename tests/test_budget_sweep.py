from __future__ import annotations

import json
import os
from functools import cache
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.reports.budget_sweep import (
    build_budget_sweep_report,
    group_clustered,
    render_budget_sweep_markdown,
)
from cogmembench.reports.capture_cost import load_prices
from cogmembench.reports.comparison import (
    ComparisonError,
    build_comparison_report,
    load_bundle,
    render_comparison_markdown,
)
from cogmembench.runners import budget_sweep
from cogmembench.runners.budget_sweep import (
    SweepRefused,
    SweepSpec,
    SweepSystem,
    k_for_budget,
    plan_sweep,
    run_budget_sweep,
)
from cogmembench.runners.campaign import MINDGRAPH_SETTINGS_ENV, SUPERMEMORY_SETTINGS_ENV
from cogmembench.runners.campaign_cost import CampaignRefused, cents_up, load_rates
from cogmembench.runners.controls import BUNDLE_KIND, ControlsSpec, run_standard_controls
from cogmembench.scenarios.efficiency import efficiency_groups
from cogmembench.scenarios.generators import generate_decision_lineage
from cogmembench.scenarios.history import observed_tokens
from cogmembench.scenarios.schema import Scenario, save_jsonl
from cogmembench.substrate.dense_content import DENSE_CONTENT_PRICE_PER_MILLION
from cogmembench.telemetry.tokens import count_tokens

P_IN, P_OUT = 0.75e-6, 4.5e-6  # strong-model in configs/models.yaml
ENV = {"OPENAI_API_KEY": "test-key"}  # builds the dense adapter; nothing is requested
# Plain worlds (not efficiency worlds) and a stated context window for the paid model.
PLAIN = {"allow_plain_worlds": True, "context_window_tokens": 200_000}


@cache
def _two_worlds() -> tuple[Scenario, ...]:
    return tuple(generate_decision_lineage(42, variants=2)[:2])


@cache
def _group_worlds() -> tuple[Scenario, ...]:
    return tuple(
        efficiency_groups(
            "decision_lineage",
            references="alias",
            seed=20261112,
            groups=2,
            group_size=2,
            ratio=4,
            ratio_budget=100,
        )
    )


def _suite(tmp_path: Path, worlds) -> Path:
    path = tmp_path / "suite.jsonl"
    save_jsonl(path, list(worlds))
    return path


def _recording_runner(calls: list[dict], spend: float | None = None, ledger: Path | None = None):
    class FakeRunner:
        def __init__(self, *, adapter, conditions, run_id, results_root, **kwargs) -> None:
            self.record = {"adapter": adapter, "conditions": conditions, "run_id": run_id, **kwargs}
            calls.append(self.record)
            self.manifest_path = Path(results_root) / "raw" / f"{run_id}.manifest.json"

        def run(self, _path):
            from cogmembench.substrate.mindgraph_natural import MindGraphNaturalAdapter

            self.record["settings_env"] = os.environ.get(MINDGRAPH_SETTINGS_ENV)
            self.record["supermemory_env"] = os.environ.get(SUPERMEMORY_SETTINGS_ENV)
            self.record["extraction_tokens_used"] = MindGraphNaturalAdapter.extraction_tokens_used
            if ledger is not None and self.record["adapter"].endswith("-natural"):
                with ledger.open("a") as handle:
                    handle.write(json.dumps({"provider_cost_usd": 0.5}) + "\n")
            if spend is not None:
                self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
                self.manifest_path.write_text(json.dumps({"inference_cost": {"spent_usd": spend}}))
            return {"invalid_trials": 0}

    return FakeRunner


# ── plan ─────────────────────────────────────────────────────────────────────


def test_the_plan_has_three_cells_per_budget_and_two_budget_free_arms() -> None:
    cells = plan_sweep(SweepSpec(scenarios=Path("w.jsonl"), sweep_id="s"))
    assert len(cells) == 4 * 3 + 2
    assert [cell.cell_id for cell in cells[:3]] == [
        "bm25-content@300", "dense-content@300", "transcript@300",
    ]  # fmt: skip
    assert [cell.cell_id for cell in cells[-2:]] == ["stateless", "transcript-full"]
    assert {cell.run for cell in cells if cell.budget == 1200} == {"s-b1200"}
    assert {cell.run for cell in cells if cell.budget is None} == {"s-free"}
    with_systems = plan_sweep(
        SweepSpec(
            scenarios=Path("w.jsonl"),
            sweep_id="s",
            systems=(
                SweepSystem.parse('mg-c0=mindgraph-natural:{"chunk_limit":0}'),
                SweepSystem.parse("mg-c5=mindgraph-natural"),
            ),
        )
    )
    assert len(with_systems) == 4 * 5 + 2
    runs = {cell.run for cell in with_systems if cell.arm == "mg-c0"}
    assert runs == {f"s-b{b}-mg-c0" for b in (300, 600, 1200, 2400)}


def test_k_grows_with_the_budget_under_fill_and_stays_under_fixed() -> None:
    assert [k_for_budget(b) for b in (300, 600, 1200, 2400)] == [8, 16, 32, 64]
    assert [k_for_budget(b, "fixed") for b in (300, 600, 1200, 2400)] == [8, 8, 8, 8]
    cells = plan_sweep(SweepSpec(scenarios=Path("w.jsonl"), sweep_id="s", k_policy="fixed"))
    assert {cell.k for cell in cells if cell.budget} == {8}
    with pytest.raises(ValueError, match="k policy"):
        SweepSpec(scenarios=Path("w.jsonl"), sweep_id="s", k_policy="grow")


def test_system_parsing_and_bad_specs() -> None:
    system = SweepSystem.parse('mg=mindgraph-natural:{"chunk_limit":0}')
    assert (system.name, system.adapter, dict(system.settings)) == (
        "mg", "mindgraph-natural", {"chunk_limit": 0},
    )  # fmt: skip
    assert json.loads(system.env()[MINDGRAPH_SETTINGS_ENV]) == {"chunk_limit": 0}
    assert SweepSystem.parse("ref=reference").env() == {}
    with pytest.raises(ValueError, match="NAME=ADAPTER"):
        SweepSystem.parse("reference")
    base = {"scenarios": Path("w.jsonl"), "sweep_id": "s"}
    with pytest.raises(ValueError, match="control arm"):
        SweepSpec(**base, systems=(SweepSystem("transcript", "reference"),))
    with pytest.raises(ValueError, match="unknown adapter"):
        SweepSpec(**base, systems=(SweepSystem("x", "nope"),))
    with pytest.raises(ValueError, match="settings apply only"):
        SweepSpec(**base, systems=(SweepSystem("x", "reference", {"k": 1}),))
    with pytest.raises(ValueError, match="distinct"):
        SweepSpec(**base, budgets=(300, 300))


# ── estimate and guard ─────────────────────────────────────────────────────────


def _hand_total(worlds, budgets, *, o=500, a=150, supermemory=False) -> tuple[float, float]:
    """The design's formula, written out: (total, largest runner run).

    Runs: per budget bm25-content (bm25 + transcript), dense-content and each system; once,
    the budget-free run (stateless + transcript-full).
    """
    histories = [observed_tokens(world) for world in worlds]
    embed = sum(count_tokens(e.content) for w in worlds for e in w.public.events)
    embed_usd = embed * DENSE_CONTENT_PRICE_PER_MILLION / 1_000_000
    runs = []
    for budget in budgets:
        read = sum((o + min(budget, h)) * P_IN + a * P_OUT for h in histories)
        runs += [3 * read + embed_usd]  # one block: bm25, dense (+ embeddings), transcript
        if supermemory:
            runs.append(read + sum(h / 1000 * 0.005 for h in histories))
    stateless = sum(o * P_IN + a * P_OUT for _ in histories)
    full = sum((o + h) * P_IN + a * P_OUT for h in histories)
    runs.append(stateless + full)  # the budget-free run
    return sum(runs), max(runs)


def _bound(tokens: int) -> float:
    """The guard's conservative bound on one call of ``tokens`` input tokens, by hand.

    UTF-8 bytes at 4 per token plus the 4,096 framing allowance at the input price, 1,024
    output tokens at the output price, times the safety multiplier 2.
    """
    return 2 * ((4 * tokens + 4096) * P_IN + 1024 * P_OUT)


def _hand_headroom(worlds, budgets, *, o=500, systems=0) -> float:
    """One conservative call per runner run, at the run's largest request.

    Per budget: the bm25-content run (bm25 and transcript), the dense-content run and each
    system's run read ``o + min(B, H)``; the budget-free run reads ``o + H`` (transcript-full).
    """
    longest = max(observed_tokens(world) for world in worlds)
    per_budget = sum((2 + systems) * _bound(o + min(budget, longest)) for budget in budgets)
    return per_budget + _bound(o + longest)


def test_the_estimate_matches_the_hand_formula_on_two_worlds(tmp_path: Path, capsys) -> None:
    worlds = list(_two_worlds())
    assert min(observed_tokens(w) for w in worlds) > 100  # so min(B, H) takes both branches
    spec = SweepSpec(
        scenarios=_suite(tmp_path, worlds),
        sweep_id="s",
        model="strong-model",
        budgets=(100, 400),
        results_root=tmp_path,
        **PLAIN,
    )
    with pytest.raises(CampaignRefused, match="--acknowledge-estimate"):
        run_budget_sweep(spec, runner_factory=_recording_runner([]), env=ENV)
    printed = capsys.readouterr().out
    total, largest = _hand_total(worlds, (100, 400))
    headroom = _hand_headroom(worlds, (100, 400))
    assert f"Estimated ${total:.2f} for 8 cells" in printed
    assert f"Guard headroom: ${headroom:.4f}, one conservative call per runner run (5 runs" in (
        printed
    )
    assert f"Required cap: ${cents_up(total + 0.25 * largest + headroom):.2f}" in printed

    systems = (SweepSystem("sm", "supermemory-natural"),)
    spec = SweepSpec(**{**spec.__dict__, "systems": systems, "allow_reingestion": True})
    estimate, detail = budget_sweep.estimate_sweep(
        spec,
        worlds,
        plan_sweep(spec),
        dense_embedding=budget_sweep._dense_embedding(spec.model, ENV),
        rates=load_rates(),
        prices=load_prices(),
    )
    total, _ = _hand_total(worlds, (100, 400), supermemory=True)
    assert estimate.total_usd == pytest.approx(total)
    assert detail["sm@100"]["fidelity"] == "lower_bound"
    assert estimate.fidelity == "lower_bound"


def test_a_paid_sweep_needs_an_acknowledgement_and_a_cap(tmp_path: Path, capsys) -> None:
    worlds = list(_two_worlds())
    base = SweepSpec(
        scenarios=_suite(tmp_path, worlds),
        sweep_id="s",
        model="strong-model",
        budgets=(100, 400),
        results_root=tmp_path,
        **PLAIN,
    )
    total, largest = _hand_total(worlds, (100, 400))
    headroom = _hand_headroom(worlds, (100, 400))
    needed, cap = cents_up(total), cents_up(total + 0.25 * largest + headroom)
    calls: list[dict] = []
    for ack, limit, message in (
        (None, None, "--acknowledge-estimate"),
        (needed - 0.01, cap, "below the estimate"),
        (needed, None, "--max-sweep-usd"),
        (needed, cap - 0.01, "below the spend so far"),
    ):
        spec = SweepSpec(**{**base.__dict__, "acknowledge_estimate": ack, "max_sweep_usd": limit})
        with pytest.raises(CampaignRefused, match=message):
            run_budget_sweep(spec, runner_factory=_recording_runner(calls), env=ENV)
    assert calls == []
    assert not (tmp_path / "raw").exists()

    spec = SweepSpec(**{**base.__dict__, "acknowledge_estimate": needed, "max_sweep_usd": cap})
    document = run_budget_sweep(spec, runner_factory=_recording_runner(calls), env=ENV)
    assert document["complete"] and document["stopped_before"] is None
    assert [(c["run_id"], c["adapter"], c["conditions"]) for c in calls] == [
        ("s-b100-bm25-content", "bm25-content", ["transcript", "automatic-passive"]),
        ("s-b100-dense-content", "dense-content", ["automatic-passive"]),
        ("s-b400-bm25-content", "bm25-content", ["transcript", "automatic-passive"]),
        ("s-b400-dense-content", "dense-content", ["automatic-passive"]),
        ("s-free-bm25-content", "bm25-content", ["stateless", "transcript-full"]),
    ]
    assert [(c["retrieval_tokens"], c["retrieval_k"]) for c in calls[:4]] == [
        (100, 3), (100, 3), (400, 11), (400, 11),
    ]  # fmt: skip
    # The runner shares and the embedding reserve never pass the cap.
    shares = sum(c["max_inference_cost_usd"] for c in calls)
    assert shares <= cap
    # Every run's guard cap holds its estimate plus one conservative call at its largest read.
    estimate = document["estimate"]
    longest = max(observed_tokens(world) for world in worlds)
    for call in calls:
        budget = call["retrieval_tokens"]
        tokens = 500 + (longest if "transcript-full" in call["conditions"] else min(budget, longest))
        assert estimate["headroom_by_run"][call["run_id"]] == pytest.approx(_bound(tokens))
    for call, cells in zip(calls, (["bm25-content@100", "transcript@100"], ["dense-content@100"])):
        own = sum(estimate["cells"][cell]["agent_usd"] for cell in cells)
        assert call["max_inference_cost_usd"] >= own + _bound(500 + 100)
    assert estimate["headroom_usd"] == pytest.approx(headroom)
    assert document["spent_usd"] == pytest.approx(total)
    bundle = json.loads((tmp_path / "raw" / "s-free.controls.json").read_text())
    assert bundle["arms"] == ["stateless", "transcript-full"]


def test_the_sweep_stops_before_a_block_that_could_pass_the_cap(tmp_path: Path) -> None:
    worlds = list(_two_worlds())
    total, largest = _hand_total(worlds, (100, 400))
    headroom = _hand_headroom(worlds, (100, 400))
    spec = SweepSpec(
        scenarios=_suite(tmp_path, worlds),
        sweep_id="s",
        model="strong-model",
        budgets=(100, 400),
        results_root=tmp_path,
        acknowledge_estimate=cents_up(total),
        max_sweep_usd=cents_up(total + 0.25 * largest + headroom),
        **PLAIN,
    )
    calls: list[dict] = []
    document = run_budget_sweep(spec, runner_factory=_recording_runner(calls, spend=1.0), env=ENV)
    assert not document["complete"]
    assert document["stopped_before"] == "s-b400"
    assert [c["run_id"] for c in calls] == ["s-b100-bm25-content", "s-b100-dense-content"]
    assert json.loads((tmp_path / "raw" / "s.sweep.json").read_text())["stopped_before"] == "s-b400"


def test_a_sweep_at_the_printed_cap_runs_every_block(tmp_path: Path, capsys) -> None:
    # A large prompt overhead, so cents_up cannot hide a cap that misses the free block.
    worlds = list(_two_worlds())
    spec = SweepSpec(
        scenarios=_suite(tmp_path, worlds),
        sweep_id="s",
        model="strong-model",
        budgets=(100, 400),
        results_root=tmp_path,
        prompt_overhead_tokens=3000,
        **PLAIN,
    )
    with pytest.raises(CampaignRefused, match="--acknowledge-estimate"):
        run_budget_sweep(spec, runner_factory=_recording_runner([]), env=ENV)
    printed = capsys.readouterr().out
    total, largest = _hand_total(worlds, (100, 400), o=3000)
    cap = cents_up(total + 0.25 * largest + _hand_headroom(worlds, (100, 400), o=3000))
    assert f"Required cap: ${cap:.2f}" in printed
    calls: list[dict] = []
    spec = SweepSpec(
        **{**spec.__dict__, "acknowledge_estimate": cents_up(total), "max_sweep_usd": cap}
    )
    document = run_budget_sweep(spec, runner_factory=_recording_runner(calls), env=ENV)
    assert document["complete"] and document["stopped_before"] is None
    assert calls[-1]["run_id"] == "s-free-bm25-content"
    assert document["estimate"]["required_cap"] == cap


def test_the_sweep_refuses_budgets_the_worlds_were_not_built_for(tmp_path: Path) -> None:
    worlds = list(_group_worlds())  # ratio 4, ratio budget 100
    suite = _suite(tmp_path, worlds)
    base = {"scenarios": suite, "sweep_id": "s", "results_root": tmp_path}
    with pytest.raises(SweepRefused, match="above the worlds' ratio budget 100"):
        run_budget_sweep(SweepSpec(**base, budgets=(50, 200)), runner_factory=_recording_runner([]))
    with pytest.raises(SweepRefused, match="not efficiency worlds"):
        run_budget_sweep(
            SweepSpec(**{**base, "scenarios": _suite(tmp_path / "plain", _two_worlds())}),
            runner_factory=_recording_runner([]),
        )
    short = worlds[0].hidden_world["efficiency_history"]
    assert observed_tokens(worlds[0]) >= short["ratio"] * short["ratio_budget"]
    rule = budget_sweep.truncation_rule(worlds, (25, 50))
    low = min(observed_tokens(w) for w in worlds) / 50
    high = max(observed_tokens(w) for w in worlds) / 25
    assert f"{low:.0f}x to {high:.0f}x the budget" in rule[1]
    assert "20x to 160x" not in " ".join(rule)


def test_named_system_extraction_is_capped_and_measured(tmp_path: Path) -> None:
    from cogmembench.substrate.mindgraph_natural import MindGraphNaturalAdapter

    worlds = list(_two_worlds())
    ledger = tmp_path / "llm-usage.jsonl"
    spec = SweepSpec(
        scenarios=_suite(tmp_path, worlds),
        sweep_id="s",
        model="strong-model",
        budgets=(100,),
        systems=(SweepSystem("mg", "mindgraph-natural"), SweepSystem("sm", "supermemory-natural")),
        allow_reingestion=True,
        results_root=tmp_path,
        usage_log=ledger,
        acknowledge_estimate=10.0,
        max_sweep_usd=10.0,
        **PLAIN,
    )
    MindGraphNaturalAdapter.extraction_tokens_used = 999
    calls: list[dict] = []
    document = run_budget_sweep(
        spec, runner_factory=_recording_runner(calls, ledger=ledger), env=ENV
    )
    estimate = document["estimate"]["cells"]
    mg = next(c for c in calls if c["run_id"] == "s-b100-mg")
    sm = next(c for c in calls if c["run_id"] == "s-b100-sm")
    # Each run starts its extraction count at zero, and gets a token cap.
    assert mg["extraction_tokens_used"] == 0
    assert json.loads(mg["settings_env"])["max_extraction_tokens"] > 0
    assert json.loads(sm["supermemory_env"])["max_ingest_tokens"] > 0
    # The agent cap is the agent part: twice its estimate plus one conservative call at its
    # largest read, not the run's whole share.
    headroom = _bound(500 + min(100, max(observed_tokens(world) for world in worlds)))
    assert document["estimate"]["headroom_by_run"]["s-b100-mg"] == pytest.approx(headroom)
    assert mg["max_inference_cost_usd"] == pytest.approx(
        2 * estimate["mg@100"]["agent_usd"] + headroom
    )
    # Extraction spend comes from the usage ledger, per run.
    assert document["extraction_spent_usd"] == {
        "s-b100-mg": pytest.approx(0.5), "s-b100-sm": pytest.approx(0.5),
    }  # fmt: skip
    controls = sum(
        row["total_usd"] for cell, row in estimate.items() if not cell.startswith(("mg", "sm"))
    )
    agents = estimate["mg@100"]["agent_usd"] + estimate["sm@100"]["agent_usd"]
    assert document["spent_usd"] == pytest.approx(controls + agents + 1.0)


def test_named_systems_need_allow_reingestion_and_a_price(tmp_path: Path) -> None:
    suite = _suite(tmp_path, _two_worlds())
    base = {
        "scenarios": suite, "sweep_id": "s", "budgets": (100,), "results_root": tmp_path, **PLAIN,
    }  # fmt: skip
    calls: list[dict] = []
    with pytest.raises(SweepRefused, match="--allow-reingestion"):
        run_budget_sweep(
            SweepSpec(**base, systems=(SweepSystem("ref", "reference"),)),
            runner_factory=_recording_runner(calls),
        )
    with pytest.raises(CampaignRefused, match="no rate"):
        run_budget_sweep(
            SweepSpec(**base, systems=(SweepSystem("m0", "mem0-natural"),), allow_reingestion=True),
            runner_factory=_recording_runner(calls),
        )
    assert calls == []


def test_a_named_system_runs_at_each_budget_with_its_settings(tmp_path: Path, capsys) -> None:
    worlds = list(_two_worlds())
    system = SweepSystem.parse('mg-c0=mindgraph-natural:{"chunk_limit":0}')
    spec = SweepSpec(
        scenarios=_suite(tmp_path, worlds),
        sweep_id="s",
        budgets=(100, 400),
        systems=(system,),
        allow_reingestion=True,
        results_root=tmp_path,
        **PLAIN,
    )
    with pytest.raises(CampaignRefused, match="--acknowledge-estimate"):
        run_budget_sweep(spec, runner_factory=_recording_runner([]))
    printed = capsys.readouterr().out
    # Extraction only (deterministic-v1 is free): the campaign's estimate, sessions x the
    # decision-lineage rate per world, plus one $0.01 preflight sentinel per run.
    per_budget = sum(len({e.session_id for e in w.public.events}) * 0.0097 for w in worlds) + 0.01
    assert f"mg-c0@100: ${per_budget:.4f} (measured)" in printed
    assert "2 worlds x 2 budgets = 4 ingestions per system" in printed
    calls: list[dict] = []
    spec = SweepSpec(**{**spec.__dict__, "acknowledge_estimate": 1.0, "max_sweep_usd": 1.0})
    document = run_budget_sweep(spec, runner_factory=_recording_runner(calls))
    system_calls = [c for c in calls if c["adapter"] == "mindgraph-natural"]
    assert [c["run_id"] for c in system_calls] == ["s-b100-mg-c0", "s-b400-mg-c0"]
    assert [c["retrieval_tokens"] for c in system_calls] == [100, 400]
    # The run's settings carry an extraction cap from its share of the cap.
    settings = [json.loads(c["settings_env"]) for c in system_calls]
    assert all(row["chunk_limit"] == 0 for row in settings)
    # campaign_cost.unit_limits: sessions x 52,000 tokens, and what the run's share affords.
    share = 1.0 * per_budget / document["estimate"]["total_usd"]
    sessions = sum(len({e.session_id for e in w.public.events}) for w in worlds)
    expected = min(sessions * 52_000, int((share - 0.01) / 2.53e-7))
    assert {row["max_extraction_tokens"] for row in settings} == {expected}
    assert all(c["max_inference_cost_usd"] is None for c in system_calls)  # a free agent
    assert os.environ.get(MINDGRAPH_SETTINGS_ENV) is None
    assert document["systems"]["mg-c0"]["runs"] == {"100": "s-b100-mg-c0", "400": "s-b400-mg-c0"}


def test_transcript_full_needs_a_known_context_window(tmp_path: Path) -> None:
    base = {
        "scenarios": _suite(tmp_path, _two_worlds()),
        "sweep_id": "s",
        "model": "strong-model",
        "budgets": (100,),
        "results_root": tmp_path,
        "allow_plain_worlds": True,
    }
    # configs/models.yaml gives strong-model no context window: a paid sweep is refused.
    with pytest.raises(SweepRefused, match="no known context window"):
        run_budget_sweep(SweepSpec(**base), runner_factory=_recording_runner([]), env=ENV)
    with pytest.raises(SweepRefused, match="context window is 200"):
        run_budget_sweep(
            SweepSpec(**base, context_window_tokens=200),
            runner_factory=_recording_runner([]),
            env=ENV,
        )
    # Past the window check, the acknowledgement is what stops it.
    with pytest.raises(CampaignRefused, match="--acknowledge-estimate"):
        run_budget_sweep(
            SweepSpec(**base, context_window_tokens=200_000),
            runner_factory=_recording_runner([]),
            env=ENV,
        )
    # The free model needs no window.
    free = {**base, "model": "deterministic-v1"}
    run_budget_sweep(SweepSpec(**free), runner_factory=_recording_runner([]), env=ENV)


def test_controls_spec_condition_options_keep_the_default_plan(tmp_path: Path) -> None:
    suite = _suite(tmp_path, _two_worlds()[:1])
    calls: list[dict] = []
    default = run_standard_controls(
        ControlsSpec(scenarios=suite, bundle_id="d", results_root=tmp_path),
        runner_factory=_recording_runner(calls),
    )
    assert default["arms"] == ["stateless", "bm25-content", "dense-content", "transcript-full"]
    assert [c["conditions"] for c in calls] == [
        ["stateless", "transcript-full", "automatic-passive"], ["automatic-passive"],
    ]  # fmt: skip
    calls.clear()
    free = run_standard_controls(
        ControlsSpec(
            scenarios=suite,
            bundle_id="f",
            results_root=tmp_path,
            keyword_conditions=("stateless", "transcript-full"),
            dense_conditions=(),
        ),
        runner_factory=_recording_runner(calls),
    )
    assert free["arms"] == ["stateless", "transcript-full"]
    assert [c["adapter"] for c in calls] == ["bm25-content"]


# ── report ───────────────────────────────────────────────────────────────────

BUDGETS = (300, 600)
BM25 = {300: 0.2, 600: 0.4}
DENSE = {300: 0.1, 600: 0.5}
TRANSCRIPT = {300: 0.0, 600: 0.3}
LIFT = (0.1, 0.3)  # the system's lift over the best control, by group


def _row(world: Scenario, condition: str, backend: str, score: float, budget: int) -> dict:
    return {
        "scenario_id": world.public.scenario_id,
        "scenario_public_hash": world.public_hash(),
        "family": world.public.family,
        "condition": condition,
        "backend": backend,
        "model": "deterministic-v1",
        "valid": True,
        "retrievals": {"audit": {"budget_tokens": budget, "context_tokens": budget // 2}},
        "metrics": {"retrieved_context_tokens": budget // 2, "historical_context_tokens": 0},
        "evaluation": {"scoring_version": "natural-v1", "metrics": {"answer_accuracy": score}},
    }


def _write(root: Path, run: str, rows: list[dict]) -> None:
    path = root / "evaluated" / f"{run}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def _bundle(root: Path, bundle: str, runs: dict[str, str]) -> None:
    path = root / "raw" / f"{bundle}.controls.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"kind": BUNDLE_KIND, "bundle_id": bundle, "runs": runs}))


def _synthetic_sweep(root: Path, worlds: list[Scenario]) -> dict:
    groups = sorted({w.hidden_world["efficiency_history"]["group_id"] for w in worlds})
    for budget in BUDGETS:
        _write(root, f"s-b{budget}-bm25-content", [
            row for w in worlds for row in (
                _row(w, "automatic-passive", "bm25-content", BM25[budget], budget),
                _row(w, "transcript", "none", TRANSCRIPT[budget], budget),
            )
        ])  # fmt: skip
        _write(root, f"s-b{budget}-dense-content", [
            _row(w, "automatic-passive", "dense-content", DENSE[budget], budget) for w in worlds
        ])  # fmt: skip
        _bundle(root, f"s-b{budget}", {
            "bm25-content": f"s-b{budget}-bm25-content",
            "dense-content": f"s-b{budget}-dense-content",
        })  # fmt: skip
        best = max(BM25[budget], DENSE[budget], TRANSCRIPT[budget])
        _write(
            root,
            f"s-b{budget}-sys",
            [
                _row(
                    w,
                    "automatic-passive",
                    "reference",
                    best + LIFT[groups.index(w.hidden_world["efficiency_history"]["group_id"])],
                    budget,
                )
                for w in worlds
            ],
        )
    _write(root, "s-free-bm25-content", [
        row for w in worlds for row in (
            _row(w, "stateless", "none", 0.0, 2400),
            _row(w, "transcript-full", "none", 1.0, 2400),
        )
    ])  # fmt: skip
    _bundle(root, "s-free", {"bm25-content": "s-free-bm25-content"})
    return {
        "kind": "cogmembench-budget-sweep",
        "sweep_id": "s",
        "model": "deterministic-v1",
        "budgets": list(BUDGETS),
        "k_policy": "fill",
        "k_by_budget": {"300": 8, "600": 16},
        "bundles": {"300": "s-b300", "600": "s-b600", "free": "s-free"},
        "systems": {
            "sys": {
                "adapter": "reference",
                "settings": {},
                "runs": {"300": "s-b300-sys", "600": "s-b600-sys"},
            }
        },
        "complete": True,
    }


def test_the_report_gives_per_budget_means_and_never_picks_the_full_transcript(
    tmp_path: Path,
) -> None:
    worlds = list(_group_worlds())
    sweep = _synthetic_sweep(tmp_path, worlds)
    report = build_budget_sweep_report(sweep, worlds, results_root=tmp_path)
    accuracy = report["accuracy"]
    for budget in BUDGETS:
        key = str(budget)
        assert accuracy["bm25-content"][key]["mean"] == pytest.approx(BM25[budget])
        assert accuracy["dense-content"][key]["mean"] == pytest.approx(DENSE[budget])
        assert accuracy["transcript"][key]["mean"] == pytest.approx(TRANSCRIPT[budget])
        assert accuracy["transcript-full"][key]["mean"] == pytest.approx(1.0)
        assert accuracy["bm25-content"][key]["tokens_read"] == pytest.approx(budget // 2)
        versus = report["system_minus_best_budget_control"]["sys"][key]
        assert versus["control"] != "transcript-full"
        assert versus["control"] == ("bm25-content" if budget == 300 else "dense-content")
        # Group-clustered: two groups, the mean of the group means, not of the worlds.
        assert versus["groups"] == 2 and versus["worlds"] == len(worlds)
        assert versus["mean_difference"] == pytest.approx(sum(LIFT) / 2)
        # The full-transcript ceiling would have been the best control in the default report.
        assert report["per_budget"][key]["conditions"]["matched"]
    assert report["ceiling"]["mean"] == pytest.approx(1.0)
    assert report["smallest_budget_reaching_ceiling"]["bm25-content"] is None
    assert report["keyword_at_most_screen"]["by_budget"] == {"300": True, "600": True}
    assert any("history group(s)" in warning for warning in report["warnings"])
    markdown = render_budget_sweep_markdown(report)
    assert "| Keyword search (bm25-content) | 0.20 (150 tok) | 0.40 (300 tok) |" in markdown
    assert "Full transcript (ceiling, over budget)" in markdown
    assert "whole messages, newest first" in markdown


def test_group_clustering_weights_groups_not_worlds() -> None:
    worlds = list(_group_worlds())
    by_hash = {w.public_hash(): w for w in worlds}
    hashes = list(by_hash)
    system = dict.fromkeys(hashes, 1.0)
    control = dict.fromkeys(hashes, 1.0)
    first_group = worlds[0].hidden_world["efficiency_history"]["group_id"]
    for world in worlds:
        if world.hidden_world["efficiency_history"]["group_id"] == first_group:
            control[world.public_hash()] = 0.0  # +1.0 on group one, 0 on group two
    result = group_clustered(system, control, by_hash)
    assert result["groups"] == 2
    assert result["mean_difference"] == pytest.approx(0.5)
    assert result["ci95"] is not None and result["sign_flip_p"] == pytest.approx(1.0)
    without_group = group_clustered(system, control, {})
    assert without_group["groups"] == len(worlds)


def test_budget_free_arms_skip_only_the_budget_check(tmp_path: Path) -> None:
    worlds = list(_group_worlds())
    _synthetic_sweep(tmp_path, worlds)
    inputs = [
        *load_bundle(tmp_path / "raw" / "s-b300.controls.json", tmp_path),
        *load_bundle(tmp_path / "raw" / "s-free.controls.json", tmp_path),
    ]
    with pytest.raises(ComparisonError, match="read budget differs"):
        build_comparison_report(inputs, scenarios=worlds)
    report = build_comparison_report(
        inputs, scenarios=worlds, budget_free_arms=("stateless", "transcript-full")
    )
    assert report["conditions"]["matched"]


def test_compare_v2_without_sweep_is_unchanged(tmp_path: Path, capsys) -> None:
    worlds = list(_group_worlds())
    _synthetic_sweep(tmp_path, worlds)
    bundles = [tmp_path / "raw" / f"{name}.controls.json" for name in ("s-b300", "s-free")]
    inputs = [item for bundle in bundles for item in load_bundle(bundle)]
    expected = render_comparison_markdown(
        build_comparison_report(inputs, allow_mismatched_conditions=True)
    )
    args = [part for bundle in bundles for part in ("--bundle", str(bundle))]
    assert main(["compare-v2", *args, "--allow-mismatched-conditions"]) == 0
    assert capsys.readouterr().out == expected
    # The default report keeps the top-level keys it had before p7 (the golden fixture).
    golden = Path(__file__).parent / "fixtures" / "compare_v2_default" / "expected.json"
    report = build_comparison_report(inputs, allow_mismatched_conditions=True)
    assert set(report) == set(json.loads(golden.read_text()))
    with pytest.raises(SystemExit, match="--plot draws a budget sweep"):
        main(["compare-v2", *args, "--plot", str(tmp_path / "x.svg")])
    # --sweep reads its runs from the manifest; other inputs are refused, not ignored.
    sweep = tmp_path / "raw" / "s.sweep.json"
    for extra in (args[:2], ["--controls", "x.jsonl"], ["--raw-system", "x"]):
        with pytest.raises(SystemExit, match="--sweep reads its runs from the sweep manifest"):
            main(["compare-v2", "--sweep", str(sweep), *extra])


def test_a_free_deterministic_sweep_runs_end_to_end(tmp_path: Path, capsys) -> None:
    suite = _suite(tmp_path, _group_worlds())
    results = tmp_path / "results"
    code = main([
        "run-budget-sweep", "--scenarios", str(suite), "--sweep-id", "tiny",
        "--budgets", "25,50", "--results-root", str(results),
        "--system", "ref=reference", "--allow-reingestion",
    ])  # fmt: skip
    assert code == 0
    printed = capsys.readouterr().out
    assert "Estimated $0.00" in printed and "ref@25" in printed
    sweep = json.loads((results / "raw" / "tiny.sweep.json").read_text())
    assert sweep["bundles"] == {"25": "tiny-b25", "50": "tiny-b50", "free": "tiny-free"}
    assert sweep["k_by_budget"] == {"25": 1, "50": 2}
    rows = [
        json.loads(line)
        for line in (results / "evaluated" / "tiny-b50-bm25-content.jsonl").read_text().splitlines()
    ]
    assert {r["retrievals"]["audit"]["budget_tokens"] for r in rows} == {50}
    assert all(r["metrics"]["historical_context_tokens"] <= 50 for r in rows)

    plot = tmp_path / "curve.svg"
    output = tmp_path / "sweep.json"
    code = main([
        "compare-v2", "--sweep", str(results / "raw" / "tiny.sweep.json"),
        "--plot", str(plot), "--output-json", str(output),
    ])  # fmt: skip
    assert code == 0
    markdown = capsys.readouterr().out
    assert "## Accuracy by read budget" in markdown and "| ref |" in markdown
    assert plot.read_text().startswith("<svg") and "polyline" in plot.read_text()
    assert json.loads(output.read_text())["kind"] == "cogmembench-budget-sweep-report"


# ── agent trials per read ────────────────────────────────────────────────────


def test_agent_trials_multiply_the_agent_estimate_and_reach_every_runner(tmp_path: Path) -> None:
    worlds = list(_two_worlds())
    base = {
        "scenarios": _suite(tmp_path, worlds),
        "sweep_id": "s",
        "model": "strong-model",
        "budgets": (100, 400),
        "results_root": tmp_path,
        "systems": (SweepSystem("sm", "supermemory-natural"),),
        "allow_reingestion": True,
        **PLAIN,
    }

    def estimate(trials: int):
        spec = SweepSpec(**base, agent_trials=trials)
        return budget_sweep.estimate_sweep(
            spec,
            worlds,
            plan_sweep(spec),
            dense_embedding=budget_sweep._dense_embedding(spec.model, ENV),
            rates=load_rates(),
            prices=load_prices(),
        )[0]

    one, three = estimate(1), estimate(3)
    agent = lambda e: sum(unit.agent_usd for unit in e.units.values())  # noqa: E731
    extraction = lambda e: sum(unit.extraction_usd for unit in e.units.values())  # noqa: E731
    assert agent(three) == pytest.approx(3 * agent(one))
    assert extraction(three) == pytest.approx(extraction(one))  # the history is read once
    assert three.agent_trials == 3

    calls: list[dict] = []
    spec = SweepSpec(
        **{**base, "agent_trials": 3, "acknowledge_estimate": 1e6, "max_sweep_usd": 1e6}
    )
    document = run_budget_sweep(spec, runner_factory=_recording_runner(calls, spend=0.0), env=ENV)
    assert document["agent_trials"] == 3
    assert len(calls) == 7  # two control runs per budget, the free run, the system per budget
    assert all(call["agent_trials"] == 3 for call in calls)

    calls.clear()
    spec = SweepSpec(**{**base, "acknowledge_estimate": 1e6, "max_sweep_usd": 1e6})
    run_budget_sweep(spec, runner_factory=_recording_runner(calls, spend=0.0), env=ENV)
    assert calls and all("agent_trials" not in call for call in calls)  # one trial: as before

    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="agent_trials"):
            SweepSpec(**base, agent_trials=bad)


def test_a_sweep_with_agent_trials_writes_replicates_for_every_arm(tmp_path: Path, capsys) -> None:
    suite = _suite(tmp_path, _group_worlds())
    results = tmp_path / "results"
    code = main([
        "run-budget-sweep", "--scenarios", str(suite), "--sweep-id", "tiny",
        "--budgets", "25,50", "--results-root", str(results),
        "--system", "ref=reference", "--allow-reingestion", "--agent-trials", "3",
    ])  # fmt: skip
    assert code == 0
    assert "3 agent trials" in capsys.readouterr().out
    evaluated = sorted((results / "evaluated").glob("tiny-*.jsonl"))
    assert len(evaluated) == 7
    for path in evaluated:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            assert len(row["evaluation_replicates"]) == 2, path.name
            assert all(len(answers) == 2 for answers in row["answer_replicates"].values())
    sweep = results / "raw" / "tiny.sweep.json"
    assert json.loads(sweep.read_text())["agent_trials"] == 3
    output = tmp_path / "sweep.json"
    assert main(["compare-v2", "--sweep", str(sweep), "--output-json", str(output)]) == 0
    assert "3 agent trials per read" in capsys.readouterr().out
    assert json.loads(output.read_text())["agent_trials"] == 3


def test_reports_score_a_world_by_the_mean_over_its_agent_trials(tmp_path: Path) -> None:
    worlds = list(_group_worlds())
    sweep = _synthetic_sweep(tmp_path, worlds)
    plain = build_budget_sweep_report(sweep, worlds, results_root=tmp_path)
    # The system's 300-token rows gain two replicates scoring 0.0: its world means fall to a third.
    path = tmp_path / "evaluated" / "s-b300-sys.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        row["evaluation_replicates"] = [
            {"scoring_version": "natural-v1", "metrics": {"answer_accuracy": 0.0}}
        ] * 2
    _write(tmp_path, "s-b300-sys", rows)
    report = build_budget_sweep_report(
        {**sweep, "agent_trials": 3}, worlds, results_root=tmp_path
    )
    before, after = (r["accuracy"]["sys"] for r in (plain, report))
    assert after["300"]["mean"] == pytest.approx(before["300"]["mean"] / 3)
    assert after["600"] == before["600"]
    versus = lambda r: r["system_minus_best_budget_control"]["sys"]["300"]  # noqa: E731
    best = max(BM25[300], DENSE[300], TRANSCRIPT[300])
    # The paired difference is taken on the trial means too (two equal groups).
    assert versus(plain)["mean_difference"] == pytest.approx(sum(LIFT) / 2)
    assert versus(report)["mean_difference"] == pytest.approx((best + sum(LIFT) / 2) / 3 - best)
    arms = {arm["arm"]: arm for arm in report["per_budget"]["300"]["arms"]}
    assert arms["sys"]["agent_trials"] == [3, 3] and "agent_trials" not in arms["bm25-content"]
    assert report["agent_trials"] == 3 and "agent_trials" not in plain
    assert "3 agent trials per read" in render_budget_sweep_markdown(report)
    assert "agent trials" not in render_budget_sweep_markdown(plain)


def test_run_budget_sweep_exits_2_when_refused(tmp_path: Path, capsys) -> None:
    suite = _suite(tmp_path, _two_worlds())
    code = main([
        "run-budget-sweep", "--scenarios", str(suite), "--sweep-id", "x",
        "--results-root", str(tmp_path), "--system", "ref=reference",
    ])  # fmt: skip
    assert code == 2
    assert "--allow-reingestion" in capsys.readouterr().err
    assert not (tmp_path / "raw").exists()
