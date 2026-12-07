from __future__ import annotations

import argparse
import json
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest
from test_mindgraph_natural import FakeMindGraph, _adapter

from cogmembench.cli import build_parser
from cogmembench.runners import CognitiveV2Runner
from cogmembench.savedgraph import store
from cogmembench.savedgraph.capture import GraphSaver, artifact_id_for
from cogmembench.savedgraph.store import load_saved_graph, verify_saved_graph
from cogmembench.savedgraph_cli import graph_saver_from_args
from cogmembench.scenarios.generators import generate_bitemporal_belief_revision
from cogmembench.scenarios.schema import save_jsonl
from cogmembench.substrate import MindGraphNaturalAdapter, NaturalSettings

Usage = namedtuple("Usage", "total used free")


@pytest.fixture(autouse=True)
def _tmp_is_durable_here(monkeypatch):
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())


class SavingFakeMindGraph(FakeMindGraph):
    """Adds the two routes the hook reads: ``GET /jobs`` and ``GET /stats``."""

    def __init__(self, *, jobs: Any = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.jobs_response = jobs

    def request(self, method: str, path: str, body: Any = None, *, allow_not_found: bool = False):
        if method == "GET" and path == "/jobs":
            self.calls.append((method, path, body))
            if self.jobs_response is None:
                return {"jobs": [{"id": "j1", "status": "completed"}]}
            return self.jobs_response
        if method == "GET" and path == "/stats":
            self.calls.append((method, path, body))
            return {"node_count": len(self.sessions), "edge_count": 0}
        return super().request(method, path, body, allow_not_found=allow_not_found)


def _db(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / "CURRENT").write_text("MANIFEST-1\n")
    (path / "000001.sst").write_bytes(b"graph")
    return path


def _saver(tmp_path: Path, **kwargs: Any) -> GraphSaver:
    return GraphSaver(
        root=tmp_path / "artifacts",
        db_path=kwargs.pop("db_path", None) or _db(tmp_path / "live-db"),
        server_build_sha="abc1234",
        binary_sha256="b" * 64,
        clock=lambda: "2026-11-17T12:00:00+00:00",
        sleep=lambda _s: None,
        env={"MINDGRAPH_CONTEXT_SOURCE_DEFAULT": "chunks", "OPENAI_API_KEY": "sk-secret"},
        **kwargs,
    )


def _run(tmp_path: Path, monkeypatch, server: FakeMindGraph, graph_saver: Any, run_id: str):
    monkeypatch.setattr(
        MindGraphNaturalAdapter, "from_env", classmethod(lambda cls: _adapter(server))
    )
    monkeypatch.setattr(store.shutil, "disk_usage", lambda _p: Usage(10**12, 0, 10**12))
    scenario_path = tmp_path / "suite.jsonl"
    save_jsonl(scenario_path, [generate_bitemporal_belief_revision(42, variants=1)[0]])
    runner = CognitiveV2Runner(
        adapter="mindgraph-natural",
        run_id=run_id,
        conditions=["stateless", "automatic-passive"],
        results_root=tmp_path / "results",
        capture_repository_state=False,
        graph_saver=graph_saver,
    )
    manifest = runner.run(scenario_path)
    rows = {
        row["condition"]: row
        for row in map(json.loads, runner.evaluated_path.read_text().splitlines())
    }
    return runner, manifest, rows


def test_the_runner_saves_the_automatic_passive_graph(tmp_path: Path, monkeypatch) -> None:
    saver = _saver(tmp_path)
    runner, manifest, rows = _run(tmp_path, monkeypatch, SavingFakeMindGraph(), saver, "save")

    row = rows["automatic-passive"]
    assert row["valid"]
    assert "saved_graph" not in rows["stateless"]
    saved = row["saved_graph"]
    assert saved["artifact_id"] == artifact_id_for("save", row["trial_id"])
    artifact = load_saved_graph(saved["path"])
    assert verify_saved_graph(artifact)["passed"]
    world = artifact.manifest["world"]
    assert world["scenario_id"] == row["scenario_id"]
    assert world["scenario_public_hash"] == row["scenario_public_hash"]
    assert artifact.manifest["created_at"] == "2026-11-17T12:00:00+00:00"
    assert artifact.manifest["server"]["build_sha"] == "abc1234"
    assert artifact.manifest["server"]["binary_sha256"] == "b" * 64
    assert artifact.manifest["server"]["env"] == {"MINDGRAPH_CONTEXT_SOURCE_DEFAULT": "chunks"}
    assert artifact.manifest["server"]["stats_at_save"]["node_count"] >= 1
    assert artifact.manifest["capture"]["jobs_check"] == "no-running-jobs"
    assert artifact.manifest["capture"]["consistency"] == "idle-copy-verified"
    assert artifact.manifest["run"]["run_id"] == "save"
    assert artifact.manifest["run"]["answer_accuracy"] == row["evaluation"]["metrics"]["answer_accuracy"]
    assert artifact.manifest["adapter"]["settings"] == NaturalSettings(poll_seconds=0).to_manifest()
    assert artifact.manifest["executor"]["retrieval_k"] == runner.retrieval_k
    assert "sk-secret" not in (Path(saved["path"]) / "manifest.json").read_text()

    on_disk = json.loads(runner.manifest_path.read_text())
    assert on_disk["saved_graphs"] == manifest["saved_graphs"]
    assert manifest["saved_graphs"]["saved"] == [saved["artifact_id"]]
    assert manifest["saved_graphs"]["failed"] == []


def test_without_a_saver_rows_and_manifest_keep_their_keys(tmp_path: Path, monkeypatch) -> None:
    _, manifest, rows = _run(tmp_path / "a", monkeypatch, SavingFakeMindGraph(), None, "plain")
    _, saved_manifest, saved_rows = _run(
        tmp_path / "b", monkeypatch, SavingFakeMindGraph(), _saver(tmp_path / "b"), "plain"
    )

    assert "saved_graphs" not in manifest
    assert all("saved_graph" not in row for row in rows.values())
    assert set(saved_manifest) - set(manifest) == {"saved_graphs"}
    assert set(saved_rows["automatic-passive"]) - set(rows["automatic-passive"]) == {"saved_graph"}


def test_a_failed_save_keeps_the_trial_valid(tmp_path: Path, monkeypatch) -> None:
    saver = _saver(tmp_path, db_path=tmp_path / "missing-db")
    _, manifest, rows = _run(tmp_path, monkeypatch, SavingFakeMindGraph(), saver, "fails")

    row = rows["automatic-passive"]
    assert row["valid"]
    assert row["saved_graph"]["error"].startswith("FileNotFoundError")
    assert manifest["saved_graphs"]["saved"] == []
    assert manifest["saved_graphs"]["failed"][0]["trial_id"] == row["trial_id"]
    assert not list((tmp_path / "artifacts").rglob("manifest.json"))


def test_running_jobs_are_waited_for_then_recorded(tmp_path: Path) -> None:
    ticks = iter(range(0, 1000, 30))
    saver = _saver(tmp_path, monotonic=lambda: next(ticks))
    server = SavingFakeMindGraph(jobs=[{"id": "j", "status": "running"}])
    assert saver._jobs_check(server) == "running-jobs-at-save"
    assert sum(1 for call in server.calls if call[1] == "/jobs") >= 2
    assert saver._jobs_check(SavingFakeMindGraph(jobs="not a list")) == "unavailable"


def test_other_adapters_and_conditions_are_skipped(tmp_path: Path) -> None:
    saver = _saver(tmp_path)
    runner = argparse.Namespace(adapter_name="reference")
    assert saver.after_trial(runner=runner, scenario=None, condition_id="automatic-passive",
                             trial_id="t", adapter=object(), trial={}, evaluation={}) is None
    runner = argparse.Namespace(adapter_name="mindgraph-natural")
    assert saver.after_trial(runner=runner, scenario=None, condition_id="stateless",
                             trial_id="t", adapter=None, trial={}, evaluation={}) is None
    assert saver.saved == [] and saver.failed == []


def test_artifact_ids_carry_the_extraction_index() -> None:
    assert artifact_id_for("run", "trial") == "run--trial"
    assert artifact_id_for("run", "trial", 2) == "run--trial--x2"


def _parse(*extra: str) -> argparse.Namespace:
    return build_parser().parse_args(["run-cognitive-v2", "--scenarios", "s.jsonl", *extra])


def test_save_graphs_options(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("COGMEMBENCH_MINDGRAPH_DB_PATH", raising=False)
    assert graph_saver_from_args(_parse()) is None
    with pytest.raises(SystemExit, match="mindgraph-natural"):
        graph_saver_from_args(_parse("--save-graphs"))
    with pytest.raises(SystemExit, match="mindgraph-db-path"):
        graph_saver_from_args(_parse("--save-graphs", "--adapter", "mindgraph-natural"))

    monkeypatch.setenv("MINDGRAPH_SERVER_SOURCE_SHA", "envsha")
    saver = graph_saver_from_args(_parse(
        "--save-graphs", "--adapter", "mindgraph-natural", "--mindgraph-db-path", str(tmp_path),
        "--artifacts-dir", str(tmp_path / "keep"), "--min-free-gb", "2",
    ))
    assert saver.root == (tmp_path / "keep").resolve()
    assert saver.server_build_sha == "envsha"
    assert saver.min_free_bytes == 2 << 30


def test_save_graphs_refuses_a_scratch_root(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(SystemExit, match="scratchpad"):
        graph_saver_from_args(_parse(
            "--save-graphs", "--adapter", "mindgraph-natural",
            "--mindgraph-db-path", str(tmp_path),
            "--artifacts-dir", str(tmp_path / "scratchpad" / "artifacts"),
        ))


def test_a_save_with_running_jobs_is_not_labelled_idle(tmp_path: Path, monkeypatch) -> None:
    ticks = iter(range(0, 100000, 30))
    saver = _saver(tmp_path, monotonic=lambda: next(ticks))
    server = SavingFakeMindGraph(jobs=[{"id": "j", "status": "running"}])
    _, _, rows = _run(tmp_path, monkeypatch, server, saver, "busy")
    artifact = load_saved_graph(rows["automatic-passive"]["saved_graph"]["path"])
    assert artifact.manifest["capture"]["jobs_check"] == "running-jobs-at-save"
    assert artifact.manifest["capture"]["consistency"] == "unknown"
    assert artifact.manifest["server"]["env_source"].startswith("benchmark process")
