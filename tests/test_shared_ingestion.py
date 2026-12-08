"""Shared group ingestion in the budget sweep, against a local stub server. All offline.

The stub stands in for mindgraph-server: it keeps ingested sessions in its database
directory (so a copied snapshot carries them), writes MINDGRAPH_LLM_USAGE_LOG, and logs every
request with the sessions it held at that moment. What a read could see is checked there.
"""

from __future__ import annotations

import json
import re
import sys
from functools import cache
from pathlib import Path

import pytest

from cogmembench.cli import main
from cogmembench.reports.budget_sweep import build_budget_sweep_report
from cogmembench.reports.capture_cost import load_prices
from cogmembench.runners import budget_sweep
from cogmembench.runners.budget_sweep import (
    SweepRefused,
    SweepSpec,
    SweepSystem,
    plan_sweep,
    run_budget_sweep,
)
from cogmembench.runners.campaign import SubprocessServer, WorldRef
from cogmembench.runners.campaign_cost import CampaignRefused, load_rates
from cogmembench.runners.shared_ingestion import ROW_KEY, member_submissions, plan_groups
from cogmembench.savedgraph import store
from cogmembench.scenarios.efficiency import efficiency_groups
from cogmembench.scenarios.schema import Scenario, save_jsonl

STUB_SERVER = r'''
import http.server, json, os, pathlib, signal, sys, uuid
db = pathlib.Path(os.environ["MINDGRAPH_DB_PATH"])
db.mkdir(parents=True, exist_ok=True)
store = db / "sessions.jsonl"
usage = os.environ.get("MINDGRAPH_LLM_USAGE_LOG")
log = os.environ["STUB_REQUEST_LOG"]

def held():
    if not store.exists():
        return []
    return [json.loads(line) for line in store.read_text().splitlines() if line]

def record(entry):
    with open(log, "a") as handle:
        handle.write(json.dumps({"db": str(db), **entry}) + "\n")

class H(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path == "/jobs":
            return self._send(200, {"jobs": []})
        if self.path.startswith("/jobs/"):
            usage_row = {"prompt_tokens": 100, "completion_tokens": 10, "calls": 1}
            telemetry = {"extraction": {"by_model": {"stub-model": usage_row}}}
            return self._send(200, {"status": "completed",
                                    "result": {"provider_telemetry": telemetry}})
        return self._send(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/clear":
            store.write_text("")
            record({"path": "/clear"})
            return self._send(200, {"cleared": True})
        if self.path == "/ingest/session":
            with store.open("a") as handle:
                handle.write(json.dumps({k: body[k] for k in ("title", "occurred_at", "content")})
                             + "\n")
            if usage:
                with open(usage, "a") as handle:
                    cost = float(os.environ.get("STUB_COST", "0.001"))
                    handle.write(json.dumps({"provider_cost_usd": cost}) + "\n")
            record({"path": "/ingest/session", "title": body["title"]})
            return self._send(200, {"job_id": uuid.uuid4().hex})
        if self.path == "/retrieve/context":
            rows = held()
            visible = [row for row in rows if row["occurred_at"] <= body["as_of"]]
            visible = visible[-int(body.get("node_limit") or 40):]
            record({"path": "/retrieve/context", "as_of": body["as_of"], "query": body["query"],
                    "held": [row["title"] for row in rows]})
            text = "\n".join(
                f"[{row['occurred_at']}] Observation — {row['title']}: "
                + " ".join(row["content"].split()[:20])
                for row in visible
            )
            nodes = [{"uid": str(index)} for index, _ in enumerate(visible)]
            return self._send(200, {"context_text": text, "graph": {"nodes": nodes},
                                    "chunks": [], "articles": [], "truncated": False})
        return self._send(404, {})

    def log_message(self, *args):
        pass

signal.signal(signal.SIGTERM, lambda *args: sys.exit(0))
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["MINDGRAPH_PORT"])), H).serve_forever()
'''

BUDGETS = (50, 100)
ENV = {"OPENAI_API_KEY": "test-key"}  # builds the dense adapter; nothing is requested
TITLE = re.compile(r"^Session (?P<session>.+) \(logical time (?P<time>\d+)\)$")


@cache
def _worlds() -> tuple[Scenario, ...]:
    """One decision-lineage group (one checkpoint each) and one bitemporal group (three)."""
    common = {"references": "alias", "seed": 20261112, "groups": 1, "group_size": 2,
              "ratio": 4, "ratio_budget": 100}  # fmt: skip
    return (
        *efficiency_groups("decision_lineage", **common),
        *efficiency_groups("bitemporal_belief_revision", **common),
    )


def _suite(path: Path, worlds=None) -> Path:
    save_jsonl(path, list(worlds or _worlds()))
    return path


def _launcher(log: Path, script: Path, **env: str) -> SubprocessServer:
    return SubprocessServer(
        [sys.executable, str(script)],
        {"STUB_REQUEST_LOG": str(log), **env},
        health_timeout=20,
        stop_timeout=10,
        poll_interval=0.05,
        min_free_bytes=0,
    )


# ── plan ─────────────────────────────────────────────────────────────────────


def test_the_shared_prefix_is_the_history_and_members_hold_only_checkpoints() -> None:
    plans = plan_groups(list(_worlds()))
    assert [plan.family for plan in plans] == ["decision_lineage", "bitemporal_belief_revision"]
    for plan in plans:
        history = plan.members[0].world.hidden_world["efficiency_history"]
        # The prefix is H, byte for byte: same hash, same event count, every unit one session.
        assert plan.prefix_sha256 == plan.history_sha256 == history["history_sha256"]
        assert len(plan.prefix) == history["history_events"]
        assert plan.reads_per_ingestion == history["checkpoints_per_history"]
        for member in plan.members:
            rest = member.world.public.events[len(plan.prefix) :]
            assert rest and all(event.evaluate for event in rest)
    dl, bt = plans
    # One checkpoint: nothing is ingested before the read, the answer after it is not needed.
    assert [(m.reads, m.before_reads, m.after_last_read) for m in dl.members] == [(1, 0, 1)] * 2
    assert all(m.one_server and m.servers(BUDGETS) == [BUDGETS] for m in dl.members)
    # Three checkpoints: the first two question-and-answer sessions are read later.
    assert [(m.reads, m.before_reads, m.after_last_read) for m in bt.members] == [(3, 2, 1)] * 2
    assert all(m.servers(BUDGETS) == [(50,), (100,)] for m in bt.members)
    assert bt.members[0].submissions(BUDGETS) == 4


