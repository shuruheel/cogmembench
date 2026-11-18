"""Repeated-extraction campaigns (p3): planning, isolation, resume. All offline."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from pathlib import Path

import pytest

from cogmembench.runners import CognitiveV2Runner
from cogmembench.runners import campaign as cp
from cogmembench.scenarios.generators import (
    generate_bitemporal_belief_revision,
    generate_decision_lineage,
)
from cogmembench.scenarios.schema import save_jsonl

CONDITIONS = ("stateless", "automatic-passive")
# A paid campaign (mindgraph-natural) must be acknowledged and capped; the fakes spend nothing.
ACK = {"acknowledged_usd": 100.0, "cap_usd": 100.0}


@pytest.fixture
def bank(tmp_path: Path) -> Path:
    path = tmp_path / "bank.jsonl"
    save_jsonl(
        path,
        [
            *generate_bitemporal_belief_revision(42, variants=2),
            generate_decision_lineage(42, variants=1)[0],
        ],
    )
    return path


@pytest.fixture
def worlds(bank: Path, tmp_path: Path) -> tuple[cp.WorldRef, ...]:
    return cp.load_worlds(bank, split_dir=tmp_path / "split")


def _spec(worlds, **overrides) -> cp.CampaignSpec:
    values = {
        "campaign_id": "c1",
        "arm": "test",
        "worlds": worlds,
        "adapter": "mindgraph-natural",
        "conditions": CONDITIONS,
        "extractions": 2,
    }
    values.update(overrides)
    return cp.CampaignSpec(**values)


class FakeLauncher:
    """Stands in for a server: makes the db directory, optionally writes a usage ledger."""

    isolation = "server"

    def __init__(self, usage_usd: float | None = None) -> None:
        self.starts: list[Path] = []
        self.stops = 0
        self.usage_usd = usage_usd

    def provenance(self) -> dict:
        return {"server_build_sha": "abc1234", "server_binary_sha256": "0" * 64}

    def start(self, unit_dir: Path, db_dir: Path, port: int) -> str:
        if db_dir.exists():
            raise FileExistsError(db_dir)
        db_dir.mkdir(parents=True)
        self.starts.append(db_dir)
        if self.usage_usd is not None:
            unit_dir.mkdir(parents=True, exist_ok=True)
            (unit_dir / "llm-usage.jsonl").write_text(
                json.dumps({"provider_cost_usd": self.usage_usd}) + "\n"
            )
        return f"http://127.0.0.1:{port}"

    def stop(self) -> dict:
        self.stops += 1
        return {"server_exit_code": 0, "stopped_cleanly": True}


class RecordingFactory:
    """Builds the real runner on the reference substrate and records the unit environment."""

    def __init__(self, fail_on: set[str] | None = None, die_on: set[str] | None = None) -> None:
        self.envs: list[dict] = []
        self.fail_on = fail_on or set()
        self.die_on = die_on or set()

    def __call__(self, **kwargs):
        self.envs.append(
            {
                key: os.environ.get(key)
                for key in (
                    "MINDGRAPH_BASE_URL",
                    cp.MINDGRAPH_DEDICATED_ENV,
                    cp.MINDGRAPH_SETTINGS_ENV,
                )
            }
        )
        run_id = kwargs["run_id"]
        if any(run_id.endswith(name) for name in self.die_on):
            raise KeyboardInterrupt  # the process dies: no ledger entry after "started"
        if any(run_id.endswith(name) for name in self.fail_on):
            raise RuntimeError("extraction failed")
        return CognitiveV2Runner(**{**kwargs, "adapter": "reference"})


def _ledger(campaign_dir: Path) -> list[dict]:
    return cp.CampaignLedger(campaign_dir / "ledger.jsonl").events()


def _rows(campaign_dir: Path, run_id: str) -> list[dict]:
    path = campaign_dir / "evaluated" / f"{run_id}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_load_worlds_splits_byte_copies_and_filters(bank: Path, tmp_path: Path) -> None:
    worlds = cp.load_worlds(bank, split_dir=tmp_path / "split")
    lines = bank.read_bytes().splitlines(keepends=True)
    assert len(worlds) == 3
    for world, line in zip(worlds, lines, strict=True):
        assert Path(world.path).read_bytes() == line
        assert world.sessions >= 1 and world.checkpoints >= 1
        assert len(world.public_hash) == 64
    # A directory of single-world files is used in place.
    in_place = cp.load_worlds(tmp_path / "split")
    assert {Path(w.path).parent for w in in_place} == {tmp_path / "split"}
    picked = cp.load_worlds(bank, world_ids=[worlds[2].world_id], split_dir=tmp_path / "s2")
    assert [w.world_id for w in picked] == [worlds[2].world_id]
    with pytest.raises(ValueError, match="unknown world ids"):
        cp.load_worlds(bank, world_ids=["nope"], split_dir=tmp_path / "s3")
    with pytest.raises(ValueError, match="split_dir"):
        cp.load_worlds(bank)
    # A duplicated world is refused even when the filter leaves it out.
    doubled = tmp_path / "doubled.jsonl"
    doubled.write_bytes(lines[0] + lines[0] + lines[1])
    with pytest.raises(ValueError, match="more than once"):
        cp.load_worlds(doubled, world_ids=[worlds[1].world_id], split_dir=tmp_path / "s4")


def test_plan_orders_extractions_outer_and_families_round_robin(worlds) -> None:
    spec = _spec(worlds, max_extraction_tokens=5000)
    units = cp.plan_units(spec)
    assert len(units) == 6
    assert [u.extraction_index for u in units] == [0, 0, 0, 1, 1, 1]
    families = [u.world.family for u in units[:3]]
    assert families[0] != families[1]  # round-robin: two families alternate first
    assert units[0].unit_id == f"{units[0].world.world_id}-x0"
    assert units[3].run_id == f"c1-{units[3].world.world_id}-x1"
    assert all(u.runner_kwargs["extraction_index"] == u.extraction_index for u in units)
    env = units[0].adapter_env
    assert env[cp.MINDGRAPH_DEDICATED_ENV] == "1"
    assert json.loads(env[cp.MINDGRAPH_SETTINGS_ENV]) == {"max_extraction_tokens": 5000}


def test_namespace_adapter_gets_a_namespace_per_extraction(worlds) -> None:
    spec = _spec(
        worlds, adapter="supermemory-natural", adapter_settings={"namespace_prefix": "lane"}
    )
    prefixes = {
        u.extraction_index: json.loads(u.adapter_env[cp.SUPERMEMORY_SETTINGS_ENV])[
            "namespace_prefix"
        ]
        for u in cp.plan_units(spec)
    }
    assert prefixes == {0: "lane-x0", 1: "lane-x1"}
    default = _spec(worlds, adapter="supermemory-natural")
    unit = cp.plan_units(default)[-1]
    assert json.loads(unit.adapter_env[cp.SUPERMEMORY_SETTINGS_ENV]) == {
        "namespace_prefix": "sessions-x1"
    }


def test_non_extracting_adapter_runs_one_extraction(worlds) -> None:
    spec = _spec(worlds, adapter="bm25-content", extractions=1)
    units = cp.plan_units(spec)
    assert len(units) == len(worlds)
    assert {u.isolation for u in units} == {"none"}
    assert all(u.adapter_env == {} for u in units)
    with pytest.raises(ValueError, match="adapter_settings"):
        _spec(worlds, adapter="bm25-content", extractions=1, adapter_settings={"x": 1})
    # E > 1 on an adapter the campaign cannot isolate is refused, not collapsed to 1.
    for adapter in ("bm25-content", "mem0-oss", "zep-cloud", "cognee", "vector", "hybrid"):
        with pytest.raises(ValueError, match="repeated extraction"):
            _spec(worlds, adapter=adapter, extractions=3)


def test_spec_refuses_conditions_the_unit_could_never_complete(worlds) -> None:
    # Answer-dependent context with agent replicates: the runner would raise after launch.
    for condition in ("agent-directed-active", "oracle-passive"):
        with pytest.raises(ValueError, match="does not depend on the answer"):
            _spec(
                worlds,
                adapter="bm25-content",
                extractions=1,
                conditions=(condition,),
                agent_trials=2,
            )
    # The natural adapters expose automatic capture only: these would be capability_absent.
    for adapter in ("mindgraph-natural", "supermemory-natural"):
        for condition in ("agent-directed-active", "oracle-passive"):
            with pytest.raises(ValueError, match="captures automatically only"):
                _spec(worlds, adapter=adapter, conditions=("automatic-passive", condition))
    spec = _spec(worlds, conditions=("transcript", "automatic-passive"), agent_trials=3)
    assert len(cp.plan_units(spec)) == 2 * len(worlds)


def test_plan_hash_ignores_paths_and_pins_world_content(worlds) -> None:
    moved = tuple(
        cp.WorldRef(**{**w.__dict__, "path": "/elsewhere/" + Path(w.path).name}) for w in worlds
    )
    assert _spec(worlds).plan_hash() == _spec(moved).plan_hash()
    changed = (cp.WorldRef(**{**worlds[0].__dict__, "public_hash": "f" * 64}), *worlds[1:])
    assert _spec(worlds).plan_hash() != _spec(changed).plan_hash()
    assert _spec(worlds).plan_hash() != _spec(worlds, extractions=3).plan_hash()
    spec = _spec(worlds, adapter_settings={"a": 1})
    assert cp.CampaignSpec.from_dict(spec.to_dict()) == spec


def test_campaign_gives_each_extraction_a_fresh_server_and_distinct_trials(
    worlds, tmp_path: Path
) -> None:
    launcher = FakeLauncher(usage_usd=0.25)
    factory = RecordingFactory()
    campaign_dir = tmp_path / "campaign"
    result = cp.run_campaign(
        _spec(worlds),
        campaign_dir=campaign_dir,
        executor=cp.InProcessUnitExecutor(factory),
        launcher=launcher,
        graphs_dir=tmp_path / "graphs",
        **ACK,
    )
    assert result.stopped_reason is None
    assert len(result.finished) == 6 and not result.failed
    assert len(set(launcher.starts)) == 6 and launcher.stops == 6
    assert all(env["MINDGRAPH_BASE_URL"] == "http://127.0.0.1:18800" for env in factory.envs)
    assert all(env[cp.MINDGRAPH_DEDICATED_ENV] == "1" for env in factory.envs)
    assert result.spent_usd == pytest.approx(6 * 0.25)
    units = cp.plan_units(_spec(worlds))
    ids_by_extraction: dict[int, set[str]] = {0: set(), 1: set()}
    for unit in units:
        rows = _rows(campaign_dir, unit.run_id)
        assert len(rows) == len(CONDITIONS)
        assert all(row["extraction_index"] == unit.extraction_index for row in rows)
        ids_by_extraction[unit.extraction_index] |= {row["trial_id"] for row in rows}
        graph = json.loads((campaign_dir / "units" / unit.unit_id / "graph.json").read_text())
        assert graph["schema"] == cp.GRAPH_SCHEMA
        assert graph["world_id"] == unit.world.world_id
        assert graph["scenario_public_hash"] == unit.world.public_hash
        assert graph["extraction_index"] == unit.extraction_index
        assert graph["db_path"] == str(tmp_path / "graphs" / unit.unit_id / "db")
        assert graph["server_build_sha"] == "abc1234"
        assert graph["stopped_cleanly"] is True
        assert graph["usage_ledger"].endswith("llm-usage.jsonl")
        unit_json = json.loads((campaign_dir / "units" / unit.unit_id / "unit.json").read_text())
        written = cp.UnitSpec.from_dict(unit_json)
        # The plan's unit plus its per-unit limit: one extraction run of 52k tokens a session.
        settings = json.loads(written.adapter_env[cp.MINDGRAPH_SETTINGS_ENV])
        assert settings == {"max_extraction_tokens": unit.world.sessions * 52000}
        assert written.runner_kwargs == unit.runner_kwargs  # a free agent gets no cost limit
        assert (written.unit_id, written.run_id, written.world) == (
            unit.unit_id,
            unit.run_id,
            unit.world,
        )
    assert len(ids_by_extraction[0]) == len(ids_by_extraction[1]) == 6
    assert ids_by_extraction[0].isdisjoint(ids_by_extraction[1])
    finished = [e for e in _ledger(campaign_dir) if e["event"] == "finished"]
    assert all(e["extraction_source"] == "server-ledger" for e in finished)

    # Running it again does nothing: every unit is complete, so there is nothing to acknowledge.
    again = cp.run_campaign(
        _spec(worlds),
        campaign_dir=campaign_dir,
        executor=cp.InProcessUnitExecutor(factory),
        launcher=launcher,
        graphs_dir=tmp_path / "graphs",
    )
    assert len(again.skipped) == 6 and not again.finished
    assert len(launcher.starts) == 6


def test_resume_retries_failed_and_interrupted_units(worlds, tmp_path: Path) -> None:
    campaign_dir = tmp_path / "campaign"
    graphs = tmp_path / "graphs"
    units = cp.plan_units(_spec(worlds))
    second, third = units[1], units[2]

    first = cp.run_campaign(
        _spec(worlds),
        campaign_dir=campaign_dir,
        executor=cp.InProcessUnitExecutor(RecordingFactory(fail_on={second.unit_id})),
        launcher=FakeLauncher(),
        graphs_dir=graphs,
        **ACK,
    )
    assert first.finished == [units[0].unit_id]
    assert first.failed == [second.unit_id]
    assert "extraction failed" in first.stopped_reason

    # Resume; the third unit's process dies mid-run.
    with pytest.raises(KeyboardInterrupt):
        cp.run_campaign(
            _spec(worlds),
            campaign_dir=campaign_dir,
            executor=cp.InProcessUnitExecutor(RecordingFactory(die_on={third.unit_id})),
            launcher=FakeLauncher(),
            graphs_dir=graphs,
            **ACK,
        )
    state = cp.CampaignLedger(campaign_dir / "ledger.jsonl").state()
    assert state[second.unit_id].status == "finished"
    assert state[second.unit_id].attempts == 2
    assert state[third.unit_id].status == "started"
    assert (graphs / third.unit_id / "db").exists()
    assert (campaign_dir / "attempts" / f"{second.run_id}.1").is_dir()

    launcher = FakeLauncher()
    final = cp.run_campaign(
        _spec(worlds),
        campaign_dir=campaign_dir,
        executor=cp.InProcessUnitExecutor(RecordingFactory()),
        launcher=launcher,
        graphs_dir=graphs,
        **ACK,
    )
    assert final.skipped == [units[0].unit_id, second.unit_id]
    assert final.finished == [u.unit_id for u in units[2:]]
    # The interrupted unit got a fresh database, not the half-written one.
    assert launcher.starts[0] == graphs / third.unit_id / "db"
    events = [e for e in _ledger(campaign_dir) if e["unit_id"] == third.unit_id]
    assert [e["event"] for e in events] == ["started", "abandoned", "started", "finished"]
    assert events[-1]["attempt"] == 2
    assert len(_rows(campaign_dir, third.run_id)) == len(CONDITIONS)


def test_kept_failed_graph_is_renamed_not_reused(worlds, tmp_path: Path) -> None:
    campaign_dir = tmp_path / "campaign"
    graphs = tmp_path / "graphs"
    first_unit = cp.plan_units(_spec(worlds))[0]
    cp.run_campaign(
        _spec(worlds),
        campaign_dir=campaign_dir,
        executor=cp.InProcessUnitExecutor(RecordingFactory(fail_on={first_unit.unit_id})),
        launcher=FakeLauncher(),
        graphs_dir=graphs,
        **ACK,
    )
    launcher = FakeLauncher()
    cp.run_campaign(
        _spec(worlds),
        campaign_dir=campaign_dir,
        executor=cp.InProcessUnitExecutor(RecordingFactory()),
        launcher=launcher,
        graphs_dir=graphs,
        **ACK,
        keep_failed_graphs=True,
    )
    assert (graphs / f"{first_unit.unit_id}.1" / "db").is_dir()
    assert launcher.starts[0] == graphs / first_unit.unit_id / "db"


def test_a_different_plan_is_refused(worlds, tmp_path: Path) -> None:
    campaign_dir = tmp_path / "campaign"
    spec = _spec(worlds, adapter="reference", extractions=1)
    cp.run_campaign(spec, campaign_dir=campaign_dir, executor=cp.InProcessUnitExecutor())
    with pytest.raises(ValueError, match="different plan"):
        cp.run_campaign(
            _spec(worlds, adapter="reference", extractions=1, seed=7),
            campaign_dir=campaign_dir,
            executor=cp.InProcessUnitExecutor(),
        )


def test_launcher_rules_and_dry_run(worlds, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="server launcher"):
        cp.run_campaign(
            _spec(worlds), campaign_dir=tmp_path / "a", executor=cp.InProcessUnitExecutor()
        )
    with pytest.raises(ValueError, match="does not run against"):
        cp.run_campaign(
            _spec(worlds, adapter="reference", extractions=1),
            campaign_dir=tmp_path / "b",
            executor=cp.InProcessUnitExecutor(),
            launcher=FakeLauncher(),
        )
    out = tmp_path / "plan.txt"
    with out.open("w") as handle:
        result = cp.run_campaign(
            _spec(worlds),
            campaign_dir=tmp_path / "c",
            executor=cp.InProcessUnitExecutor(),
            dry_run=True,
            stdout=handle,
        )
    assert result.planned == 6
    assert sum(1 for line in out.read_text().splitlines() if "\t" in line) == 6
    assert not (tmp_path / "c").exists()


def test_reader_settings_do_not_change_the_plan_but_a_scoring_version_does(worlds) -> None:
    base = _spec(worlds).plan_hash()
    gated = _spec(worlds, reader_qualification="require", reader_qualification_record="/r.json")
    assert gated.plan_hash() == base
    assert _spec(worlds, scoring_version="natural-v1").plan_hash() != base
    # natural-v1 is left out of the hash, so plans written before natural-v2 became the
    # default keep their hash; a campaign.json without the field reads back as natural-v1.
    legacy = _spec(worlds, scoring_version="natural-v1")
    data = legacy.to_dict()
    del data["scoring_version"]
    assert cp.CampaignSpec.from_dict(data) == legacy
    with pytest.raises(ValueError, match="unknown scoring version"):
        _spec(worlds, scoring_version="natural-v9")
    with pytest.raises(ValueError, match="qualification policy"):
        _spec(worlds, reader_qualification="maybe")
    unit = cp.plan_units(_spec(worlds, scoring_version="natural-v2"))[0]
    assert unit.runner_kwargs["scoring_version"] == "natural-v2"
    assert unit.runner_kwargs["reader_qualification"] == "warn"


def test_an_unqualified_reader_is_refused_once_before_anything_runs(worlds, tmp_path) -> None:
    from cogmembench.validation.reader_qualification import ReaderQualificationError

    spec = _spec(worlds, model="open-model", reader_qualification="require")
    status = cp.check_campaign_reader(
        _spec(worlds, model="open-model", reader_qualification="off"), directory=tmp_path / "q"
    )
    assert status["status"] == "off"
    campaign_dir = tmp_path / "campaign"
    factory = RecordingFactory()
    with pytest.raises(ReaderQualificationError, match="missing"):
        cp.run_campaign(
            spec,
            campaign_dir=campaign_dir,
            executor=cp.InProcessUnitExecutor(factory),
            launcher=FakeLauncher(),
            graphs_dir=tmp_path / "graphs",
            qualification_dir=tmp_path / "q",
            **ACK,
        )
    assert not campaign_dir.exists() and not factory.envs


def test_the_record_found_once_is_handed_to_every_unit(worlds, tmp_path, monkeypatch) -> None:
    calls: list[dict] = []

    def passed(**kwargs):
        calls.append(kwargs)
        return {"status": "passed", "record": "/q/reader.json", "qualified": True}

    monkeypatch.setattr(cp, "check_qualification", passed)
    seen: list[dict] = []
    factory = RecordingFactory()

    def recording(**kwargs):
        seen.append(kwargs)
        return factory(**kwargs)

    campaign_dir = tmp_path / "campaign"
    cp.run_campaign(
        _spec(worlds, extractions=1),
        campaign_dir=campaign_dir,
        executor=cp.InProcessUnitExecutor(recording),
        launcher=FakeLauncher(),
        graphs_dir=tmp_path / "graphs",
        **ACK,
    )
    assert len(calls) == 1 and len(seen) == 3
    assert all(kwargs["reader_qualification_record"] == "/q/reader.json" for kwargs in seen)
    estimate = json.loads((campaign_dir / "estimates.jsonl").read_text().splitlines()[-1])
    assert estimate["reader_qualification"]["status"] == "passed"


def test_default_graphs_dir_is_outside_the_repository(monkeypatch, tmp_path: Path) -> None:
    from cogmembench.artifacts import ARTIFACTS_ENV

    monkeypatch.setenv(ARTIFACTS_ENV, str(tmp_path))
    assert cp.default_graphs_dir("c9") == tmp_path / "graphs" / ".campaign-work" / "c9"
    monkeypatch.delenv(ARTIFACTS_ENV)
    default = Path.home() / ".local" / "share" / "cogmembench" / "graphs" / ".campaign-work"
    assert cp.default_graphs_dir("c9") == default / "c9"
    assert not cp.default_graphs_dir("c9").is_relative_to(cp.ROOT)


def test_subprocess_unit_executor_runs_the_unit_entry_point(worlds, tmp_path: Path) -> None:
    spec = _spec(worlds[:1], adapter="reference", extractions=1, agent_trials=2)
    campaign_dir = tmp_path / "campaign"
    result = cp.run_campaign(spec, campaign_dir=campaign_dir, executor=cp.SubprocessUnitExecutor())
    unit = cp.plan_units(spec)[0]
    assert result.finished == [unit.unit_id]
    manifest = json.loads(
        (campaign_dir / "units" / unit.unit_id / "run.out").read_text().splitlines()[-1]
    )
    assert manifest["run_id"] == unit.run_id
    assert manifest["agent_trials"] == 2
    assert manifest["extraction_index"] == 0
    rows = _rows(campaign_dir, unit.run_id)
    assert all(len(row["evaluation_replicates"]) == 1 for row in rows)


# ── SubprocessServer against a tiny local stand-in (no MindGraph binary needed) ──

FAKE_SERVER = """
import http.server, os, pathlib, sys
if os.environ.get("FAKE_EXIT"):
    sys.exit(3)
