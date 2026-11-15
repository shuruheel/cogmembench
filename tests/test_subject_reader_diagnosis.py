"""No provider calls: freeze, paired stop policy and shared transport regression."""

import io
import json

import pytest

from cogmembench.experiments import subject_reader_dev as dev
from cogmembench.experiments import subject_reader_diagnosis as diag


def test_context_ladder_and_cutoff_are_controlled():
    world = diag.generate_world(diag.SEED)
    rows = diag.requests_for(world)
    assert len(rows) == 6
    assert sum(r["bound_microdollars"] for r in rows) < diag.CAP
    for a, b in zip(rows[::2], rows[1::2]):
        assert a["context_sha256"] == b["context_sha256"]
        assert (
            b["body"]["messages"][1]["content"] == a["body"]["messages"][1]["content"] + diag.CUTOFF
        )
    for r, n in zip(rows[::2], (5, 6, 25)):
        assert r["body"]["messages"][1]["content"].count(" source=") == n
    assert " is called " not in rows[0]["body"]["messages"][1]["content"]
    assert " is called " in rows[2]["body"]["messages"][1]["content"]
    assert world.hidden_world["incident_world"]["root_cause"] not in str(rows)


@pytest.mark.parametrize(
    "pass_ids,expected",
    [([], 2), (["direct-cutoff"], 4), (["direct-original", "linked-cutoff"], 6)],
)
def test_fixed_pair_stop_and_accounting(tmp_path, monkeypatch, pass_ids, expected):
    protocol = tmp_path / "protocol.md"
    protocol.write_text("offline fixture")
    root = tmp_path / "run"
    m = diag.prepare(root, protocol)
    mh = dev.digest((root / "manifest.json").read_bytes())
    shared = dict(manifest_sha256=mh, run_id=m["run_id"], run_directory=m["run_directory"])
    approval, review, report = [tmp_path / p for p in ("approval.json", "review.json", "review.md")]
    report.write_text("offline fixture")
    dev.write_new(
        approval,
        dict(
            **shared,
            cap_microdollars=diag.CAP,
            owner_authorized=True,
            owner_instruction="test fixture",
        ),
    )
    dev.write_new(
        review,
        dict(
            **shared,
            verdict="READY",
            report_path=str(report),
            report_sha256=dev.digest(report.read_bytes()),
        ),
    )
    requests = diag.requests_for(diag.generate_world(diag.SEED))
    calls = []

    class Fake:
        def open(self, req, timeout):
            r = requests[len(calls)]
            assert json.loads(req.data) == r["body"]
            calls.append(r["id"])
            answer = dict(
                diag.generate_world(diag.SEED).evaluator.expected_answer, later_evidence_excluded=[]
            )
            if r["id"] not in pass_ids:
                answer.update({k: "unknown" for k in dev.FIELDS})
            response = dict(
                model=dev.MODEL,
                provider="OpenAI",
                usage=dict(prompt_tokens=100, completion_tokens=100),
                choices=[dict(finish_reason="stop", message=dict(content=json.dumps(answer)))],
            )
            return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only")
    monkeypatch.setattr(dev.urllib.request, "build_opener", lambda *a: Fake())
    dev.run(
        root,
        protocol,
        approval,
        review,
        validator=diag.validate,
        cap=diag.CAP,
        stop_after=diag.stop_after,
    )
    result = diag.report(root, protocol)
    assert len(calls) == len(result["rows"]) == expected
    assert result["accounting"]["settled_calls"] == expected
    assert not result["accounting"]["retained_bounds"]
    assert len(result["not_run"]) == 6 - expected
    with pytest.raises(FileExistsError):
        dev.run(
            root,
            protocol,
            approval,
            review,
            validator=diag.validate,
            cap=diag.CAP,
            stop_after=diag.stop_after,
        )
    assert len(calls) == expected
