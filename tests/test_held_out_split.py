"""Open/held-out split: seed assignment, commitment, verification and the repository guard."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from cogmembench import split_cli
from cogmembench.savedgraph import store
from cogmembench.scenarios.schema import save_jsonl
from cogmembench.scenarios.split import (
    COMMITMENT_SCHEMA,
    assign_seeds,
    build_commitment,
    commitment_sha256,
    draw_seeds,
    find_committed_held_out,
    held_out_secret_tokens,
    line_sha256,
    load_commitments,
    seed_commitment,
    verify_commitment,
    world_set_sha256,
    world_sha256,
)
from cogmembench.scenarios.transforms import recipe_label, stratum_of

PROJECT = Path(__file__).resolve().parents[1]
RECIPE = ["--generator-version", "cognitive-v2", "--scale", "development",
          "--family", "decision_lineage"]
STATE = {"sha": "0" * 40, "dirty": False, "paths": ["cogmembench", "configs"]}


@pytest.fixture(scope="module")
def worlds():
    return {seed: split_cli.generate_worlds(RECIPE, seed) for seed in (11, 12)}


def _commitment(held, seeds, nonce="ab" * 16):
    return build_commitment(
        name="t", recipe_argv=RECIPE, generator_state=STATE, held_out=held,
        held_out_seeds=seeds, nonce_hex=nonce, open_seeds=[1], held_out_fraction=0.5,
        created_at="2026-11-17T00:00:00+00:00",
    )


def test_assignment_is_deterministic_and_order_free():
    seeds = list(range(100, 120))
    first = assign_seeds(seeds, name="n", held_out_fraction=0.5)
    assert first == assign_seeds(list(reversed(seeds)), name="n", held_out_fraction=0.5)
    assert sum(side == "held-out" for side in first.values()) == 10
    assert first != assign_seeds(seeds, name="other", held_out_fraction=0.5)


def test_assignment_keeps_one_world_on_each_side():
    sides = assign_seeds([1, 2], name="n", held_out_fraction=0.99)
    assert sorted(sides.values()) == ["held-out", "open"]
    with pytest.raises(ValueError):
        assign_seeds([1, 2], name="n", held_out_fraction=1.0)
    with pytest.raises(ValueError):
        assign_seeds([1, 1], name="n", held_out_fraction=0.5)


def test_public_seeds_are_never_held_out():
    drawn = draw_seeds(3, rng=random.Random(1))
    for name in ("natural-20261120", "a", "b", "c", "d", "e"):
        for fraction in (0.1, 0.5, 0.99):
            sides = assign_seeds([20261112, *drawn], name=name, held_out_fraction=fraction,
                                 public=[20261112])
            assert sides[20261112] == "open"
            assert any(sides[seed] == "held-out" for seed in drawn)
    # With a public seed on the open side, every drawn seed may be held out.
    assert assign_seeds([5, 6], name="n", held_out_fraction=0.99, public=[5]) == {
        5: "open", 6: "held-out"
    }
    with pytest.raises(ValueError, match="drawn"):
        assign_seeds([1, 2], name="n", held_out_fraction=0.5, public=[1, 2])


def test_drawn_seeds_are_distinct_62_bit():
    seeds = draw_seeds(50, rng=random.Random(3))
    assert len(set(seeds)) == 50
    assert all(0 <= s < 2**62 for s in seeds)
    assert seeds == draw_seeds(50, rng=random.Random(3))


def test_world_sha256_is_the_hash_of_the_written_line(worlds, tmp_path):
    world = worlds[11][0]
    path = tmp_path / "w.jsonl"
    save_jsonl(path, [world])
    assert line_sha256(path.read_text()) == world_sha256(world)


def test_commitment_holds_no_seed_id_or_text(worlds):
    held = worlds[12]
    seeds = draw_seeds(1, rng=random.Random(9))
    commitment = _commitment(held, seeds)
    text = json.dumps(commitment)
    assert commitment["schema"] == COMMITMENT_SCHEMA
    assert str(seeds[0]) not in text
    for world in held:
        assert world.public.scenario_id not in text
        assert world.public.events[0].content[:40] not in text
    assert commitment["held_out_public_set_sha256"] == world_set_sha256(
        w.public_hash() for w in held
    )
    assert [r["world_sha256"] for r in commitment["held_out_worlds"]] == sorted(
        world_sha256(w) for w in held
    )
    # Strata come from p1's transforms, the same labels the headroom gate reports.
    assert sorted(r["stratum"] for r in commitment["held_out_worlds"]) == sorted(
        stratum_of(w) for w in held
    )
    assert {r["recipe"] for r in commitment["held_out_worlds"]} == {recipe_label(w) for w in held}


def test_verify_commitment(worlds):
    held = worlds[12]
    commitment = _commitment(held, [7, 8], nonce="cd" * 16)
    ok = verify_commitment(commitment, held, seeds=[8, 7], nonce_hex="cd" * 16)
    assert ok["passed"] and ok["seed_commitment_ok"] and ok["count"] == len(held)
    missing = verify_commitment(commitment, held[1:])
    assert not missing["passed"] and len(missing["missing"]) == 1
    extra = verify_commitment(commitment, [*held, worlds[11][0]])
    assert not extra["passed"] and extra["unexpected"] == [world_sha256(worlds[11][0])]
    wrong_nonce = verify_commitment(commitment, held, seeds=[7, 8], nonce_hex="00" * 16)
    assert not wrong_nonce["passed"] and wrong_nonce["seed_commitment_ok"] is False
    assert seed_commitment([1, 2], "x") == seed_commitment([2, 1], "x")


def test_guard_finds_held_out_worlds_and_raw_rows(worlds, tmp_path):
    held = worlds[12]
    commitment = _commitment(held, [7])
    save_jsonl(tmp_path / "scenarios" / "leak.jsonl", [held[0]])
    save_jsonl(tmp_path / "scenarios" / "open.jsonl", worlds[11])
    raw = tmp_path / "results" / "raw" / "run.jsonl"
    raw.parent.mkdir(parents=True)
    raw.write_text(json.dumps({"scenario_public_hash": held[1].public_hash()}) + "\n")
    found = find_committed_held_out(tmp_path, [commitment])
    assert found == [tmp_path / "scenarios" / "leak.jsonl", raw]


def test_guard_scans_reports_records_and_secret_tokens(worlds, tmp_path):
    held = worlds[12]
    commitment = _commitment(held, [7])
    results = tmp_path / "results" / "aggregated"
    results.mkdir(parents=True)
    (results / "ok.md").write_text("open world " + worlds[11][0].public.scenario_id + "\n")
    record = results / "record.json"
    record.write_text(json.dumps({"worlds": [held[0].public_hash()]}))
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "scenarios" / "t.commitment.json").write_text(json.dumps(commitment))
    assert find_committed_held_out(tmp_path, [commitment]) == [record]
    report = results / "report.md"
    report.write_text(f"| {held[1].public.scenario_id} | 0.9 |\n")
    assert find_committed_held_out(tmp_path, [commitment]) == [record]
    private = {"seeds": [{"seed": 12, "side": "held-out"}, {"seed": 11, "side": "open"}],
               "held_out_files": [f"{w.public.scenario_id}.jsonl" for w in held]}
    tokens = held_out_secret_tokens(private, held)
    assert "12" in tokens and "11" not in tokens
    assert held[1].public.scenario_id in tokens
    assert find_committed_held_out(tmp_path, [commitment], secret_tokens=tokens) == [
        record, report,
    ]


def test_repository_holds_no_committed_held_out_world():
    commitments = list(load_commitments([PROJECT / "scenarios" / "held-out"]).values())
    assert find_committed_held_out(PROJECT, commitments) == []


def test_parse_recipe_refuses_seed_and_output():
    assert split_cli.parse_recipe("--scale development") == ["--scale", "development"]
    for bad in ("--seed 3", "--output x.jsonl", "--seed=3"):
        with pytest.raises(ValueError):
            split_cli.parse_recipe(bad)


@pytest.fixture
def durable(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())
    return tmp_path


def _split(tmp_path, **overrides):
    kwargs = {
        "name": "t1", "recipe_argv": RECIPE, "public_seeds": [11], "draw": 2, "rng": random.Random(5),
        "held_out_fraction": 0.3, "tiers": None, "open_dir": tmp_path / "repo" / "scenarios" / "open",
        "private_root": tmp_path / "private", "commitment_path": tmp_path / "repo" / "t1.json",
        "state": STATE, "created_at": "2026-11-17T00:00:00+00:00",
    }
    kwargs.update(overrides)
    return split_cli.split_worlds(**kwargs)


def test_split_worlds_writes_open_files_private_worlds_and_commitment(durable, worlds):
    summary = _split(durable)
    private_dir = durable / "private" / "held-out" / "t1"
    private = json.loads((private_dir / "split.private.json").read_text())
    commitment = json.loads((durable / "repo" / "t1.json").read_text())
    held_seeds = [r["seed"] for r in private["seeds"] if r["side"] == "held-out"]
    assert summary["held_out_seed_count"] == len(held_seeds) == 1
    assert commitment["open_seeds"] == summary["open_seeds"]
    assert private["commitment_sha256"] == commitment_sha256(commitment)
    assert not list((durable / "repo").rglob("split.private.json"))
    # Open files are byte-identical to `generate` with the same arguments.
    for seed in summary["open_seeds"]:
        for world in split_cli.generate_worlds(RECIPE, seed):
            path = durable / "repo" / "scenarios" / "open" / f"{world.public.scenario_id}.jsonl"
            expected = json.dumps(world.to_dict(), sort_keys=True) + "\n"
            assert path.read_text() == expected
    report = split_cli.verify_held_out(
        commitment, split_cli._load_worlds(private_dir), private=private, regenerate=True,
        current_sha="1" * 40,
    )
    assert report["passed"] and report["seed_commitment_ok"]
    assert report["regenerated"]["same_worlds_as_given"]
    assert "warning" in report["regenerated"]
    assert list((durable / "repo" / "scenarios" / "open").glob("*.jsonl"))
    assert find_committed_held_out(durable / "repo", [commitment]) == []


def test_split_worlds_refuses_overwrite_and_filters_tiers(durable):
    _split(durable, tiers=["easy"])
    commitment = json.loads((durable / "repo" / "t1.json").read_text())
    assert {r["difficulty_tier"] for r in commitment["held_out_worlds"]} == {"easy"}
    assert commitment["tiers"] == ["easy"]
    with pytest.raises(FileExistsError):
        _split(durable, tiers=["easy"])


def test_split_with_drawn_seeds_keeps_them_out_of_the_commitment(durable):
    summary = _split(durable, public_seeds=[11], draw=2, rng=random.Random(4),
                     held_out_fraction=0.5)
    assert 11 in summary["open_seeds"]
    private = json.loads(
        (durable / "private" / "held-out" / "t1" / "split.private.json").read_text()
    )
    text = (durable / "repo" / "t1.json").read_text()
    drawn = [row for row in private["seeds"] if row["seed"] != 11]
    assert len(drawn) == 2
    for row in drawn:
        assert (str(row["seed"]) in text) == (row["side"] == "open")
    assert summary["held_out_seed_count"] >= 1
    assert {"seed": 11, "side": "open"} in private["seeds"]


def test_split_refuses_public_seeds_only(durable):
    with pytest.raises(ValueError, match="--draw"):
        _split(durable, public_seeds=[11, 12], draw=0)