pathlib.Path(os.environ["MINDGRAPH_DB_PATH"]).mkdir(parents=True)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()
    def log_message(self, *args):
        pass
http.server.HTTPServer(("127.0.0.1", int(os.environ["MINDGRAPH_PORT"])), H).serve_forever()
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_subprocess_server_starts_fresh_and_stops(tmp_path: Path) -> None:
    script = tmp_path / "fake_server.py"
    script.write_text(FAKE_SERVER)
    server = cp.SubprocessServer(
        [sys.executable, str(script)],
        {"MINDGRAPH_SERVER_SOURCE_SHA": "abc1234"},
        health_timeout=20,
        stop_timeout=5,
        poll_interval=0.05,
    )
    port = _free_port()
    db = tmp_path / "graphs" / "u-x0" / "db"
    base_url = server.start(tmp_path / "unit", db, port)
    assert base_url == f"http://127.0.0.1:{port}"
    assert db.is_dir()
    stopped = server.stop()
    assert stopped["stopped_cleanly"] is True
    assert server.provenance()["server_build_sha"] == "abc1234"
    assert len(server.provenance()["server_binary_sha256"]) == 64
    assert (tmp_path / "unit" / "server.log").exists()
    with pytest.raises(FileExistsError):
        server.start(tmp_path / "unit", db, port)


