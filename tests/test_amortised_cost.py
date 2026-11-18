from __future__ import annotations

import json
from functools import cache
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.reports.amortised_cost import (
    _accuracy_text,
    _usd_range,
    arm_cell,
    break_even,
    build_amortised,
    checkpoints_per_history,
    cost_per_correct,
    format_break_even,
    parse_usage_ledgers,
    render_amortised_markdown,
    split_by_budget,
)
from cogmembench.reports.budget_sweep import (
    build_budget_sweep_report,
    render_budget_sweep_markdown,
)
from cogmembench.reports.capture_cost import load_prices
from cogmembench.runners.controls import BUNDLE_KIND
from cogmembench.scenarios.efficiency import efficiency_groups
from cogmembench.scenarios.schema import Scenario

PRICES = load_prices()
GOLDEN = Path(__file__).parent / "fixtures" / "compare_v2_default"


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


def _row(
    world: str,
    *,
    backend: str = "none",
    condition: str = "automatic-passive",
    score: float = 1.0,
    cost: float | None = 0.0,
    budget: int | None = 1200,
    checkpoints: int = 1,
    family: str = "decision_lineage",
    scenario_id: str | None = None,
    **extra,
) -> dict:
    names = ["audit"] if checkpoints == 1 else [f"cp{i}" for i in range(checkpoints)]
    retrievals = {
        name: ({} if budget is None else {"budget_tokens": budget}) for name in names
    }
    metrics = {} if cost is None else {"estimated_inference_cost_usd": cost}
    return {
        "scenario_id": scenario_id or world,
        "scenario_public_hash": world,
        "family": family,
        "condition": condition,
        "backend": backend,
        "model": "deterministic-v1",
        "valid": True,
        "retrievals": retrievals,
        "metrics": metrics,
        "evaluation": {"scoring_version": "natural-v1", "metrics": {"answer_accuracy": score}},
        **extra,
    }


def _ledger(tmp_path: Path, usd: float, lines: int = 3) -> Path:
    path = tmp_path / "usage.jsonl"
    path.write_text(
        "".join(json.dumps({"provider_cost_usd": usd / lines}) + "\n" for _ in range(lines))
        + "{cut short\n"
    )
    return path


def _beam_section(tmp_path: Path) -> dict:
    """BEAM: $37.71 of extraction over 20 conversations, full context $0.03 a read."""
    system = [_row(f"w{i}", backend="mindgraph-natural", score=0.8, cost=0.0) for i in range(20)]
    full = [
        _row(f"w{i}", condition="transcript-full", score=0.8, cost=0.03) for i in range(20)
    ]
    ledgers = parse_usage_ledgers([f"mindgraph-natural={_ledger(tmp_path, 37.71)}"])
    return build_amortised(
        {"1200": {"mindgraph-natural": system}},
        {"transcript-full": full},
        prices=PRICES,
        ledgers=ledgers,
    )


def test_beam_break_even_is_about_sixty_reads(tmp_path: Path) -> None:
    section = _beam_section(tmp_path)
    cell = section["by_budget"]["1200"]["decision_lineage"]["mindgraph-natural"]
    assert cell["e_usd"] == pytest.approx(1.8855)
    assert cell["e_status"] == "known"
    assert cell["break_even"]["n"] == pytest.approx([62.85, 62.85])
    assert format_break_even(cell["break_even"]) == "62.9"
    assert cell["cpc_n1"]["usd"] == pytest.approx([1.8855 / 0.8] * 2)
    assert cell["cpc_unbounded"]["usd"] == pytest.approx([0.0, 0.0])
    reference = section["reference"]["decision_lineage"]
    assert reference["cpc_unbounded"]["usd"] == pytest.approx([0.0375, 0.0375])
    assert reference["e_usd"] == 0.0 and reference["break_even"]["status"] == "reference"
    # Past N*, the arm is cheaper per correct answer than the full transcript.
    for n, cheaper in ((62, False), (63, True)):
        cpc = cost_per_correct(cell, n)["usd"][0]
        assert (cpc < 0.0375) is cheaper
    text = "\n".join(render_amortised_markdown(section))
    assert "$37.7100 over 20 trial(s)" in text
    assert "| mindgraph-natural | 0.800 | $1.8855 | $0.0000 | $2.3569 |" in text


