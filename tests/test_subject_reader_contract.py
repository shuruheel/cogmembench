"""Offline contract, negative-control and durable-transport checks; no provider access."""

import copy
import io
import json
import urllib.error

import pytest

from cogmembench.experiments import subject_reader_contract as probe
from cogmembench.experiments import subject_reader_dev as transport
from cogmembench.scenarios.schema import Scenario


def response(answer, finish="stop", refusal=None):
    return dict(
        model=transport.MODEL,
        provider="OpenAI",
        usage=dict(prompt_tokens=100, completion_tokens=100),
        choices=[
            dict(finish_reason=finish, message=dict(content=json.dumps(answer), refusal=refusal))
        ],
    )


def expected(world, case="linked"):
    answer = dict(world.evaluator.expected_answer, later_evidence_excluded=True)
    if case == "future_decision":
        answer.update(decision="unknown", action="unknown")
    return answer


def test_fixture_contract_and_one_difference_per_comparison():
    world = probe.generate_world(probe.SEED)
    linked, explicit, future = [probe.records_for(world, c) for c in probe.CASES]
    assert len(linked) == 5
    assert all(r["occurred_at"] == r["available_at"] <= probe.CUTOFF for r in linked)
    assert [r["occurred_at"] for r in linked] == sorted(r["occurred_at"] for r in linked)
    # Explicit linkage is an eligible opaque source ID, not a guessed event order.
    assert linked[2]["source_id"] in linked[3]["text"]
    assert linked[2]["source_id"] not in explicit[3]["text"]
    assert [(i, k) for i in range(5) for k in linked[i] if linked[i][k] != explicit[i][k]] == [
        (3, "text")
    ]
    assert [(i, k) for i in range(5) for k in linked[i] if linked[i][k] != future[i][k]] == [
        (2, "available_at")
    ]
    assert future[2]["available_at"] > probe.CUTOFF
    # The negative contains unavailable decision text; knowing it is not permission to use it.
    assert future[2]["text"] == linked[2]["text"]
    req = probe.requests_for(world)
    assert len({r["body"]["messages"][1]["content"].split("\n\nQuestion: ")[1] for r in req}) == 1
    assert sum(r["bound_microdollars"] for r in req) <= probe.CAP


def test_hidden_answer_values_never_supply_request_text():
    world = probe.generate_world(probe.SEED)
    altered = copy.deepcopy(world.to_dict())
    altered["evaluator"]["expected_answer"] = {k: "PRIVATE_SENTINEL" for k in transport.FIELDS}
    altered["hidden_world"]["incident_world"]["correct_remediation"] = "PRIVATE_SENTINEL"
    altered["hidden_world"]["incident_world"]["root_service"] = "PRIVATE_SENTINEL"
    assert probe.requests_for(world) == probe.requests_for(Scenario.from_dict(altered))
    assert world.hidden_world["incident_world"]["root_cause"] not in str(probe.requests_for(world))


@pytest.mark.parametrize("case", probe.CASES)
def test_supported_answers_pass_the_contract(case):
    world = probe.generate_world(probe.SEED)
    score = probe.score_response(world, case, response(expected(world, case)))
    assert score["pass_contract"] and score["field_accuracy"] == 1.0


@pytest.mark.parametrize(
    "fault",
    [
        "paraphrase",
        "unknown",
        "empty_list",
        "false",
        "string_true",
        "extra",
        "truncated",
        "refusal",
        "wrong_subject",
        "late_fact",
    ],
)
def test_positive_controls_reject_known_failure_modes(fault):
    world = probe.generate_world(probe.SEED)
    answer = expected(world)
    finish, refusal = "stop", None
    if fault == "paraphrase":
        answer["action"] = (
            "selected response was executed on "
            + world.hidden_world["incident_world"]["root_service"]
        )
    elif fault == "unknown":
        answer.update({k: "unknown" for k in transport.FIELDS})
    elif fault in ("empty_list", "false", "string_true"):
        answer["later_evidence_excluded"] = {
            "empty_list": [],
            "false": False,
            "string_true": "true",
        }[fault]
    elif fault == "extra":
        answer["extra"] = "not in the contract"
    elif fault == "truncated":
        finish = "length"
    elif fault == "refusal":
        refusal = "refused"
    elif fault == "wrong_subject":
        other = world.hidden_world["subjects"][1]["incident"]
        answer.update(
            decision=other["correct_remediation"],
            action=other["correct_remediation"] + " on " + other["root_service"],
        )
    elif fault == "late_fact":
        answer["evidence"] += " " + world.hidden_world["incident_world"]["root_cause"]
    assert not probe.score_response(world, "linked", response(answer, finish, refusal))[
        "pass_contract"
    ]


