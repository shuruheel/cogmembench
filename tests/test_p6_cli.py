"""split-worlds, verify-held-out, leaderboard-row and leaderboard through the CLI."""

from __future__ import annotations

import argparse
import json

import pytest
from test_leaderboard import ADAPTER, WORLDS, _headroom, _rows

from cogmembench import leaderboard_cli, split_cli
from cogmembench.cli import main
from cogmembench.savedgraph import store

RECIPE = "--generator-version cognitive-v2 --scale development --family decision_lineage"


@pytest.fixture
def durable(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())
    monkeypatch.setattr(
        split_cli, "generator_state",
        lambda *a: {"sha": "0" * 40, "dirty": False, "paths": ["cogmembench", "configs"]},
    )
    return tmp_path


def test_split_and_verify_commands(durable, capsys):
    repo = durable / "repo"
    argv = ["split-worlds", "--name", "c1", "--recipe", RECIPE, "--seed", "21", "--draw", "1",
            "--artifacts-dir", str(durable / "private"), "--open-dir", str(repo / "open"),
            "--commitment", str(repo / "c1.commitment.json"), "--created-at", "2026-11-17"]
    assert main(argv) == 0
    summary = json.loads(capsys.readouterr().out)
    private = durable / "private" / "held-out" / "c1"
    base = ["verify-held-out", "--commitment", summary["commitment"]]
    assert main([*base, "--worlds", str(private),
                 "--private", str(private / "split.private.json"), "--regenerate"]) == 0
    capsys.readouterr()
    assert main([*base, "--worlds", str(repo / "open")]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["missing"] and report["unexpected"]
    assert main(argv) == 2  # refuses to overwrite
    capsys.readouterr()
    leak = repo / "results" / "aggregated" / "r.md"
    leak.parent.mkdir(parents=True)
    held_id = min(private.glob("*.jsonl")).stem
    leak.write_text(f"| {held_id} | 0.5 |\n")
    assert main([*base, "--worlds", str(private), "--private",
                 str(private / "split.private.json"), "--scan-repo", str(repo)]) == 1
    assert json.loads(capsys.readouterr().out)["leaks"] == [str(leak)]
    assert main([*base, "--worlds", str(private), "--scan-repo", str(repo)]) == 2
    assert 21 in summary["open_seeds"] and summary["held_out_seed_count"] == 1
    capsys.readouterr()
    assert main(["split-worlds", "--name", "c2", "--recipe", RECIPE, "--seed", "21",
                 "--artifacts-dir", str(durable / "private")]) == 2
    assert "--draw" in capsys.readouterr().err


def test_split_refuses_scratch_root_dirty_tree_and_seed_in_recipe(durable, monkeypatch, capsys):
    assert main(["split-worlds", "--name", "x", "--recipe", "--seed 3", "--seed", "1"]) == 2
    monkeypatch.setattr(store, "scratch_prefixes", lambda: (durable,))
    assert main(["split-worlds", "--name", "x", "--recipe", RECIPE, "--seed", "1", "--draw", "1",
                 "--artifacts-dir", str(durable / "a")]) == 2
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())
    monkeypatch.setattr(split_cli, "generator_state", lambda *a: {"sha": "1", "dirty": True})
    assert main(["split-worlds", "--name", "x", "--recipe", RECIPE, "--seed", "1", "--draw", "1",
                 "--artifacts-dir", str(durable / "a")]) == 2
    assert "uncommitted" in capsys.readouterr().err


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_leaderboard_row_and_board_commands(tmp_path, capsys):
    from cogmembench.scenarios.split import world_set_sha256

    rows = _write_jsonl(tmp_path / "rows.jsonl", _rows())
    record = tmp_path / "rq.json"
    record.write_text(json.dumps({"record_version": "reader-qualification-v1", "passed": True,
                                  "record_id": "rq-7"}))
    headroom = tmp_path / "headroom.json"
    headroom.write_text(json.dumps(_headroom(world_set_sha256(w for w, _ in WORLDS))))
    settings = tmp_path / "settings.json"
    settings.write_text("{}")
    common = ["leaderboard-row", "--system-adapter", ADAPTER, "--system-name", "MindGraph",
              "--system-version", "abc", "--rows", str(rows), "--split", "open",
              "--read-budget", "1200", "--evidence-record", "results/aggregated/x.md",
              "--created-at", "2026-11-17T00:00:00+00:00"]
    good = [*common, "--system-settings", str(settings), "--reader-qualification-record",
            str(record), "--cost-total-per-world", "0.4",
            "--cost-source", "ledger", "--capture-p50", "1", "--capture-p90", "2",
            "--capture-method", "flags", "--capture-measured", "6"]
    # A hand-written headroom field is refused: headroom comes from a measured gate report
    # checked on the row's own worlds.
    assert main([*good, "--headroom-report", str(headroom),
                 "--output", str(tmp_path / "hand.json")]) == 2
    assert "gate report" in capsys.readouterr().err
    good[good.index("open")] = "diagnostic"
    # Pre-judged rows that record no judge: provenance is never taken from a flag default.
    assert main([*good, "--output", str(tmp_path / "nojudge.json")]) == 1
    assert "missing scores.judged.judge_model" in json.loads(capsys.readouterr().out)["reasons"]
    good += ["--judge-model", "openai/gpt-5.5", "--judge-prompt-version", "v1",
             "--output", str(tmp_path / "rows" / "good.json")]
    assert main(good) == 0
    assert json.loads(capsys.readouterr().out)["accepted"] is True
    assert main([*common, "--output", str(tmp_path / "rows" / "bad.json")]) == 1
    reasons = json.loads(capsys.readouterr().out)["reasons"]
    assert "missing reader_qualification.record_id" in reasons
    assert (tmp_path / "rows" / "bad.json").exists()

    assert main(["leaderboard", "--rows", str(tmp_path / "rows"),
                 "--output", str(tmp_path / "board"), "--generated-at", "2026-11-17"]) == 1
    board = json.loads((tmp_path / "board.json").read_text())
    assert len(board["tables"][0]["rows"]) == 1 and len(board["rejected"]) == 1
    assert "| MindGraph (abc) |" in (tmp_path / "board.md").read_text()
    capsys.readouterr()
    (tmp_path / "rows" / "broken.json").write_text("{not json")
    assert main(["leaderboard", "--rows", str(tmp_path / "rows"),
                 "--output", str(tmp_path / "board2")]) == 1
    board = json.loads((tmp_path / "board2.json").read_text())
    assert len(board["rejected"]) == 2


def test_judge_provenance_is_read_from_the_rows():
    rows = _rows()
    for row in rows:
        row["evaluation"]["judge"] = {"model": "judge-x", "prompt_version": "v9"}
    assert leaderboard_cli.recorded_judge(rows) == ("judge-x", "v9")
    rows[0]["evaluation"]["judge"] = {"model": "judge-y", "prompt_version": "v9"}
    assert leaderboard_cli.recorded_judge(rows) is None
    args = argparse.Namespace(verdicts=None, judge_model=None, judge_prompt_version=None)
    assert leaderboard_cli.judge_provenance(args, rows) == (None, None)
    args.verdicts = "v.jsonl"
    assert leaderboard_cli.judge_provenance(args, rows) == ("openai/gpt-5.5", "v1")
