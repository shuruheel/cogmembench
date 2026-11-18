"""Saved MindGraph graphs: a database directory kept with a manifest, so it can be read again.

Layout under the artifacts root::

    <root>/graphs/<world_id>/<artifact_id>/db/             the server's MINDGRAPH_DB_PATH
    <root>/graphs/<world_id>/<artifact_id>/manifest.json   written last
    <root>/graphs/<world_id>/<artifact_id>.partial/        in progress; never listed or replayed

Hash method ``tree-sha256-v1``: sha256 over the UTF-8 lines
``"<relative posix path>\\0<sha256 of the file's bytes>\\n"`` for every regular file, sorted by
path. A symlink is refused. Anyone can recompute it with ``sha256sum`` and ``sort``.

Code never deletes an artifact. The only things removed here are this module's own failed
partial copies.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = "cogmembench-saved-graph-v1"
ARTIFACTS_ENV = "COGMEMBENCH_ARTIFACTS_DIR"
HASH_METHOD = "tree-sha256-v1"
DEFAULT_MIN_FREE_BYTES = 1 << 30  # leave 1 GiB free after a copy
PARTIAL_SUFFIX = ".partial"
CAPTURE_MODES = ("attached-copy", "import-move", "import-copy")
CONSISTENCY = ("idle-copy-verified", "stopped-server", "unknown")

# Server settings worth recording. Any other MINDGRAPH_* key is kept unless it looks like a
# credential or an address; nothing else from the environment is ever written.
_ENV_ALLOW = frozenset(
    {
        "MINDGRAPH_CONTEXT_SOURCE_DEFAULT",
        "MINDGRAPH_WIKI_AUTOCOMPILE",
        "MINDGRAPH_BIBLIO_ENRICHMENT",
        "MINDGRAPH_LLM_MODEL",
        "MINDGRAPH_EMBEDDING_MODEL",
        "MINDGRAPH_SUBJECT_RESOLUTION",
    }
)
# Names that hold a credential. The replay server strips these from its environment too.
CREDENTIAL_SUFFIXES = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_ENV_DENY_SUFFIXES = (*CREDENTIAL_SUFFIXES, "_URL")
# ``server.env`` is read from the benchmark process, not from the server it describes.
RUNNER_ENV_SOURCE = "benchmark process environment; not read from the server"


class InsufficientDisk(RuntimeError):
    """A copy would leave less free space than allowed."""


class UnstableSource(RuntimeError):
    """The source database changed during every copy attempt."""


def default_artifacts_root() -> Path:
    """``$COGMEMBENCH_ARTIFACTS_DIR``, else ``~/.local/share/cogmembench``.

    The default is outside every git worktree on purpose: graphs kept in a scratch directory or
    a worktree have been lost before. The shared ``cogmembench.artifacts`` module, when present,
    decides instead.
    """
    try:
        from .. import artifacts  # type: ignore[attr-defined]
    except ImportError:
        value = os.environ.get(ARTIFACTS_ENV, "").strip()
        return Path(value).expanduser() if value else Path.home() / ".local" / "share" / "cogmembench"
    return Path(artifacts.default_artifacts_root())


def graphs_root(root: Path) -> Path:
    return Path(root) / "graphs"


class ScratchRoot(ValueError):
    """The artifacts root is a scratch or temporary directory, which gets cleared."""


def scratch_prefixes() -> tuple[Path, ...]:
    """Directories that are cleared on reboot or by routine cleanup."""
    paths = {Path("/tmp"), Path("/private/tmp"), Path("/var/tmp"), Path("/private/var/tmp"),
             Path(tempfile.gettempdir())}
    return tuple(sorted({path.resolve() for path in paths}))


def check_durable_root(root: Path) -> Path:
    """Refuse an artifacts root inside a scratchpad or a temporary directory.

    Graphs kept in a cleared scratch directory have been lost before. Returns the resolved root.
    """
    resolved = Path(root).expanduser().resolve()
    if "scratchpad" in resolved.parts:
        raise ScratchRoot(f"artifacts root {resolved} is inside a scratchpad; use a durable path")
    for prefix in scratch_prefixes():
        if resolved == prefix or resolved.is_relative_to(prefix):
            raise ScratchRoot(
                f"artifacts root {resolved} is under the temporary directory {prefix}; "
                f"set ${ARTIFACTS_ENV} or --artifacts-dir to a durable path"
            )
    return resolved


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_files(path: Path) -> list[tuple[str, str, int]]:
    """``(relative posix path, sha256, size)`` for every regular file, sorted by path."""
    root = Path(path)
    if not root.is_dir():
        raise FileNotFoundError(f"database directory not found: {root}")
    rows = []
    for current, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(dirs + files):
            item = Path(current) / name
            if item.is_symlink():
                raise ValueError(f"symlinks are not allowed in a saved graph: {item}")
        for name in files:
            item = Path(current) / name
            if not item.is_file():
                raise ValueError(f"not a regular file: {item}")
            rows.append((item.relative_to(root).as_posix(), file_sha256(item), item.stat().st_size))
    return sorted(rows)


def _tree_digest(files: list[tuple[str, str, int]]) -> str:
    digest = hashlib.sha256()
    for relative, sha, _size in files:
        digest.update(f"{relative}\0{sha}\n".encode())
    return digest.hexdigest()


def tree_sha256(path: Path) -> tuple[str, int, int]:
    """``(digest, size in bytes, file count)`` of a directory, by ``tree-sha256-v1``."""
    files = tree_files(path)
    return _tree_digest(files), sum(row[2] for row in files), len(files)


def safe_env(env: Mapping[str, str]) -> dict[str, str]:
    """The server settings from ``env`` that may be written down; never a credential."""
    kept = {}
    for key, value in env.items():
        if not key.startswith("MINDGRAPH_"):
            continue
        if key in _ENV_ALLOW or not key.endswith(_ENV_DENY_SUFFIXES):
            kept[key] = str(value)
    return dict(sorted(kept.items()))


@dataclass(frozen=True)
class SavedGraph:
    path: Path
    manifest: dict[str, Any]

    @property
    def db_path(self) -> Path:
        return self.path / "db"

    @property
    def artifact_id(self) -> str:
        return str(self.manifest["artifact_id"])


def _dir_size(path: Path) -> int:
    return sum(item.stat().st_size for item in Path(path).rglob("*") if item.is_file())


def copy_idle_database(
    source: Path,
    destination: Path,
    *,
    attempts: int = 3,
    settle_seconds: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Copy ``source`` to ``destination`` only if no file changed while copying.

    Each attempt hashes the source, copies it, hashes the source again and hashes the copy. All
    three must agree. Otherwise the copy is removed (it is this function's own) and the attempt
    is repeated after ``settle_seconds``. A file removed or renamed during the walk (a RocksDB
    compaction) counts as a change, not as a failure.
    """
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    if not Path(source).is_dir():
        raise FileNotFoundError(f"no database directory at {source}")
    for attempt in range(1, attempts + 1):
        try:
            before = tree_sha256(source)[0]
            shutil.copytree(source, destination, symlinks=True)
            after = tree_sha256(source)[0]
            copied = tree_sha256(destination)[0]
        except (shutil.Error, OSError):
            before, after, copied = "changed", "", ""
        if before == after == copied:
            return {"attempts": attempt, "digest": copied}
        if Path(destination).exists():
            shutil.rmtree(destination)
        if attempt < attempts:
            sleep(settle_seconds)
    raise UnstableSource(
        f"{source} changed during each of {attempts} copy attempts; stop the server or wait "
        "for extraction to finish, then save again"
    )


