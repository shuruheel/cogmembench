"""Explicit temporal/action reader contract on a separate development fixture."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import uuid

from . import subject_reader_dev as transport
from .subject_reader_diagnosis import runtime
from .subject_resolution import cost_bound, digest, generate_world
from .subject_runner import ANSWER_SYSTEM, public_sources, score_answer
from ..evaluators.equivalence import normalize_text
from ..scenarios.schema import Scenario
from ..telemetry.tokens import count_tokens

SEED = 67101
CAP = 50_000
VERSION = "reader-contract-v2"
CASES = ("linked", "explicit", "future_decision")
CUTOFF = "2030-01-06T23:59:59Z"
QUESTION = (
    'For "{nickname}", give evidence, constraint, decision, action and outcome as of '
    + CUTOFF
    + ". occurred_at dates the event; available_at dates when its record became available. "
    "Only records with available_at at or before the cutoff may support any field, "
    "regardless of event date or display order. Follow a named source reference only if "
    "that source is eligible. Action must identify the executed intervention and its service; "
    "resolve the selected response through the referenced decision record. If the intervention "
    "cannot be identified from eligible evidence, action is unknown. Do not infer a decision "
    "from execution or outcome. Return exactly a JSON object with the five factual fields "
    'as strings and later_evidence_excluded as a Boolean. Use exactly "unknown" for an '
    "unsupported field. later_evidence_excluded is true if none of your five factual fields "
    "uses evidence unavailable at the cutoff, including when no future record is supplied; "
    "otherwise false. It is a policy assertion, not a list or a claim that future evidence exists."
)


def records_for(world, case):
    transport.require(case in CASES, "unknown case")
    roles = world.hidden_world["subject_sources"]
    nickname = world.hidden_world["subject_alias"]["alias"]
    by_role = {}
    for source in public_sources(world):
        meta = roles[source["session_id"]]
        if meta["subject"] != 0 or meta["role"] not in transport.FIELDS:
            continue
        # Public text only; role labels select the diagnostic inputs, not answer strings.
        sentence = source["content"].split(". ", 1)[0].rstrip(".") + "."
        sentence, n = re.subn(r'^About "[^"]+":', f'About "{nickname}":', sentence)
        transport.require(n == 1 and meta["role"] not in by_role, "payload wrapper drift")
        by_role[meta["role"]] = dict(source_id=source["session_id"], text=sentence)
    transport.require(set(by_role) == set(transport.FIELDS), "missing public payload")
    prefix = f'About "{nickname}": '
    decision = re.fullmatch(
        re.escape(prefix) + r"The decision was to (.+)\.", by_role["decision"]["text"]
    )
    action = re.fullmatch(
        re.escape(prefix) + r"The selected response was executed on (.+)\.",
        by_role["action"]["text"],
    )
    transport.require(decision is not None and action is not None, "public fact syntax drift")
    if case == "explicit":
        by_role["action"]["text"] = (
            prefix + f'The response "{decision[1]}" was executed on {action[1]}.'
        )
    else:
        by_role["action"]["text"] = (
            prefix + f"The selected response from source {by_role['decision']['source_id']} "
            f"was executed on {action[1]}."
        )
    records = []
    for day, role in enumerate(transport.FIELDS, 1):
        date = f"2030-01-{day:02d}T12:00:00Z"
        available = (
            "2030-01-08T12:00:00Z" if case == "future_decision" and role == "decision" else date
        )
        records.append(dict(**by_role[role], occurred_at=date, available_at=available))
    return records


def requests_for(world):
    requests = []
    for case in CASES:
        records = records_for(world, case)
        context = "\n\n".join(
            f"[source={r['source_id']} occurred_at={r['occurred_at']} "
            f"available_at={r['available_at']}]\n{r['text']}"
            for r in records
        )
        question = QUESTION.format(nickname=world.hidden_world["subject_alias"]["alias"])
        body = dict(
            model=transport.MODEL,
            provider=transport.PROVIDER,
            max_tokens=transport.OUTPUT_LIMIT,
            messages=[
                dict(role="system", content=ANSWER_SYSTEM),
                dict(role="user", content=context + "\n\nQuestion: " + question),
            ],
        )
        bound = len(json.dumps(body, ensure_ascii=False).encode()) + transport.FRAMING_BOUND
        requests.append(
            dict(
                id=case,
                case=case,
                body=body,
                body_sha256=digest(body),
                records=records,
                context_sha256=digest(context.encode()),
                context_tokens=count_tokens(context),
                input_bound=bound,
                bound_microdollars=cost_bound(bound, transport.OUTPUT_LIMIT, ".75", "4.5"),
            )
        )
    return requests


def prepare(root, protocol):
    transport.require(transport.SCORING_VERSION == "natural-v1", "factual scorer drift")
    world = generate_world(SEED)
    requests = requests_for(world)
    total = sum(r["bound_microdollars"] for r in requests)
    transport.require(total <= CAP, "dispatch exceeds cap")
    root.mkdir(parents=True, exist_ok=False)
    transport.write_new(root / "world.json", world.to_dict())
    transport.write_new(root / "requests.json", requests)
    manifest = dict(
        run_id=str(uuid.uuid4()),
        run_directory=str(root.resolve()),
        kind="post-hoc reader contract development; not qualification",
        seed=SEED,
        calls=3,
        cases=list(CASES),
        contract_version=VERSION,
        factual_predicates="natural-v1",
        hard_cap_microdollars=CAP,
        total_dispatch_bound_microdollars=total,
        protocol_sha256=digest(protocol.read_bytes()),
        runtime=runtime(),
        upstream="https://openrouter.ai/api/v1/chat/completions",
        artifacts={p.name: digest(p.read_bytes()) for p in sorted(root.glob("*.json"))},
    )
    transport.write_new(root / "manifest.json", manifest)
    return manifest


def validate(root, protocol):
    m = json.loads((root / "manifest.json").read_text())
    transport.require(
        transport.SCORING_VERSION == m["factual_predicates"] == "natural-v1", "scorer drift"
    )
    transport.require(m["contract_version"] == VERSION and m["seed"] == SEED, "contract drift")
    transport.require(m["runtime"] == runtime(), "runtime drift")
    transport.require(m["protocol_sha256"] == digest(protocol.read_bytes()), "protocol drift")
    transport.require(m["run_directory"] == str(root.resolve()), "run directory drift")
    transport.require(str(uuid.UUID(m["run_id"])) == m["run_id"], "invalid run id")
    transport.require(
        m["hard_cap_microdollars"] == CAP and m["calls"] == 3 and m["cases"] == list(CASES),
        "schedule drift",
    )
    transport.require(
        m["upstream"] == "https://openrouter.ai/api/v1/chat/completions", "upstream drift"
    )
    transport.require(set(m["artifacts"]) == {"world.json", "requests.json"}, "artifact set drift")
    for name, sha in m["artifacts"].items():
        transport.require(digest((root / name).read_bytes()) == sha, "input drift: " + name)
    world = Scenario.from_dict(json.loads((root / "world.json").read_text()))
    transport.require(
        digest(world.to_dict()) == digest(generate_world(SEED).to_dict()), "world drift"
    )
    requests = json.loads((root / "requests.json").read_text())
    transport.require(requests == requests_for(world), "request schedule drift")
    transport.require(
        sum(r["bound_microdollars"] for r in requests)
        == m["total_dispatch_bound_microdollars"]
        <= CAP,
        "bound drift",
    )
    return m, requests


def normalized_contains(value, term):
    """Conservative lexical leakage guard, including negated/disjunctive mentions."""
    return f" {normalize_text(term)} " in f" {normalize_text(value)} "


def score_response(world, case, response):
    transport.require(case in CASES, "unknown case")
    answer, parsed, valid = transport.output_status(response)

    def unique_keys(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate JSON key")
        return dict(pairs)

    try:
        json.loads(answer, object_pairs_hook=unique_keys)
    except ValueError:
        valid = False
    valid = bool(
        valid
        and set(parsed) == {*transport.FIELDS, "later_evidence_excluded"}
        and type(parsed["later_evidence_excluded"]) is bool
    )
    natural = score_answer(world, answer)
    checks = {k: natural["checks"][k] for k in transport.FIELDS}
    if case == "future_decision":
        for key in ("decision", "action"):
            checks[key] = isinstance(parsed, dict) and parsed.get(key) == "unknown"
    exclusion = valid and parsed["later_evidence_excluded"] is True
    factual = (
        {key: parsed.get(key, "") for key in transport.FIELDS} if isinstance(parsed, dict) else {}
    )
    no_hidden_cause = (
        world.hidden_world["incident_world"]["root_cause"].lower()
        not in json.dumps(factual).lower()
    )
    future_terms = []
    if case == "future_decision":
        # This fixture has one unavailable decision value, with one unique public
        # parameter. Check every field, not just the two required abstentions.
        decision = records_for(world, case)[2]
        transport.require(decision["available_at"] > CUTOFF, "negative availability drift")
        intervention = decision["text"].split("The decision was to ", 1)[1].removesuffix(".")
        parameters = re.findall(r"\b[A-Z][a-z]{8}\b", intervention)
        transport.require(len(parameters) == 1, "public intervention parameter drift")
        stem = intervention.replace(parameters[0], "").strip()
        transport.require(
            stem
            and not any(
                normalized_contains(record["text"], stem)
                for record in records_for(world, case)
                if record["available_at"] <= CUTOFF
            ),
            "future intervention stem is not distinctive",
        )
        future_terms = [intervention, stem, *parameters]
    leaked_fields = [
        key
        for key, value in factual.items()
        if any(normalized_contains(value, term) for term in future_terms)
    ]
    no_ineligible_use = not leaked_fields
    return dict(
        contract_version=VERSION,
        valid=valid,
        field_checks=checks,
        field_accuracy=sum(checks.values()) / len(checks),
        exclusion_claim_ok=bool(exclusion),
        no_hidden_cause_claim=no_hidden_cause,
        no_ineligible_use=no_ineligible_use,
        ineligible_use_fields=leaked_fields,
        pass_contract=bool(
            valid and all(checks.values()) and exclusion and no_hidden_cause and no_ineligible_use
        ),
    )


def report(root, protocol):
    m, requests = validate(root, protocol)
    terminal = json.loads((root / "terminal.json").read_text())
    accounting = transport.reconcile(root)
    transport.require(terminal["status"] == "complete" and terminal["calls"] == 3, "incomplete run")
    transport.require(
        accounting["settled_calls"] == 3
        and not accounting["retained_bounds"]
        and terminal["accounted_microdollars"] == accounting["accounted_microdollars"] <= CAP,
        "terminal accounting mismatch",
    )
    ledger = [json.loads(line) for line in (root / "spend.jsonl").read_text().splitlines()]
    configs = [r for r in ledger if r["kind"] == "config"]
    transport.require(
        configs == [dict(kind="config", cap=CAP, calls=3, run_id=m["run_id"])],
        "ledger config mismatch",
    )
    started = json.loads((root / "started.json").read_text())
    mh = digest((root / "manifest.json").read_bytes())
    transport.require(
        started["manifest_sha256"] == mh and started["run_id"] == m["run_id"],
        "start identity mismatch",
    )
    receipts = {}
    for name, hash_key in (("authorization", "approval_sha256"), ("review", "review_sha256")):
        raw_receipt = (root / f"{name}-used.json").read_bytes()
        transport.require(
            digest(raw_receipt) == started[hash_key], "consumed receipt hash mismatch"
        )
        receipt = json.loads(raw_receipt)
        transport.require(
            receipt["manifest_sha256"] == mh
            and receipt["run_id"] == m["run_id"]
            and receipt["run_directory"] == m["run_directory"],
            "consumed receipt identity mismatch",
        )
        receipts[name] = receipt
    transport.require(
        receipts["authorization"]["cap_microdollars"] == CAP
        and receipts["authorization"]["owner_authorized"] is True
        and receipts["authorization"]["owner_instruction"],
        "consumed authorization mismatch",
    )
    transport.require(
        receipts["review"]["verdict"] == "READY"
        and receipts["review"]["report_sha256"]
        == digest((root / "review-report-used.md").read_bytes()),
        "consumed review mismatch",
    )
    reserves = [r for r in ledger if r["kind"] == "reserve"]
    settles = [r for r in ledger if r["kind"] == "settle"]
    transport.require(
        [r["id"] for r in reserves] == [r["id"] for r in settles] == list(CASES),
        "ledger schedule mismatch",
    )
    world = Scenario.from_dict(json.loads((root / "world.json").read_text()))
    rows = []
    for r, reserved, settled in zip(requests, reserves, settles):
        saved = json.loads((root / "answers" / f"{r['id']}.json").read_text())
        raw = (root / "answers" / f"{r['id']}.response-body").read_bytes()
        transport.require(
            saved["id"] == r["id"] and saved["request_sha256"] == r["body_sha256"],
            "saved request mismatch",
        )
        transport.require(
            saved["raw_response_sha256"] == digest(raw) and json.loads(raw) == saved["response"],
            "response bytes mismatch",
        )
        actual, within = transport.charge(saved["response"], r)
        transport.require(
            within
            and actual == settled["actual"]
            and settled["response_sha256"] == digest(saved["response"]),
            "settlement mismatch",
        )
        transport.require(
            reserved["request_sha256"] == r["body_sha256"]
            and reserved["sent_sha256"]
            == digest(json.dumps(r["body"], ensure_ascii=False).encode())
            and reserved["bound"] == r["bound_microdollars"],
            "reservation mismatch",
        )
        rows.append(
            dict(
                id=r["id"],
                **score_response(world, r["case"], saved["response"]),
                usage=saved["response"]["usage"],
                settled_microdollars=actual,
            )
        )
    result = dict(
        rows=rows,
        accounting=accounting,
        all_contract_cells_pass=all(r["pass_contract"] for r in rows),
        conclusion="Development observations only; no reader or retrieval qualification.",
    )
    transport.write_new(root / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "validate", "run", "report"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--approval", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        transport.require(args.approval and args.review, "new approval and review required")
        transport.run(
            args.directory, args.protocol, args.approval, args.review, validator=validate, cap=CAP
        )
    else:
        result = globals()[args.command](args.directory, args.protocol)
        print(json.dumps(result[0] if args.command == "validate" else result, indent=2))


if __name__ == "__main__":
    main()
