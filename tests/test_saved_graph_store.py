from __future__ import annotations

import hashlib
import json
import subprocess
from collections import namedtuple
from pathlib import Path

import pytest

from cogmembench.config import ROOT
from cogmembench.savedgraph import store
from cogmembench.savedgraph.store import (
    SCHEMA,
    InsufficientDisk,
    ScratchRoot,
    UnstableSource,
    check_durable_root,
    copy_idle_database,
    default_artifacts_root,
    list_saved_graphs,
    load_saved_graph,
    safe_env,
    save_graph,
    tree_sha256,
    verify_saved_graph,
)

CREATED = "2026-11-17T12:00:00+00:00"
_REAL_SCRATCH_PREFIXES = store.scratch_prefixes
Usage = namedtuple("Usage", "total used free")


@pytest.fixture(autouse=True)
def _tmp_is_durable_here(monkeypatch):
    # pytest's tmp_path sits under the system temp directory; the scratch check has its own tests.
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())


def _db(path: Path) -> Path:
    (path / "sub").mkdir(parents=True)
    (path / "CURRENT").write_bytes(b"MANIFEST-000001\n")
    (path / "000001.sst").write_bytes(b"x" * 300)
    (path / "sub" / "LOG").write_text("log line\n")
    return path


def _save(source: Path, root: Path, **overrides):
    kwargs = {
        "root": root,
        "artifact_id": "run-1--trial-a",
        "world": {"scenario_id": "world-1", "scenario_public_hash": "abc123"},
        "run": {"run_id": "run-1", "trial_id": "trial-a"},
        "executor": {"retrieval_k": 8},
        "adapter": {"name": "mindgraph-natural", "settings": {"chunk_limit": None}},
        "server": {"build_sha": "deadbeef", "binary_sha256": "f" * 64, "env": {}},
        "capture_mode": "attached-copy",
        "consistency": "idle-copy-verified",
        "created_at": CREATED,
        "disk_usage": lambda _path: Usage(10**12, 0, 10**12),
    }
    kwargs.update(overrides)
    return save_graph(source, **kwargs)


def test_tree_hash_matches_the_documented_shell_recipe(tmp_path: Path) -> None:
    db = _db(tmp_path / "db")
    lines = []
    for relative in ("000001.sst", "CURRENT", "sub/LOG"):
        lines.append(f"{relative}\0{hashlib.sha256((db / relative).read_bytes()).hexdigest()}\n")
    expected = hashlib.sha256("".join(lines).encode()).hexdigest()

    digest, size, count = tree_sha256(db)

    assert digest == expected
    assert count == 3
    assert size == sum((db / name).stat().st_size for name in ("000001.sst", "CURRENT", "sub/LOG"))


def test_a_symlink_is_refused(tmp_path: Path) -> None:
    db = _db(tmp_path / "db")
    (db / "link").symlink_to(db / "CURRENT")
    with pytest.raises(ValueError, match="symlinks"):
        tree_sha256(db)


def test_save_writes_a_manifest_and_leaves_the_source(tmp_path: Path) -> None:
    db = _db(tmp_path / "db")
    root = tmp_path / "artifacts"

    saved = _save(db, root)

    assert saved.path == root / "graphs" / "world-1" / "run-1--trial-a"
    assert db.is_dir()
    manifest = json.loads((saved.path / "manifest.json").read_text())
    assert manifest == saved.manifest
    assert manifest["schema"] == SCHEMA
    assert manifest["created_at"] == CREATED
    assert manifest["retention"] == "keep"
    assert manifest["world"] == {"scenario_id": "world-1", "scenario_public_hash": "abc123"}
    assert manifest["server"]["build_sha"] == "deadbeef"
    assert manifest["server"]["binary_sha256"] == "f" * 64
    assert manifest["database"]["sha256"] == tree_sha256(db)[0]
    assert manifest["database"]["size_bytes"] == tree_sha256(db)[1]
    assert manifest["capture"]["mode"] == "attached-copy"
    assert manifest["capture"]["attempts"] == 1
    assert not list((root / "graphs" / "world-1").glob("*.partial"))