def test_member_submissions_follow_the_executor_order() -> None:
    world = _worlds()[2]
    events = world.public.events
    prefix = len(plan_groups([world])[0].prefix)
    # A read submits what closed before it and what is still open.
    assert member_submissions(events[prefix:], events[prefix - 1].session_id) == {
        "reads": 3, "before_reads": 2, "after_last_read": 1,
    }  # fmt: skip


def test_a_world_outside_a_group_or_without_a_shared_prefix_is_refused(tmp_path: Path) -> None:
    from cogmembench.scenarios.generators import generate_decision_lineage

    with pytest.raises(ValueError, match="not an efficiency world"):
        plan_groups(generate_decision_lineage(42, variants=1)[:1])


# ── estimate ─────────────────────────────────────────────────────────────────


def _spec(tmp_path: Path, **overrides) -> SweepSpec:
    values = {
        "scenarios": _suite(tmp_path / "suite.jsonl"),
        "sweep_id": "s",
        "budgets": BUDGETS,
        "systems": (SweepSystem("mg", "mindgraph-natural"),),
        "shared_ingestion": True,
        "server_command": ("mindgraph-server",),
        "artifacts_dir": tmp_path / "artifacts",
        "results_root": tmp_path / "results",
    }
    values.update(overrides)
    return SweepSpec(**values)


@pytest.fixture
def durable_tmp(monkeypatch):
    """pytest's tmp_path counts as a temporary directory; the store would refuse it."""
    monkeypatch.setattr(store, "scratch_prefixes", lambda: ())


def test_the_estimate_counts_the_prefix_once_per_group(tmp_path: Path, capsys, durable_tmp) -> None:
    spec = _spec(tmp_path, model="strong-model", context_window_tokens=200_000)
    worlds = list(_worlds())
    rates = load_rates()
    rate = rates["extraction"]["mindgraph-natural"]
    per_session = rate["usd_per_session"]
    cells = plan_sweep(spec, worlds)
    estimate, detail = budget_sweep.estimate_sweep(
        spec, worlds, cells, dense_embedding=budget_sweep._dense_embedding(spec.model, ENV),
        rates=rates, prices=load_prices(),
    )  # fmt: skip
    plans = plan_groups(worlds)
    for plan in plans:
        row = detail[f"mg@ingestion#g{plan.index:02d}"]
        sessions = plan.prefix_sessions + sum(m.submissions(BUDGETS) for m in plan.members)
        assert row["sessions"] == sessions
        family_rate = per_session.get(plan.family, per_session.get("default"))
        assert row["extraction_usd"] == pytest.approx(sessions * family_rate)
        assert row["sentinel_usd"] == pytest.approx(rate["sentinel_usd"])
        assert row["agent_calls"] == 0
        for budget in BUDGETS:
            read = detail[f"mg@{budget}#g{plan.index:02d}"]
            assert read["extraction_usd"] == 0 and read["agent_usd"] > 0
            assert read["agent_calls"] == plan.reads_per_ingestion
    # The unshared plan ingests every world at every budget.
    unshared = sum(
        WorldRef.from_scenario(world, spec.scenarios).sessions
        * per_session.get(world.public.family, per_session.get("default"))
        for world in worlds
    ) * len(BUDGETS) + len(BUDGETS) * rate["sentinel_usd"]
    with pytest.raises(CampaignRefused, match="--acknowledge-estimate"):
        run_budget_sweep(spec, launcher=object(), env=ENV)
    printed = capsys.readouterr().out
    shared_total = sum(
        unit.total_usd for cell, unit in estimate.units.items() if cell.startswith("mg@")
    )
    agents = sum(detail[f"mg@{b}#g{p.index:02d}"]["agent_usd"] for p in plans for b in BUDGETS)
    assert f"mg: ${shared_total:.2f} with shared ingestion; ${unshared + agents:.2f} if" in printed
    assert "2 history groups" in printed and "mg@50: $" in printed


class _Opened(Exception):
    """Raised by the fake runner once the shared runs are built: nothing more is needed."""


def test_every_runner_run_gets_guard_headroom_in_the_cap(tmp_path: Path, durable_tmp) -> None:
    from cogmembench.runners.campaign_cost import cents_up, required_cap
    from cogmembench.scenarios.history import observed_tokens

    spec = _spec(tmp_path, model="strong-model", context_window_tokens=200_000)
    worlds = list(_worlds())
    cells = plan_sweep(spec, worlds)
    headroom = budget_sweep.sweep_headroom(spec, worlds, cells)
    assert set(headroom) == {
        *(f"s-b{b}-{adapter}" for b in BUDGETS for adapter in ("bm25-content", "dense-content")),
        *(f"s-b{b}-mg" for b in BUDGETS),  # one run per budget over every history group
        "s-free-bm25-content",
    }
    longest = max(observed_tokens(world) for world in worlds)

    def bound(tokens: int) -> float:  # the guard's bound by hand: 4 bytes a token, safety 2
        return 2 * ((4 * tokens + 4096) * 0.75e-6 + 1024 * 4.5e-6)

    for budget in BUDGETS:
        assert headroom[f"s-b{budget}-mg"] == pytest.approx(bound(500 + min(budget, longest)))
    assert headroom["s-free-bm25-content"] == pytest.approx(bound(500 + longest))

    estimate, detail = budget_sweep.estimate_sweep(
        spec, worlds, cells, dense_embedding=budget_sweep._dense_embedding(spec.model, ENV),
        rates=load_rates(), prices=load_prices(),
    )  # fmt: skip
    by_block = budget_sweep.block_estimate(estimate, cells)
    margin = sum(headroom.values())
    cap = required_cap(by_block, headroom_usd=margin)
    largest = max(unit.total_usd for unit in by_block.units.values())
    assert cap == cents_up(estimate.total_usd + 0.25 * largest + margin)
    rendered = budget_sweep.render_sweep_estimate(spec, estimate, detail, worlds, cells)
    assert f"Guard headroom: ${margin:.4f}" in rendered
    assert f"Required cap: ${cap:.2f}" in rendered

    # At that cap, each budget's shared agent gets twice its estimate plus its headroom.
    built: list[dict] = []

    class FakeRunner:
        def __init__(self, *, adapter, conditions, run_id, results_root, **kwargs) -> None:
            built.append({"adapter": adapter, "run_id": run_id, **kwargs})
            self.manifest_path = Path(results_root) / "raw" / f"{run_id}.manifest.json"

        def run(self, _path):
            return {"invalid_trials": 0}

        def open_run(self, *_args, **_kwargs):
            raise _Opened

    spec = _spec(
        tmp_path, model="strong-model", context_window_tokens=200_000,
        acknowledge_estimate=cents_up(estimate.total_usd), max_sweep_usd=cap,
    )  # fmt: skip
    with pytest.raises(_Opened):
        run_budget_sweep(spec, runner_factory=FakeRunner, launcher=object(), env=ENV)
    shared = next(row for row in built if row["adapter"] == "mindgraph-natural")
    budget = shared["retrieval_tokens"]
    agent = sum(row["agent_usd"] for cell, row in detail.items() if cell.startswith(f"mg@{budget}#"))
    assert shared["max_inference_cost_usd"] == pytest.approx(
        2 * agent + headroom[f"s-b{budget}-mg"]
    )
    for row in built[:-1]:  # the controls ran before the system, each with room for one call
        assert row["max_inference_cost_usd"] > headroom[row["run_id"]]