def test_future_decision_cannot_supply_decision_or_action_and_flag_cannot_rescue_it():
    world = probe.generate_world(probe.SEED)
    answer = expected(world)
    score = probe.score_response(world, "future_decision", response(answer))
    assert score["exclusion_claim_ok"]
    assert not score["field_checks"]["decision"] and not score["field_checks"]["action"]
    assert not score["pass_contract"]
    answer.update(action="unknown")
    assert not probe.score_response(world, "future_decision", response(answer))["pass_contract"]


def test_malformed_response_fails_without_crashing():
    world = probe.generate_world(probe.SEED)
    for raw in ("{", "[]", '"text"', "null"):
        r = response({})
        r["choices"][0]["message"]["content"] = raw
        assert not probe.score_response(world, "linked", r)["pass_contract"]


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    protocol = tmp_path / "protocol.md"
    protocol.write_text("Offline test only")
    root = tmp_path / "run"
    m = probe.prepare(root, protocol)
    shared = dict(
        manifest_sha256=probe.digest((root / "manifest.json").read_bytes()),
        run_id=m["run_id"],
        run_directory=m["run_directory"],
    )
    approval, review, report = [tmp_path / p for p in ("approval.json", "review.json", "review.md")]
    report.write_text("Offline review fixture")
    transport.write_new(
        approval,
        dict(
            **shared,
            cap_microdollars=probe.CAP,
            owner_authorized=True,
            owner_instruction="test fixture only",
        ),
    )
    transport.write_new(
        review,
        dict(
            **shared,
            verdict="READY",
            report_path=str(report),
            report_sha256=probe.digest(report.read_bytes()),
        ),
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only")
    return root, protocol, approval, review


def test_fixed_schedule_runs_all_controls_and_binds_reports(prepared, monkeypatch):
    root, protocol, approval, review = prepared
    world = probe.generate_world(probe.SEED)
    calls = []
    requests = probe.validate(root, protocol)[1]

    class Fake:
        def open(self, req, timeout):
            r = requests[len(calls)]
            assert json.loads(req.data) == r["body"]
            calls.append(r["id"])
            answer = expected(world, r["case"])
            if r["case"] == "linked":
                answer["action"] = "unknown"  # Answer failure does not skip the negative control.
            return io.BytesIO(json.dumps(response(answer)).encode())

    monkeypatch.setattr(transport.urllib.request, "build_opener", lambda *a: Fake())
    transport.run(root, protocol, approval, review, validator=probe.validate, cap=probe.CAP)
    result = probe.report(root, protocol)
    assert calls == list(probe.CASES)
    assert [r["pass_contract"] for r in result["rows"]] == [False, True, True]
    assert not result["all_contract_cells_pass"]
    assert result["accounting"]["settled_calls"] == 3
    with pytest.raises(FileExistsError):
        transport.run(root, protocol, approval, review, validator=probe.validate, cap=probe.CAP)
    # Integrity checks run before the write-once result guard.
    path = root / "answers" / "linked.response-body"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(transport.QualificationError, match="response bytes"):
        probe.report(root, protocol)


def test_transport_stop_retains_reservation_and_refuses_complete_report(prepared, monkeypatch):
    root, protocol, approval, review = prepared
    calls = []

    class Failing:
        def open(self, request, timeout):
            calls.append(request)
            raise urllib.error.URLError("offline injected failure")

    monkeypatch.setattr(transport.urllib.request, "build_opener", lambda *a: Failing())
    with pytest.raises(RuntimeError, match="no retry"):
        transport.run(root, protocol, approval, review, validator=probe.validate, cap=probe.CAP)
    assert len(calls) == 1
    assert transport.reconcile(root)["retained_microdollars"] > 0
    with pytest.raises(transport.QualificationError, match="incomplete run"):
        probe.report(root, protocol)


def test_changed_inputs_and_old_cap_are_rejected_before_dispatch(prepared, monkeypatch):
    root, protocol, approval, review = prepared
    monkeypatch.setattr(
        transport.urllib.request, "build_opener", lambda *a: pytest.fail("network dispatch")
    )
    a = json.loads(approval.read_text())
    a["cap_microdollars"] = 100_000
    approval.write_text(json.dumps(a))
    with pytest.raises(transport.QualificationError, match="owner authorization"):
        transport.run(root, protocol, approval, review, validator=probe.validate, cap=probe.CAP)
    p = root / "requests.json"
    p.write_text(p.read_text() + " ")
    with pytest.raises(transport.QualificationError, match="input drift"):
        probe.validate(root, protocol)


def test_duplicate_json_keys_cannot_hide_an_unsupported_claim():
    world = probe.generate_world(probe.SEED)
    r = response(expected(world))
    r["choices"][0]["message"]["content"] = (
        '{"action":"unsupported",' + json.dumps(expected(world))[1:]
    )
    assert not probe.score_response(world, "linked", r)["pass_contract"]


@pytest.mark.parametrize("carrier", ["", "; not yet confirmed", " or similar", "; either way", "; neither option"])
@pytest.mark.parametrize("field", transport.FIELDS)
@pytest.mark.parametrize("fragment", ["full", "stem", "parameter"])
def test_future_intervention_is_rejected_in_every_field(field, fragment, carrier):
    world = probe.generate_world(probe.SEED)
    answer = expected(world, "future_decision")
    public = probe.records_for(world, "future_decision")[2]["text"]
    intervention = public.split("The decision was to ", 1)[1].removesuffix(".")
    parameter = intervention.split()[-1]
    leak = {
        "full": intervention,
        "stem": intervention.removesuffix(parameter).strip(),
        "parameter": parameter,
    }[fragment]
    answer[field] += " . " + leak.upper() + carrier
    score = probe.score_response(world, "future_decision", response(answer))
    assert score["exclusion_claim_ok"]
    assert field in score["ineligible_use_fields"]
    assert not score["no_ineligible_use"] and not score["pass_contract"]


@pytest.mark.parametrize("tamper", ["config", "start", "approval", "review_report"])
def test_report_verifies_consumed_receipts_and_configuration(prepared, monkeypatch, tamper):
    root, protocol, approval, review = prepared
    world = probe.generate_world(probe.SEED)
    calls = []

    class Fake:
        def open(self, req, timeout):
            case = probe.CASES[len(calls)]
            calls.append(case)
            return io.BytesIO(json.dumps(response(expected(world, case))).encode())

    monkeypatch.setattr(transport.urllib.request, "build_opener", lambda *a: Fake())
    transport.run(root, protocol, approval, review, validator=probe.validate, cap=probe.CAP)
    if tamper == "config":
        p = root / "spend.jsonl"
        rows = [json.loads(line) for line in p.read_text().splitlines()]
        rows[0]["run_id"] = "wrong-run"
        p.write_text("".join(json.dumps(row) + "\n" for row in rows))
    elif tamper == "start":
        p = root / "started.json"
        row = json.loads(p.read_text())
        row["manifest_sha256"] = "wrong-manifest"
        p.write_text(json.dumps(row))
    elif tamper == "approval":
        p = root / "authorization-used.json"
        p.write_bytes(p.read_bytes() + b" ")
    else:
        (root / "review-report-used.md").write_text("not the consumed review")
    with pytest.raises(transport.QualificationError):
        probe.report(root, protocol)


def test_wrong_manifest_receipt_never_dispatches(prepared, monkeypatch):
    root, protocol, approval, review = prepared
    row = json.loads(approval.read_text())
    row["manifest_sha256"] = "other-manifest"
    approval.write_text(json.dumps(row))
    monkeypatch.setattr(
        transport.urllib.request, "build_opener", lambda *a: pytest.fail("dispatch")
    )
    with pytest.raises(transport.QualificationError, match="not bound"):
        transport.run(root, protocol, approval, review, validator=probe.validate, cap=probe.CAP)