def test_unknown_e_stays_unknown_but_r_over_acc_is_known() -> None:
    rows = [_row("w1", backend="mindgraph-natural", score=0.5, cost=0.01)]
    full = arm_cell([_row("w1", condition="transcript-full", cost=0.02)], prices=PRICES)
    cell = arm_cell(rows, prices=PRICES)  # mindgraph prices are empty in capture_prices.json
    assert cell["e_usd"] is None and cell["e_status"] == "unknown"
    assert cost_per_correct(cell, 1) == {"usd": None, "status": "unknown"}
    assert cost_per_correct(cell, None)["usd"] == pytest.approx([0.02, 0.02])
    assert format_break_even(break_even(cell, full)) == "unknown"
    for backend in ("mem0-natural", "zep-natural"):
        assert arm_cell([_row("w1", backend=backend)], prices=PRICES)["e_status"] == "unknown"


def test_a_lower_bound_e_gives_lower_bound_costs_and_break_even() -> None:
    usage = {"metadata": {"submitted_content_tokens": 48_000}}  # $0.24 at $0.005 per 1k
    rows = [_row("w1", backend="supermemory-natural", score=0.5, cost=0.0, usage=usage)]
    full = arm_cell([_row("w1", condition="transcript-full", score=0.5, cost=0.03)], prices=PRICES)
    cell = arm_cell(rows, prices=PRICES)
    assert cell["e_usd"] == pytest.approx(0.24) and cell["e_status"] == "lower_bound"
    cpc = cost_per_correct(cell, 1)
    assert cpc["status"] == "lower_bound" and cpc["usd"][0] == pytest.approx(0.48)
    n = break_even(cell, full)
    assert n["status"] == "lower_bound" and n["n"][0] == pytest.approx(8.0)
    assert format_break_even(n) == ">= 8.0"
    assert _usd_range(cpc) == ">= $0.4800"


def test_never_always_and_no_correct_answers() -> None:
    full = arm_cell([_row("w1", condition="transcript-full", score=1.0, cost=0.03)], prices=PRICES)
    dear = arm_cell([_row("w1", backend="mindgraph-natural", score=0.5, cost=0.02)], prices=PRICES)
    dear = {**dear, "e_usd": 1.0, "e_status": "known"}
    # acc r_full / acc_full - r = 0.5 * 0.03 - 0.02 < 0: reads alone cost more per answer.
    assert format_break_even(break_even(dear, full)) == "never"
    cheap = arm_cell([_row("w1", backend="bm25-content", score=0.9, cost=0.001)], prices=PRICES)
    assert cheap["e_status"] == "local" and cheap["e_usd"] == 0.0
    assert format_break_even(break_even(cheap, full)) == "always"
    wrong = arm_cell([_row("w1", backend="bm25-content", score=0.0, cost=None)], prices=PRICES)
    assert cost_per_correct(wrong, 1)["status"] == "no_correct"
    assert format_break_even(break_even(wrong, full)) == "never"
    section = build_amortised(
        {"1200": {"bm25-content": [_row("w1", backend="bm25-content", score=0.0)]}},
        {},
        prices=PRICES,
    )
    text = "\n".join(render_amortised_markdown(section))
    assert "no correct answers" in text and "no full transcript" in text
    zero_full = arm_cell([_row("w1", condition="transcript-full", score=0.0)], prices=PRICES)
    assert format_break_even(break_even(cheap, zero_full)).startswith("n/a")


def _judged(score: float, lower: float, upper: float, complete: bool) -> dict:
    return {
        "complete": complete,
        "answer_accuracy_judged": score,
        "lower_bound": lower,
        "upper_bound": upper,
        "fields_unjudged": 0 if complete else 1,
    }


def test_judged_metric_gives_a_range() -> None:
    rows = [
        _row("w1", backend="mindgraph-natural", score=1.0, cost=0.0),
        _row("w2", backend="mindgraph-natural", score=0.0, cost=0.0),
    ]
    rows[0]["evaluation"]["judged"] = _judged(1.0, 1.0, 1.0, True)
    rows[1]["evaluation"]["judged"] = _judged(0.0, 0.0, 1.0, False)
    full_rows = [_row("w1", condition="transcript-full", cost=0.03)]
    full_rows[0]["evaluation"]["judged"] = _judged(1.0, 1.0, 1.0, True)
    full = arm_cell(full_rows, prices=PRICES, metric="answer_accuracy_judged")
    cell = arm_cell(rows, prices=PRICES, metric="answer_accuracy_judged")
    assert cell["accuracy"] == [0.5, 1.0] and cell["accuracy_status"] == "incomplete"
    cell = {**cell, "e_usd": 0.3, "e_status": "known"}
    assert cost_per_correct(cell, 1)["usd"] == pytest.approx([0.3, 0.6])
    # N* = 0.3 / (acc * 0.03): 10 at acc 1.0, 20 at acc 0.5.
    n = break_even(cell, full)
    assert n["n"] == pytest.approx([10.0, 20.0])
    assert format_break_even(n) == "10.0–20.0"
    assert _usd_range(cost_per_correct(cell, 1)) == "$0.3000–$0.6000"
    assert _accuracy_text(cell) == "0.500–1.000, incomplete"
    rows_without = [_row("w3", backend="mindgraph-natural")]
    unjudged = arm_cell(rows_without, prices=PRICES, metric="answer_accuracy_judged")
    assert unjudged["accuracy"] is None and unjudged["accuracy_status"] == "not judged"
    assert cost_per_correct(unjudged, 1)["status"] == "not judged"