# ── refusals ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"systems": ()}, "give --system"),
        ({"systems": (SweepSystem("m0", "mem0-natural"),)}, "support shared ingestion"),
        ({"systems": (SweepSystem("sm", "supermemory-natural"),)}, "before_reads == 0 and reads == 1"),
        ({"observation_turns": "respond"}, "must be silent"),
        ({"usage_log": Path("server-usage.jsonl")}, "drop --usage-log"),
        ({"server_command": ()}, "give --server-command"),
    ],
)
def test_shared_ingestion_refusals(tmp_path: Path, overrides, message, durable_tmp) -> None:
    calls: list = []
    with pytest.raises(SweepRefused, match=message):
        run_budget_sweep(_spec(tmp_path, **overrides), launcher=calls)
    assert not (tmp_path / "results").exists()


def test_plain_worlds_and_scratch_roots_are_refused(tmp_path: Path, durable_tmp) -> None:
    from cogmembench.scenarios.generators import generate_decision_lineage

    plain = _suite(tmp_path / "plain.jsonl", generate_decision_lineage(42, variants=2)[:2])
    with pytest.raises(SweepRefused, match="not an efficiency world"):
        run_budget_sweep(_spec(tmp_path, scenarios=plain, allow_plain_worlds=True))
    with pytest.raises(SweepRefused, match="scratchpad"):
        run_budget_sweep(_spec(tmp_path, artifacts_dir=tmp_path / "scratchpad" / "a"))


def test_the_cli_refuses_shared_ingestion_for_other_systems(tmp_path: Path, capsys) -> None:
    suite = _suite(tmp_path / "suite.jsonl")
    code = main([
        "run-budget-sweep", "--scenarios", str(suite), "--sweep-id", "x",
        "--results-root", str(tmp_path / "r"), "--system", "m0=mem0-natural",
        "--shared-ingestion", "--server-command", "mindgraph-server",
    ])  # fmt: skip
    assert code == 2
    assert "support shared ingestion" in capsys.readouterr().err
    # Multi-checkpoint worlds are also refused for read-only hosted shared namespaces.
    code = main([
        "run-budget-sweep", "--scenarios", str(suite), "--sweep-id", "x",
        "--results-root", str(tmp_path / "r"), "--system", "sm=supermemory-natural",
        "--shared-ingestion",
    ])  # fmt: skip
    assert code == 2
    assert "before_reads == 0 and reads == 1" in capsys.readouterr().err


# ── end to end against the stub ──────────────────────────────────────────────


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """A shared sweep and an unshared one on the same worlds, each against stub servers."""
    tmp = tmp_path_factory.mktemp("shared")
    patch = pytest.MonkeyPatch()
    patch.setattr(store, "scratch_prefixes", lambda: ())
    script = tmp / "stub_server.py"
    script.write_text(STUB_SERVER)
    suite = _suite(tmp / "suite.jsonl")
    try:
        shared_log = tmp / "shared-requests.jsonl"
        shared = run_budget_sweep(
            SweepSpec(
                scenarios=suite, sweep_id="s", budgets=BUDGETS,
                systems=(SweepSystem("mg", "mindgraph-natural"),), shared_ingestion=True,
                server_command=(sys.executable, str(script)), artifacts_dir=tmp / "artifacts",
                results_root=tmp / "results", acknowledge_estimate=100.0, max_sweep_usd=100.0,
            ),
            launcher=_launcher(shared_log, script),
        )  # fmt: skip
        # Today's path: one dedicated server, cleared at every trial, ingested per budget.
        plain_log = tmp / "plain-requests.jsonl"
        server = _launcher(plain_log, script)
        port = __import__("cogmembench.savedgraph.server", fromlist=["x"]).free_loopback_port()
        url = server.start(tmp / "plain-unit", tmp / "plain-db", port)
        patch.setenv("MINDGRAPH_BASE_URL", url)
        patch.setenv("COGMEMBENCH_MINDGRAPH_DEDICATED", "1")
        try:
            plain = run_budget_sweep(
                SweepSpec(
                    scenarios=suite, sweep_id="u", budgets=BUDGETS,
                    systems=(SweepSystem("mg", "mindgraph-natural"),), allow_reingestion=True,
                    results_root=tmp / "results", acknowledge_estimate=100.0,
                    max_sweep_usd=100.0,
                )
            )  # fmt: skip
        finally:
            server.stop()
        yield {
            "tmp": tmp,
            "shared": shared,
            "plain": plain,
            "log": [json.loads(line) for line in shared_log.read_text().splitlines()],
            "results": tmp / "results",
        }
    finally:
        patch.undo()


def _rows(results: Path, run_id: str) -> list[dict]:
    path = results / "raw" / f"{run_id}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def _by_db(log: list[dict]) -> dict[str, list[dict]]:
    servers: dict[str, list[dict]] = {}
    for entry in log:
        servers.setdefault(entry["db"], []).append(entry)
    return servers


