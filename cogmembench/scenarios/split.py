"""Open and held-out worlds, with a public commitment to the held-out ones.

Generation is public and deterministic, so a world made from a public seed can be made again by
anyone. The unit of the split is therefore the generator seed. Open seeds are public. Held-out
seeds are drawn at random (62 bits) and kept in a private manifest, never committed. A public
seed never goes to the held-out side.

What is committed (``scenarios/held-out/<name>.commitment.json``) holds no seed, no scenario id
(ids embed the seed) and no event text: only each held-out world's sha256 and public hash, its
family and difficulty tier, and a sha256 over the sorted held-out seeds and a secret nonce. At
reveal, a verifier given the seeds and the nonce regenerates the worlds with the public generator
at the recorded commit and checks both. That shows the held-out worlds came from the generator,
were not hand-picked, and were fixed before any result.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import secrets
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from ..evaluators.trial_io import world_set_sha256
from .schema import Scenario
from .transforms import recipe_label, stratum_of

SPLIT_VERSION = "split-v1"
COMMITMENT_SCHEMA = "cogmembench-held-out-commitment-v1"
PRIVATE_SCHEMA = "cogmembench-held-out-private-v1"
SEED_BITS = 62


def world_sha256(scenario: Scenario) -> str:
    """sha256 of the exact line ``save_jsonl`` writes for this world, without the newline."""
    return hashlib.sha256(json.dumps(scenario.to_dict(), sort_keys=True).encode()).hexdigest()


def line_sha256(line: str) -> str:
    return hashlib.sha256(line.rstrip("\n").encode()).hexdigest()


def draw_seeds(count: int, *, rng: random.Random | None = None) -> list[int]:
    if count < 0:
        raise ValueError("count cannot be negative")
    source = rng or secrets.SystemRandom()
    seeds: set[int] = set()
    while len(seeds) < count:
        seeds.add(source.getrandbits(SEED_BITS))
    return sorted(seeds)


def assign_seeds(
    seeds: Sequence[int],
    *,
    name: str,
    held_out_fraction: float,
    public: Iterable[int] = (),
) -> dict[int, str]:
    """Each seed's side, ``held-out`` or ``open``; the same whatever the input order.

    Seeds in ``public`` are known to others and always go to the open side: a held-out world
    made from a known seed could be regenerated, gold included. The held-out fraction applies
    to the other (drawn, secret) seeds only, and at least one of them is held out.
    """
    if not 0 < held_out_fraction < 1:
        raise ValueError("held_out_fraction must be strictly between 0 and 1")
    if len(set(seeds)) != len(seeds):
        raise ValueError("duplicate seeds")
    if not seeds:
        return {}
    known = set(public)
    secret = [seed for seed in seeds if seed not in known]
    if not secret:
        raise ValueError("the held-out side needs at least one drawn (secret) seed")
    ranked = sorted(
        secret,
        key=lambda seed: hashlib.sha256(f"{SPLIT_VERSION}\0{name}\0{seed}".encode()).hexdigest(),
    )
    held = max(math.ceil(held_out_fraction * len(ranked)), 1)
    if not known and len(ranked) >= 2:
        held = min(held, len(ranked) - 1)
    sides = {seed: ("held-out" if rank < held else "open") for rank, seed in enumerate(ranked)}
    sides.update({seed: "open" for seed in seeds if seed in known})
    return sides


def seed_commitment(seeds: Sequence[int], nonce_hex: str) -> str:
    material = json.dumps({"nonce": nonce_hex, "seeds": sorted(int(s) for s in seeds)},
                          sort_keys=True)
    return hashlib.sha256(material.encode()).hexdigest()


def difficulty_tier(scenario: Scenario) -> str:
    hidden = scenario.hidden_world or {}
    incident = hidden.get("incident_world") or {}
    return str(hidden.get("difficulty_tier") or incident.get("difficulty_tier") or "unspecified")


def _group_id(scenario: Scenario) -> str | None:
    """The efficiency history group of a world, or None. It embeds the seed: never publish it."""
    history = (scenario.hidden_world or {}).get("efficiency_history") or {}
    group = history.get("group_id")
    return str(group) if group else None


def history_group_keys(worlds: Sequence[Scenario]) -> dict[str, str]:
    """A seed-free key per efficiency history group: sha256 over its members' world hashes.

    Members of a group share one history, so a run is clustered by group; the group id names
    the seed and cannot be committed. Worlds outside the efficiency tier get no key.
    """
    members: dict[str, list[str]] = {}
    for world in worlds:
        group = _group_id(world)
        if group is not None:
            members.setdefault(group, []).append(world_sha256(world))
    return {
        group: hashlib.sha256("\n".join(sorted(hashes)).encode()).hexdigest()
        for group, hashes in members.items()
    }


def _world_entry(scenario: Scenario, groups: dict[str, str] | None = None) -> dict[str, Any]:
    group = _group_id(scenario)
    extra = {"history_group": groups[group]} if groups and group in groups else {}
    return {
        **extra,
        "family": scenario.public.family,
        "difficulty_tier": difficulty_tier(scenario),
        # The headroom gate's stratum and recipe (p1's ``transforms``), so a held-out set can be
        # checked against a gate report stratum by stratum.
        "stratum": stratum_of(scenario),
        "recipe": recipe_label(scenario),
        "public_hash": scenario.public_hash(),
        "world_sha256": world_sha256(scenario),
    }


def build_commitment(
    *,
    name: str,
    recipe_argv: list[str],
    generator_state: dict[str, Any],
    held_out: Sequence[Scenario],
    held_out_seeds: Sequence[int],
    nonce_hex: str,
    open_seeds: Sequence[int],
    held_out_fraction: float,
    created_at: str,
    tiers: Sequence[str] | None = None,
    generator_command: str = "generate",
) -> dict[str, Any]:
    """The public commitment. ``tiers`` records a tier filter applied after generation.

    Efficiency worlds carry ``history_group``, a seed-free key shared by a group's members
    (``history_group_keys``), never the group id, which names the seed.
    """
    groups = history_group_keys(held_out)
    worlds = sorted(
        (_world_entry(s, groups) for s in held_out), key=lambda row: row["world_sha256"]
    )
    return {
        "schema": COMMITMENT_SCHEMA,
        "split_version": SPLIT_VERSION,
        "name": name,
        "created_at": created_at,
        "generator_command": generator_command,
        "recipe_argv": list(recipe_argv),
        "generator": dict(generator_state),
        "held_out_fraction": held_out_fraction,
        "tiers": sorted(tiers) if tiers else None,
        "open_seeds": sorted(int(s) for s in open_seeds),
        "held_out_seed_count": len(held_out_seeds),
        "seed_commitment_sha256": seed_commitment(held_out_seeds, nonce_hex),
        "held_out_worlds": worlds,
        "held_out_set_sha256": hashlib.sha256(
            "\n".join(row["world_sha256"] for row in worlds).encode()
        ).hexdigest(),
        "held_out_public_set_sha256": world_set_sha256(row["public_hash"] for row in worlds),
    }


def commitment_sha256(commitment: dict[str, Any]) -> str:
    """sha256 of the commitment file's canonical text; what a leaderboard row cites."""
    return hashlib.sha256(json.dumps(commitment, indent=2, sort_keys=True).encode()).hexdigest()