def test_subprocess_server_reports_an_early_exit(tmp_path: Path) -> None:
    script = tmp_path / "fake_server.py"
    script.write_text(FAKE_SERVER)
    server = cp.SubprocessServer(
        [sys.executable, str(script)], {"FAKE_EXIT": "1"}, health_timeout=20, poll_interval=0.05
    )
    with pytest.raises(RuntimeError, match="code 3"):
        server.start(tmp_path / "unit", tmp_path / "db", _free_port())


def test_subprocess_server_refuses_to_start_on_a_full_disk(tmp_path: Path) -> None:
    from cogmembench.artifacts import InsufficientDisk

    server = cp.SubprocessServer(
        [sys.executable, "-c", "import time; time.sleep(30)"], min_free_bytes=1 << 62
    )
    with pytest.raises(InsufficientDisk):
        server.start(tmp_path / "unit", tmp_path / "graphs" / "db", _free_port())
    assert server._process is None
    assert not (tmp_path / "graphs").exists()


def test_subprocess_server_refuses_a_port_another_server_holds(tmp_path: Path) -> None:
    """An orphan or foreign server on the port must not stand in for the unit's fresh graph."""
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        server = cp.SubprocessServer(
            [sys.executable, "-c", "import time; time.sleep(30)"], poll_interval=0.05
        )
        with pytest.raises(RuntimeError, match="already in use"):
            server.start(tmp_path / "unit", tmp_path / "graphs" / "db", port)
    assert server._process is None
    assert not (tmp_path / "graphs").exists()


