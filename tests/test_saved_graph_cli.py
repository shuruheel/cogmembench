from __future__ import annotations

import json
from collections import namedtuple
from pathlib import Path
from typing import ClassVar

import pytest

from cogmembench import savedgraph_cli
from cogmembench.cli import main
from cogmembench.savedgraph import store
from cogmembench.scenarios.generators import generate_bitemporal_belief_revision
from cogmembench.scenarios.schema import save_jsonl

Usage = namedtuple("Usage", "total used free")


@pytest.fixture(autouse=True)
def _tmp_is_durable_here(monkeypatch):
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())
    monkeypatch.setattr(store.shutil, "disk_usage", lambda _p: Usage(10**12, 0, 10**12))


def _lines(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]


def test_import_list_and_verify(tmp_path: Path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-never-written")
    scenario = generate_bitemporal_belief_revision(42, variants=1)[0]
    scenarios = tmp_path / "suite.jsonl"
    save_jsonl(scenarios, [scenario])
    db = tmp_path / "stopped-db"
    db.mkdir()
    (db / "CURRENT").write_text("MANIFEST-1\n")
    (db / "LOG").write_text("server log\n")
    log = tmp_path / "run.err"
    log.write_text("server stderr\n")
    root = tmp_path / "keep"

    assert main(["saved-graphs", "import", "--db", str(db), "--copy", "--scenarios", str(scenarios),
                 "--world", scenario.public.scenario_id, "--artifact-id", "bank6-w1",
                 "--server-build-sha", "abc", "--server-log", str(log),
                 "--artifacts-dir", str(root)]) == 0
    imported = _lines(capsys)[0]
    assert imported["artifact_id"] == "bank6-w1"
    assert db.is_dir()  # --copy leaves the source
    manifest = json.loads((Path(imported["path"]) / "manifest.json").read_text())
    assert manifest["world"]["scenario_public_hash"] == scenario.public_hash()
    assert manifest["capture"] == {**manifest["capture"], "mode": "import-copy",
                                   "consistency": "stopped-server"}
    assert manifest["server"]["build_sha"] == "abc"
    assert (Path(imported["path"]) / "server.log").read_text() == "server stderr\n"
    assert "sk-never-written" not in json.dumps(manifest)

    assert main(["saved-graphs", "list", "--artifacts-dir", str(root)]) == 0
    rows = _lines(capsys)
    assert rows[0]["artifact_id"] == "bank6-w1"
    assert rows[-1]["count"] == 1

    assert main(["saved-graphs", "verify", "--all", "--artifacts-dir", str(root)]) == 0
    assert _lines(capsys)[0]["passed"] is True
    (Path(imported["path"]) / "db" / "LOG").write_text("changed\n")
    assert main(["saved-graphs", "verify", "bank6-w1", "--artifacts-dir", str(root)]) == 1
    assert _lines(capsys)[0]["changed_files"] == ["LOG"]


def test_import_refuses_a_world_not_in_the_file(tmp_path: Path) -> None:
    scenarios = tmp_path / "suite.jsonl"
    save_jsonl(scenarios, [generate_bitemporal_belief_revision(42, variants=1)[0]])
    (tmp_path / "db").mkdir()
    with pytest.raises(SystemExit, match="0 worlds"):
        main(["saved-graphs", "import", "--db", str(tmp_path / "db"), "--scenarios", str(scenarios),
              "--world", "nope", "--artifacts-dir", str(tmp_path / "keep")])
    assert (tmp_path / "db").is_dir()


def test_verify_open_compares_stats(tmp_path: Path, capsys, monkeypatch) -> None:
    db = tmp_path / "db"
    db.mkdir()
    (db / "CURRENT").write_text("x\n")
    root = tmp_path / "keep"
    store.save_graph(
        db, root=root, artifact_id="a1", world={"scenario_id": "w"}, run={}, executor={},
        adapter={}, server={"stats_at_save": {"node_count": 5, "edge_count": 2, "uptime": 9}},
        capture_mode="import-copy", consistency="stopped-server", created_at="t",
    )
    opened = {}

    class FakeServer:
        def __init__(self, binary, db_path, *, extra_env, log_path) -> None:
            opened.update(db=db_path, extra_env=extra_env)
            self.base_url = "http://127.0.0.1:9"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

    class FakeTransport:
        stats: ClassVar[dict] = {"node_count": 5, "edge_count": 2, "uptime": 1}

        def __init__(self, url, timeout) -> None:
            pass

        def request(self, method, path, body=None):
            assert (method, path) == ("GET", "/stats")
            return self.stats

    monkeypatch.setattr(savedgraph_cli, "LocalMindGraphServer", FakeServer)
    from cogmembench.substrate import vendors

    monkeypatch.setattr(vendors, "HTTPJSONTransport", FakeTransport)
    args = ["saved-graphs", "verify", "a1", "--open", "--server-binary", "bin",
            "--artifacts-dir", str(root)]
    assert main(args) == 0
    result = _lines(capsys)[0]
    assert result["open"]["stats_compared"] == ["edge_count", "node_count"]
    assert opened["db"] != root / "graphs" / "w" / "a1" / "db"
    assert not opened["db"].exists()  # the working copy is removed

    FakeTransport.stats = {"node_count": 4, "edge_count": 2}
    assert main(args) == 1
    assert _lines(capsys)[0]["open"]["stats_differ"] == {"node_count": [5, 4]}

    with pytest.raises(SystemExit, match="server-binary"):
        main(["saved-graphs", "verify", "a1", "--open", "--artifacts-dir", str(root)])