def test_observed_n_with_and_without_group_metadata() -> None:
    worlds = list(_group_worlds())
    shared = checkpoints_per_history(worlds)
    assert set(shared) == {world.public_hash() for world in worlds}
    record = worlds[0].hidden_world["efficiency_history"]
    assert shared[worlds[0].public_hash()] == record["checkpoints_per_history"] == 2
    rows = [_row(world.public_hash(), backend="bm25-content") for world in worlds]
    cell = arm_cell(rows, prices=PRICES, shared=shared)
    assert cell["n_as_run"] == 1 and cell["n_if_shared"] == 2
    assert cell["shared_from_metadata"]
    # Without metadata, if shared is the world's own checkpoint count.
    bare = arm_cell([_row("x", backend="bm25-content", checkpoints=3)], prices=PRICES, shared={})
    assert bare["n_as_run"] == 3 and bare["n_if_shared"] == 3
    assert not bare["shared_from_metadata"]
    cell = {**cell, "e_usd": 1.0, "e_status": "known", "read_usd_per_checkpoint": 0.1}
    assert cost_per_correct(cell, cell["n_if_shared"])["usd"][0] == pytest.approx(0.6)


def test_split_by_budget_keeps_free_arms_apart() -> None:
    rows_by_arm = {
        "bm25-content": [
            _row("a", backend="bm25-content", budget=300),
            _row("b", backend="bm25-content", budget=600),
            _row("c", backend="bm25-content", budget=None),
        ],
        "transcript-full": [_row("a", condition="transcript-full", budget=None)],
    }
    by_budget, free = split_by_budget(rows_by_arm)
    assert sorted(by_budget) == ["300", "600", "unrecorded"]
    assert list(free) == ["transcript-full"]


def test_the_sweep_names_systems_after_themselves_but_prices_their_adapter() -> None:
    usage = {"metadata": {"submitted_content_tokens": 1000}}
    row = _row("w1", backend="sm-chunks", score=1.0, usage=usage)
    row["adapter_backend"] = "supermemory-natural"
    cell = arm_cell([row], prices=PRICES)
    assert cell["e_status"] == "lower_bound" and cell["e_usd"] == pytest.approx(0.005)


def _controls(world: str, budget: int = 1200) -> list[dict]:
    return [
        _row(world, condition="stateless", score=0.0, cost=0.001, budget=budget),
        _row(world, backend="bm25-content", score=0.5, cost=0.002, budget=budget),
        _row(world, backend="dense-content", score=0.5, cost=0.002, budget=budget),
        _row(world, condition="transcript-full", score=1.0, cost=0.03, budget=budget),
    ]


