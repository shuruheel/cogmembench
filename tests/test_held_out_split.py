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
    reveal_matches,
    seed_commitment,
    unrevealed_commitments,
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
    commitments = unrevealed_commitments(PROJECT / "scenarios" / "held-out")
    assert find_committed_held_out(PROJECT, commitments) == []


def test_every_commitment_in_the_repository_loads():
    assert load_commitments([PROJECT / "scenarios" / "held-out"])


def _private(seeds, nonce="ab" * 16):
    return {"schema": "cogmembench-held-out-private-v1", "nonce": nonce,
            "seeds": [{"seed": s, "side": "held-out"} for s in seeds] + [{"seed": 1, "side": "open"}]}


def test_a_matching_reveal_releases_its_set_and_is_not_scanned(worlds, tmp_path):
    commitment = _commitment(worlds[11], [11])
    folder = tmp_path / "scenarios" / "held-out"
    folder.mkdir(parents=True)
    (folder / "t.commitment.json").write_text(json.dumps(commitment))
    assert unrevealed_commitments(folder) == [commitment]
    private = _private([11])
    assert reveal_matches(commitment, private)
    (folder / "t.reveal.json").write_text(json.dumps(private))
    assert unrevealed_commitments(folder) == []
    # The reveal file names the seeds, but the scan never reads it.
    tokens = ["11", worlds[11][0].public.scenario_id]
    assert find_committed_held_out(tmp_path, [commitment], secret_tokens=tokens) == []


def test_a_wrong_or_orphaned_reveal_raises(worlds, tmp_path):
    commitment = _commitment(worlds[11], [11])
    folder = tmp_path / "held-out"
    folder.mkdir()
    (folder / "t.commitment.json").write_text(json.dumps(commitment))
    assert not reveal_matches(commitment, _private([12]))
    assert not reveal_matches(commitment, _private([11], nonce="cd" * 16))
    assert not reveal_matches(commitment, {"schema": "other"})
    (folder / "t.reveal.json").write_text(json.dumps(_private([12])))
    with pytest.raises(ValueError, match="does not match"):
        unrevealed_commitments(folder)
    (folder / "t.reveal.json").unlink()
    (folder / "u.reveal.json").write_text(json.dumps(_private([11])))
    with pytest.raises(ValueError, match="no commitment"):
        unrevealed_commitments(folder)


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


# The efficiency tier: whole history groups per seed, never committed


EFFICIENCY_RECIPE = ["--family", "decision_lineage", "--groups", "2", "--group-size", "2",
                     "--ratio", "4", "--ratio-budget", "300"]


def _efficiency_split(tmp_path, **overrides):
    kwargs = {
        "recipe_argv": EFFICIENCY_RECIPE, "command": "generate-efficiency",
        "open_dir": tmp_path / "private" / "open" / "t1", "held_out_fraction": 0.5,
        "project_root": tmp_path / "repo",
    }
    return _split(tmp_path, **{**kwargs, **overrides})


def _group(world):
    return world.hidden_world["efficiency_history"]["group_id"]


def test_an_efficiency_split_keeps_whole_history_groups_on_one_side(durable):
    summary = _efficiency_split(durable)
    private_dir = durable / "private" / "held-out" / "t1"
    private = json.loads((private_dir / "split.private.json").read_text())
    commitment = json.loads((durable / "repo" / "t1.json").read_text())
    held_seeds = [r["seed"] for r in private["seeds"] if r["side"] == "held-out"]
    held = split_cli._load_worlds(private_dir)
    opened = split_cli._load_worlds(durable / "private" / "open" / "t1")
    assert commitment["generator_command"] == private["generator_command"] == "generate-efficiency"
    # Each seed makes 2 groups of 2; a group's members are all on the side of their seed.
    assert len(held) == 4 * len(held_seeds) and summary["held_out_history_groups"] == 2 * len(held_seeds)
    assert not {_group(w) for w in held} & {_group(w) for w in opened}
    for world in held:
        assert any(f"-{seed}-g" in _group(world) for seed in held_seeds)
    # Members of one group share a seed-free key; different groups do not.
    by_group: dict[str, set[str]] = {}
    keys = {row["world_sha256"]: row["history_group"] for row in commitment["held_out_worlds"]}
    for world in held:
        by_group.setdefault(_group(world), set()).add(keys[world_sha256(world)])
    assert all(len(found) == 1 for found in by_group.values())
    assert len({next(iter(found)) for found in by_group.values()}) == len(by_group)
    # The commitment names no held-out seed, scenario id or group id.
    text = (durable / "repo" / "t1.json").read_text()
    for token in held_out_secret_tokens(private, held) + sorted({_group(w) for w in held}):
        assert token not in text
    # Nothing was written into the repository but the commitment.
    assert [p.name for p in (durable / "repo").rglob("*") if p.is_file()] == ["t1.json"]
    report = split_cli.verify_held_out(
        commitment, held, private=private, regenerate=True, current_sha=STATE["sha"]
    )
    assert report["passed"] and report["history_groups_ok"] is True
    assert report["regenerated"]["passed"] and report["regenerated"]["same_worlds_as_given"]


