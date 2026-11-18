"""Campaign cost estimate and guard (p3). All offline: fakes and the deterministic provider."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from cogmembench.config import ROOT
from cogmembench.runners import CognitiveV2Runner
from cogmembench.runners import campaign as cp
from cogmembench.runners import campaign_cost as cc
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
)
from cogmembench.scenarios.schema import save_jsonl

BANK = ROOT / "scenarios" / "diagnostic" / "natural-bank-20261112"
CONDITIONS = ("stateless", "automatic-passive")


@pytest.fixture
def worlds(tmp_path: Path) -> tuple[cp.WorldRef, ...]:
    path = tmp_path / "bank.jsonl"
    save_jsonl(
        path,
        [
            *generate_bitemporal_belief_revision(42, variants=1),
            generate_decision_lineage(42, variants=1)[0],
        ],
    )
    return cp.load_worlds(path, split_dir=tmp_path / "split")


def _spec(worlds, **overrides) -> cp.CampaignSpec:
    values = {
        "campaign_id": "c1",
        "arm": "test",
        "worlds": worlds,
        "adapter": "mindgraph-natural",
        "conditions": CONDITIONS,
        "extractions": 1,
    }
    values.update(overrides)
    return cp.CampaignSpec(**values)


def _flat_rates(unit_usd: float = 0.5, usd_per_token: float = 1e-5) -> dict:
    """Every mindgraph-natural unit costs exactly ``unit_usd`` (all of it in the sentinel)."""
    rates = cc.load_rates()
    rates["extraction"]["mindgraph-natural"] = {
        "fidelity": "measured",
        "usd_per_session": {"default": 0.0},
        "usd_per_token": usd_per_token,
        "sentinel_usd": unit_usd,
        "max_tokens_per_session": 52000,
    }
    return rates


class FakeLauncher:
    isolation = "server"

    def __init__(self, usage_usd: float | None = None) -> None:
        self.usage_usd = usage_usd
        self.starts = 0

    def start(self, unit_dir: Path, db_dir: Path, port: int) -> str:
        db_dir.mkdir(parents=True)
        self.starts += 1
        if self.usage_usd is not None:
            unit_dir.mkdir(parents=True, exist_ok=True)
            (unit_dir / "llm-usage.jsonl").write_text(
                json.dumps({"provider_cost_usd": self.usage_usd}) + "\n"
            )
        return f"http://127.0.0.1:{port}"

    def stop(self) -> dict:
        return {"server_exit_code": 0, "stopped_cleanly": True}


class Factory:
    """The real runner on the reference substrate; counts calls; can kill a unit."""

    def __init__(self, die_on: str | None = None) -> None:
        self.calls = 0
        self.die_on = die_on

    def __call__(self, **kwargs):
        self.calls += 1
        if self.die_on and kwargs["run_id"].endswith(self.die_on):
            raise KeyboardInterrupt
        return CognitiveV2Runner(**{**kwargs, "adapter": "reference"})


def _run(spec, tmp_path: Path, factory=None, launcher=None, **kwargs):
    out = io.StringIO()
    result = cp.run_campaign(
        spec,
        campaign_dir=tmp_path / "campaign",
        executor=cp.InProcessUnitExecutor(factory or Factory()),
        launcher=launcher if launcher is not None else FakeLauncher(),
        graphs_dir=tmp_path / "graphs",
        stdout=out,
        **kwargs,
    )
    return result, out.getvalue()


def _ledger(tmp_path: Path) -> list[dict]:
    return cp.CampaignLedger(tmp_path / "campaign" / "ledger.jsonl").events()


# ── estimate ──────────────────────────────────────────────────────────────────


def test_bank_estimate_matches_the_recorded_spend() -> None:
    """Nine bank worlds, one extraction, MindGraph arm: $5.20 + $0.09 + $0.03.

    The three recorded runs spent $5.07, $5.15 and $5.19. The estimate must not be below the
    largest and must be within 5% of it.
    """
    worlds = cp.load_worlds(BANK)
    spec = _spec(worlds, conditions=("automatic-passive",), model="strong-model")
    estimate = cc.estimate_campaign(cp.plan_units(spec), spec, cc.load_rates())
    data = estimate.to_dict()
    assert sum(world.sessions for world in worlds) == 516
    assert data["extraction_usd"] == pytest.approx(5.20, abs=0.01)
    assert data["sentinel_usd"] == pytest.approx(0.09)
    assert data["agent_usd"] == pytest.approx(0.03, abs=0.01)
    assert 5.19 <= estimate.total_usd <= 5.19 * 1.05
    assert estimate.fidelity == "measured"
    assert set(estimate.by_family) == {
        "bitemporal_belief_revision",
        "decision_lineage",
        "recursive_investigation",
    }


def test_extraction_runs_once_per_automatic_condition(worlds) -> None:
    rates = cc.load_rates()
    one = cc.estimate_unit(worlds[0], _spec(worlds), rates)
    assert one.extraction_runs == 1
    assert one.extraction_usd == pytest.approx(worlds[0].sessions * 0.0091)
    none = cc.estimate_unit(worlds[0], _spec(worlds, conditions=("stateless",)), rates)
    assert none.extraction_runs == 0 and none.extraction_usd == 0 and none.sentinel_usd == 0
    assert none.fidelity == "free"
    # A second extraction is a second unit, not a costlier one.
    spec = _spec(worlds, extractions=3)
    assert cc.estimate_campaign(cp.plan_units(spec), spec, rates).total_usd == pytest.approx(
        3 * cc.estimate_campaign(cp.plan_units(_spec(worlds)), _spec(worlds), rates).total_usd
    )


def test_agent_calls_count_trials_active_pull_and_respond_turns(worlds) -> None:
    rates = cc.load_rates()
    world = worlds[0]
    passive = cc.estimate_agent_calls([world], ["automatic-passive"], "strong-model", rates)
    assert passive == {
        "usd": pytest.approx(world.checkpoints * 0.0014),
        "calls": world.checkpoints,
        "fidelity": "measured",
    }
    trials = cc.estimate_agent_calls(
        [world], ["automatic-passive"], "strong-model", rates, agent_trials=4
    )
    assert trials["calls"] == 4 * world.checkpoints
    active = cc.estimate_agent_calls([world], ["agent-directed-active"], "strong-model", rates)
    assert active["calls"] == 3 * world.checkpoints
    assert active["usd"] == pytest.approx(3 * world.checkpoints * 0.0025)  # default rate
    respond = cc.estimate_agent_calls(
        [world], ["stateless"], "strong-model", rates, observation_turns="respond"
    )
    assert respond["calls"] == world.events
    free = cc.estimate_agent_calls([world], ["stateless"], "deterministic-v1", rates)
    assert free == {"usd": 0.0, "calls": world.checkpoints, "fidelity": "free"}
    unknown = cc.estimate_agent_calls([world], ["stateless"], "open-model", rates)
    assert unknown["fidelity"] == "unknown" and unknown["usd"] == 0.0


def test_agent_calls_accept_scenarios() -> None:
    scenario = generate_decision_lineage(42, variants=1)[0]
    checkpoints = sum(1 for event in scenario.public.events if event.evaluate)
    result = cc.estimate_agent_calls(
        [scenario], ["transcript-full"], "strong-model", cc.load_rates()
    )
    assert result["calls"] == checkpoints
    assert result["usd"] == pytest.approx(checkpoints * 0.0024)


def test_lower_bound_is_printed_as_at_least(worlds) -> None:
    spec = _spec(worlds, adapter="supermemory-natural")
    estimate = cc.estimate_campaign(cp.plan_units(spec), spec, cc.load_rates())
    assert estimate.fidelity == "lower_bound"
    text = cc.render_estimate(estimate, 1.0)
    assert text.startswith("Estimated at least $")
    assert "Cap $1.00." in text


def test_cents_up_and_usage_ledger(tmp_path: Path) -> None:
    assert cc.cents_up(5.3205) == 5.33
    assert cc.cents_up(0.5) == 0.5
    assert cc.cents_up(0.1 + 0.2) == 0.3  # float noise is not a cent
    assert cc.read_usage_ledger(tmp_path / "missing.jsonl") is None
    ledger = tmp_path / "llm-usage.jsonl"
    ledger.write_text('{"provider_cost_usd": 0.25}\n{"provider_cost_usd": 0.5}\n{"cut sho\n')
    assert cc.read_usage_ledger(ledger) == {
        "usd": pytest.approx(0.75),
        "calls": 2,
        "source": "server-ledger",
    }


# ── acknowledgement ───────────────────────────────────────────────────────────


def test_unacknowledged_campaign_prints_estimate_and_runs_nothing(worlds, tmp_path) -> None:
    factory = Factory()
    launcher = FakeLauncher()
    out = io.StringIO()
    with pytest.raises(cc.CampaignRefused) as refused:
        cp.run_campaign(
            _spec(worlds),
            campaign_dir=tmp_path / "campaign",
            executor=cp.InProcessUnitExecutor(factory),
            launcher=launcher,
            graphs_dir=tmp_path / "graphs",
            cap_usd=10.0,
            stdout=out,
        )
    assert refused.value.exit_code == 2
    assert out.getvalue().startswith("Estimated $")
    assert "Nothing was run. Re-run with --acknowledge-estimate" in str(refused.value)
    assert factory.calls == 0 and launcher.starts == 0
    assert not (tmp_path / "campaign").exists()


def test_acknowledgement_below_estimate_refused(worlds, tmp_path) -> None:
    spec = _spec(worlds)
    needed = cc.cents_up(cc.estimate_campaign(cp.plan_units(spec), spec, cc.load_rates()).total_usd)
    with pytest.raises(cc.CampaignRefused, match="below the estimate"):
        _run(spec, tmp_path, acknowledged_usd=needed - 0.01, cap_usd=10.0)
    result, _ = _run(spec, tmp_path, acknowledged_usd=needed, cap_usd=10.0)
    assert len(result.finished) == 2 and result.exit_code == 0


def test_cap_missing_or_below_estimate_refused(worlds, tmp_path) -> None:
    with pytest.raises(cc.CampaignRefused, match="needs a cap"):
        _run(_spec(worlds), tmp_path, acknowledged_usd=10.0)
    with pytest.raises(cc.CampaignRefused, match="cap \\$0.01 is below"):
        _run(_spec(worlds), tmp_path, acknowledged_usd=10.0, cap_usd=0.01)
    assert not (tmp_path / "campaign").exists()


def test_free_campaign_needs_no_acknowledgement(worlds, tmp_path) -> None:
    out = io.StringIO()
    result = cp.run_campaign(
        _spec(worlds, adapter="bm25-content", conditions=("stateless", "automatic-passive")),
        campaign_dir=tmp_path / "campaign",
        executor=cp.InProcessUnitExecutor(),
        stdout=out,
    )
    assert result.estimate.total_usd == 0 and result.estimate.fidelity == "free"
    assert len(result.finished) == 2 and result.exit_code == 0
    assert out.getvalue().startswith("Estimated $0.00 for 2 units")


def test_unknown_cost_refused_unless_allowed(worlds) -> None:
    rates = cc.load_rates()
    spec = _spec(worlds, model="open-model")
    estimate = cc.estimate_campaign(cp.plan_units(spec), spec, rates)
    assert estimate.fidelity == "unknown"
    with pytest.raises(cc.CampaignRefused, match="no rate"):
        cc.check_acknowledgement(estimate, 10.0, 10.0)
    cc.check_acknowledgement(estimate, 10.0, 10.0, allow_unknown=True)
    unpriced = _spec(worlds, adapter="mindgraph")
    assert cc.estimate_unit(worlds[0], unpriced, rates).fidelity == "unknown"


def test_dry_run_prints_plan_and_estimate_and_needs_nothing(worlds, tmp_path) -> None:
    result, out = _run(_spec(worlds), tmp_path, launcher=None, dry_run=True)
    lines = out.splitlines()
    assert sum(1 for line in lines if "\t$" in line) == 2
    assert any(line.startswith("Estimated $") for line in lines)
    assert lines[-1] == "Dry run: nothing was run."
    assert result.planned == 2 and not (tmp_path / "campaign").exists()


# ── guard while running ───────────────────────────────────────────────────────


def test_guard_stops_before_exceeding_cap(worlds, tmp_path) -> None:
    """Units spend $0.60 against a $0.50 estimate; the cap is $1.20; the margin is 1.25.

    Unit 1: 0 + 1.25 x 0.50 <= 1.20, so it runs. Unit 2: 0.60 + 0.625 > 1.20, so it stops.
    """
    rates = _flat_rates()
    spec = _spec(worlds, conditions=("automatic-passive",))
    result, out = _run(
        spec,
        tmp_path,
        launcher=FakeLauncher(usage_usd=0.6),
        rates=rates,
        acknowledged_usd=1.0,
        cap_usd=1.2,
    )
    first, second = cp.plan_units(spec)
    assert result.finished == [first.unit_id]
    assert result.stopped_at_cap and result.exit_code == 3
    assert result.stopped_reason.startswith("stopped_at_cap")
    assert result.spent_usd == pytest.approx(0.6)
    assert "stopped_at_cap" in out
    events = _ledger(tmp_path)
    assert [e["event"] for e in events] == ["started", "finished", "stopped_at_cap"]
    assert events[1]["spend_usd"] == pytest.approx(0.6)
    assert events[2]["unit_id"] == second.unit_id and events[2]["cap_usd"] == 1.2

    # Resuming asks again, for the remaining unit only, and a higher cap lets it run.
    with pytest.raises(cc.CampaignRefused) as refused:
        _run(spec, tmp_path, rates=rates, cap_usd=2.0)
    assert "for 1 remaining units" in str(refused.value)
    assert "Already spent in this campaign: $0.60." in str(refused.value)
    with pytest.raises(cc.CampaignRefused, match="below the spend so far"):
        _run(spec, tmp_path, rates=rates, acknowledged_usd=0.5, cap_usd=1.0)
    resumed, _ = _run(
        spec,
        tmp_path,
        launcher=FakeLauncher(usage_usd=0.6),
        rates=rates,
        acknowledged_usd=0.5,
        cap_usd=2.0,
    )
    assert resumed.skipped == [first.unit_id] and resumed.finished == [second.unit_id]
    assert resumed.spent_usd == pytest.approx(1.2) and resumed.exit_code == 0
    estimates = (tmp_path / "campaign" / "estimates.jsonl").read_text().splitlines()
    assert [json.loads(line)["remaining"]["units"] for line in estimates] == [2, 1]


def test_unit_limits_follow_remaining_budget(worlds, tmp_path) -> None:
    rates = _flat_rates(unit_usd=0.5, usd_per_token=1e-5)
    spec = _spec(worlds, conditions=("automatic-passive",))
    _run(
        spec,
        tmp_path,
        launcher=FakeLauncher(usage_usd=0.6),
        rates=rates,
        acknowledged_usd=1.0,
        cap_usd=1.2,
    )
    first = cp.plan_units(spec)[0]
    unit = cp.UnitSpec.from_dict(
        json.loads((tmp_path / "campaign" / "units" / first.unit_id / "unit.json").read_text())
    )
    # (1.20 left - 0.50 sentinel) / 1e-5 = 70,000 tokens, below sessions x 52,000.
    settings = json.loads(unit.adapter_env[cp.MINDGRAPH_SETTINGS_ENV])
    assert settings["max_extraction_tokens"] == 70000 < first.world.sessions * 52000
    started = next(e for e in _ledger(tmp_path) if e["event"] == "started")
    assert started["max_extraction_tokens"] == 70000
    assert started["estimate_usd"] == pytest.approx(0.5)

    # The agent limit: twice the agent estimate, but no more than is left after extraction.
    estimate = cc.UnitEstimate(0.30, 0.10, 0.01, "measured", sessions=10, extraction_runs=1)
    paid = _spec(worlds, model="strong-model")
    measured = cc.load_rates()
    assert cc.unit_limits(estimate, 10.0, measured, paid).max_inference_cost_usd == 0.2
    assert cc.unit_limits(estimate, 0.35, measured, paid).max_inference_cost_usd == (
        pytest.approx(0.04)
    )
    capped = _spec(
        worlds, model="strong-model", max_inference_cost_usd=0.05, max_extraction_tokens=1000
    )
    limits = cc.unit_limits(estimate, 10.0, measured, capped)
    assert limits.max_inference_cost_usd == 0.05 and limits.max_extraction_tokens == 1000
    assert cc.unit_limits(estimate, None, measured, paid).max_extraction_tokens == 520000


def test_interrupted_unit_without_usage_ledger_is_charged_its_estimate(worlds, tmp_path) -> None:
    rates = _flat_rates(unit_usd=0.5)
    spec = _spec(worlds, conditions=("automatic-passive",))
    first = cp.plan_units(spec)[0]
    with pytest.raises(KeyboardInterrupt):
        _run(
            spec,
            tmp_path,
            factory=Factory(die_on=first.unit_id),
            rates=rates,
            acknowledged_usd=1.0,
            cap_usd=5.0,
        )
    result, _ = _run(spec, tmp_path, rates=rates, acknowledged_usd=1.0, cap_usd=5.0)
    abandoned = next(e for e in _ledger(tmp_path) if e["event"] == "abandoned")
    assert abandoned["extraction_source"] == "estimate"
    assert abandoned["spend_usd"] == pytest.approx(0.5)
    # Both finished units are charged their estimate too: the fake server writes no ledger.
    assert result.spent_usd == pytest.approx(1.5)


def test_cap_equal_to_the_estimate_is_refused_and_the_required_cap_finishes(
    worlds, tmp_path
) -> None:
    """The between-unit rule keeps (safety - 1) x a unit in reserve; the preflight agrees.

    Two units at $0.50 each: the estimate is $1.00. With a $1.00 cap the second unit could
    never start (0.50 + 1.25 x 0.50 > 1.00), so that cap is refused up front. The required cap
    is 1.00 + 0.25 x 0.50 = $1.13, and with it both units run at exactly their estimate.
    """
    rates = _flat_rates()
    spec = _spec(worlds, conditions=("automatic-passive",))
    estimate = cc.estimate_campaign(cp.plan_units(spec), spec, rates)
    assert estimate.total_usd == pytest.approx(1.0)
    assert cc.required_cap(estimate) == pytest.approx(1.13)
    with pytest.raises(cc.CampaignRefused, match=r"margin on the largest unit \(\$1.13\)"):
        cc.check_acknowledgement(estimate, 1.0, 1.0)
    with pytest.raises(cc.CampaignRefused, match="--max-campaign-usd 1.13"):
        cc.check_acknowledgement(estimate, None, None)
    result, _ = _run(
        spec,
        tmp_path,
        launcher=FakeLauncher(usage_usd=0.5),
        rates=rates,
        acknowledged_usd=1.0,
        cap_usd=cc.required_cap(estimate),
    )
    assert len(result.finished) == 2 and not result.stopped_at_cap and result.exit_code == 0


def test_the_required_cap_adds_the_guard_headroom(worlds) -> None:
    """The budget sweep's guard headroom sits on top of the estimate and the 0.25 x margin."""
    rates = _flat_rates()
    spec = _spec(worlds, conditions=("automatic-passive",))
    estimate = cc.estimate_campaign(cp.plan_units(spec), spec, rates)
    assert cc.required_cap(estimate, headroom_usd=0.3) == pytest.approx(1.43)
    assert cc.required_cap(estimate, headroom_usd=0.0) == cc.required_cap(estimate)
    with pytest.raises(cc.CampaignRefused, match=r"plus the \$0.30 guard headroom \(\$1.43\)"):
        cc.check_acknowledgement(estimate, 1.0, 1.13, headroom_usd=0.3)
    with pytest.raises(cc.CampaignRefused, match="--max-campaign-usd 1.43"):
        cc.check_acknowledgement(estimate, None, None, headroom_usd=0.3)
    cc.check_acknowledgement(estimate, 1.0, 1.43, headroom_usd=0.3)