def test_subprocess_server_stop_kills_the_process_group(tmp_path: Path) -> None:
    """A child the server spawned dies with it, so no orphan keeps the port."""
    script = tmp_path / "fake_server.py"
    script.write_text(FAKE_SERVER)
    pid_file = tmp_path / "child.pid"
    wrapper = tmp_path / "wrapper.py"
    wrapper.write_text(
        "import os, subprocess, sys\n"
        f"child = subprocess.Popen([sys.executable, {str(script)!r}])\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        "child.wait()\n"
    )
    server = cp.SubprocessServer(
        [sys.executable, str(wrapper)], health_timeout=20, stop_timeout=5, poll_interval=0.05
    )
    port = _free_port()
    server.start(tmp_path / "unit", tmp_path / "graphs" / "db", port)
    child = int(pid_file.read_text())
    server.stop()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not cp._port_free("127.0.0.1", port):
        time.sleep(0.05)
    assert cp._port_free("127.0.0.1", port)
    with pytest.raises(ProcessLookupError):
        for _ in range(100):
            os.kill(child, 0)
            time.sleep(0.05)


@pytest.mark.parametrize(
    ("adapter", "env_key"),
    [("mem0-natural", cp.MEM0_SETTINGS_ENV), ("zep-natural", cp.ZEP_SETTINGS_ENV)],
)
def test_vendor_adapters_get_a_user_per_extraction(worlds, adapter, env_key) -> None:
    spec = _spec(worlds, adapter=adapter, adapter_settings={"max_ingest_tokens": 9000})
    assert spec.isolation == "namespace"
    settings = {u.extraction_index: json.loads(u.adapter_env[env_key]) for u in cp.plan_units(spec)}
    assert settings == {
        0: {"max_ingest_tokens": 9000, "user_prefix": "sessions-x0"},
        1: {"max_ingest_tokens": 9000, "user_prefix": "sessions-x1"},
    }


