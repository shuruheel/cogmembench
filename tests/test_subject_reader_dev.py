"""Offline qualification-runner tests; all transport is replaced by a fake opener."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.error

import pytest

from cogmembench.experiments import subject_reader_dev as dev
from cogmembench.scenarios.schema import Scenario


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    protocol = tmp_path / "protocol.md"
    protocol.write_text("offline test fixture, no execution authorization")
    root = tmp_path / "run"
    manifest = dev.prepare(root, protocol)
    mh = dev.digest((root / "manifest.json").read_bytes())
    approval = tmp_path / "approval.json"
    review = tmp_path / "review.json"
    dev.write_new(
        approval,
        dict(
            manifest_sha256=mh,
            cap_microdollars=dev.CAP,
            owner_authorized=True,
            owner_instruction="test fixture only",
            run_id=manifest["run_id"],
            run_directory=manifest["run_directory"],
        ),
    )
    report = tmp_path / "review-report.md"
    report.write_text("Offline fixture only")
    dev.write_new(
        review,
        dict(
            manifest_sha256=mh,
            verdict="READY",
            run_id=manifest["run_id"],
            run_directory=manifest["run_directory"],
            report_path=str(report),
            report_sha256=dev.digest(report.read_bytes()),
        ),
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "offline-test-only")
    return root, protocol, approval, review


def test_fixed_inputs_and_mask_integrity(prepared):
    root, protocol, *_ = prepared
    m, rows = dev.validate(root, protocol)
    assert m["total_dispatch_bound_microdollars"] <= dev.CAP
    assert {r["seed"] for r in rows} == {67101, 67102, 67103}
    for seed in dev.DEVELOPMENT_SEEDS:
        world = Scenario.from_dict(json.loads((root / f"{seed}.world.json").read_text()))
        controls = {r["case"]: r for r in rows if r["seed"] == seed}
        for case in ("missing_bridge_linking", "missing_decision_linking"):
            removed = controls[case]["excluded_sessions"]
            assert removed == world.hidden_world["mask_sessions"][case.removesuffix("_linking")]
            text = controls[case]["body"]["messages"][1]["content"]
            for event in world.public.events[:-1]:
                assert (event.content in text) == (event.session_id not in removed)
    # Frozen request alteration is detected before dispatch.
    path = root / "requests.json"
    path.write_text(path.read_text() + " ")
    with pytest.raises(dev.QualificationError):
        dev.validate(root, protocol)


def test_transport_failure_retains_bound_and_cannot_restart(prepared, monkeypatch):
    root, protocol, approval, review = prepared
    calls = []

    class FailingOpener:
        def open(self, request, timeout):
            calls.append(request)
            raise urllib.error.URLError("offline injected failure")

    monkeypatch.setattr(dev.urllib.request, "build_opener", lambda *unused: FailingOpener())
    with pytest.raises(RuntimeError, match="no retry"):
        dev.run(root, protocol, approval, review)
    assert len(calls) == 1
    ledger = [json.loads(x) for x in (root / "spend.jsonl").read_text().splitlines()]
    assert [x["kind"] for x in ledger] == ["config", "reserve", "stop"]
    assert dev.reconcile(root)["retained_microdollars"] == ledger[1]["bound"] > 0
    with pytest.raises(FileExistsError):
        dev.run(root, protocol, approval, review)
    assert len(calls) == 1


def test_complete_fake_transport_scoring_and_response_identity(prepared, monkeypatch):
    root, protocol, approval, review = prepared
    rows = iter(json.loads((root / "requests.json").read_text()))

    class FakeOpener:
        def open(self, request, timeout):
            r = next(rows)
            assert json.loads(request.data) == r["body"]
            world = Scenario.from_dict(json.loads((root / f"{r['seed']}.world.json").read_text()))
            answer = dict(world.evaluator.expected_answer, later_evidence_excluded=True)
            if r["case"] == "missing_bridge_linking":
                answer.update({k: "unknown" for k in dev.FIELDS})
            elif r["case"] == "missing_decision_linking":
                answer.update(decision="unknown", action="unknown")
            raw = dict(
                model=dev.MODEL,
                provider="OpenAI",
                usage=dict(prompt_tokens=4600, completion_tokens=150, cost=0.0042),
                choices=[
                    dict(
                        finish_reason="stop", message=dict(content=json.dumps(answer), refusal=None)
                    )
                ],
            )
            return io.BytesIO(json.dumps(raw).encode())

    monkeypatch.setattr(dev.urllib.request, "build_opener", lambda *unused: FakeOpener())
    dev.run(root, protocol, approval, review)
    result = dev.report(root, protocol)
    assert result["verdict"] == "DEVELOPMENT_QUALIFIED"
    assert result["means"]["full_linking"] == 1 and len(result["rows"]) == 45
    assert set(result["prior_only_floor"].values()) == {0.4}
    assert result["accounting"]["settled_calls"] == 45
    assert result["accounting"]["retained_microdollars"] == 0
    assert all(
        v["linking_minus_original"] == 0 for v in result["paired_world_differences"].values()
    )
    assert all(
        r["context_tokens"] > 0 and r["provider_usage"]["prompt_tokens"] == 4600
        for r in result["rows"]
    )
    first = next(
        p for p in (root / "answers").glob("*.json") if not p.name.endswith(".response-meta.json")
    )
    data = json.loads(first.read_text())
    data["response"]["choices"][0]["message"]["content"] = "{}"
    first.write_text(json.dumps(data))
    with pytest.raises(dev.QualificationError):
        dev.report(root, protocol)


def test_output_limit_is_reader_failure_and_charges_are_conservative():
    raw = dict(
        usage=dict(prompt_tokens=100, completion_tokens=1024, cost=0.005),
        choices=[dict(finish_reason="length", message=dict(content="{", refusal=None))],
    )
    assert dev.output_status(raw) == ("{", None, False)
    assert dev.charge(raw, dict(input_bound=100, bound_microdollars=6000)) == (5000, True)
    assert dev.charge(raw, dict(input_bound=99, bound_microdollars=6000)) == (5000, False)


@pytest.mark.parametrize(
    "field,value,which",
    [
        ("owner_authorized", False, "approval"),
        ("cap_microdollars", 1, "approval"),
        ("manifest_sha256", "wrong", "approval"),
        ("run_id", "wrong", "approval"),
        ("verdict", "NOT_READY", "review"),
        ("manifest_sha256", "wrong", "review"),
        ("report_sha256", "wrong", "review"),
    ],
)
def test_receipts_fail_before_dispatch(prepared, monkeypatch, field, value, which):
    root, protocol, approval, review = prepared
    path = approval if which == "approval" else review
    body = json.loads(path.read_text())
    body[field] = value
    path.write_text(json.dumps(body))
    monkeypatch.setattr(
        dev.urllib.request, "build_opener", lambda *a: pytest.fail("no transport permitted")
    )
    with pytest.raises(dev.QualificationError):
        dev.run(root, protocol, approval, review)
    assert not (root / "started.json").exists()


def test_receipts_cannot_be_reused_for_new_directory(prepared):
    root, protocol, approval, review = prepared
    second = root.parent / "another-run"
    dev.prepare(second, protocol)
    with pytest.raises(dev.QualificationError):
        dev.run(second, protocol, approval, review)
    assert not (second / "started.json").exists()


def test_gate_remains_enabled_under_optimized_python(prepared):
    root, protocol, approval, review = prepared
    data = json.loads(approval.read_text())
    data["owner_authorized"] = False
    approval.write_text(json.dumps(data))
    env = dict(os.environ)
    env.pop("OPENROUTER_API_KEY", None)
    env["PYTHONPATH"] = str(Path(dev.__file__).parents[2])
    command = [
        sys.executable,
        "-O",
        "-m",
        "cogmembench.experiments.subject_reader_dev",
        "run",
        "--directory",
        str(root),
        "--protocol",
        str(protocol),
        "--approval",
        str(approval),
        "--review",
        str(review),
    ]
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    assert result.returncode != 0 and "missing owner authorization" in result.stderr
    assert not (root / "started.json").exists()


@pytest.mark.parametrize(
    "kind,settled",
    [
        ("http", False),
        ("redirect", False),
        ("timeout", False),
        ("malformed", False),
        ("no_usage", False),
        ("model", True),
        ("over_bound", True),
        ("missing_message", True),
        ("finish_error", True),
        ("interrupt", False),
    ],
)
def test_provider_failures_stop_once_and_reconcile(prepared, monkeypatch, kind, settled):
    root, protocol, approval, review = prepared
    calls = []

    class BadOpener:
        def open(self, request, timeout):
            calls.append(request)
            if kind in ("http", "redirect"):
                raise urllib.error.HTTPError(
                    request.full_url,
                    402 if kind == "http" else 302,
                    "fixture",
                    {},
                    io.BytesIO(b"fixture error body"),
                )
            if kind == "timeout":
                raise TimeoutError("fixture timeout")
            if kind == "interrupt":
                raise KeyboardInterrupt()
            if kind == "malformed":
                return io.BytesIO(b"{")
            raw = dict(
                model=dev.MODEL,
                provider="OpenAI",
                usage=dict(prompt_tokens=100, completion_tokens=5),
                choices=[dict(finish_reason="stop", message=dict(content="{}"))],
            )
            if kind == "no_usage":
                raw.pop("usage")
            if kind == "model":
                raw["model"] = "wrong"
            if kind == "over_bound":
                raw["usage"]["prompt_tokens"] = 30000
            if kind == "missing_message":
                raw["choices"][0].pop("message")
            if kind == "finish_error":
                raw["choices"][0]["finish_reason"] = "error"
            return io.BytesIO(json.dumps(raw).encode())

    monkeypatch.setattr(dev.urllib.request, "build_opener", lambda *unused: BadOpener())
    with pytest.raises(RuntimeError, match="no retry"):
        dev.run(root, protocol, approval, review)
    assert len(calls) == 1
    totals = dev.reconcile(root)
    assert totals["reserved_calls"] == 1 and totals["settled_calls"] == int(settled)
    assert (totals["retained_microdollars"] > 0) != settled
    terminal = json.loads((root / "terminal.json").read_text())
    assert terminal["status"] == "stopped" and terminal["failing_id"]
    assert terminal["accounted_microdollars"] == totals["accounted_microdollars"]
    if kind in ("http", "redirect"):
        assert terminal["http_status"] in (402, 302)
        assert next((root / "answers").glob("*.error-body")).read_bytes() == b"fixture error body"
    if kind == "malformed":
        assert next((root / "answers").glob("*.response-body")).read_bytes() == b"{"


def test_missing_key_concurrency_and_no_network_utilities(prepared, monkeypatch):
    root, protocol, approval, review = prepared
    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setattr(
        dev.urllib.request, "build_opener", lambda *a: pytest.fail("no transport permitted")
    )
    dev.validate(root, protocol)
    assert dev.reconcile(root)["reserved_calls"] == 0
    with pytest.raises(KeyError):
        dev.run(root, protocol, approval, review)
    assert not (root / "started.json").exists()
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")
    with (root / "run.lock").open("a") as lock:
        dev.fcntl.flock(lock, dev.fcntl.LOCK_EX | dev.fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            dev.run(root, protocol, approval, review)
    assert not (root / "started.json").exists()
    dev.append(root / "spend.jsonl", dict(kind="reserve", id="interrupted", bound=24000))
    assert dev.reconcile(root)["retained_microdollars"] == 24000
    with (root / "spend.jsonl").open("a") as stream:
        stream.write('{"kind":"settle",')
    totals = dev.reconcile(root)
    assert totals["retained_microdollars"] == 24000 and totals["incomplete_trailing_row"]