def test_save_never_overwrites(tmp_path: Path) -> None:
    db = _db(tmp_path / "db")
    root = tmp_path / "artifacts"
    first = _save(db, root)
    before = (first.path / "manifest.json").read_text()

    with pytest.raises(FileExistsError):
        _save(db, root, created_at="later")

    assert (first.path / "manifest.json").read_text() == before


def test_a_failed_save_removes_only_its_partial_copy(tmp_path: Path) -> None:
    db = _db(tmp_path / "db")
    root = tmp_path / "artifacts"

    with pytest.raises(TypeError):
        _save(db, root, world={"scenario_id": "world-1", "bad": object()})

    assert db.is_dir() and (db / "CURRENT").is_file()
    assert list((root / "graphs" / "world-1").iterdir()) == []


def test_save_refuses_a_copy_that_would_fill_the_disk(tmp_path: Path) -> None:
    db = _db(tmp_path / "db")
    with pytest.raises(InsufficientDisk):
        _save(db, tmp_path / "artifacts", disk_usage=lambda _path: Usage(10**9, 0, 500))
    assert not (tmp_path / "artifacts" / "graphs").exists()


def test_a_database_that_keeps_changing_is_not_copied(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path / "db")
    calls = {"n": 0}
    real = store.tree_sha256

    def changing(path):
        calls["n"] += 1
        if Path(path) == db:
            (db / "CURRENT").write_bytes(f"MANIFEST-{calls['n']}\n".encode())
        return real(path)

    monkeypatch.setattr(store, "tree_sha256", changing)
    with pytest.raises(UnstableSource):
        copy_idle_database(db, tmp_path / "copy", attempts=2, sleep=lambda _s: None)
    assert not (tmp_path / "copy").exists()


def test_import_move_moves_the_database_into_the_store(tmp_path: Path) -> None:
    db = _db(tmp_path / "db")
    digest = tree_sha256(db)[0]

    saved = _save(db, tmp_path / "artifacts", capture_mode="import-move", consistency="stopped-server")

    assert not db.exists()
    assert saved.manifest["database"]["sha256"] == digest
    assert saved.manifest["capture"]["attempts"] is None
    assert verify_saved_graph(saved)["passed"]


def test_load_list_and_verify(tmp_path: Path) -> None:
    root = tmp_path / "artifacts"
    saved = _save(_db(tmp_path / "db"), root)
    (root / "graphs" / "world-1" / "other.partial").mkdir()
    (root / "graphs" / "world-1" / "other.partial" / "junk").write_text("x")

    assert load_saved_graph("run-1--trial-a", root=root).path == saved.path
    assert load_saved_graph(saved.path).artifact_id == "run-1--trial-a"
    assert load_saved_graph(saved.path / "manifest.json").artifact_id == "run-1--trial-a"
    with pytest.raises(FileNotFoundError):
        load_saved_graph("missing", root=root)
    with pytest.raises(ValueError, match="unfinished"):
        load_saved_graph(root / "graphs" / "world-1" / "other.partial")

    listing = list_saved_graphs(root)
    assert [row["artifact_id"] for row in listing["artifacts"]] == ["run-1--trial-a"]
    assert listing["partial"] == {"count": 1, "bytes": 1}
    assert listing["total_bytes"] == saved.manifest["database"]["size_bytes"]
    # Listing never deletes anything.
    assert (root / "graphs" / "world-1" / "other.partial" / "junk").is_file()

    assert verify_saved_graph(saved)["passed"]
    (saved.db_path / "000001.sst").write_bytes(b"y" * 300)
    (saved.db_path / "NEW").write_text("n")
    result = verify_saved_graph(saved)
    assert not result["passed"]
    assert result["changed_files"] == ["000001.sst", "NEW"]