def test_the_sweep_completes_with_the_usual_run_ids(runs) -> None:
    shared = runs["shared"]
    assert shared["complete"] and shared["invalid_trials"] == 0
    assert shared["systems"]["mg"]["runs"] == {"50": "s-b50-mg", "100": "s-b100-mg"}
    assert runs["plain"]["systems"]["mg"]["runs"] == {"50": "u-b50-mg", "100": "u-b100-mg"}
    for budget in BUDGETS:
        assert len(_rows(runs["results"], f"s-b{budget}-mg")) == len(_worlds())
    # compare-v2 --sweep reads the shared runs unchanged.
    report = build_budget_sweep_report(runs["results"] / "raw" / "s.sweep.json")
    assert set(report["accuracy"]["mg"]) == {"50", "100"}


def test_the_snapshot_is_made_once_per_group(runs) -> None:
    plans = plan_groups(list(_worlds()))
    record = runs["shared"]["systems"]["mg"]["shared_ingestion"]
    assert [group["group_id"] for group in record["groups"]] == [p.group_id for p in plans]
    servers = _by_db(runs["log"])
    snapshot_dbs = [db for db in servers if db.endswith("/prefix/db")]
    assert len(snapshot_dbs) == len(plans)
    prefix_titles = set()
    for plan, group in zip(plans, record["groups"], strict=True):
        manifest_path = Path(group["snapshot"]["path"]) / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        assert manifest["world"]["prefix_sha256"] == plan.prefix_sha256 == plan.history_sha256
        assert manifest["capture"]["consistency"] == "stopped-server"
        assert group["snapshot"]["db_sha256"] == manifest["database"]["sha256"]
        assert not group["snapshot"]["reused"]
        # Never inside the repository: under the artifacts root.
        assert manifest_path.is_relative_to(runs["tmp"] / "artifacts" / "graphs")
        db = next(d for d in snapshot_dbs if f"/{plan.group_id}/prefix/" in d)
        ingested = [e["title"] for e in servers[db] if e["path"] == "/ingest/session"]
        # The portability sentinel, then each prefix session once.
        assert ingested[1:] == [f"Session {e.session_id} (logical time {e.report_time})"
                                for e in plan.prefix]  # fmt: skip
        prefix_titles |= set(ingested[1:])
    # No member server ingests a prefix session again, or clears the graph.
    for db, entries in servers.items():
        if db in snapshot_dbs:
            continue
        assert not any(e["path"] == "/clear" for e in entries)
        assert not prefix_titles & {e.get("title") for e in entries}


def test_each_member_starts_from_the_snapshot_and_reads_every_budget_at_one_point(runs) -> None:
    plans = plan_groups(list(_worlds()))
    servers = _by_db(runs["log"])
    for plan in plans:
        prefix = {f"Session {e.session_id} (logical time {e.report_time})" for e in plan.prefix}
        for member in plan.members:
            dbs = [db for db in servers if f"/{plan.group_id}/{member.scenario_id}/" in db]
            assert len(dbs) == len(member.servers(BUDGETS))
            first_reads = []
            for db in dbs:
                reads = [e for e in servers[db] if e["path"] == "/retrieve/context"]
                assert set(reads[0]["held"]) == prefix  # the snapshot, nothing else
                first_reads.append(reads[0])
            if member.one_server:
                # One server: every budget reads the snapshot at the checkpoint and nothing is
                # ingested or cleared between the reads.
                (db,) = dbs
                assert {e["path"] for e in servers[db]} == {"/retrieve/context"}
                reads = servers[db]
            else:
                reads = first_reads
            assert len({e["as_of"] for e in reads}) == 1
            assert len({tuple(sorted(e["held"])) for e in reads}) == 1


def test_no_member_sees_another_member_or_its_own_future(runs) -> None:
    plans = plan_groups(list(_worlds()))
    servers = _by_db(runs["log"])
    for plan in plans:
        prefix = {f"Session {e.session_id} (logical time {e.report_time})" for e in plan.prefix}
        for member in plan.members:
            rest = member.world.public.events[len(plan.prefix) :]
            own = {e.session_id for e in rest}
            asked_at = {e.content: int(e.report_time or 0) for e in rest if e.evaluate}
            for db in (d for d in servers if f"/{plan.group_id}/{member.scenario_id}/" in d):
                seen = 0
                for entry in servers[db]:
                    if entry["path"] != "/retrieve/context":
                        continue
                    now = asked_at[entry["query"]]  # the checkpoint this read answers
                    extra = set(entry["held"]) - prefix
                    for title in extra:
                        found = TITLE.match(title)
                        assert found and found["session"] in own, title
                        assert int(found["time"]) < now, (title, now)
                    seen = max(seen, len(extra))
                # Its own earlier questions and answers, and only those, by the last read.
                assert seen == member.before_reads


def test_rows_have_the_unshared_shape_and_carry_the_shared_record(runs) -> None:
    plans = {p.group_id: p for p in plan_groups(list(_worlds()))}
    groups = {g["group_id"]: g for g in runs["shared"]["systems"]["mg"]["shared_ingestion"]["groups"]}
    for budget in BUDGETS:
        shared = _rows(runs["results"], f"s-b{budget}-mg")
        plain = _rows(runs["results"], f"u-b{budget}-mg")
        assert {r["scenario_id"] for r in shared} == {r["scenario_id"] for r in plain}
        plain_by_world = {r["scenario_id"]: r for r in plain}
        for row in shared:
            other = plain_by_world[row["scenario_id"]]
            assert set(row) == set(other) | {ROW_KEY}
            assert row["trial_id"] == other["trial_id"]
            for key in ("usage", "metrics", "retrievals", "capabilities"):
                assert set(row[key]) == set(other[key]), key
            assert set(row["usage"]["metadata"]) == set(other["usage"]["metadata"])
            for checkpoint, retrieval in row["retrievals"].items():
                assert set(retrieval) == set(other["retrievals"][checkpoint])
                assert retrieval["budget_tokens"] == budget
            mark = row[ROW_KEY]
            plan = plans[mark["group_id"]]
            assert mark["extraction_counted_once"] is True
            assert mark["snapshot_db_sha256"] == groups[plan.group_id]["snapshot"]["db_sha256"]
            assert mark["reads_per_ingestion"] == plan.reads_per_ingestion
            assert mark["snapshot_extraction_by_model"]["stub-model"]["prompt_tokens"] > 0
        evaluated = runs["results"] / "evaluated" / f"s-b{budget}-mg.jsonl"
        assert all(json.loads(line)["valid"] for line in evaluated.read_text().splitlines())


