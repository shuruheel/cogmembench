"""Six-call maximum development diagnostic, with a frozen two-call stage stop."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import uuid

from . import subject_reader_dev as transport
from .subject_resolution import cost_bound, digest, generate_world
from .subject_runner import ANSWER_SYSTEM, public_sources, score_answer
from ..scenarios.schema import Scenario
from ..telemetry.tokens import count_tokens

SEED = 67101
CAP = 100_000
STAGES = ("direct", "linked", "distractors")
CUTOFF = (
    " The question is asked as of 2030-01-31, after all supplied source dates. "
    "Use all supplied evidence up to that cutoff. later_evidence_excluded lists only "
    "evidence after that cutoff; return an empty list when there is none."
)


def runtime():
    package = Path(__file__).resolve().parents[1]
    return {
        str(p.relative_to(package)): digest(p.read_bytes()) for p in sorted(package.rglob("*.py"))
    }


def requests_for(world):
    sources = public_sources(world)
    roles = world.hidden_world["subject_sources"]
    nickname = world.hidden_world["subject_alias"]["alias"]
    contexts = {}
    for stage in STAGES:
        parts = []
        for source in sources:
            meta = roles[source["session_id"]]
            if stage != "distractors" and (meta["subject"] != 0 or meta["role"] == "neutral"):
                continue
            if stage == "direct" and meta["role"] == "bridge":
                continue
            text = source["content"]
            if meta["role"] not in ("bridge", "neutral"):
                # The factual first sentence is public input; remove only generator padding.
                text = text.split(". ", 1)[0].rstrip(".") + "."
                if stage == "direct":
                    text, n = re.subn(r'^About "[^"]+":', f'About "{nickname}":', text)
                    transport.require(n == 1, "payload wrapper differs")
            parts.append(f"[{source['date']} source={source['session_id']}]\n{text}")
        contexts[stage] = "\n\n".join(parts)
    requests = []
    for stage in STAGES:
        for cutoff in (False, True):
            question = world.public.events[-1].content + (CUTOFF if cutoff else "")
            body = dict(
                model=transport.MODEL,
                provider=transport.PROVIDER,
                max_tokens=transport.OUTPUT_LIMIT,
                messages=[
                    dict(role="system", content=ANSWER_SYSTEM),
                    dict(role="user", content=contexts[stage] + "\n\nQuestion: " + question),
                ],
            )
            bound = len(json.dumps(body, ensure_ascii=False).encode()) + transport.FRAMING_BOUND
            requests.append(
                dict(
                    id=f"{stage}-{'cutoff' if cutoff else 'original'}",
                    stage=stage,
                    cutoff=cutoff,
                    body=body,
                    body_sha256=digest(body),
                    context_sha256=digest(contexts[stage].encode()),
                    context_tokens=count_tokens(contexts[stage]),
                    input_bound=bound,
                    bound_microdollars=cost_bound(bound, transport.OUTPUT_LIMIT, ".75", "4.5"),
                )
            )
    return requests


def prepare(root, protocol):
    transport.require(transport.SCORING_VERSION == "natural-v1", "scorer drift")
    world = generate_world(SEED)
    requests = requests_for(world)
    total = sum(r["bound_microdollars"] for r in requests)
    transport.require(total <= CAP, "dispatch bound exceeds cap")
    root.mkdir(parents=True, exist_ok=False)
    transport.write_new(root / "world.json", world.to_dict())
    transport.write_new(root / "requests.json", requests)
    manifest = dict(
        run_id=str(uuid.uuid4()),
        run_directory=str(root.resolve()),
        kind="staged reader diagnosis; not qualification",
        calls=6,
        seed=SEED,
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
    transport.require(m["runtime"] == runtime(), "runtime drift")
    transport.require(m["protocol_sha256"] == digest(protocol.read_bytes()), "protocol drift")
    transport.require(m["run_directory"] == str(root.resolve()), "run directory drift")
    transport.require(str(uuid.UUID(m["run_id"])) == m["run_id"], "invalid run id")
    transport.require(m["hard_cap_microdollars"] == CAP and m["calls"] == 6, "cap/count drift")
    transport.require(
        m["upstream"] == "https://openrouter.ai/api/v1/chat/completions", "upstream drift"
    )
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


def scored(root, request):
    saved = json.loads((root / "answers" / f"{request['id']}.json").read_text())
    transport.require(saved["request_sha256"] == request["body_sha256"], "request hash mismatch")
    raw = (root / "answers" / f"{request['id']}.response-body").read_bytes()
    transport.require(
        saved["raw_response_sha256"] == digest(raw) and json.loads(raw) == saved["response"],
        "response hash mismatch",
    )
    answer, parsed, valid = transport.output_status(saved["response"])
    world = Scenario.from_dict(json.loads((root / "world.json").read_text()))
    score = score_answer(world, answer)
    accuracy = score["metrics"]["answer_accuracy"]
    return dict(
        id=request["id"],
        valid=valid,
        accuracy=accuracy,
        pass_positive=valid and accuracy == 1.0,
        parsed=parsed,
        score=score,
        usage=saved["response"]["usage"],
    )


def stop_after(root, requests, request):
    if not request["cutoff"]:
        return False
    pair = [scored(root, r) for r in requests if r["stage"] == request["stage"]]
    stop = not any(r["pass_positive"] for r in pair)
    transport.write_new(
        root / f"stage-{request['stage']}.json",
        dict(rows=pair, stop=stop, rule="stop if neither paired positive passes"),
    )
    return stop


def report(root, protocol):
    _, requests = validate(root, protocol)
    terminal = json.loads((root / "terminal.json").read_text())
    transport.require(terminal["status"] == "complete", "incomplete transport run")
    accounting = transport.reconcile(root)
    n = accounting["settled_calls"]
    transport.require(n in (2, 4, 6) and not accounting["retained_bounds"], "incomplete stage")
    transport.require(
        terminal["calls"] == n and accounting["accounted_microdollars"] <= CAP,
        "terminal accounting mismatch",
    )
    ledger = [json.loads(line) for line in (root / "spend.jsonl").read_text().splitlines()]
    reserves = [r for r in ledger if r["kind"] == "reserve"]
    settles = [r for r in ledger if r["kind"] == "settle"]
    expected = [r["id"] for r in requests[:n]]
    transport.require(
        [r["id"] for r in reserves] == [r["id"] for r in settles] == expected,
        "ledger differs from frozen prefix",
    )
    for request, reserved, settled in zip(requests, reserves, settles):
        saved = json.loads((root / "answers" / f"{request['id']}.json").read_text())
        actual, within = transport.charge(saved["response"], request)
        transport.require(within and actual == settled["actual"], "charge mismatch")
        transport.require(
            settled["response_sha256"] == digest(saved["response"]), "settlement hash"
        )
        transport.require(
            reserved["request_sha256"] == request["body_sha256"]
            and reserved["sent_sha256"]
            == digest(json.dumps(request["body"], ensure_ascii=False).encode())
            and reserved["bound"] == request["bound_microdollars"],
            "reservation mismatch",
        )
    rows = [scored(root, r) for r in requests[:n]]
    for index in range(0, n, 2):
        stop = not any(r["pass_positive"] for r in rows[index : index + 2])
        transport.require(index + 2 == n or not stop, "execution continued after stop")
    transport.require(n == 6 or not any(r["pass_positive"] for r in rows[-2:]), "early stop")
    result = dict(
        kind="one development world; diagnostic only",
        rows=rows,
        not_run=[r["id"] for r in requests[n:]],
        accounting=accounting,
        conclusion="No reader or retrieval qualification follows from these probes.",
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
        transport.require(args.approval and args.review, "approval and review required")
        transport.run(
            args.directory,
            args.protocol,
            args.approval,
            args.review,
            validator=validate,
            cap=CAP,
            stop_after=stop_after,
        )
    else:
        result = globals()[args.command](args.directory, args.protocol)
        print(json.dumps(result[0] if args.command == "validate" else result, indent=2))


if __name__ == "__main__":
    main()