def test_safe_env_never_records_a_credential() -> None:
    env = {
        "MINDGRAPH_CONTEXT_SOURCE_DEFAULT": "chunks",
        "MINDGRAPH_LLM_MODEL": "m",
        "MINDGRAPH_TOKEN": "secret",
        "MINDGRAPH_API_KEY": "secret",
        "MINDGRAPH_JWT_SECRET": "secret",
        "MINDGRAPH_BASE_URL": "http://x",
        "MINDGRAPH_DB_PASSWORD": "secret",
        "MINDGRAPH_PORT": "18790",
        "OPENAI_API_KEY": "secret",
        "HOME": "/Users/x",
    }
    assert safe_env(env) == {
        "MINDGRAPH_CONTEXT_SOURCE_DEFAULT": "chunks",
        "MINDGRAPH_LLM_MODEL": "m",
        "MINDGRAPH_PORT": "18790",
    }


def test_the_default_root_is_durable_and_outside_the_repository(monkeypatch) -> None:
    monkeypatch.delenv("COGMEMBENCH_ARTIFACTS_DIR", raising=False)
    root = default_artifacts_root()
    assert root == Path.home() / ".local" / "share" / "cogmembench"
    assert not root.resolve().is_relative_to(ROOT.resolve().parent)
    monkeypatch.setenv("COGMEMBENCH_ARTIFACTS_DIR", "/data/cmb")
    assert default_artifacts_root() == Path("/data/cmb")


def test_artifacts_under_the_project_are_ignored_by_git() -> None:
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert "/artifacts/" in lines
    done = subprocess.run(
        ["git", "-C", str(ROOT), "check-ignore", "-q", "artifacts/graphs/w/a/manifest.json"],
        check=False,
    )
    assert done.returncode == 0


def test_a_scratch_root_is_refused(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(ScratchRoot, match="scratchpad"):
        check_durable_root(tmp_path / "scratchpad" / "artifacts")
    monkeypatch.setattr(store, "scratch_prefixes", lambda: (tmp_path.resolve(),))
    with pytest.raises(ScratchRoot, match="temporary"):
        check_durable_root(tmp_path / "artifacts")
    with pytest.raises(ScratchRoot):
        _save(_db(tmp_path / "db"), tmp_path / "artifacts")
    assert not (tmp_path / "artifacts").exists()
    assert check_durable_root(Path.home() / ".local" / "share" / "cogmembench")


def test_the_real_scratch_prefixes_include_tmp() -> None:
    prefixes = _REAL_SCRATCH_PREFIXES()
    assert Path("/tmp").resolve() in prefixes
    assert Path("/var/tmp").resolve() in prefixes


def test_a_file_removed_during_the_copy_is_retried(tmp_path: Path, monkeypatch) -> None:
    db = _db(tmp_path / "db")
    calls = {"n": 0}
    real = store.tree_sha256

    def vanishing(path):
        calls["n"] += 1
        if calls["n"] == 1:
            raise FileNotFoundError("000001.sst removed by compaction")
        return real(path)

    monkeypatch.setattr(store, "tree_sha256", vanishing)
    result = copy_idle_database(db, tmp_path / "copy", attempts=2, sleep=lambda _s: None)
    assert result["attempts"] == 2
    assert tree_sha256(tmp_path / "copy")[0] == tree_sha256(db)[0]

    def copy_fails(src, dst, **_k):
        Path(dst).mkdir()
        raise store.shutil.Error([("a", "b", "gone")])

    monkeypatch.setattr(store, "tree_sha256", real)
    monkeypatch.setattr(store.shutil, "copytree", copy_fails)
    with pytest.raises(UnstableSource):
        copy_idle_database(db, tmp_path / "copy2", attempts=2, sleep=lambda _s: None)
    assert not (tmp_path / "copy2").exists()


def test_replay_server_strips_every_credential_suffix() -> None:
    from cogmembench.savedgraph.server import credential_keys, strip_credentials

    env = {"OPENAI_API_KEY": "a", "VOYAGE_KEY": "b", "DB_PASSWORD": "c", "GH_TOKEN": "d",
           "X_SECRET": "e", "PATH": "/bin", "MINDGRAPH_LLM_MODEL": "m"}
    assert strip_credentials(env) == {"PATH": "/bin", "MINDGRAPH_LLM_MODEL": "m"}
    assert credential_keys(env) == ["DB_PASSWORD", "GH_TOKEN", "OPENAI_API_KEY", "VOYAGE_KEY",
                                    "X_SECRET"]
