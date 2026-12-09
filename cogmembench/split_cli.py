"""Commands for the open/held-out split: ``split-worlds`` and ``verify-held-out``.

Held-out worlds and their seeds go to the private artifacts root, never into the repository.
Only the commitment file (hashes, no seed, no world text) is written under ``scenarios/``.

``--generator generate-efficiency`` splits the efficiency tier. One seed makes whole history
groups (K worlds sharing one history), so splitting on the seed keeps every group on one side.
Its worlds are about 650 KB each and never committed: open worlds go to the artifacts root
too, and anyone can make them again from the open seeds and the recipe in the commitment.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import secrets
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .savedgraph.store import ScratchRoot, check_durable_root, default_artifacts_root
from .scenarios.schema import Scenario, load_jsonl, save_jsonl
from .scenarios.split import (
    PRIVATE_SCHEMA,
    assign_seeds,
    build_commitment,
    commitment_sha256,
    difficulty_tier,
    draw_seeds,
    find_committed_held_out,
    held_out_secret_tokens,
    reveal_matches,
    reveal_path,
    verify_commitment,
    world_sha256,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GENERATOR_PATHS = ("cogmembench", "configs")
FORBIDDEN_RECIPE_FLAGS = ("--seed", "--output")
# The generator commands a split can drive. A commitment without ``generator_command`` was
# made with ``generate``.
GENERATOR_COMMANDS = ("generate", "generate-efficiency")
DEFAULT_GENERATOR = "generate"
# Generators whose worlds are never committed, open ones included.
UNCOMMITTED_GENERATORS = frozenset({"generate-efficiency"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def generator_state(project_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    """HEAD sha and whether the generator paths have uncommitted changes."""

    def git(*argv: str) -> str:
        return subprocess.run(
            ["git", "-C", str(project_root), *argv],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    return {
        "sha": git("rev-parse", "HEAD").strip(),
        "dirty": bool(git("status", "--porcelain", "--", *GENERATOR_PATHS).strip()),
        "paths": list(GENERATOR_PATHS),
    }


def parse_recipe(recipe: str) -> list[str]:
    argv = shlex.split(recipe)
    for token in argv:
        if token.split("=", 1)[0] in FORBIDDEN_RECIPE_FLAGS:
            raise ValueError(f"--recipe must not contain {token.split('=', 1)[0]}")
    return argv


def generate_worlds(
    recipe_argv: list[str], seed: int, command: str = DEFAULT_GENERATOR
) -> list[Scenario]:
    """The worlds ``cogmembench <command> <recipe> --seed <seed>`` writes, byte for byte."""
    from .cli import build_parser  # cli imports this module

    if command not in GENERATOR_COMMANDS:
        raise ValueError(f"unknown generator {command!r}; choose from {GENERATOR_COMMANDS}")
    with tempfile.TemporaryDirectory(prefix="cogmembench-split-") as tmp:
        output = Path(tmp) / "worlds.jsonl"
        args = build_parser().parse_args(
            [command, *recipe_argv, "--seed", str(seed), "--output", str(output)]
        )
        with contextlib.redirect_stdout(io.StringIO()):
            code = int(args.func(args))
        if code != 0:
            raise RuntimeError(f"{command} exited {code} for seed {seed}")
        return load_jsonl(output)


def _keep(scenarios: list[Scenario], tiers: list[str] | None) -> list[Scenario]:
    if not tiers:
        return scenarios
    return [s for s in scenarios if difficulty_tier(s) in set(tiers)]


def _write_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def split_worlds(
    *,
    name: str,
    recipe_argv: list[str],
    public_seeds: list[int],
    draw: int,
    held_out_fraction: float,
    tiers: list[str] | None,
    open_dir: Path,
    private_root: Path,
    commitment_path: Path,
    state: dict[str, Any],
    created_at: str,
    rng: Any = None,
    command: str = DEFAULT_GENERATOR,
    project_root: Path = PROJECT_ROOT,
) -> dict[str, Any]:
    if not name or "/" in name or name.startswith("."):
        raise ValueError(f"bad split name {name!r}")
    if command not in GENERATOR_COMMANDS:
        raise ValueError(f"unknown generator {command!r}; choose from {GENERATOR_COMMANDS}")
    if command in UNCOMMITTED_GENERATORS and _inside(open_dir, project_root):
        raise ValueError(
            f"{command} worlds are never committed; give an --open-dir outside the repository "
            "(the default is the artifacts root)"
        )
    if len(set(public_seeds)) != len(public_seeds):
        raise ValueError("duplicate --seed")
    if draw < 1:
        raise ValueError(
            "held-out worlds come only from drawn seeds; give --draw 1 or more "
            "(every --seed is public and goes to the open side)"
        )
    seeds = sorted(set(public_seeds) | set(draw_seeds(draw, rng=rng)))
    if len(seeds) < 2:
        raise ValueError("a split needs at least two seeds")
    if len(seeds) != len(public_seeds) + draw:
        raise ValueError("a drawn seed collided with a public seed; run again")
    private_dir = private_root / "held-out" / name
    for path in (private_dir, commitment_path):
        if path.exists():
            raise FileExistsError(f"refusing to overwrite {path}")
    sides = assign_seeds(
        seeds, name=name, held_out_fraction=held_out_fraction, public=public_seeds
    )
    by_seed = {seed: _keep(generate_worlds(recipe_argv, seed, command), tiers) for seed in seeds}
    held_seeds = [seed for seed in seeds if sides[seed] == "held-out"]
    open_seeds = [seed for seed in seeds if sides[seed] == "open"]
    held = [world for seed in held_seeds for world in by_seed[seed]]
    opened = [world for seed in open_seeds for world in by_seed[seed]]
    if not held or not opened:
        raise ValueError("each side needs at least one world after the tier filter")
    open_files = [open_dir / f"{world.public.scenario_id}.jsonl" for world in opened]
    for path in open_files:
        if path.exists():
            raise FileExistsError(f"refusing to overwrite {path}")

    nonce = secrets.token_hex(16)
    commitment = build_commitment(
        name=name,
        recipe_argv=recipe_argv,
        generator_state=state,
        held_out=held,
        held_out_seeds=held_seeds,
        nonce_hex=nonce,
        open_seeds=open_seeds,
        held_out_fraction=held_out_fraction,
        created_at=created_at,
        tiers=tiers,
        generator_command=command,
    )
    held_files = []
    private_dir.mkdir(parents=True)
    for world in held:
        path = private_dir / f"{world.public.scenario_id}.jsonl"
        save_jsonl(path, [world])
        held_files.append(path.name)
    for world, path in zip(opened, open_files, strict=True):
        save_jsonl(path, [world])
    private = {
        "schema": PRIVATE_SCHEMA,
        "name": name,
        "created_at": created_at,
        "seeds": [{"seed": seed, "side": sides[seed]} for seed in seeds],
        "nonce": nonce,
        "recipe_argv": recipe_argv,
        "generator_command": command,
        "tiers": sorted(tiers) if tiers else None,
        "generator": state,
        "held_out_fraction": held_out_fraction,
        "held_out_files": held_files,
        "open_files": [str(path) for path in open_files],
        "commitment_path": str(commitment_path),
        "commitment_sha256": commitment_sha256(commitment),
    }
    _write_json(private_dir / "split.private.json", private)
    _write_json(commitment_path, commitment)
    return {
        "name": name,
        "generator_command": command,
        "open_worlds": len(opened),
        "held_out_worlds": len(held),
        "held_out_history_groups": len(
            {row["history_group"] for row in commitment["held_out_worlds"] if "history_group" in row}
        ),
        "open_seeds": open_seeds,
        "held_out_seed_count": len(held_seeds),
        "open_dir": str(open_dir),
        "private_dir": str(private_dir),
        "commitment": str(commitment_path),
        "commitment_sha256": private["commitment_sha256"],
    }


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _load_worlds(target: Path) -> list[Scenario]:
    files = sorted(target.glob("*.jsonl")) if target.is_dir() else [target]
    return [world for path in files for world in load_jsonl(path)]


def cmd_split_worlds(args: argparse.Namespace) -> int:
    try:
        recipe = parse_recipe(args.recipe)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    if not args.draw:
        print("give --draw (held-out worlds come only from drawn seeds)", file=sys.stderr)
        return 2
    try:
        root = check_durable_root(
            Path(args.artifacts_dir).expanduser() if args.artifacts_dir else default_artifacts_root()
        )
    except ScratchRoot as error:
        print(str(error), file=sys.stderr)
        return 2
    state = generator_state()
    if state["dirty"] and not args.allow_dirty:
        print(
            "generator paths (cogmembench, configs) have uncommitted changes; commit them or "
            "pass --allow-dirty (the commitment records dirty: true)",
            file=sys.stderr,
        )
        return 2
    command = args.generator
    default_open = (
        root / "open" / args.name
        if command in UNCOMMITTED_GENERATORS
        else PROJECT_ROOT / "scenarios" / "open" / args.name
    )
    open_dir = Path(args.open_dir) if args.open_dir else default_open
    commitment = Path(
        args.commitment
        or PROJECT_ROOT / "scenarios" / "held-out" / f"{args.name}.commitment.json"
    )
    try:
        summary = split_worlds(
            name=args.name,
            recipe_argv=recipe,
            public_seeds=list(args.seed or []),
            draw=int(args.draw or 0),
            held_out_fraction=args.held_out_fraction,
            tiers=args.tier,
            open_dir=open_dir,
            private_root=root,
            commitment_path=commitment,
            state=state,
            created_at=args.created_at or _now(),
            command=command,
        )
    except (ValueError, FileExistsError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


def verify_held_out(
    commitment: dict[str, Any],
    worlds: list[Scenario],
    *,
    private: dict[str, Any] | None = None,
    regenerate: bool = False,
    current_sha: str | None = None,
) -> dict[str, Any]:
    seeds = nonce = None
    if private is not None:
        if private.get("schema") != PRIVATE_SCHEMA:
            raise ValueError("not a held-out private manifest")
        seeds = [row["seed"] for row in private["seeds"] if row["side"] == "held-out"]
        nonce = private["nonce"]
    report = verify_commitment(commitment, worlds, seeds=seeds, nonce_hex=nonce)
    if regenerate:
        if seeds is None:
            raise ValueError("--regenerate needs --private")
        made = [
            world
            for seed in seeds
            for world in _keep(
                generate_worlds(
                    list(commitment["recipe_argv"]),
                    seed,
                    commitment.get("generator_command", DEFAULT_GENERATOR),
                ),
                commitment.get("tiers"),
            )
        ]
        again = verify_commitment(commitment, made, seeds=seeds, nonce_hex=nonce)
        report["regenerated"] = {
            "passed": again["passed"],
            "missing": again["missing"],
            "unexpected": again["unexpected"],
            "same_worlds_as_given": sorted(map(world_sha256, made))
            == sorted(map(world_sha256, worlds)),
        }
        recorded = (commitment.get("generator") or {}).get("sha")
        if current_sha and recorded and current_sha != recorded:
            report["regenerated"]["warning"] = (
                f"generated at {current_sha}, committed at {recorded}; a mismatch may come from "
                "a generator change, not from the held-out set"
            )
        report["passed"] = report["passed"] and again["passed"]
    return report


def cmd_verify_held_out(args: argparse.Namespace) -> int:
    commitment = json.loads(Path(args.commitment).read_text(encoding="utf-8"))
    private = json.loads(Path(args.private).read_text(encoding="utf-8")) if args.private else None
    current = None
    if args.regenerate:
        try:
            current = generator_state()["sha"]
        except (OSError, subprocess.CalledProcessError):
            current = None
    if args.scan_repo and private is None:
        print("--scan-repo needs --private (the scan looks for the held-out seeds and ids)",
              file=sys.stderr)
        return 2
    worlds = _load_worlds(Path(args.worlds))
    try:
        report = verify_held_out(
            commitment,
            worlds,
            private=private,
            regenerate=args.regenerate,
            current_sha=current,
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    if args.scan_repo:
        reveal = reveal_path(Path(args.commitment))
        if reveal.exists():
            # A revealed set may be named anywhere; the reveal must still match the commitment.
            ok = reveal_matches(commitment, json.loads(reveal.read_text(encoding="utf-8")))
            report["revealed"] = str(reveal) if ok else None
            report["leaks"] = []
            report["passed"] = report["passed"] and ok
        else:
            leaks = find_committed_held_out(
                Path(args.scan_repo), [commitment],
                secret_tokens=held_out_secret_tokens(private, worlds),
            )
            report["leaks"] = [str(path) for path in leaks]
            report["passed"] = report["passed"] and not leaks
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


def register_split_commands(sub: Any) -> None:
    split = sub.add_parser(
        "split-worlds", help="split generator seeds into open worlds and committed held-out worlds"
    )
    split.add_argument("--name", required=True)
    split.add_argument(
        "--generator",
        choices=GENERATOR_COMMANDS,
        default=DEFAULT_GENERATOR,
        help="the command the recipe is passed to; generate-efficiency splits whole history "
        "groups and writes no world into the repository",
    )
    split.add_argument(
        "--recipe",
        required=True,
        help='arguments of --generator, e.g. "--generator-version cognitive-v2 --scale '
        'development --history-pressure tiered"; no --seed or --output',
    )
    split.add_argument(
        "--seed", type=int, action="append", help="public seed, always open; repeatable"
    )
    split.add_argument(
        "--draw", type=int, default=0,
        help="number of secret seeds to draw; the held-out side comes only from these",
    )
    split.add_argument("--held-out-fraction", type=float, default=0.5)
    split.add_argument("--tier", action="append", choices=["easy", "medium", "hard"])
    split.add_argument("--open-dir")
    split.add_argument("--artifacts-dir")
    split.add_argument("--commitment")
    split.add_argument("--allow-dirty", action="store_true")
    split.add_argument("--created-at")
    split.set_defaults(func=cmd_split_worlds)

    verify = sub.add_parser(
        "verify-held-out", help="check held-out worlds against a committed commitment file"
    )
    verify.add_argument("--commitment", required=True)
    verify.add_argument("--worlds", required=True, help="a JSONL file or a directory of them")
    verify.add_argument("--private", help="private manifest; adds the seed commitment check")
    verify.add_argument("--regenerate", action="store_true",
                        help="with --private: regenerate the worlds from the seeds and compare")
    verify.add_argument(
        "--scan-repo",
        help="with --private: fail if any text file under scenarios/ or results/ of this "
        "directory names a held-out seed, scenario id or hash",
    )
    verify.set_defaults(func=cmd_verify_held_out)