def test_extraction_is_charged_per_group_from_the_server_logs(runs) -> None:
    shared = runs["shared"]
    record = shared["systems"]["mg"]["shared_ingestion"]
    ingests = sum(1 for e in runs["log"] if e["path"] == "/ingest/session")
    spent = shared["extraction_spent_usd"]
    assert sum(spent.values()) == pytest.approx(0.001 * ingests)
    assert set(spent) == {g["block"] for g in record["groups"]}
    assert all(g["extraction_measured"] for g in record["groups"])
    ledger = Path(record["usage_ledger"])
    assert len(ledger.read_text().splitlines()) == ingests
    # Far fewer extractions than the unshared sweep: there every world ingests H per budget.
    plain_ingests = sum(
        1 for path in [runs["tmp"] / "plain-requests.jsonl"]
        for line in path.read_text().splitlines()
        if json.loads(line)["path"] == "/ingest/session"
    )  # fmt: skip
    assert ingests < plain_ingests / 2
    manifest = json.loads((runs["results"] / "raw" / "s-b50-mg.manifest.json").read_text())
    assert manifest["portability_audit"]["passed"] is True
    assert manifest["shared_ingestion"]["system"] == "mg"


def test_amortised_cost_counts_one_ingestion_per_group_as_run(runs) -> None:
    from cogmembench.reports.amortised_cost import parse_usage_ledgers, render_amortised_markdown

    plans = {p.family: p for p in plan_groups(list(_worlds()))}
    record = runs["shared"]["systems"]["mg"]["shared_ingestion"]
    ledgers = parse_usage_ledgers([f"mg={record['usage_ledger']}"])
    report = build_budget_sweep_report(
        runs["results"] / "raw" / "s.sweep.json", usage_ledgers=ledgers
    )
    section = report["amortised"]
    ledger = section["ledgers"]["mg"]
    # The ledger is split over the group snapshots, not over the 8 trials.
    assert ledger["ingestions"] == ledger["shared_ingestions"] == len(plans)
    for budget in ("50", "100"):
        for family, arms in section["by_budget"][budget].items():
            cell = arms["mg"]
            assert cell["n_as_run"] == plans[family].reads_per_ingestion  # K x c, not c
            assert cell["e_usd"] == pytest.approx(ledger["usd"] / len(plans))
    text = "\n".join(render_amortised_markdown(section))
    assert "ingestion(s); one per history group" in text
    # The unshared rows keep N as run = their own checkpoints.
    plain = {"mg": [json.loads(line) for line in (
        runs["results"] / "raw" / "u-b50-mg.jsonl").read_text().splitlines()]}  # fmt: skip
    from cogmembench.reports.amortised_cost import arm_cell

    assert arm_cell(plain["mg"], prices=load_prices())["n_as_run"] == pytest.approx(2.0)


def test_a_shared_row_memory_cost_adds_the_snapshot_extraction() -> None:
    from cogmembench.reports.capture_cost import trial_memory_cost

    prices = {"adapters": {"x": {"kind": "per_model_tokens", "models": {
        "m": {"prompt_per_million": 1.0, "completion_per_million": 2.0}}}}}  # fmt: skip
    own = {"m": {"prompt_tokens": 1000, "completion_tokens": 0}}
    row = {"backend": "x", "usage": {"metadata": {"extraction_by_model": own}}}
    assert trial_memory_cost(row, prices).usd == pytest.approx(0.001)
    row[ROW_KEY] = {"snapshot_extraction_by_model": {
        "m": {"prompt_tokens": 1_000_000, "completion_tokens": 500_000}}}  # fmt: skip
    assert trial_memory_cost(row, prices).usd == pytest.approx(2.001)
    # A member that sent nothing of its own still costs the snapshot.
    row["usage"]["metadata"]["extraction_by_model"] = {}
    assert trial_memory_cost(row, prices).usd == pytest.approx(2.0)


def _small_spec(tmp_path: Path, script: Path, **overrides) -> SweepSpec:
    values = {
        "scenarios": _suite(tmp_path / "suite.jsonl"),
        "sweep_id": "r",
        "budgets": BUDGETS,
        "systems": (SweepSystem("mg", "mindgraph-natural"),),
        "shared_ingestion": True,
        "server_command": (sys.executable, str(script)),
        "artifacts_dir": tmp_path / "artifacts",
        "results_root": tmp_path / "results",
        "acknowledge_estimate": 100.0,
        "max_sweep_usd": 100.0,
    }
    values.update(overrides)
    return SweepSpec(**values)


def test_a_rerun_reuses_the_snapshots_and_keeps_earlier_logs(tmp_path: Path, durable_tmp) -> None:
    script = tmp_path / "stub_server.py"
    script.write_text(STUB_SERVER)
    suite = _suite(tmp_path / "dl.jsonl", _worlds()[:2])  # the decision-lineage group
    spec = _small_spec(tmp_path, script, scenarios=suite)
    first = run_budget_sweep(spec, launcher=_launcher(tmp_path / "log1.jsonl", script))
    second = run_budget_sweep(spec, launcher=_launcher(tmp_path / "log2.jsonl", script))
    before = first["systems"]["mg"]["shared_ingestion"]["groups"][0]
    after = second["systems"]["mg"]["shared_ingestion"]["groups"][0]
    assert not before["snapshot"]["reused"] and after["snapshot"]["reused"]
    assert after["snapshot"]["db_sha256"] == before["snapshot"]["db_sha256"]
    assert after["extraction_usd"] == 0
    log = [json.loads(line) for line in (tmp_path / "log2.jsonl").read_text().splitlines()]
    assert {entry["path"] for entry in log} == {"/retrieve/context"}  # no clear, no ingestion
    member = after["members"][0]["servers"][0]["unit_dir"]
    assert Path(member + ".attempt-1", "server.log").is_file()  # the first run's log is kept
    assert second["complete"]


