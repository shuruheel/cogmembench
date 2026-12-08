"""The budget counter: how read budgets are counted, and what never changes with it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.reports.budget_sweep import build_budget_sweep_report, render_budget_sweep_markdown
from cogmembench.reports.comparison import condition_differences
from cogmembench.runners.budget_sweep import SweepSpec
from cogmembench.scenarios.efficiency import efficiency_groups
from cogmembench.scenarios.history import observed_tokens
from cogmembench.scenarios.schema import save_jsonl
from cogmembench.telemetry import tokens

TEXT = "Legend: [current] = the value on 2030-01-26; naïve café, gateway-d7b0cb, 日本語のテキスト. " * 30


@pytest.fixture
def o200k():
    pytest.importorskip("tiktoken")
    try:
        tokens.COUNTERS["o200k"].count("ready")
    except Exception as exc:  # noqa: BLE001 - the encoding is fetched once; skip when offline
        pytest.skip(f"o200k_base encoding not available: {exc}")
    return tokens.COUNTERS["o200k"]


def _worlds():
    return efficiency_groups(
        "decision_lineage",
        references="alias",
        seed=20261112,
        groups=2,
        group_size=2,
        ratio=4,
        ratio_budget=400,
    )


def test_the_word_counter_is_the_default_and_never_moves(o200k) -> None:
    assert tokens.active_counter() == "words"
    assert tokens.count_tokens(TEXT) == tokens.count_words(TEXT)
    assert tokens.truncate_tokens(TEXT, 50) == tokens.truncate_words(TEXT, 50)
    words = tokens.count_words(TEXT)
    with tokens.using_counter("o200k"):
        assert tokens.active_counter() == "o200k"
        assert tokens.count_tokens(TEXT) == o200k.count(TEXT) > words  # denser than words
        assert tokens.count_words(TEXT) == words
        assert tokens.truncate_tokens(TEXT, 50) != tokens.truncate_words(TEXT, 50)
        assert tokens.count_messages([{"content": TEXT}]) == 6 + o200k.count(TEXT)
    assert tokens.active_counter() == "words"


def test_using_counter_restores_the_counter_after_an_error() -> None:
    with pytest.raises(RuntimeError, match="boom"), tokens.using_counter("words"):
        raise RuntimeError("boom")
    assert tokens.active_counter() == "words"
    with pytest.raises(ValueError, match="unknown budget counter"):
        tokens.use_counter("cl100k")
    with pytest.raises(ValueError, match="budget counter"):
        SweepSpec(scenarios=Path("w.jsonl"), sweep_id="s", budget_counter="cl100k")
    assert tokens.active_counter() == "words"


def test_o200k_truncation_is_a_prefix_within_the_limit(o200k) -> None:
    total = o200k.count(TEXT)
    for limit in (0, 1, 2, 7, 50, 333, total - 1, total, total + 5):
        cut = o200k.truncate(TEXT, limit)
        assert TEXT.startswith(cut) and o200k.count(cut) <= limit
    assert o200k.truncate(TEXT, total) == TEXT
    assert o200k.count(o200k.truncate(TEXT, 333)) > 300  # not cut far short of the limit


def test_worlds_and_their_sizes_do_not_change_with_the_counter(o200k) -> None:
    plain = _worlds()
    with tokens.using_counter("o200k"):
        counted = _worlds()
        sizes = [observed_tokens(world) for world in counted]
    assert [w.public_hash() for w in counted] == [w.public_hash() for w in plain]
    assert sizes == [observed_tokens(world) for world in plain]


def _rows(root: Path, run: str) -> list[dict]:
    return [json.loads(line) for line in (root / "raw" / f"{run}.jsonl").read_text().splitlines()]


def test_a_sweep_under_o200k_holds_every_arm_to_the_budget_in_o200k(
    tmp_path: Path, capsys, o200k
) -> None:
    suite = tmp_path / "w.jsonl"
    save_jsonl(suite, _worlds())
    reports = {}
    for counter in ("words", "o200k"):
        root = tmp_path / counter
        code = main([
            "run-budget-sweep", "--scenarios", str(suite), "--sweep-id", "s",
            "--budgets", "100,400", "--results-root", str(root),
            "--system", "ref=reference", "--allow-reingestion", "--budget-counter", counter,
        ])  # fmt: skip
        assert code == 0 and tokens.active_counter() == "words"
        capsys.readouterr()
        sweep = root / "raw" / "s.sweep.json"
        assert json.loads(sweep.read_text())["budget_counter"] == counter
        reports[counter] = build_budget_sweep_report(sweep)

    over = 0
    for budget in (100, 400):
        for run, condition in (
            (f"s-b{budget}-bm25-content", "automatic-passive"),
            (f"s-b{budget}-dense-content", "automatic-passive"),
            (f"s-b{budget}-ref", "automatic-passive"),
        ):
            rows = [r for r in _rows(tmp_path / "o200k", run) if r["condition"] == condition]
            assert rows and all(row["budget_counter"] == "o200k" for row in rows)
            for row in rows:
                shown = row["retrievals"]["audit"]["context"]
                assert o200k.count(shown) <= budget
                assert row["metrics"]["retrieved_context_tokens"] == o200k.count(shown)
                assert row["metrics"]["retrieved_context_words"] == tokens.count_words(shown)
            plain = [r for r in _rows(tmp_path / "words", run) if r["condition"] == condition]
            assert all("budget_counter" not in row for row in plain)
            assert all("retrieved_context_words" not in row["metrics"] for row in plain)
            shown = [row["retrievals"]["audit"]["context"] for row in plain]
            assert all(tokens.count_words(text) <= budget for text in shown)
            over += sum(o200k.count(text) > budget for text in shown)
        # The transcript window is counted the same way.
        window = [
            r
            for r in _rows(tmp_path / "o200k", f"s-b{budget}-bm25-content")
            if r["condition"] == "transcript"
        ]
        assert window and all(
            0 < r["metrics"]["historical_context_tokens"] <= budget
            and r["metrics"]["historical_context_words"] < r["metrics"]["historical_context_tokens"]
            for r in window
        )
    # Under the word counter the same arms pass the budget when counted in o200k.
    assert over > 0

    counted, plain = reports["o200k"], reports["words"]
    assert counted["budget_counter"] == "o200k" and "budget_counter" not in plain
    cell = counted["accuracy"]["bm25-content"]["400"]
    assert cell["tokens_read_words"] < cell["tokens_read"] <= 400
    assert "tokens_read_words" not in plain["accuracy"]["bm25-content"]["400"]
    markdown = render_budget_sweep_markdown(counted)
    assert "counted in o200k_base tokens, every arm alike" in markdown and "in words)" in markdown
    assert "o200k" not in render_budget_sweep_markdown(plain)


def test_arms_counted_differently_are_not_compared() -> None:
    def row(counter: str | None) -> dict:
        return {
            "scenario_public_hash": "w",
            "model": "m",
            "operating_mode": "natural",
            "observation_turns": "silent",
            **({"budget_counter": counter} if counter else {}),
        }

    mixed = condition_differences({"sys": [row("o200k")], "bm25-content": [row(None)]}, {"w"})
    assert mixed == ["budget_counter differs: bm25-content words; sys o200k"]
    assert condition_differences({"sys": [row("o200k")], "c": [row("o200k")]}, {"w"}) == []
    # Rows from before the setting existed are word-counter rows, and compare with each other.
    assert condition_differences({"sys": [row(None)], "c": [row(None)]}, {"w"}) == []
    assert condition_differences({"sys": [row("words")], "c": [row(None)]}, {"w"}) == []