def test_a_wrong_history_group_fails_verification(durable):
    _efficiency_split(durable)
    held = split_cli._load_worlds(durable / "private" / "held-out" / "t1")
    commitment = json.loads((durable / "repo" / "t1.json").read_text())
    rows = commitment["held_out_worlds"]
    rows[0] = {**rows[0], "history_group": "0" * 64}
    report = verify_commitment(commitment, held)
    assert report["history_groups_ok"] is False and report["passed"] is False


def test_efficiency_worlds_are_never_written_into_the_repository(durable):
    with pytest.raises(ValueError, match="never committed"):
        _efficiency_split(durable, open_dir=durable / "repo" / "scenarios" / "open" / "t1")
    assert not (durable / "private" / "held-out" / "t1").exists()


def test_split_worlds_command_puts_open_efficiency_worlds_under_the_artifacts_root(durable, capsys):
    from cogmembench.cli import main

    code = main(
        ["split-worlds", "--name", "eff-t", "--generator", "generate-efficiency",
         "--recipe", " ".join(EFFICIENCY_RECIPE), "--seed", "11", "--draw", "1",
         "--artifacts-dir", str(durable / "artifacts"),
         "--commitment", str(durable / "eff-t.commitment.json"), "--allow-dirty"]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["open_dir"] == str(durable / "artifacts" / "open" / "eff-t")
    assert summary["open_worlds"] == 4 and summary["held_out_worlds"] == 4
    commitment = json.loads((durable / "eff-t.commitment.json").read_text())
    assert commitment["open_seeds"] == [11]
    assert main(
        ["verify-held-out", "--commitment", str(durable / "eff-t.commitment.json"),
         "--worlds", str(durable / "artifacts" / "held-out" / "eff-t"),
         "--private", str(durable / "artifacts" / "held-out" / "eff-t" / "split.private.json"),
         "--regenerate"]
    ) == 0


def test_a_commitment_without_a_generator_command_regenerates_with_generate(durable):
    _split(durable)
    commitment = json.loads((durable / "repo" / "t1.json").read_text())
    private_dir = durable / "private" / "held-out" / "t1"
    assert commitment.pop("generator_command") == "generate"
    report = split_cli.verify_held_out(
        commitment, split_cli._load_worlds(private_dir),
        private=json.loads((private_dir / "split.private.json").read_text()), regenerate=True,
    )
    assert report["regenerated"]["passed"] and report["history_groups_ok"] is None


def test_verify_held_out_reports_a_revealed_set_instead_of_scanning(durable, capsys):
    from cogmembench.cli import main

    _split(durable, commitment_path=durable / "repo" / "scenarios" / "held-out" / "t1.commitment.json")
    folder = durable / "repo" / "scenarios" / "held-out"
    private_dir = durable / "private" / "held-out" / "t1"
    private = json.loads((private_dir / "split.private.json").read_text())
    # A report naming a held-out seed fails the scan while the set is held out ...
    seed = next(row["seed"] for row in private["seeds"] if row["side"] == "held-out")
    (durable / "repo" / "results").mkdir()
    (durable / "repo" / "results" / "report.md").write_text(f"seed {seed}\n")
    argv = ["verify-held-out", "--commitment", str(folder / "t1.commitment.json"),
            "--worlds", str(private_dir), "--private", str(private_dir / "split.private.json"),
            "--scan-repo", str(durable / "repo")]
    assert main(argv) == 1
    assert json.loads(capsys.readouterr().out)["leaks"]
    # ... and passes once the private manifest is committed beside the commitment.
    (folder / "t1.reveal.json").write_text((private_dir / "split.private.json").read_text())
    assert main(argv) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["revealed"] == str(folder / "t1.reveal.json") and report["leaks"] == []
    assert unrevealed_commitments(folder) == []
    # A reveal that does not match fails.
    (folder / "t1.reveal.json").write_text(json.dumps({**private, "nonce": "00" * 16}))
    assert main(argv) == 1
    assert json.loads(capsys.readouterr().out)["revealed"] is None