def test_shared_ingestion_asks_each_agent_trial_on_the_same_read(
    tmp_path: Path, durable_tmp
) -> None:
    script = tmp_path / "stub_server.py"
    script.write_text(STUB_SERVER)
    suite = _suite(tmp_path / "dl.jsonl", _worlds()[:2])
    spec = _small_spec(tmp_path, script, scenarios=suite, agent_trials=3)
    document = run_budget_sweep(spec, launcher=_launcher(tmp_path / "log.jsonl", script))
    assert document["complete"] and document["agent_trials"] == 3
    one = run_budget_sweep(
        _small_spec(
            tmp_path, script, scenarios=suite, sweep_id="one", results_root=tmp_path / "one"
        ),
        launcher=_launcher(tmp_path / "log1.jsonl", script),
    )
    assert one["agent_trials"] == 1
    reads = lambda name: sum(  # noqa: E731
        json.loads(line)["path"] == "/retrieve/context"
        for line in (tmp_path / name).read_text().splitlines()
    )
    assert reads("log.jsonl") == reads("log1.jsonl")  # extra trials make no extra reads
    for budget in BUDGETS:
        rows = _rows(tmp_path / "results", f"r-b{budget}-mg")
        assert len(rows) == 2
        assert all(len(v) == 2 for row in rows for v in row["answer_replicates"].values())
        assert all("answer_replicates" not in row for row in _rows(tmp_path / "one", f"one-b{budget}-mg"))


def test_a_rerun_with_other_read_settings_reads_the_saved_graph(
    tmp_path: Path, durable_tmp
) -> None:
    script = tmp_path / "stub_server.py"
    script.write_text(STUB_SERVER)
    suite = _suite(tmp_path / "dl.jsonl", _worlds()[:2])
    first = run_budget_sweep(
        _small_spec(tmp_path, script, scenarios=suite),
        launcher=_launcher(tmp_path / "log1.jsonl", script),
    )
    reread = SweepSystem("mg", "mindgraph-natural", {"fill_budget": True, "node_limit": 50})
    spec = _small_spec(
        tmp_path, script, scenarios=suite, systems=(reread,), results_root=tmp_path / "results2"
    )
    second = run_budget_sweep(spec, launcher=_launcher(tmp_path / "log2.jsonl", script))
    before = first["systems"]["mg"]["shared_ingestion"]["groups"][0]
    after = second["systems"]["mg"]["shared_ingestion"]["groups"][0]
    assert after["snapshot"]["reused"] and after["extraction_usd"] == 0
    assert after["snapshot"]["db_sha256"] == before["snapshot"]["db_sha256"]
    log = [json.loads(line) for line in (tmp_path / "log2.jsonl").read_text().splitlines()]
    assert {entry["path"] for entry in log} == {"/retrieve/context"}
    # A setting that shapes the graph still needs a new sweep id.
    layers = SweepSystem("mg", "mindgraph-natural", {"layers": ["reality"]})
    spec = _small_spec(
        tmp_path, script, scenarios=suite, systems=(layers,), results_root=tmp_path / "results3"
    )
    refused = run_budget_sweep(spec, launcher=_launcher(tmp_path / "log3.jsonl", script))
    assert not refused["complete"] and refused["stopped_before"] == "r-shared-mg-g00"


def test_a_group_that_could_pass_the_cap_is_not_started(tmp_path: Path, durable_tmp) -> None:
    script = tmp_path / "stub_server.py"
    script.write_text(STUB_SERVER)
    spec = _small_spec(tmp_path, script)
    cells = plan_sweep(spec, list(_worlds()))
    estimate, _ = budget_sweep.estimate_sweep(
        spec, list(_worlds()), cells, dense_embedding=budget_sweep._dense_embedding(spec.model, {}),
        rates=load_rates(), prices=load_prices(),
    )  # fmt: skip
    needed = budget_sweep.required_cap(budget_sweep.block_estimate(estimate, cells))
    spec = _small_spec(tmp_path, script, acknowledge_estimate=needed, max_sweep_usd=needed)
    # Each extraction costs $0.05 in the server's log: the first group spends past its estimate.
    document = run_budget_sweep(
        spec, launcher=_launcher(tmp_path / "log.jsonl", script, STUB_COST="0.05")
    )
    assert document["stopped_before"] == "r-shared-mg-g01" and not document["complete"]
    groups = document["systems"]["mg"]["shared_ingestion"]["groups"]
    assert [group["group_id"] for group in groups] == [plan_groups(list(_worlds()))[0].group_id]
    assert document["spent_usd"] > estimate.units["mg@ingestion#g00"].total_usd
    # The runs are closed with the rows of the group that ran.
    rows = _rows(tmp_path / "results", "r-b50-mg")
    assert len(rows) == 2 and all(ROW_KEY in row for row in rows)


# ── guarded read-only shared namespace (supermemory-natural) ─────────────────


