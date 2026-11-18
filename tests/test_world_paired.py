"""World-clustered analysis: paired differences, bootstrap, sign-flip, variance components
and design power. Synthetic rows with known components; no model calls."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from cogmembench.evaluators.outcome_v2 import SCORING_VERSION
from cogmembench.reports import compare_repetitions
from cogmembench.reports.power import (
    build_design_power,
    build_power_analysis,
    design_variance,
    minimum_detectable_effect,
    optimal_extractions,
    required_worlds_for_design,
)
from cogmembench.reports.world_paired import (
    Observation,
    build_paired_analysis,
    contrast_components,
    observations_from_replay_file,
    observations_from_rows,
    render_paired_markdown,
    sign_flip_test,
    variance_components,
    world_bootstrap_ci,
    world_differences,
    world_means,
)

ROOT = Path(__file__).resolve().parents[1]


def obs(world, extraction, values, *, arm="t", family="f"):
    return [Observation(family, world, arm, extraction, i, v) for i, v in enumerate(values)]


def simulate(rng, *, worlds, extractions, trials, s_w, s_e, s_a, arm="t", effects=None, mu=0.5):
    """y_wea = mu + u_w + v_we + e_wea with normal components (variances s_w, s_e, s_a)."""
    out = []
    for w in range(worlds):
        u = rng.gauss(0, math.sqrt(s_w)) if effects is None else effects[w]
        count = extractions(w) if callable(extractions) else extractions
        for e in range(count):
            v = rng.gauss(0, math.sqrt(s_e))
            n = trials(w, e) if callable(trials) else trials
            for a in range(n):
                y = mu + u + v + rng.gauss(0, math.sqrt(s_a))
                out.append(Observation(f"fam{w % 3}", f"w{w:03d}", arm, f"x{e}", a, y))
    return out


# ── variance components ──────────────────────────────────────────────────────


def test_components_exact_agent_term_with_unequal_trials():
    """Agent 0.02 from x0 = [1, 0.8]; extraction means 0.9 and 0.2 (x1 has one trial).

    S_e = 2 x 0.35^2 = 0.245 on 1 df. The agent term is (1 - 1/2) x (1/2 + 1/1) = 0.75 times
    the agent variance, so extraction = 0.245 - 0.75 x 0.02 = 0.23.
    """
    components = variance_components(obs("A", "x0", [1, 0.8]) + obs("A", "x1", [0.2]))
    assert components.agent == pytest.approx(0.02)
    assert components.extraction == pytest.approx(0.23)
    assert components.extraction_label == "extraction"


def test_components_exact_small_case():
    # World A: extractions 1,1 and 0,0; world B: 1,1 twice. Agent 0, extraction 0.25.
    data = obs("A", "x0", [1, 1]) + obs("A", "x1", [0, 0]) + obs("B", "x0", [1, 1])
    data += obs("B", "x1", [1, 1])
    comp = variance_components(data)
    assert comp.agent == 0.0
    assert comp.extraction == pytest.approx(0.25)
    # Variance of world means (0.5, 1.0) is 0.125; expected noise is 0.25 / 2.
    assert comp.world == pytest.approx(0.0)
    assert comp.truncated == []
    assert comp.worlds == 2 and comp.observations == 8


def test_components_truncate_at_zero_and_record_it():
    data = obs("A", "x0", [1, 0]) + obs("A", "x1", [0, 1])
    data += obs("B", "x0", [1, 0]) + obs("B", "x1", [0, 1])
    comp = variance_components(data)
    assert comp.agent == pytest.approx(0.5)
    assert comp.extraction == 0.0
    assert comp.world == 0.0
    assert set(comp.truncated) == {"extraction", "world"}


def test_components_recover_known_values_balanced():
    rng = random.Random(7)
    data = simulate(rng, worlds=600, extractions=3, trials=4, s_w=0.04, s_e=0.01, s_a=0.0025)
    comp = variance_components(data)
    assert comp.agent == pytest.approx(0.0025, rel=0.08)
    assert comp.extraction == pytest.approx(0.01, rel=0.15)
    assert comp.world == pytest.approx(0.04, rel=0.15)
    assert comp.extraction_label == "extraction" and comp.world_label == "world"


def test_components_recover_known_values_unbalanced():
    rng = random.Random(11)
    data = simulate(
        rng,
        worlds=800,
        extractions=lambda w: 2 + w % 3,
        trials=lambda w, e: 1 + (w + e) % 4,
        s_w=0.03,
        s_e=0.02,
        s_a=0.01,
    )
    comp = variance_components(data)
    assert comp.agent == pytest.approx(0.01, rel=0.1)
    assert comp.extraction == pytest.approx(0.02, rel=0.15)
    assert comp.world == pytest.approx(0.03, rel=0.15)
    assert 2 < comp.mean_extractions < 4


def test_components_unidentifiable_terms_are_none_with_reasons():
    rng = random.Random(3)
    one_extraction = simulate(rng, worlds=50, extractions=1, trials=3, s_w=0.04, s_e=0.01, s_a=0.01)
    comp = variance_components(one_extraction)
    assert comp.extraction is None
    assert comp.reasons["extraction"] == "one extraction per world"
    assert comp.world_label == "world_plus_extraction"

    one_trial = simulate(rng, worlds=50, extractions=2, trials=1, s_w=0.04, s_e=0.01, s_a=0.01)
    comp = variance_components(one_trial)
    assert comp.agent is None
    assert comp.reasons["agent"] == "one agent trial per extraction"
    assert comp.extraction_label == "extraction_plus_agent"

    borrowed = variance_components(one_trial, agent_variance=0.01)
    assert borrowed.agent == 0.01 and borrowed.borrowed == {"agent": 0.01}
    assert borrowed.extraction_label == "extraction"

    single = variance_components(obs("A", "x0", [0.5]))
    assert single.world is None and single.world_label == "world"
    assert single.reasons["world"] == "fewer than two worlds"


# ── means, pairing ───────────────────────────────────────────────────────────


def test_world_means_weigh_each_extraction_equally():
    data = obs("A", "x0", [1, 1, 1, 1]) + obs("A", "x1", [0])
    assert world_means(data) == {"A": ("f", 0.5)}


def test_world_differences_drop_unpaired_worlds_with_warnings():
    treatment = obs("A", "x0", [1]) + obs("B", "x0", [1]) + obs("C", "x0", [0.5])
    baseline = obs("A", "x9", [0], arm="b") + obs("B", "x9", [0.5], arm="b")
    baseline += obs("D", "x9", [0], arm="b")
    paired = world_differences(treatment, baseline)
    assert paired.worlds == ["A", "B"]
    assert paired.differences == [1.0, 0.5]
    assert any("C" in w for w in paired.warnings) and any("D" in w for w in paired.warnings)


def test_pair_on_extraction_needs_matching_keys_and_cancels_extraction():
    treatment = obs("A", "g1", [0.9]) + obs("A", "g2", [0.3])
    baseline = obs("A", "g1", [0.8], arm="b") + obs("A", "g2", [0.2], arm="b")
    paired = world_differences(treatment, baseline, pair_on="extraction")
    assert paired.differences == [pytest.approx(0.1)]
    with pytest.raises(ValueError, match="same extractions"):
        world_differences(treatment, obs("A", "g1", [0.8], arm="b"), pair_on="extraction")
    with pytest.raises(ValueError, match="pair_on"):
        world_differences(treatment, baseline, pair_on="trial")


def test_family_mismatch_is_refused():
    with pytest.raises(ValueError, match="families"):
        world_differences(obs("A", "x0", [1]), obs("A", "x0", [1], arm="b", family="g"))


# ── inference ────────────────────────────────────────────────────────────────


def test_sign_flip_exact_values():
    assert sign_flip_test([1.0, 1.0, 1.0]) == {
        "method": "exact",
        "p_value": 0.25,
        "draws": 8,
        "worlds": 3,
    }
    assert sign_flip_test([1.0, -1.0])["p_value"] == 1.0
    # Only all-plus and all-minus reach |sum| = 1.0; the next largest is 0.8.
    p = sign_flip_test([0.1, 0.2, 0.3, 0.4])["p_value"]
    assert p == 2 / 16
    assert sign_flip_test([])["p_value"] is None


def test_sign_flip_monte_carlo_above_exact_limit():
    result = sign_flip_test([0.1] * 20, draws=2000)
    assert result["method"] == "monte_carlo"
    # Only the all-plus and all-minus patterns reach |mean| = 0.1.
    assert result["p_value"] < 0.01
    assert result == sign_flip_test([0.1] * 20, draws=2000)
    null = sign_flip_test([(-1) ** i * 0.1 for i in range(20)], draws=2000)
    assert null["p_value"] == 1.0


def test_bootstrap_is_seeded_and_stratified_by_family():
    differences = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0]
    families = ["a", "a", "a", "b", "b", "b"]
    # Within-family resampling of constant families keeps every replicate mean at 0.5.
    assert world_bootstrap_ci(differences, families, iterations=500) == (0.5, 0.5)
    low, high = world_bootstrap_ci(differences, families, iterations=500, stratify=False)
    assert low < 0.5 < high
    assert world_bootstrap_ci([0.2, 0.4], iterations=200, seed=5) == world_bootstrap_ci(
        [0.2, 0.4], iterations=200, seed=5
    )
    assert world_bootstrap_ci([]) is None
    with pytest.raises(ValueError):
        world_bootstrap_ci([0.1], ["a", "b"])


def test_bootstrap_covers_true_mean_at_about_nominal_rate():
    rng = random.Random(21)
    covered = 0
    for _ in range(60):
        differences = [rng.gauss(0.1, 0.2) for _ in range(30)]
        low, high = world_bootstrap_ci(differences, iterations=400, seed=rng.randrange(10**6))
        covered += low <= 0.1 <= high
    assert covered >= 50


# ── contrast and design ──────────────────────────────────────────────────────


def test_contrast_interaction_recovered_one_extracted():
    rng = random.Random(5)
    worlds, tau2 = 1200, 0.02
    base = [rng.gauss(0, 0.2) for _ in range(worlds)]
    shift = [b + rng.gauss(0, math.sqrt(tau2)) for b in base]
    treatment = simulate(
        rng, worlds=worlds, extractions=2, trials=2, s_w=0, s_e=0.015, s_a=0.002, effects=shift
    )
    baseline = simulate(
        rng,
        worlds=worlds,
        extractions=1,
        trials=2,
        s_w=0,
        s_e=0.0,
        s_a=0.002,
        effects=base,
        arm="b",
    )
    paired = world_differences(treatment, baseline)
    result = contrast_components(treatment, baseline, paired, baseline_extraction_variance=0.0)
    assert result["interaction"] == pytest.approx(tau2, rel=0.2)
    assert result["interaction_is_upper_bound"] is False


def test_contrast_upper_bound_when_noise_unidentifiable():
    rng = random.Random(9)
    treatment = simulate(rng, worlds=40, extractions=1, trials=1, s_w=0.04, s_e=0.01, s_a=0.01)
    baseline = simulate(
        rng, worlds=40, extractions=1, trials=1, s_w=0.04, s_e=0.0, s_a=0.01, arm="b"
    )
    result = contrast_components(treatment, baseline, world_differences(treatment, baseline))
    assert result["interaction_is_upper_bound"] is True
    borrowed = contrast_components(
        treatment,
        baseline,
        world_differences(treatment, baseline),
        treatment_components=variance_components(treatment, agent_variance=0.01),
        baseline_components=variance_components(baseline, agent_variance=0.01),
        treatment_extraction_variance=0.01,
        baseline_extraction_variance=0.0,
    )
    assert borrowed["interaction_is_upper_bound"] is False
    assert borrowed["noise"]["treatment"] == pytest.approx(0.02)
    assert borrowed["noise"]["baseline"] == pytest.approx(0.01)


def test_design_variance_formulas():
    kw = {"interaction": 0.04, "extraction": 0.015, "agent": 0.002}
    assert design_variance(**kw, extractions=2, agent_trials=1, contrast="one-extracted") == (
        pytest.approx(0.04 + 0.0075 + 0.001 + 0.002)
    )
    assert design_variance(
        **kw, extractions=2, agent_trials=1, contrast="one-extracted", control_agent=0.0
    ) == pytest.approx(0.0485)
    assert design_variance(
        **kw, extractions=3, agent_trials=2, contrast="both-extracted"
    ) == pytest.approx(0.04 + 0.01 + 2 * 0.002 / 6)
    assert design_variance(**kw, extractions=1, agent_trials=3, contrast="same-graph") == (
        pytest.approx(0.04 + 2 * 0.002 / 3)
    )
    with pytest.raises(ValueError):
        design_variance(**kw, extractions=1, agent_trials=1, contrast="other")
    with pytest.raises(ValueError):
        design_variance(**kw, extractions=0, agent_trials=1, contrast="same-graph")


def test_required_worlds_and_mde_are_inverse():
    variance = 0.0606
    n = required_worlds_for_design(0.10, variance)
    z = 1.959963984540054 + 0.8416212335729143
    assert n == math.ceil(z**2 * variance / 0.01 + 1.959963984540054**2 / 2)
    assert n == 50
    mde = minimum_detectable_effect(n, variance)
    assert mde <= 0.10 and minimum_detectable_effect(n - 1, variance) > 0.10
    assert minimum_detectable_effect(1, variance) is None
    assert required_worlds_for_design(0.1, 0.0) == 2
    assert required_worlds_for_design(0.1, variance, comparisons=3) > n


def test_optimal_extractions_minimises_cost():
    kw = {"interaction": 0.017, "extraction": 0.015, "agent": 0.0015, "agent_trials": 1}
    best = optimal_extractions(
        **kw, cost_per_world_usd=0.05, cost_per_extraction_usd=0.6, contrast="both-extracted"
    )
    expected = math.sqrt((0.015 + 0.0015) * 0.05 / (0.017 * 0.6))
    assert best == pytest.approx(expected)
    assert (
        optimal_extractions(
            **kw, cost_per_world_usd=1, cost_per_extraction_usd=1, contrast="same-graph"
        )
        is None
    )


def test_build_design_power_rows_and_costs():
    design = build_design_power(
        {"interaction": 0.042, "extraction": 0.015, "agent": 0.0015},
        effects=(0.05, 0.10),
        extractions=(1, 2),
        agent_trials=(1,),
        contrast="both-extracted",
        observed_worlds=9,
        costs={"per_world_usd": 0.01, "per_extraction_usd": 0.6},
    )
    first = design["rows"][0]
    assert first["required_worlds"]["0.1"] == required_worlds_for_design(0.1, first["variance"])
    assert first["extractions_needed"]["0.1"] == first["required_worlds"]["0.1"] * 2
    assert first["cost_usd"]["0.1"] == pytest.approx(first["required_worlds"]["0.1"] * 1.21)
    assert design["optimal_extractions"]["1"] > 0


# ── loaders ──────────────────────────────────────────────────────────────────


def row(world, condition, value, **extra):
    data = {
        "scenario_id": world,
        "family": "f",
        "condition": condition,
        "valid": True,
        "evaluation": {"scoring_version": SCORING_VERSION, "metrics": {"answer_accuracy": value}},
    }
    data.update(extra)
    return data


def test_observations_from_rows_stored_metrics_and_replicates():
    rows = [
        row(
            "A",
            "automatic-passive",
            0.5,
            extraction_index=1,
            evaluation_replicates=[{"metrics": {"answer_accuracy": 0.7}}],
        ),
        row("A", "stateless", 0.1),
        {"scenario_id": "B", "condition": "automatic-passive", "valid": False, "error": "x"},
    ]
    missing: list = []
    result = observations_from_rows(
        rows, arm="mg", condition="automatic-passive", extraction="ignored", missing=missing
    )
    assert result == [
        Observation("f", "A", "mg", "x1", 0, 0.5),
        Observation("f", "A", "mg", "x1", 1, 0.7),
    ]
    assert missing == [{"arm": "mg", "world": "B", "condition": "automatic-passive", "error": "x"}]
    labelled = observations_from_rows(rows[1:2], arm="s", extraction="run2")
    assert labelled[0].extraction == "run2"
    with pytest.raises(ValueError, match="scoring version"):
        observations_from_rows(rows, arm="mg", scoring_version="natural-v0")


def test_observations_refuse_other_scoring_versions_and_merged_extractions():
    old = row("A", "automatic-passive", 0.9)
    old["evaluation"]["scoring_version"] = "pre-natural-v0"
    with pytest.raises(ValueError, match="scored with 'pre-natural-v0'"):
        observations_from_rows([old], arm="mg")
    # Two runs of one world without extraction_index would become one cell.
    twice = [row("A", "automatic-passive", 0.5), row("A", "automatic-passive", 0.7)]
    with pytest.raises(ValueError, match="merged into one extraction"):
        observations_from_rows(twice, arm="mg")
    keyed = observations_from_rows(twice[:1], arm="mg", extraction="run1")
    keyed += observations_from_rows(twice[1:], arm="mg", extraction="run2")
    assert {o.extraction for o in keyed} == {"run1", "run2"}


def test_observations_from_rows_rescore_checks_world_hash():
    from cogmembench.scenarios.schema import load_jsonl

    bank = ROOT / "scenarios/diagnostic/natural-bank-20261112"
    scenario = load_jsonl(bank / "recursive-20261112-00.jsonl")[0]
    raw = ROOT / "results/raw/natural-bank-20261112/third-recursive-20261112-00.jsonl"
    rows = [json.loads(line) for line in raw.read_text().splitlines()]
    scenarios = {scenario.public.scenario_id: scenario}
    values = observations_from_rows(
        rows, arm="mg", condition="automatic-passive", scenarios=scenarios
    )
    assert len(values) == 1 and 0 <= values[0].value <= 1
    with pytest.raises(ValueError, match="no scenario"):
        observations_from_rows(rows, arm="mg")
    rows[0]["scenario_public_hash"] = "0" * 64
    with pytest.raises(ValueError, match="another version"):
        observations_from_rows(rows[:1], arm="mg", scenarios=scenarios)
    with pytest.raises(ValueError, match="verdicts"):
        observations_from_rows(rows, arm="mg", metric="answer_accuracy_judged")


def test_rows_that_share_an_id_but_not_a_hash_are_not_paired():
    # The bank and nickname worlds share ids; stored evaluations must not pair them.
    bank = row("w1", "automatic-passive", 0.9, scenario_public_hash="A" * 64)
    nick = row("w1", "stateless", 0.1, scenario_public_hash="B" * 64)
    treatment = observations_from_rows([bank], arm="t")
    baseline = observations_from_rows([nick], arm="b")
    assert treatment[0].world_hash == "A" * 64
    with pytest.raises(ValueError, match="two public hashes"):
        world_differences(treatment, baseline)
    with pytest.raises(ValueError, match="two public hashes"):
        observations_from_rows(
            [{**bank, "extraction_index": 0}, {**nick, "extraction_index": 1}], arm="t"
        )
    same = observations_from_rows([{**nick, "scenario_public_hash": "A" * 64}], arm="b")
    assert world_differences(treatment, same).differences == [pytest.approx(0.8)]


def test_stored_rows_are_matched_to_given_worlds_by_hash():
    from cogmembench.scenarios.schema import load_jsonl

    bank = ROOT / "scenarios/diagnostic/natural-bank-20261112"
    scenario = load_jsonl(bank / "recursive-20261112-00.jsonl")[0]
    world = scenario.public.scenario_id
    stored = row(world, "automatic-passive", 0.5, scenario_public_hash="0" * 64)
    with pytest.raises(ValueError, match="another version"):
        observations_from_rows([stored], arm="mg", scenarios={world: scenario})
    stored["scenario_public_hash"] = scenario.public_hash()
    (value,) = observations_from_rows([stored], arm="mg", scenarios={world: scenario})
    assert value.world_hash == scenario.public_hash()


def test_observations_rescore_through_trial_io_under_either_scoring_version():
    from cogmembench.evaluators import trial_io

    bank = ROOT / "scenarios/diagnostic/natural-bank-20261112"
    scenarios = {s.public.scenario_id: s for s in trial_io.load_scenarios([bank])}
    raw = ROOT / "results/raw/natural-bank-20261112/third-recursive-20261112-00.jsonl"
    rows = trial_io.load_trials([raw])
    by_version = {
        version: observations_from_rows(
            rows,
            arm="mg",
            condition="automatic-passive",
            scenarios=scenarios,
            scoring_version=version,
        )
        for version in ("natural-v1", "natural-v2")
    }
    # p2 showed every committed answer scores the same under both versions.
    assert by_version["natural-v1"] == by_version["natural-v2"]
    # A stored natural-v1 evaluation is rescored, not reused, for a natural-v2 analysis.
    stored = row(
        "recursive-20261112-00",
        "automatic-passive",
        0.123,
        evaluation={"scoring_version": "natural-v1", "metrics": {"answer_accuracy": 0.123}},
    )
    with pytest.raises(ValueError, match="scored with 'natural-v1', not 'natural-v2'"):
        observations_from_rows([stored], arm="mg", scoring_version="natural-v2")
    rows[0]["scenario_public_hash"] = "0" * 64
    with pytest.raises(trial_io.HashMismatch):
        observations_from_rows(rows[:1], arm="mg", scenarios=scenarios)


def test_a_judged_metric_needs_every_stored_judged_score_complete():
    complete = row("A", "automatic-passive", 0.5)
    complete["evaluation"]["metrics"]["answer_accuracy_judged"] = 0.6
    incomplete = row("B", "automatic-passive", 0.5)
    incomplete["evaluation"]["judged"] = {"complete": False}
    judged = observations_from_rows([complete], arm="mg", metric="answer_accuracy_judged")
    assert [o.value for o in judged] == [0.6]
    with pytest.raises(ValueError, match="1 of 2 valid trials have no complete judged score"):
        observations_from_rows(
            [complete, incomplete],
            arm="mg",
            metric="answer_accuracy_judged",
            extraction="run1",
        )


def test_observations_from_replay_file(tmp_path):
    path = tmp_path / "w.json"
    document = {
        "world": "W",
        "scoring_version": SCORING_VERSION,
        "arms": {"five": {"trials": [{"metrics": {"answer_accuracy": v}} for v in (0.5, 0.75)]}},
    }
    path.write_text(json.dumps(document))
    result = observations_from_replay_file(path, arm_label="r5", replay_arm="five", family="fam")
    assert result == [
        Observation("fam", "W", "r5", "x0", 0, 0.5),
        Observation("fam", "W", "r5", "x0", 1, 0.75),
    ]
    with pytest.raises(ValueError, match="no replay arm"):
        observations_from_replay_file(path, arm_label="r", replay_arm="zero")
    document["scoring_version"] = "natural-v0"
    path.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="scored with"):
        observations_from_replay_file(path, arm_label="r", replay_arm="five")


# ── assembled analysis ───────────────────────────────────────────────────────


def test_build_paired_analysis_end_to_end():
    rng = random.Random(13)
    base = [rng.gauss(0, 0.2) for _ in range(12)]
    treatment = simulate(
        rng,
        worlds=12,
        extractions=2,
        trials=2,
        s_w=0,
        s_e=0.01,
        s_a=0.002,
        effects=[b + 0.1 for b in base],
    )
    baseline = simulate(
        rng, worlds=12, extractions=1, trials=1, s_w=0, s_e=0, s_a=0.002, effects=base, arm="b"
    )
    analysis = build_paired_analysis(treatment, baseline, iterations=500, baseline_extracts=False)
    assert analysis["treatment"] == "t" and analysis["baseline"] == "b"
    assert analysis["contrast"] == "one-extracted"
    assert not any("taken as 0" in w for w in analysis["warnings"])
    assert len(analysis["per_world"]) == 12
    assert analysis["mean_difference"] == pytest.approx(0.1, abs=0.06)
    low, high = analysis["bootstrap"]["ci"]
    assert low < analysis["mean_difference"] < high
    assert analysis["sign_flip"]["method"] == "exact"
    assert set(analysis["by_family"]) == {"fam0", "fam1", "fam2"}
    assert analysis["design"]["rows"][0]["extractions"] == 1
    assert analysis["scoring_version"] == SCORING_VERSION
    json.dumps(analysis)
    markdown = render_paired_markdown(analysis)
    assert "t minus b, by world" in markdown and "| E | A |" in markdown

    same = build_paired_analysis(treatment, _rearm(treatment), pair_on="extraction", iterations=100)
    assert same["contrast"] == "same-graph"
    assert same["mean_difference"] == pytest.approx(0.0)
    both = build_paired_analysis(
        treatment, baseline, iterations=100, baseline_extraction_variance=0.01
    )
    assert both["contrast"] == "both-extracted"
    with pytest.raises(ValueError, match="different arms"):
        build_paired_analysis(treatment, treatment, iterations=10)
    with pytest.raises(ValueError, match="needs a baseline that does not extract"):
        build_paired_analysis(
            treatment, baseline, iterations=10, contrast="one-extracted", baseline_extracts=True
        )
    with pytest.raises(ValueError, match="contrast"):
        build_paired_analysis(treatment, baseline, iterations=10, contrast="nope")


def test_auto_contrast_does_not_assume_a_once_extracted_baseline_is_a_control():
    """An extracting baseline run once per world shows no extraction variance. Auto must not
    read that as "does not extract": its extraction noise would land in tau2 unflagged."""
    rng = random.Random(5)
    base = [rng.gauss(0, 0.2) for _ in range(30)]
    treatment = simulate(
        rng, worlds=30, extractions=3, trials=1, s_w=0, s_e=0.1, s_a=0, effects=base
    )
    baseline = simulate(
        rng, worlds=30, extractions=1, trials=1, s_w=0, s_e=0.3, s_a=0, effects=base, arm="b"
    )
    auto = build_paired_analysis(treatment, baseline, iterations=50)
    assert auto["contrast"] == "both-extracted"
    assert auto["components"]["contrast"]["interaction_is_upper_bound"] is True
    assert any("could not tell whether the baseline extracts" in w for w in auto["warnings"])
    # Forcing one-extracted without saying the baseline is a control: flagged, not silent.
    forced = build_paired_analysis(treatment, baseline, iterations=50, contrast="one-extracted")
    assert forced["components"]["contrast"]["interaction_is_upper_bound"] is True
    assert any("taken as 0" in w for w in forced["warnings"])


def test_control_rerun_per_unit_is_read_as_agent_trials():
    """A transcript control stamped x0..x2 by a campaign: its spread is agent noise only."""
    rng = random.Random(9)
    base = [rng.gauss(0, 0.2) for _ in range(20)]
    treatment = simulate(
        rng, worlds=20, extractions=3, trials=1, s_w=0, s_e=0.05, s_a=0, effects=base
    )
    control = simulate(
        rng, worlds=20, extractions=3, trials=1, s_w=0, s_e=0, s_a=0.04, effects=base, arm="b"
    )
    analysis = build_paired_analysis(treatment, control, iterations=50, baseline_extracts=False)
    assert analysis["contrast"] == "one-extracted"
    baseline = analysis["components"]["baseline"]
    assert baseline["extraction"] is None and baseline["mean_extractions"] == 1
    assert baseline["mean_agent_trials"] == 3 and baseline["agent"] is not None
    with pytest.raises(ValueError, match="needs a baseline that extracts"):
        build_paired_analysis(
            treatment, control, iterations=10, contrast="both-extracted", baseline_extracts=False
        )


def _rearm(observations):
    return [
        Observation(o.family, o.world, "b", o.extraction, o.agent_trial, o.value)
        for o in observations
    ]


def test_analysis_warns_when_design_leaves_terms_out():
    treatment = [o for w in "ABC" for o in obs(w, "x0", [0.2 + 0.1 * "ABC".index(w)])]
    baseline = [o for w in "ABC" for o in obs(w, "x0", [0.1], arm="b")]
    analysis = build_paired_analysis(treatment, baseline, iterations=50)
    joined = " ".join(analysis["warnings"])
    assert "extraction variance is not identifiable" in joined
    assert "agent variance is not identifiable" in joined
    assert "upper bound" in joined


# ── power.build_power_analysis and repetitions: defaults unchanged ──────────


def _power_rows():
    rows = []
    for i in range(6):
        for cond, v in (
            ("stateless", 0.1 * (i % 3)),
            ("automatic-passive", 0.1 * (i % 3) + 0.2 + 0.05 * (i % 2)),
        ):
            rows.append(
                {
                    "scenario_id": f"w{i}",
                    "condition": cond,
                    "valid": True,
                    "difficulty_tier": "hard" if i < 4 else "easy",
                    "evaluation": {
                        "scoring_version": SCORING_VERSION,
                        "metrics": {"answer_accuracy": v},
                    },
                }
            )
    return rows


FROZEN_POWER = {
    "schema_version": 1,
    "method": "two-sided paired normal approximation at the scenario/world unit",
    "metric": "answer_accuracy",
    "contrast": {"treatment": "automatic-passive", "baseline": "stateless"},
    "tier_field": "difficulty_tier",
    "minimum_effect": 0.1,
    "alpha_familywise": 0.05,
    "target_power": 0.8,
    "multiplicity": {"method": "Bonferroni", "comparisons": 1, "per_comparison_alpha": 0.05},
    "minimum_pilot_pairs_per_tier": 12,
    "frozen_pilot": False,
    "publication_ready": False,
    "tiers": {
        "easy": {
            "pilot_pairs": 2,
            "observed_mean_difference": 0.22500000000000003,
            "observed_paired_sd": 0.03535533905932735,
            "planning_sd": 0.03535533905932735,
            "required_worlds": 2,
            "status": "provisional",
        },
        "hard": {
            "pilot_pairs": 4,
            "observed_mean_difference": 0.225,
            "observed_paired_sd": 0.02886751345948128,
            "planning_sd": 0.02886751345948128,
            "required_worlds": 2,
            "status": "provisional",
        },
    },
    "interpretation": "Provisional planning output; do not freeze publication sample sizes from it.",
}


def test_build_power_analysis_unchanged_without_design():
    # Frozen from origin/main's power.py on the same rows.
    result = build_power_analysis(
        _power_rows(),
        metric="answer_accuracy",
        treatment="automatic-passive",
        baseline="stateless",
        minimum_effect=0.1,
    )
    assert result == FROZEN_POWER


def test_design_section_from_rows_with_extraction_index():
    rows = []
    rng = random.Random(17)
    for i in range(10):
        world = rng.gauss(0.5, 0.15)
        rows.append(row(f"w{i}", "stateless", world - 0.1))
        rows[-1]["family"] = "f"
        for e in range(2):
            extraction = rng.gauss(0, 0.1)
            rows.append(
                row(
                    f"w{i}",
                    "automatic-passive",
                    world + extraction,
                    extraction_index=e,
                    evaluation_replicates=[
                        {"metrics": {"answer_accuracy": world + extraction + 0.02}}
                    ],
                )
            )
    rows.append(
        {
            "scenario_id": "w0",
            "condition": "automatic-passive",
            "valid": True,
            "evaluation": {"metrics": {}},
        }
    )
    result = build_power_analysis(
        rows,
        metric="answer_accuracy",
        treatment="automatic-passive",
        baseline="stateless",
        minimum_effect=0.1,
        design_extractions=(1, 2, 3),
        design_agent_trials=(1, 2),
        contrast="one-extracted",
    )
    assert {key: result[key] for key in FROZEN_POWER} == {
        key: value for key, value in result.items() if key != "design"
    }
    design = result["design"]
    treatment = design["treatment_components"]
    assert treatment["mean_extractions"] == 2 and treatment["mean_agent_trials"] == 2
    assert treatment["agent"] == pytest.approx(0.0002)
    assert treatment["extraction"] is not None
    table = design["table"]
    assert [(r["extractions"], r["agent_trials"]) for r in table["rows"]] == [
        (1, 1),
        (1, 2),
        (2, 1),
        (2, 2),
        (3, 1),
        (3, 2),
    ]
    assert table["observed_worlds"] == 10


def test_design_section_withholds_e_gt_1_when_extraction_is_unidentified():
    """One extraction per world, one agent trial: the usual existing run."""
    rng = random.Random(23)
    rows = []
    for i in range(20):
        world = rng.gauss(0.5, 0.15)
        rows.append(row(f"w{i}", "transcript", world))
        rows.append(row(f"w{i}", "automatic-passive", world + 0.05 + rng.gauss(0, 0.2)))
    common = {
        "metric": "answer_accuracy",
        "treatment": "automatic-passive",
        "baseline": "transcript",
        "minimum_effect": 0.1,
        "design_extractions": (1, 3),
        "contrast": "one-extracted",
    }
    design = build_power_analysis(rows, **common)["design"]
    assert design["table"] is None and design["withheld_for"] == ["extraction", "agent"]
    assert design["interaction_is_upper_bound"] is True
    assert any("extraction variance is not identifiable" in w for w in design["warnings"])
    assert any("upper bound" in w for w in design["warnings"])
    # Given borrowed terms (for example the bank's 0.0150), the table distinguishes E.
    given = build_power_analysis(rows, extraction_variance=0.015, agent_variance=0.002, **common)
    table = given["design"]["table"]
    worlds = {r["extractions"]: r["required_worlds"]["0.1"] for r in table["rows"]}
    assert worlds[3] < worlds[1]
    # Only E=1, A=1: nothing extra is needed and the table is shown, flagged.
    plain = build_power_analysis(rows, **{**common, "design_extractions": (1,)})["design"]
    assert plain["table"] is not None and plain["interaction_is_upper_bound"] is True


def _repetition_runs():
    def run(run_id, passive):
        rows = []
        for world, (base, lift) in {"A": (0.1, 0.3), "B": (0.3, 0.1)}.items():
            for condition, score in (("stateless", base), ("mindgraph-passive", base + lift)):
                rows.append(
                    {
                        "scenario_id": world,
                        "family": "f",
                        "condition": condition,
                        "valid": True,
                        "metrics": {"input_tokens": 10},
                        "evaluation": {
                            "scoring_version": SCORING_VERSION,
                            "metrics": {"task_success": score + passive},
                        },
                    }
                )
        return ({"model": "m", "run_id": run_id}, rows)

    return [run("r1", 0.0), run("r2", 0.1)]


def test_compare_repetitions_unchanged_by_default_and_world_clustered_opt_in():
    default = compare_repetitions(_repetition_runs(), {"task_success": 1.0})
    explicit = compare_repetitions(_repetition_runs(), {"task_success": 1.0}, world_clustered=False)
    assert default == explicit
    assert "world_clustered" not in default["models"]["m"]
    clustered = compare_repetitions(_repetition_runs(), {"task_success": 1.0}, world_clustered=True)
    section = clustered["models"]["m"]["world_clustered"]
    contrast = section["mindgraph-passive_minus_stateless"]
    assert contrast["worlds"] == 2
    assert contrast["mean_difference"] == pytest.approx(0.2)
    assert contrast["sign_flip_p"] == 0.5
    clustered["models"]["m"].pop("world_clustered")
    assert clustered == default