def _write(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def test_compare_v2_is_unchanged_without_amortise(tmp_path: Path, capsys) -> None:
    controls = _write(tmp_path / "controls.jsonl", [r for w in ("w1", "w2") for r in _controls(w)])
    usage = {"metadata": {"submitted_content_tokens": 4000}}
    system = _write(
        tmp_path / "system.jsonl",
        [
            _row(w, backend="supermemory-natural", score=0.9, cost=0.002, usage=usage)
            for w in ("w1", "w2")
        ],
    )
    # The inputs are the golden fixture's; its output is pinned to the code before p7.
    assert controls.read_text() == (GOLDEN / "controls.jsonl").read_text()
    assert system.read_text() == (GOLDEN / "system.jsonl").read_text()
    args = ["compare-v2", "--controls", str(controls), "--system", str(system)]
    report_path = tmp_path / "report.json"
    assert main([*args, "--output-json", str(report_path)]) == 0
    expected = (GOLDEN / "expected.md").read_text()
    assert capsys.readouterr().out == expected
    report = json.loads(report_path.read_text().replace(str(tmp_path), "<dir>"))
    assert report == json.loads((GOLDEN / "expected.json").read_text())
    assert "amortised" not in report
    assert main([*args, "--amortise"]) == 0
    amortised = capsys.readouterr().out
    assert amortised.startswith(expected[:-1])
    assert "## Cost per correct answer, amortised" in amortised
    assert "### 1,200 tokens, Decision lineage" in amortised
    assert "| supermemory-natural | 0.900 | >= $0.0200 |" in amortised
    with pytest.raises(SystemExit, match="give --amortise"):
        main([*args, "--usage-ledger", f"supermemory-natural={_ledger(tmp_path, 1.0)}"])
    with pytest.raises(SystemExit, match="expected ARM=PATH"):
        main([*args, "--amortise", "--usage-ledger", "nonsense"])
    with pytest.raises(SystemExit, match="no usage log"):
        main([*args, "--amortise", "--usage-ledger", f"x={tmp_path / 'missing.jsonl'}"])
    output = tmp_path / "report.json"
    ledger = _ledger(tmp_path, 1.0)
    code = main(
        [
            *args,
            "--amortise",
            "--usage-ledger",
            f"supermemory-natural={ledger}",
            "--output-json",
            str(output),
        ]
    )
    assert code == 0
    capsys.readouterr()
    cell = json.loads(output.read_text())["amortised"]["by_budget"]["1200"]["decision_lineage"]
    assert cell["supermemory-natural"]["e_usd"] == pytest.approx(0.5)  # $1 over 2 trials
    assert cell["supermemory-natural"]["e_status"] == "known"


def test_the_sweep_report_carries_the_amortised_tables(tmp_path: Path) -> None:
    worlds = list(_group_worlds())
    ids = {world.public_hash(): world.public.scenario_id for world in worlds}
    hashes = list(ids)
    budgets = (300, 600)
    for budget in budgets:
        _write_run(tmp_path, f"s-b{budget}-bm25", [
            _row(h, scenario_id=ids[h], backend="bm25-content", score=0.5, cost=0.001, budget=budget) for h in hashes
        ])  # fmt: skip
        _write_run(tmp_path, f"s-b{budget}-sys", [
            _row(h, scenario_id=ids[h], backend="reference", score=0.75, cost=0.002, budget=budget) for h in hashes
        ])  # fmt: skip
        _write_run(tmp_path, f"s-b{budget}-dense", [
            _row(h, scenario_id=ids[h], backend="dense-content", score=0.25, budget=budget)
            for h in hashes
        ])  # fmt: skip
        _bundle(tmp_path, f"s-b{budget}", {
            "bm25-content": f"s-b{budget}-bm25", "dense-content": f"s-b{budget}-dense",
        })  # fmt: skip
    _write_run(tmp_path, "s-free", [
        r for h in hashes for r in (
            _row(h, scenario_id=ids[h], condition="stateless", score=0.0, cost=0.0005, budget=2400),
            _row(h, scenario_id=ids[h], condition="transcript-full", score=1.0, cost=0.03, budget=2400),
        )
    ])  # fmt: skip
    _bundle(tmp_path, "s-free", {"bm25-content": "s-free"})
    sweep = {
        "kind": "cogmembench-budget-sweep",
        "sweep_id": "s",
        "model": "deterministic-v1",
        "budgets": list(budgets),
        "k_policy": "fill",
        "k_by_budget": {"300": 8, "600": 16},
        "bundles": {"300": "s-b300", "600": "s-b600", "free": "s-free"},
        "systems": {
            "sys": {"adapter": "reference", "runs": {"300": "s-b300-sys", "600": "s-b600-sys"}}
        },
        "complete": True,
    }
    ledger = _ledger(tmp_path, 2.0)
    report = build_budget_sweep_report(
        sweep,
        worlds,
        results_root=tmp_path,
        allow_mismatched_conditions=True,
        usage_ledgers=parse_usage_ledgers([f"sys={ledger}"]),
    )
    section = report["amortised"]
    assert sorted(section["by_budget"]) == ["300", "600"]
    assert section["free_arms"] == ["stateless", "transcript-full"]
    # $2 over the system's 8 trials, both budgets together.
    cell = section["by_budget"]["300"]["decision_lineage"]["sys"]
    assert cell["e_usd"] == pytest.approx(0.25) and section["ledgers"]["sys"]["ingestions"] == 8
    assert cell["n_as_run"] == 1 and cell["n_if_shared"] == 2
    # N* = 0.25 / (0.75 * 0.03 / 1.0 - 0.002) = 12.2
    assert cell["break_even"]["n"][0] == pytest.approx(0.25 / (0.75 * 0.03 - 0.002))
    markdown = render_budget_sweep_markdown(report)
    assert "### 600 tokens, Decision lineage" in markdown
    assert "### Budget-free arms, Decision lineage" in markdown
    assert "| sys | 0.750 | $0.2500 | $0.0020 |" in markdown


def _write_run(root: Path, run: str, rows: list[dict]) -> None:
    path = root / "evaluated" / f"{run}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, rows)


def _bundle(root: Path, bundle: str, runs: dict[str, str]) -> None:
    path = root / "raw" / f"{bundle}.controls.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"kind": BUNDLE_KIND, "bundle_id": bundle, "runs": runs}))