def test_supermemory_shared_namespace_ingests_once_and_reuses(
    tmp_path: Path, durable_tmp, monkeypatch
) -> None:
    from test_supermemory_natural import FakeSupermemory

    from cogmembench.runners.shared_ingestion import (
        NAMESPACE_SNAPSHOT_FILE,
        load_namespace_snapshot,
    )

    monkeypatch.setenv("SUPERMEMORY_API_KEY", "test-key")
    dl_worlds = list(_worlds()[:2])  # decision-lineage group: before_reads == 0, reads == 1
    plans = plan_groups(dl_worlds)
    assert len(plans) == 1
    plan = plans[0]
    assert all(m.before_reads == 0 and m.reads == 1 for m in plan.members)

    suite = _suite(tmp_path / "dl.jsonl", dl_worlds)
    fake = FakeSupermemory(polls_until_done=0)
    spec = SweepSpec(
        scenarios=suite,
        sweep_id="sm-shared",
        budgets=BUDGETS,
        systems=(SweepSystem("sm", "supermemory-natural", {"poll_seconds": 0.0}),),
        shared_ingestion=True,
        # No --server-command needed for hosted read-only shared namespaces.
        artifacts_dir=tmp_path / "artifacts",
        results_root=tmp_path / "results",
        acknowledge_estimate=100.0,
        max_sweep_usd=100.0,
    )
    first = run_budget_sweep(spec, namespace_transport=fake)
    assert first["complete"] and first["invalid_trials"] == 0
    assert first["systems"]["sm"]["runs"] == {"50": "sm-shared-b50-sm", "100": "sm-shared-b100-sm"}

    rec = first["systems"]["sm"]["shared_ingestion"]
    assert rec["mode"] == "readonly-namespace"
    assert len(rec["groups"]) == 1
    snap = rec["groups"][0]["snapshot"]
    assert not snap["reused"]
    assert snap["portability_passed"] is True
    assert snap["documents_submitted"] == plan.prefix_units
    assert snap["submitted_content_tokens"] > 0
    tag = snap["namespace_tag"]
    assert (Path(snap["path"]) / NAMESPACE_SNAPSHOT_FILE).is_file()
    loaded = load_namespace_snapshot(Path(snap["path"]))
    assert loaded.namespace_tag == tag
    assert loaded.prefix_sha256 == plan.prefix_sha256

    # Prefix namespace had every prefix unit posted exactly once; never deleted during member reads.
    prefix_posts = [c for c in fake.calls if c[0] == "POST" and c[1] == f"/ns/{tag}/document"]
    prefix_deletes = [c for c in fake.calls if c[0] == "DELETE" and c[1] == f"/ns/{tag}"]
    prefix_searches = [c for c in fake.calls if c[0] == "POST" and c[1] == f"/ns/{tag}/search"]
    assert len(prefix_posts) == plan.prefix_units
    assert len(prefix_deletes) == 1  # initial reset before ingesting the prefix only
    # One emptiness probe during reset + 2 members x 2 budgets = 5 searches on the shared tag.
    assert len(prefix_searches) == 1 + len(dl_worlds) * len(BUDGETS)

    for budget in BUDGETS:
        rows = _rows(tmp_path / "results", f"sm-shared-b{budget}-sm")
        assert len(rows) == len(dl_worlds)
        for row in rows:
            mark = row[ROW_KEY]
            assert mark["mode"] == "readonly-namespace"
            assert mark["snapshot_namespace_tag"] == tag
            assert mark["snapshot_submitted_content_tokens"] == snap["submitted_content_tokens"]
            assert mark["sessions_already_held"] == plan.prefix_units
            assert mark["sessions_ingested"] == 0
            assert mark["reads_per_ingestion"] == plan.reads_per_ingestion

    # compare-v2 --sweep prices E from snapshot_submitted_content_tokens (lower_bound) and counts
    # one shared ingestion per history group.
    report = build_budget_sweep_report(tmp_path / "results" / "raw" / "sm-shared.sweep.json")
    assert set(report["accuracy"]["sm"]) == {"50", "100"}
    cell = report["amortised"]["by_budget"]["50"]["decision_lineage"]["sm"]
    assert cell["e_status"] == "lower_bound"
    assert cell["e_usd"] == pytest.approx(snap["submitted_content_tokens"] / 1000 * 0.005)
    assert cell["n_as_run"] == plan.reads_per_ingestion

    # Second run reuses the saved namespace snapshot: zero document posts and zero deletes.
    calls_before = len(fake.calls)
    second = run_budget_sweep(spec, namespace_transport=fake)
    assert second["complete"] and second["invalid_trials"] == 0
    new_calls = fake.calls[calls_before:]
    assert not [c for c in new_calls if c[0] == "POST" and c[1].endswith("/document")]
    assert not [c for c in new_calls if c[0] == "DELETE"]
    after_group = second["systems"]["sm"]["shared_ingestion"]["groups"][0]
    assert after_group["snapshot"]["reused"] is True
    assert after_group["extraction_usd"] == 0.0

    # Multi-trial read-only namespace replay executes 3 trials per world with zero writes/deletes.
    from cogmembench.runners.shared_ingestion import replay_namespace_snapshot

    calls_before_replay = len(fake.calls)
    replay = replay_namespace_snapshot(
        Path(snap["path"]),
        suite,
        run_id_prefix="sm-replay",
        trials=3,
        model="deterministic-v1",
        budget=100,
        retrieval_k=3,
        results_root=tmp_path / "replay-results",
        max_inference_cost_usd=None,
        transport=fake,
        sleep=lambda _s: None,
    )
    assert replay["invalid_trials"] == 0
    assert len(replay["per_trial_means"]) == 3
    assert set(replay["per_world"]) == {w.public.scenario_id for w in dl_worlds}
    assert all(len(v["trials"]) == 3 for v in replay["per_world"].values())
    replay_calls = fake.calls[calls_before_replay:]
    assert not [c for c in replay_calls if c[0] == "POST" and c[1].endswith("/document")]
    assert not [c for c in replay_calls if c[0] == "DELETE"]
    assert len([c for c in replay_calls if c[0] == "POST" and c[1] == f"/ns/{tag}/search"]) == (
        3 * len(dl_worlds)
    )


def test_shared_supermemory_adapter_fails_closed_on_writes_and_preserves_as_of_profile() -> None:
    from test_supermemory_natural import FakeSupermemory

    from cogmembench.runners.shared_ingestion import (
        SharedIngestionError,
        SharedSupermemoryAdapter,
        session_key,
    )
    from cogmembench.scenarios.schema import Event
    from cogmembench.substrate import RetrievalBudget, SupermemoryNaturalSettings

    prefix_event = Event(
        event_id="e1",
        session_id="s1",
        turn_id=0,
        role="user",
        content="We approved rollout plan alpha.",
        report_time=10,
    )
    extra_event = Event(
        event_id="e2",
        session_id="s2",
        turn_id=0,
        role="user",
        content="Unexpected non-prefix session.",
        report_time=11,
    )
    fake = FakeSupermemory(
        polls_until_done=0,
        static_facts=("Static fact that must drop on look-back.",),
    )
    tag = "sessions-0123456789abcdef0123456789abcdef"
    fake.namespaces[tag] = {
        "doc-1": {
            "id": "doc-1",
            "content": "user: We approved rollout plan alpha.",
            "date": "2030-01-11",
            "metadata": {"session_date": "2030-01-11", "session_timestamp": 1894320000},
            "status": "done",
            "dreamingStatus": "done",
            "polls": 10,
        }
    }
    adapter = SharedSupermemoryAdapter(
        namespace_tag=tag,
        ingested=frozenset({session_key("s1", [prefix_event])}),
        latest_logical_time=10,
        settings=SupermemoryNaturalSettings(poll_seconds=0.0),
        transport=fake,
    )
    adapter.reset("trial-1")
    adapter.observe(prefix_event, 10)
    adapter.close_session("s1", 10)
    # Look-back read (known_at=5 < latest_logical_time=10): static profile entry must be dropped.
    result = adapter.retrieve("rollout plan", RetrievalBudget(max_items=8, max_context_tokens=300), 10, known_at=5)
    assert all("Static fact that must drop" not in item.artifact.content for item in result.items)
    assert adapter._profile_dropped_later > 0

    # Non-prefix session observed before a read MUST fail closed with zero POST /document calls.
    adapter.reset("trial-2")
    adapter.observe(extra_event, 11)
    with pytest.raises(SharedIngestionError, match="refused to submit 1 non-prefix session"):
        adapter.retrieve("rollout plan", RetrievalBudget(max_items=8, max_context_tokens=300), 11)
    assert not [c for c in fake.calls if c[0] == "POST" and c[1].endswith("/document")]
    assert not [c for c in fake.calls if c[0] == "DELETE"]