def verify_commitment(
    commitment: dict[str, Any],
    scenarios: Sequence[Scenario],
    *,
    seeds: Sequence[int] | None = None,
    nonce_hex: str | None = None,
) -> dict[str, Any]:
    """Every committed world present, nothing else, and (with seeds and nonce) the seed hash."""
    if commitment.get("schema") != COMMITMENT_SCHEMA:
        raise ValueError(f"not a held-out commitment: schema {commitment.get('schema')!r}")
    committed = [row["world_sha256"] for row in commitment["held_out_worlds"]]
    given = [world_sha256(s) for s in scenarios]
    present = set(given)
    missing = [index for index, sha in enumerate(committed) if sha not in present]
    unexpected = sorted(sha for sha in present if sha not in set(committed))
    seed_ok = None
    if seeds is not None and nonce_hex is not None:
        seed_ok = (
            seed_commitment(seeds, nonce_hex) == commitment["seed_commitment_sha256"]
            and len(seeds) == commitment["held_out_seed_count"]
        )
    set_ok = (
        hashlib.sha256("\n".join(sorted(committed)).encode()).hexdigest()
        == commitment["held_out_set_sha256"]
    )
    # Efficiency worlds: each committed world's history group must be the key its given
    # group-mates make. None when the commitment records no groups.
    recorded = {
        row["world_sha256"]: row["history_group"]
        for row in commitment["held_out_worlds"]
        if "history_group" in row
    }
    groups_ok = None
    if recorded:
        keys = history_group_keys(scenarios)
        made = {world_sha256(s): keys.get(_group_id(s) or "") for s in scenarios}
        groups_ok = all(made.get(sha) == group for sha, group in recorded.items())
    return {
        "passed": not missing
        and not unexpected
        and set_ok
        and seed_ok is not False
        and groups_ok is not False,
        "count": len(committed),
        "missing": missing,
        "unexpected": unexpected,
        "set_hash_ok": set_ok,
        "seed_commitment_ok": seed_ok,
        "history_groups_ok": groups_ok,
    }


REVEAL_SUFFIX = ".reveal.json"
TEXT_SUFFIXES = (".jsonl", ".json", ".md", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".log")


def held_out_secret_tokens(private: dict[str, Any], worlds: Iterable[Scenario] = ()) -> list[str]:
    """Strings that reveal a held-out world: its seeds (decimal) and its scenario ids."""
    seeds = [str(row["seed"]) for row in private.get("seeds", []) if row.get("side") == "held-out"]
    names = [str(name).removesuffix(".jsonl") for name in private.get("held_out_files", [])]
    ids = [world.public.scenario_id for world in worlds]
    return sorted(set(seeds) | set(names) | set(ids))


