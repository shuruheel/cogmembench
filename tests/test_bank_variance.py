"""The committed variance report is reproduced from committed raw rows (no model calls)."""

from __future__ import annotations

import json

from cogmembench.reports import bank_variance


def test_committed_variance_report_reproduces():
    committed = json.loads(bank_variance.OUTPUT.with_suffix(".json").read_text())
    assert bank_variance.build_bank_variance() == committed
    markdown = bank_variance.OUTPUT.with_suffix(".md").read_text()
    assert markdown == bank_variance.render_markdown(committed)


def test_committed_figures():
    document = json.loads(bank_variance.OUTPUT.with_suffix(".json").read_text())
    summary = document["summary"]
    assert document["scoring_version"] == "natural-v1"
    assert round(summary["agent"], 4) == 0.0015
    assert round(summary["extraction"], 3) == 0.015
    assert round(summary["interaction_mindgraph_minus_bm25"], 3) == 0.043
    assert round(summary["interaction_rerun_minus_third"], 3) == 0.017
    fourth = document["analyses"]["fourth_minus_bank5"]
    assert round(fourth["mean_difference"], 3) == 0.011
    assert len(fourth["per_world"]) == 9
    one = document["designs"]["system_vs_no_extraction_control"]["rows"][0]
    assert (one["extractions"], one["agent_trials"]) == (1, 1)
    assert one["required_worlds"]["0.1"] == 50
    for analysis in document["analyses"].values():
        assert analysis["components"]["contrast"]["interaction_is_upper_bound"] is False
    assert len(json.dumps(document, indent=1, sort_keys=True)) < 50_000


def test_the_committed_json_says_it_is_provisional():
    document = json.loads(bank_variance.OUTPUT.with_suffix(".json").read_text())
    assert document["provisional"] is True
    assert document["note"].startswith("Provisional:")