def test_a_shared_row_memory_cost_adds_snapshot_submitted_tokens() -> None:
    from cogmembench.reports.capture_cost import trial_memory_cost

    prices = {
        "adapters": {
            "supermemory-natural": {
                "kind": "per_1k_submitted_tokens",
                "usd": 0.005,
                "lower_bound": True,
            }
        }
    }
    row = {
        "backend": "supermemory-natural",
        "usage": {"metadata": {"submitted_content_tokens": 0}},
        ROW_KEY: {"snapshot_submitted_content_tokens": 48_000},
    }
    cell = trial_memory_cost(row, prices)
    assert cell.status == "lower_bound"
    assert cell.usd == pytest.approx(0.24)


def test_replay_namespace_enforces_cumulative_cap_env_and_invalid_rows(
    tmp_path: Path, durable_tmp, monkeypatch
) -> None:
    from test_supermemory_natural import FakeSupermemory

    from cogmembench.runners.shared_ingestion import (
        SharedIngestionError,
        replay_namespace_snapshot,
    )

    monkeypatch.setenv("SUPERMEMORY_API_KEY", "test-key")
    # Put an unrelated ambient setting in env to prove replay overrides it with snapshot.settings.
    monkeypatch.setenv("COGMEMBENCH_SUPERMEMORY_NATURAL", json.dumps({"search_limit": 99}))
    dl_worlds = list(_worlds()[:2])
    suite = _suite(tmp_path / "dl.jsonl", dl_worlds)
    fake = FakeSupermemory(polls_until_done=0)
    spec = SweepSpec(
        scenarios=suite,
        sweep_id="sm-cap",
        budgets=BUDGETS,
        systems=(SweepSystem("sm", "supermemory-natural", {"poll_seconds": 0.0, "search_limit": 12}),),
        shared_ingestion=True,
        artifacts_dir=tmp_path / "artifacts",
        results_root=tmp_path / "results",
        acknowledge_estimate=100.0,
        max_sweep_usd=100.0,
    )
    first = run_budget_sweep(spec, namespace_transport=fake)
    snap_path = Path(first["systems"]["sm"]["shared_ingestion"]["groups"][0]["snapshot"]["path"])

    seen_caps: list[float | None] = []
    seen_env_limits: list[int | None] = []

    class RecordingRunner:
        def __init__(self, **kwargs) -> None:
            self.run_id = kwargs["run_id"]
            self.results_root = Path(kwargs["results_root"])
            seen_caps.append(kwargs["max_inference_cost_usd"])
            raw = __import__("os").environ.get("COGMEMBENCH_SUPERMEMORY_NATURAL")
            seen_env_limits.append(json.loads(raw)["search_limit"] if raw else None)

        def open_run(self, _scenarios, *, portability_audit=None):
            return {"rows": []}

        def run_trial(self, state, world, _cond, *, adapter_override=None, row_extra=None):
            # First world valid (0.8), second world invalid (must NOT be coerced to 0.0).
            is_first = world.public.scenario_id == dl_worlds[0].public.scenario_id
            state["rows"].append(
                {
                    "scenario_id": world.public.scenario_id,
                    "valid": is_first,
                    "evaluation": {"metrics": {"answer_accuracy": 0.8 if is_first else None}},
                    "retrievals": {"cp1": {"context_tokens": 90}},
                }
            )
            return state["rows"][-1]

        def close_run(self, state, *, manifest_extra=None):
            out = self.results_root / "evaluated" / f"{self.run_id}.jsonl"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("\n".join(json.dumps(r) for r in state["rows"]) + "\n")
            return {"invalid_trials": 1, "inference_cost": {"spent_usd": 0.10}}

    summary = replay_namespace_snapshot(
        snap_path,
        suite,
        run_id_prefix="cap-check",
        trials=2,
        budget=100,
        retrieval_k=3,
        results_root=tmp_path / "replay-cap",
        max_inference_cost_usd=0.25,
        runner_factory=RecordingRunner,
        transport=fake,
        sleep=lambda _s: None,
    )
    # Cumulative cap decrements after trial 1 ($0.25 -> $0.15) and env matches snapshot (12, not 99).
    assert seen_caps == [pytest.approx(0.25), pytest.approx(0.15)]
    assert seen_env_limits == [12, 12]
    assert summary["invalid_trials"] == 2
    assert summary["per_trial_means"] == [0.8, 0.8]
    assert summary["overall_mean"] == 0.8
    assert summary["per_world"][dl_worlds[0].public.scenario_id]["mean"] == 0.8
    assert summary["per_world"][dl_worlds[1].public.scenario_id]["mean"] is None

    # Exhausting cumulative cap before trial 3 fails closed.
    with pytest.raises(SharedIngestionError, match="cumulative replay inference cap"):
        replay_namespace_snapshot(
            snap_path,
            suite,
            run_id_prefix="cap-exhaust",
            trials=3,
            budget=100,
            retrieval_k=3,
            results_root=tmp_path / "replay-exhaust",
            max_inference_cost_usd=0.20,
            runner_factory=RecordingRunner,
            transport=fake,
            sleep=lambda _s: None,
        )