def _write_json(path: Path, document: dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def save_graph(
    source_db: Path,
    *,
    root: Path,
    artifact_id: str,
    world: Mapping[str, Any],
    run: Mapping[str, Any],
    executor: Mapping[str, Any],
    adapter: Mapping[str, Any],
    server: Mapping[str, Any],
    capture_mode: str,
    consistency: str,
    created_at: str,
    extraction_usage: Mapping[str, Any] | None = None,
    extra_files: Mapping[str, Path] | None = None,
    jobs_check: str | None = None,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    attempts: int = 3,
    settle_seconds: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    disk_usage: Callable[[Any], Any] = shutil.disk_usage,
) -> SavedGraph:
    """Keep ``source_db`` as an artifact and write its manifest last. Never overwrites."""
    if capture_mode not in CAPTURE_MODES:
        raise ValueError(f"capture_mode must be one of {CAPTURE_MODES}")
    if consistency not in CONSISTENCY:
        raise ValueError(f"consistency must be one of {CONSISTENCY}")
    if not artifact_id or "/" in artifact_id or artifact_id.endswith(PARTIAL_SUFFIX):
        raise ValueError(f"invalid artifact id: {artifact_id!r}")
    world_id = str(world.get("scenario_id") or "")
    if not world_id or "/" in world_id:
        raise ValueError("world.scenario_id is required")
    source = Path(source_db)
    if not source.is_dir():
        raise FileNotFoundError(f"database directory not found: {source}")
    root = Path(root)
    check_durable_root(root)
    graphs = graphs_root(root).resolve()
    if source.resolve().is_relative_to(graphs):
        raise ValueError(f"the source is already under the artifacts store: {source}")
    final = graphs_root(root) / world_id / artifact_id
    partial = final.with_name(final.name + PARTIAL_SUFFIX)
    if final.exists() or partial.exists():
        raise FileExistsError(f"artifact already exists: {final}")

    if capture_mode != "import-move":
        root.mkdir(parents=True, exist_ok=True)
        needed = _dir_size(source)
        free = disk_usage(root).free
        if free - needed < min_free_bytes:
            raise InsufficientDisk(
                f"copying {needed} bytes would leave {free - needed} bytes free under {root}; "
                f"at least {min_free_bytes} must stay free"
            )
    partial.mkdir(parents=True)
    copy_attempts = None
    try:
        if capture_mode == "import-move":
            try:
                os.replace(source, partial / "db")
            except OSError as exc:
                raise OSError(
                    f"cannot move {source} into the store ({exc}); use the copy mode instead"
                ) from exc
        else:
            copy_attempts = copy_idle_database(
                source, partial / "db", attempts=attempts, settle_seconds=settle_seconds,
                sleep=sleep,
            )["attempts"]
        files = tree_files(partial / "db")
        for name, path in (extra_files or {}).items():
            if Path(path).is_file():
                shutil.copy2(path, partial / name)
        manifest = {
            "schema": SCHEMA,
            "artifact_id": artifact_id,
            "created_at": created_at,
            "retention": "keep",
            "world": dict(world),
            "run": dict(run),
            "executor": dict(executor),
            "adapter": dict(adapter),
            "server": dict(server),
            "database": {
                "layout": "rocksdb-dir",
                "hash_method": HASH_METHOD,
                "sha256": _tree_digest(files),
                "size_bytes": sum(row[2] for row in files),
                "file_count": len(files),
                "files": [[relative, sha] for relative, sha, _size in files],
            },
            "capture": {
                "mode": capture_mode,
                "consistency": consistency,
                "attempts": copy_attempts,
                "source_path": str(source),
                "jobs_check": jobs_check,
            },
            "extraction_usage": dict(extraction_usage) if extraction_usage is not None else None,
        }
        _write_json(partial / "manifest.json", manifest)
    except BaseException:
        if capture_mode == "import-move" and (partial / "db").exists() and not source.exists():
            # Put the operator's database back where it was before reporting the failure.
            os.replace(partial / "db", source)
        shutil.rmtree(partial, ignore_errors=True)
        raise
    os.replace(partial, final)
    return SavedGraph(final, manifest)


def _artifact_from_dir(path: Path) -> SavedGraph:
    if path.name.endswith(PARTIAL_SUFFIX):
        raise ValueError(f"{path} is an unfinished save; it cannot be used")
    manifest_path = path / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"no manifest.json in {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA:
        raise ValueError(f"{manifest_path} has schema {manifest.get('schema')!r}, not {SCHEMA}")
    return SavedGraph(path, manifest)


def load_saved_graph(ref: str | Path, *, root: Path | None = None) -> SavedGraph:
    """An artifact by directory, manifest path, or artifact id (searched under the root)."""
    path = Path(ref).expanduser()
    if path.name == "manifest.json" and path.is_file():
        return _artifact_from_dir(path.parent)
    if path.is_dir():
        return _artifact_from_dir(path)
    graphs = graphs_root(root if root is not None else default_artifacts_root())
    matches = sorted(item for item in graphs.glob(f"*/{ref}") if item.is_dir())
    if not matches:
        raise FileNotFoundError(f"no saved graph {ref!r} under {graphs}")
    if len(matches) > 1:
        raise ValueError(f"artifact id {ref!r} is ambiguous: {[str(m) for m in matches]}")
    return _artifact_from_dir(matches[0])


def list_saved_graphs(root: Path) -> dict[str, Any]:
    """Every finished artifact, and the count and size of unfinished ones (left untouched)."""
    graphs = graphs_root(root)
    artifacts: list[dict[str, Any]] = []
    partial_count = 0
    partial_bytes = 0
    for world_dir in sorted(graphs.iterdir()) if graphs.is_dir() else []:
        if not world_dir.is_dir() or world_dir.name.startswith("."):
            continue
        for item in sorted(world_dir.iterdir()):
            if not item.is_dir():
                continue
            if item.name.endswith(PARTIAL_SUFFIX):
                partial_count += 1
                partial_bytes += _dir_size(item)
                continue
            try:
                saved = _artifact_from_dir(item)
            except (FileNotFoundError, ValueError, json.JSONDecodeError):
                continue
            manifest = saved.manifest
            artifacts.append(
                {
                    "artifact_id": saved.artifact_id,
                    "world": manifest["world"].get("scenario_id"),
                    "created_at": manifest.get("created_at"),
                    "size_bytes": manifest["database"]["size_bytes"],
                    "db_sha256": manifest["database"]["sha256"][:16],
                    "server_build_sha": (manifest.get("server") or {}).get("build_sha"),
                    "consistency": (manifest.get("capture") or {}).get("consistency"),
                    "path": str(item),
                }
            )
    artifacts.sort(key=lambda row: (str(row["world"]), str(row["created_at"])))
    return {
        "root": str(root),
        "artifacts": artifacts,
        "total_bytes": sum(row["size_bytes"] for row in artifacts),
        "partial": {"count": partial_count, "bytes": partial_bytes},
    }


def verify_saved_graph(saved: SavedGraph) -> dict[str, Any]:
    """Recompute the database hash and name every file that changed, appeared or went missing."""
    expected = saved.manifest["database"]["sha256"]
    recorded = {path: sha for path, sha in saved.manifest["database"].get("files", [])}
    try:
        files = tree_files(saved.db_path)
    except (FileNotFoundError, ValueError) as exc:
        return {"artifact_id": saved.artifact_id, "passed": False, "expected": expected,
                "actual": None, "changed_files": [], "error": str(exc)}
    actual = _tree_digest(files)
    current = {path: sha for path, sha, _size in files}
    changed = sorted(
        path for path in set(recorded) | set(current) if recorded.get(path) != current.get(path)
    )
    return {
        "artifact_id": saved.artifact_id,
        "passed": actual == expected and not changed,
        "expected": expected,
        "actual": actual,
        "changed_files": changed,
    }