def test_unit_killed_after_its_last_row_is_recovered_not_rerun(worlds, tmp_path) -> None:
    rates = _flat_rates()
    spec = _spec(worlds, conditions=("automatic-passive",))
    _run(
        spec,
        tmp_path,
        launcher=FakeLauncher(usage_usd=0.5),
        rates=rates,
        acknowledged_usd=1.0,
        cap_usd=2.0,
    )
    ledger = tmp_path / "campaign" / "ledger.jsonl"
    events = [json.loads(line) for line in ledger.read_text().splitlines()]
    last = cp.plan_units(spec)[-1].unit_id
    # The process died between the unit's last row and its "finished" event.
    kept = [e for e in events if not (e["unit_id"] == last and e["event"] == "finished")]
    ledger.write_text("".join(json.dumps(e) + "\n" for e in kept))
    factory, launcher = Factory(), FakeLauncher(usage_usd=0.5)
    result, _ = _run(spec, tmp_path, factory=factory, launcher=launcher, rates=rates)
    assert factory.calls == 0 and launcher.starts == 0
    assert last in result.skipped and not result.finished
    recovered = _ledger(tmp_path)[-1]
    assert recovered["event"] == "finished" and recovered["recovered"] is True
    assert recovered["unit_id"] == last and recovered["spend_usd"] == pytest.approx(0.5)
    assert result.spent_usd == pytest.approx(1.0)