@pytest.mark.parametrize("adapter", ["mem0-natural", "zep-natural"])
def test_an_unpriced_adapter_needs_the_flag_and_an_ingest_cap(worlds, adapter) -> None:
    rates = cp.load_rates()
    assert rates["extraction"][adapter]["fidelity"] == "unknown"
    capped = _spec(worlds, adapter=adapter, adapter_settings={"max_ingest_tokens": 9000})
    with pytest.raises(cp.CampaignRefused, match="--allow-unpriced-adapter"):
        cp.check_unpriced_adapter(capped, rates, allow=False)
    for settings in ({}, {"max_ingest_tokens": 0}, {"max_ingest_tokens": True}):
        uncapped = _spec(worlds, adapter=adapter, adapter_settings=settings)
        with pytest.raises(cp.CampaignRefused, match="max_ingest_tokens"):
            cp.check_unpriced_adapter(uncapped, rates, allow=True)
    cp.check_unpriced_adapter(capped, rates, allow=True)
    cp.check_unpriced_adapter(_spec(worlds, adapter="supermemory-natural"), rates, allow=False)


def test_run_campaign_refuses_an_unpriced_adapter_before_running(worlds, tmp_path: Path) -> None:
    campaign_dir = tmp_path / "campaign"
    with pytest.raises(cp.CampaignRefused, match="no extraction price"):
        cp.run_campaign(
            _spec(worlds, adapter="mem0-natural"),
            campaign_dir=campaign_dir,
            executor=cp.InProcessUnitExecutor(RecordingFactory()),
            **ACK,
        )
    assert not (campaign_dir / "ledger.jsonl").exists()