def find_committed_held_out(
    repo_root: Path,
    commitments: Sequence[dict[str, Any]],
    *,
    secret_tokens: Iterable[str] = (),
) -> list[Path]:
    """Text files under ``scenarios/`` or ``results/`` that reveal a committed held-out world.

    A JSONL line matches when its sha256 is a committed world hash, when it parses as a world
    whose public hash is committed, or when it is a result row whose ``scenario_public_hash``
    is committed (raw rows carry the seed, so they must stay private until reveal). Any other
    text file (``.json``, ``.md`` and so on) matches when it contains a committed world or
    public hash, because reports and records name worlds next to their scenario ids.
    Commitment and reveal files themselves are skipped. With ``secret_tokens`` (from the private manifest:
    held-out seeds and scenario ids, which embed the seed), any file containing one matches.
    """
    world_hashes = {row["world_sha256"] for c in commitments for row in c["held_out_worlds"]}
    public_hashes = {row["public_hash"] for c in commitments for row in c["held_out_worlds"]}
    tokens = sorted({str(token) for token in secret_tokens if str(token)})
    if not world_hashes and not tokens:
        return []
    found: list[Path] = []
    for folder in ("scenarios", "results"):
        base = Path(repo_root) / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
                continue
            if path.name.endswith((".commitment.json", REVEAL_SUFFIX)):
                continue
            if _file_leaks(path, world_hashes, public_hashes, tokens):
                found.append(path)
    return found


def _file_leaks(
    path: Path, world_hashes: set[str], public_hashes: set[str], tokens: Sequence[str] = ()
) -> bool:
    if path.suffix != ".jsonl" or tokens:
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(token in text for token in tokens):
            return True
        if path.suffix != ".jsonl":
            return any(digest in text for digest in (*world_hashes, *public_hashes))
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            if line_sha256(line) in world_hashes:
                return True
            if not any(public in line for public in public_hashes) and '"public"' not in line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            if row.get("scenario_public_hash") in public_hashes:
                return True
            if isinstance(row.get("public"), dict) and "evaluator" in row:
                try:
                    if Scenario.from_dict(row).public_hash() in public_hashes:
                        return True
                except (KeyError, TypeError, ValueError):
                    continue
    return False


def load_commitments(paths: Iterable[Path]) -> dict[str, dict[str, Any]]:
    """Commitment files (or directories of ``*.commitment.json``) keyed by commitment sha256."""
    found: dict[str, dict[str, Any]] = {}
    for path in paths:
        path = Path(path)
        files = sorted(path.glob("*.commitment.json")) if path.is_dir() else [path]
        for item in files:
            commitment = json.loads(item.read_text(encoding="utf-8"))
            if commitment.get("schema") != COMMITMENT_SCHEMA:
                raise ValueError(f"{item}: not a held-out commitment")
            found[commitment_sha256(commitment)] = commitment
    return found


def reveal_matches(commitment: dict[str, Any], private: dict[str, Any]) -> bool:
    """True when ``private`` is the manifest behind ``commitment``: its held-out seeds and nonce
    make the committed seed hash."""
    if private.get("schema") != PRIVATE_SCHEMA:
        return False
    try:
        seeds = [int(row["seed"]) for row in private["seeds"] if row["side"] == "held-out"]
        nonce = str(private["nonce"])
    except (KeyError, TypeError, ValueError):
        return False
    return (
        seed_commitment(seeds, nonce) == commitment["seed_commitment_sha256"]
        and len(seeds) == commitment["held_out_seed_count"]
    )


def reveal_path(commitment_file: Path) -> Path:
    """Where a commitment's revealed manifest lives: ``<name>.reveal.json`` beside it."""
    name = Path(commitment_file).name.removesuffix(".commitment.json")
    return Path(commitment_file).with_name(name + REVEAL_SUFFIX)


def unrevealed_commitments(directory: Path) -> list[dict[str, Any]]:
    """The commitments in ``directory`` whose worlds are still held out.

    A set is revealed by committing its private manifest, unchanged, as ``<name>.reveal.json``
    beside its commitment. Its worlds, seeds and rows may then appear anywhere. A reveal file
    that does not match its commitment raises, so a wrong file cannot switch the guard off.
    """
    held: list[dict[str, Any]] = []
    for item in sorted(Path(directory).glob("*.commitment.json")):
        commitment = json.loads(item.read_text(encoding="utf-8"))
        if commitment.get("schema") != COMMITMENT_SCHEMA:
            raise ValueError(f"{item}: not a held-out commitment")
        reveal = reveal_path(item)
        if not reveal.exists():
            held.append(commitment)
            continue
        if not reveal_matches(commitment, json.loads(reveal.read_text(encoding="utf-8"))):
            raise ValueError(f"{reveal}: does not match {item.name} (seed commitment differs)")
    for reveal in sorted(Path(directory).glob("*" + REVEAL_SUFFIX)):
        name = reveal.name.removesuffix(REVEAL_SUFFIX)
        if not (reveal.parent / f"{name}.commitment.json").exists():
            raise ValueError(f"{reveal}: no commitment {name}.commitment.json beside it")
    return held