def test_unit_spend_counts_replicates_and_charges_unreported_agent_cost(tmp_path) -> None:
    estimate = cc.UnitEstimate(0.0, 0.40, 0.0, "measured", agent_calls=4)
    reported = [
        {
            "metrics": {
                "model_calls": 2,
                "provider_cost_observations": 2,
                "estimated_inference_cost_usd": 0.10,
                "replicate_inference_cost_usd": 0.05,
            }
        }
    ]
    spend = cp._unit_spend(tmp_path, reported, estimate)
    assert spend["agent_usd"] == pytest.approx(0.15) and spend["agent_source"] == "provider"
    # Calls were made but the provider reported no cost: charge the estimate, not $0.
    silent = [{"metrics": {"model_calls": 2, "provider_cost_observations": 0}}]
    spend = cp._unit_spend(tmp_path, silent, estimate)
    assert spend["agent_usd"] == pytest.approx(0.40) and spend["agent_source"] == "estimate"
    # A free model (estimate $0) stays at $0.
    free = cc.UnitEstimate(0.0, 0.0, 0.0, "free")
    assert cp._unit_spend(tmp_path, silent, free)["agent_usd"] == 0.0


def test_in_process_executor_resets_the_extraction_token_count(worlds, tmp_path) -> None:
    from cogmembench.substrate.mindgraph_natural import MindGraphNaturalAdapter

    seen: list[int] = []

    class Recorder:
        def run(self, path):
            seen.append(MindGraphNaturalAdapter.extraction_tokens_used)
            MindGraphNaturalAdapter.extraction_tokens_used += 1000
            return {}

    unit = cp.plan_units(_spec(worlds, conditions=("automatic-passive",)))[0]
    executor = cp.InProcessUnitExecutor(lambda **kwargs: Recorder())
    try:
        for _ in range(2):
            executor.execute(unit, unit_dir=tmp_path, results_root=tmp_path, env={})
    finally:
        MindGraphNaturalAdapter.extraction_tokens_used = 0
    assert seen == [0, 0]
