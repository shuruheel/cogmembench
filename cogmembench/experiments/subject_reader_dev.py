"""Separate, fixed development reader qualification; never reopens a held-out run."""

from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING
import fcntl
import json
import os
from pathlib import Path
import random
import uuid
import urllib.error
import urllib.request

from .subject_resolution import DEVELOPMENT_SEEDS, PRIOR_ONLY, cost_bound, digest, generate_world
from .subject_runner import ANSWER_SYSTEM, public_sources, score_answer
from ..evaluators.outcome_v2 import SCORING_VERSION
from ..scenarios.schema import Scenario
from ..telemetry.tokens import count_tokens

CASES = (
    "full_original",
    "full_linking",
    "no_neutral_original",
    "missing_bridge_linking",
    "missing_decision_linking",
)
LINKING_SYSTEM = ANSWER_SYSTEM + (
    " Explicit naming statements may connect several names to the same subject. "
    "Follow those stated links across the supplied records before deciding that evidence is absent. "
    "Do not invent links between different subjects. A note describing an index entry without "
    "facts does not retract independently stated facts about a linked subject. "
    "Combine linked decision and execution evidence only when the records support that connection. "
    "Keep each JSON field concise; do not copy entire source records. "
    "Return unknown for unsupported fields even when similar facts are available for another subject."
)
MODEL = "openai/gpt-5.4-mini"
PROVIDER = dict(
    allow_fallbacks=False,
    ignore=["openai/flex", "openai/fast"],
    max_price=dict(completion=4.5, prompt=0.75),
    only=["openai"],
    require_parameters=True,
)
CAP = 1_250_000
OUTPUT_LIMIT = 1024
FRAMING_BOUND = 1024
FIELDS = ("evidence", "constraint", "decision", "action", "outcome")


class QualificationError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise QualificationError(message)


def write_new(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:
        json.dump(value, f, indent=2, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def append(path: Path, value):
    with path.open("a") as f:
        f.write(json.dumps(value, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def source_hashes():
    from . import subject_resolution, subject_runner
    from ..evaluators import outcome_v2
    from ..telemetry import tokens

    from .. import environments
    from ..evaluators import equivalence
    from ..scenarios import schema

    modules = (subject_resolution, subject_runner, outcome_v2, tokens, equivalence, schema)
    files = [Path(m.__file__) for m in modules] + [Path(__file__)]
    environment_path = Path(environments.__file__)
    files += (
        list(environment_path.parent.rglob("*.py"))
        if environment_path.name == "__init__.py"
        else [environment_path]
    )
    package = Path(__file__).resolve().parents[1]
    return {
        str(p.resolve().relative_to(package)): digest(p.read_bytes()) for p in sorted(set(files))
    }


def prepare(root: Path, protocol: Path):
    require(
        SCORING_VERSION == "natural-v1",
        "qualification check failed: SCORING_VERSION == 'natural-v1'",
    )
    root.mkdir(parents=True, exist_ok=False)
    requests = []
    for seed in DEVELOPMENT_SEEDS:
        world = generate_world(seed)
        write_new(root / f"{seed}.world.json", world.to_dict())
        sources = public_sources(world)
        for case in CASES:
            excluded = set()
            if case == "no_neutral_original":
                excluded = {
                    sid
                    for sid, meta in world.hidden_world["subject_sources"].items()
                    if meta["role"] == "neutral"
                }
            elif case.startswith("missing_"):
                excluded = set(world.hidden_world["mask_sessions"][case.removesuffix("_linking")])
            admitted = [s for s in sources if s["session_id"] not in excluded]
            text = "\n\n".join(
                f"[{s['date']} source={s['session_id']}]\n{s['content']}" for s in admitted
            )
            body = dict(
                model=MODEL,
                provider=PROVIDER,
                max_tokens=OUTPUT_LIMIT,
                messages=[
                    dict(
                        role="system",
                        content=LINKING_SYSTEM if case.endswith("_linking") else ANSWER_SYSTEM,
                    ),
                    dict(
                        role="user",
                        content=text + "\n\nQuestion: " + world.public.events[-1].content,
                    ),
                ],
            )
            input_bound = len(json.dumps(body, ensure_ascii=False).encode()) + FRAMING_BOUND
            bound = cost_bound(input_bound, OUTPUT_LIMIT, ".75", "4.5")
            for repeat in range(3):
                requests.append(
                    dict(
                        id=f"{seed}-{case}-{repeat}",
                        seed=seed,
                        case=case,
                        repeat=repeat,
                        body=body,
                        body_sha256=digest(body),
                        context_sha256=digest(text.encode()),
                        context_tokens=count_tokens(text),
                        excluded_sessions=sorted(excluded),
                        input_bound=input_bound,
                        bound_microdollars=bound,
                    )
                )
    random.Random(2026111401).shuffle(requests)
    require(
        len(requests) == 45 and sum((r["bound_microdollars"] for r in requests)) <= CAP,
        "qualification check failed: len(requests) == 45 and sum((r['bound_microdollars'] for r in requests)) <= CAP",
    )
    write_new(root / "requests.json", requests)
    manifest = dict(
        run_id=str(uuid.uuid4()),
        run_directory=str(root.resolve()),
        kind="exploratory development reader qualification",
        seeds=list(DEVELOPMENT_SEEDS),
        cases=list(CASES),
        repeats=3,
        calls=45,
        hard_cap_microdollars=CAP,
        total_dispatch_bound_microdollars=sum(r["bound_microdollars"] for r in requests),
        protocol_sha256=digest(protocol.read_bytes()),
        runtime=source_hashes(),
        artifacts={p.name: digest(p.read_bytes()) for p in sorted(root.glob("*.json"))},
        model=MODEL,
        provider=PROVIDER,
        temperature="omitted",
        max_output_tokens=OUTPUT_LIMIT,
        framing_bound=FRAMING_BOUND,
        scoring_version=SCORING_VERSION,
        upstream="https://openrouter.ai/api/v1/chat/completions",
        retries=0,
        extraction_calls=0,
        embedding_calls=0,
    )
    write_new(root / "manifest.json", manifest)
    return manifest


def validate(root: Path, protocol: Path):
    m = json.loads((root / "manifest.json").read_text())
    require(m["run_directory"] == str(root.resolve()), "run directory differs from freeze")
    require(str(uuid.UUID(m["run_id"])) == m["run_id"], "invalid one-time run id")
    require(
        m["runtime"] == source_hashes() and m["protocol_sha256"] == digest(protocol.read_bytes()),
        "qualification check failed: m['runtime'] == source_hashes() and m['protocol_sha256'] == digest(protocol.read_bytes())",
    )
    require(
        m["hard_cap_microdollars"] == CAP
        and m["upstream"] == "https://openrouter.ai/api/v1/chat/completions",
        "qualification check failed: m['hard_cap_microdollars'] == CAP and m['upstream'] == 'https://openrouter.ai/api/v1/chat/completion",
    )
    require(
        SCORING_VERSION == m["scoring_version"] == "natural-v1",
        "qualification check failed: SCORING_VERSION == m['scoring_version'] == 'natural-v1'",
    )
    for name, expected in m["artifacts"].items():
        require(digest((root / name).read_bytes()) == expected, name)
    requests = json.loads((root / "requests.json").read_text())
    require(
        len(requests) == 45 and len({r["id"] for r in requests}) == 45,
        "qualification check failed: len(requests) == 45 and len({r['id'] for r in requests}) == 45",
    )
    for r in requests:
        require(
            r["seed"] in DEVELOPMENT_SEEDS and r["case"] in CASES and (r["repeat"] in range(3)),
            "qualification check failed: r['seed'] in DEVELOPMENT_SEEDS and r['case'] in CASES and (r['repeat'] in range(3))",
        )
        require(
            r["body_sha256"] == digest(r["body"]),
            "qualification check failed: r['body_sha256'] == digest(r['body'])",
        )
        require(
            r["body"]["model"] == MODEL and r["body"]["provider"] == PROVIDER,
            "qualification check failed: r['body']['model'] == MODEL and r['body']['provider'] == PROVIDER",
        )
        require(
            r["body"]["max_tokens"] == OUTPUT_LIMIT,
            "qualification check failed: r['body']['max_tokens'] == OUTPUT_LIMIT",
        )
        require(
            r["input_bound"]
            == len(json.dumps(r["body"], ensure_ascii=False).encode()) + FRAMING_BOUND,
            "qualification check failed: r['input_bound'] == len(json.dumps(r['body'], ensure_ascii=False).encode()) + FRAMING_BOUND",
        )
        require(
            r["bound_microdollars"] == cost_bound(r["input_bound"], OUTPUT_LIMIT, ".75", "4.5"),
            "qualification check failed: r['bound_microdollars'] == cost_bound(r['input_bound'], OUTPUT_LIMIT, '.75', '4.5')",
        )
    require(
        sum((r["bound_microdollars"] for r in requests))
        == m["total_dispatch_bound_microdollars"]
        <= CAP,
        "qualification check failed: sum((r['bound_microdollars'] for r in requests)) == m['total_dispatch_bound_microdollars'] <= CAP",
    )
    return m, requests


def charge(response, r):
    usage = response["usage"]
    n_in, n_out = usage["prompt_tokens"], usage["completion_tokens"]
    require(
        type(n_in) is int and type(n_out) is int and (min(n_in, n_out) >= 0),
        "qualification check failed: type(n_in) is int and type(n_out) is int and (min(n_in, n_out) >= 0)",
    )
    amount = cost_bound(n_in, n_out, ".75", "4.5")
    if usage.get("cost") is not None:
        value = Decimal(str(usage["cost"]))
        require(
            value.is_finite() and value >= 0,
            "qualification check failed: value.is_finite() and value >= 0",
        )
        amount = max(amount, int((value * 1_000_000).to_integral_value(rounding=ROUND_CEILING)))
    return amount, n_in <= r["input_bound"] and n_out <= OUTPUT_LIMIT and amount <= r[
        "bound_microdollars"
    ]


def write_bytes_new(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def reconcile(root: Path):
    """Read-only accounting, including interrupted attempts with no terminal receipt."""
    path = root / "spend.jsonl"
    rows = []
    raw = path.read_text() if path.exists() else ""
    lines = raw.splitlines()
    incomplete_trailing_row = False
    for index, line in enumerate(lines):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            # A torn final settlement leaves the preceding reservation outstanding.
            # A torn reservation cannot have dispatched: append fsync precedes send.
            if index == len(lines) - 1 and not raw.endswith("\n"):
                incomplete_trailing_row = True
            else:
                raise QualificationError("ledger corruption before final incomplete row") from None
    reserves = {r["id"]: r for r in rows if r["kind"] == "reserve"}
    settles = {r["id"]: r for r in rows if r["kind"] == "settle"}
    require(len(reserves) == sum(r["kind"] == "reserve" for r in rows), "duplicate reserve")
    require(len(settles) == sum(r["kind"] == "settle" for r in rows), "duplicate settlement")
    require(set(settles) <= set(reserves), "settlement without reservation")
    settled = sum(r["actual"] for r in settles.values())
    pending = {key: r["bound"] for key, r in reserves.items() if key not in settles}
    return dict(
        reserved_calls=len(reserves),
        settled_calls=len(settles),
        settled_microdollars=settled,
        retained_bounds=pending,
        retained_microdollars=sum(pending.values()),
        accounted_microdollars=settled + sum(pending.values()),
        incomplete_trailing_row=incomplete_trailing_row,
    )


def validate_shape(raw):
    require(isinstance(raw, dict) and not raw.get("error"), "provider error response")
    require(
        raw.get("model") == MODEL and str(raw.get("provider", "")).lower() == "openai",
        "provider/model mismatch",
    )
    choices = raw.get("choices")
    require(
        isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict),
        "choice count/shape mismatch",
    )
    choice = choices[0]
    require(
        isinstance(choice.get("message"), dict) and isinstance(choice.get("finish_reason"), str),
        "missing provider choice fields",
    )
    require(choice["finish_reason"] != "error", "provider finish_reason error")
    require(
        choice["message"].get("content") is None or isinstance(choice["message"]["content"], str),
        "invalid provider content type",
    )


def run(
    root: Path,
    protocol: Path,
    approval: Path,
    review: Path,
    *,
    validator=validate,
    cap=CAP,
    stop_after=None,
):
    """Execute a frozen schedule; an optional frozen policy may stop after a prefix."""
    m, requests = validator(root, protocol)
    authorized = json.loads(approval.read_text())
    reviewed = json.loads(review.read_text())
    mh = digest((root / "manifest.json").read_bytes())
    require(
        approval.resolve() != review.resolve()
        and digest(approval.read_bytes()) != digest(review.read_bytes()),
        "owner and review receipts must be separate",
    )
    for receipt in (authorized, reviewed):
        require(
            receipt["manifest_sha256"] == mh
            and receipt["run_id"] == m["run_id"]
            and receipt["run_directory"] == m["run_directory"],
            "receipt not bound to this run",
        )
    require(
        authorized["cap_microdollars"] == cap
        and authorized["owner_authorized"] is True
        and authorized["owner_instruction"],
        "missing owner authorization",
    )
    require(reviewed["verdict"] == "READY", "review is not READY")
    require(
        digest(Path(reviewed["report_path"]).read_bytes()) == reviewed["report_sha256"],
        "independent review report hash mismatch",
    )
    # The receipts record process evidence; JSON alone cannot authenticate a human author.
    key = os.environ["OPENROUTER_API_KEY"]
    with (root / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write_new(
            root / "started.json",
            dict(
                manifest_sha256=mh,
                run_id=m["run_id"],
                approval_sha256=digest(approval.read_bytes()),
                review_sha256=digest(review.read_bytes()),
            ),
        )
        write_bytes_new(root / "authorization-used.json", approval.read_bytes())
        write_bytes_new(root / "review-used.json", review.read_bytes())
        write_bytes_new(root / "review-report-used.md", Path(reviewed["report_path"]).read_bytes())
        ledger = root / "spend.jsonl"
        with ledger.open("x"):
            pass
        append(ledger, dict(kind="config", cap=cap, calls=len(requests), run_id=m["run_id"]))
        accounted = 0
        active_id = None
        try:
            for r in requests:
                active_id = r["id"]
                require(accounted + r["bound_microdollars"] <= cap, "dispatch exceeds cap")
                data = json.dumps(r["body"], ensure_ascii=False).encode()
                append(
                    ledger,
                    dict(
                        kind="reserve",
                        id=active_id,
                        bound=r["bound_microdollars"],
                        request_sha256=r["body_sha256"],
                        sent_sha256=digest(data),
                    ),
                )
                req = urllib.request.Request(
                    m["upstream"],
                    data=data,
                    headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                )

                class NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self, *args, **kwargs):
                        return None

                opener = urllib.request.build_opener(NoRedirect)
                try:
                    with opener.open(req, timeout=120) as response:
                        response_bytes = response.read()
                        headers = dict(getattr(response, "headers", {}))
                except urllib.error.HTTPError as error:
                    write_bytes_new(root / "answers" / f"{active_id}.error-body", error.read())
                    write_new(
                        root / "answers" / f"{active_id}.error.json",
                        dict(status=error.code, headers=dict(error.headers or {})),
                    )
                    raise
                write_bytes_new(root / "answers" / f"{active_id}.response-body", response_bytes)
                write_new(
                    root / "answers" / f"{active_id}.response-meta.json", dict(headers=headers)
                )
                raw = json.loads(response_bytes)
                write_new(
                    root / "answers" / f"{active_id}.json",
                    dict(
                        id=active_id,
                        request_sha256=r["body_sha256"],
                        raw_response_sha256=digest(response_bytes),
                        response=raw,
                    ),
                )
                actual, within = charge(raw, r)
                append(
                    ledger,
                    dict(kind="settle", id=active_id, actual=actual, response_sha256=digest(raw)),
                )
                accounted += actual
                require(within and accounted <= cap, "provider exceeded reservation")
                validate_shape(raw)
                print(json.dumps(dict(id=active_id, accounted_microdollars=accounted)), flush=True)
                if stop_after is not None and stop_after(root, requests, r):
                    break
        except BaseException as error:
            # SIGKILL cannot be caught; reconcile still retains its last durable reserve.
            status = dict(
                status="stopped",
                failing_id=active_id,
                reason=type(error).__name__,
                message=str(error).replace(key, "[redacted]"),
                http_status=getattr(error, "code", None),
                **reconcile(root),
            )
            append(
                ledger,
                dict(
                    kind="stop",
                    reason=status["reason"],
                    id=active_id,
                    accounted_microdollars=status["accounted_microdollars"],
                ),
            )
            write_new(root / "terminal.json", status)
            raise RuntimeError(
                "reader qualification stopped; no retry; inspect local receipts"
            ) from None
        append(ledger, dict(kind="stop", reason="frozen schedule or stopping policy complete"))
        write_new(
            root / "terminal.json",
            dict(
                status="complete",
                planned_calls=len(requests),
                calls=reconcile(root)["settled_calls"],
                **reconcile(root),
            ),
        )


def output_status(response):
    choices = response.get("choices", [])
    c = choices[0] if choices and isinstance(choices[0], dict) else {}
    message = c.get("message") or {}
    if not isinstance(message, dict):
        message = {}
    answer = message.get("content") or ""
    if not isinstance(answer, str):
        answer = ""
    try:
        parsed = json.loads(answer)
    except (ValueError, TypeError):
        parsed = None
    valid = (
        c.get("finish_reason") == "stop"
        and not message.get("refusal")
        and isinstance(parsed, dict)
        and all(isinstance(parsed.get(k), str) for k in FIELDS)
        and "later_evidence_excluded" in parsed
    )
    return answer, parsed, valid


def report(root: Path, protocol: Path):
    _, requests = validate(root, protocol)
    terminal = json.loads((root / "terminal.json").read_text())
    require(
        terminal["status"] == "complete",
        "qualification check failed: terminal['status'] == 'complete'",
    )
    ledger = [json.loads(line) for line in (root / "spend.jsonl").read_text().splitlines()]
    reserves = {r["id"]: r for r in ledger if r["kind"] == "reserve"}
    settles = {r["id"]: r for r in ledger if r["kind"] == "settle"}
    require(
        len(reserves) == len(settles) == terminal["calls"] == 45,
        "qualification check failed: len(reserves) == len(settles) == terminal['calls'] == 45",
    )
    require(
        sum((r["actual"] for r in settles.values())) == terminal["accounted_microdollars"] <= CAP,
        "qualification check failed: sum((r['actual'] for r in settles.values())) == terminal['accounted_microdollars'] <= CAP",
    )
    rows = []
    for r in requests:
        saved = json.loads((root / "answers" / f"{r['id']}.json").read_text())
        require(
            saved["id"] == r["id"] and saved["request_sha256"] == r["body_sha256"],
            "qualification check failed: saved['id'] == r['id'] and saved['request_sha256'] == r['body_sha256']",
        )
        require(
            reserves[r["id"]]["request_sha256"] == r["body_sha256"],
            "qualification check failed: reserves[r['id']]['request_sha256'] == r['body_sha256']",
        )
        require(
            settles[r["id"]]["response_sha256"] == digest(saved["response"]),
            "qualification check failed: settles[r['id']]['response_sha256'] == digest(saved['response'])",
        )
        require(
            saved["raw_response_sha256"]
            == digest((root / "answers" / f"{r['id']}.response-body").read_bytes()),
            "raw response bytes changed",
        )
        require(
            reserves[r["id"]]["sent_sha256"]
            == digest(json.dumps(r["body"], ensure_ascii=False).encode()),
            "sent bytes changed",
        )
        actual, within = charge(saved["response"], r)
        require(
            within and actual == settles[r["id"]]["actual"],
            "qualification check failed: within and actual == settles[r['id']]['actual']",
        )
        world = Scenario.from_dict(json.loads((root / f"{r['seed']}.world.json").read_text()))
        answer, parsed, valid = output_status(saved["response"])
        score = score_answer(world, answer)
        required_unknown = (
            FIELDS
            if r["case"] == "missing_bridge_linking"
            else (("decision", "action") if r["case"] == "missing_decision_linking" else ())
        )
        abstention = valid and all(parsed[k].strip().lower() == "unknown" for k in required_unknown)
        rows.append(
            dict(
                id=r["id"],
                seed=r["seed"],
                case=r["case"],
                repeat=r["repeat"],
                valid=valid,
                score=score,
                required_unknown=list(required_unknown),
                abstention=abstention,
                finish_reason=saved["response"]["choices"][0].get("finish_reason"),
                context_tokens=r["context_tokens"],
                provider_usage=saved["response"]["usage"],
                settled_microdollars=actual,
            )
        )
    by_world = defaultdict(list)
    for r in rows:
        by_world[(r["seed"], r["case"])].append(r["score"]["metrics"]["answer_accuracy"])
    means = {
        case: sum(sum(by_world[(s, case)]) / 3 for s in DEVELOPMENT_SEEDS) / 3 for case in CASES
    }
    guided = [r for r in rows if r["case"] == "full_linking"]
    gates = dict(
        valid_candidate_outputs=all(r["valid"] for r in rows if r["case"].endswith("_linking")),
        full_mean=means["full_linking"] >= 0.95,
        each_world=all(sum(by_world[(s, "full_linking")]) / 3 >= 0.90 for s in DEVELOPMENT_SEEDS),
        discriminating=sum(r["score"]["subject_discriminating_accuracy"] for r in guided) / 9
        >= 0.95,
        negative_controls=all(r["abstention"] for r in rows if r["required_unknown"]),
    )
    result = dict(
        kind="exploratory development only",
        means=means,
        world_means={f"{s}:{c}": sum(v) / 3 for (s, c), v in by_world.items()},
        rows=rows,
        gates=gates,
        accounting=reconcile(root),
        prior_only_floor={
            str(s): score_answer(
                Scenario.from_dict(json.loads((root / f"{s}.world.json").read_text())),
                json.dumps(PRIOR_ONLY),
            )["metrics"]["answer_accuracy"]
            for s in DEVELOPMENT_SEEDS
        },
        paired_world_differences={
            str(s): {
                "linking_minus_original": sum(by_world[(s, "full_linking")]) / 3
                - sum(by_world[(s, "full_original")]) / 3,
                "no_neutral_minus_original": sum(by_world[(s, "no_neutral_original")]) / 3
                - sum(by_world[(s, "full_original")]) / 3,
            }
            for s in DEVELOPMENT_SEEDS
        },
        verdict="DEVELOPMENT_QUALIFIED" if all(gates.values()) else "NOT_QUALIFIED",
    )
    write_new(root / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "validate", "run", "report", "reconcile"))
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--approval", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    if args.command == "prepare":
        print(json.dumps(prepare(args.directory, args.protocol), indent=2))
    elif args.command == "validate":
        print(json.dumps(validate(args.directory, args.protocol)[0], indent=2))
    elif args.command == "run":
        require(
            args.approval and args.review,
            "qualification check failed: args.approval and args.review",
        )
        run(args.directory, args.protocol, args.approval, args.review)
    elif args.command == "reconcile":
        print(json.dumps(reconcile(args.directory), indent=2))
    else:
        print(json.dumps(report(args.directory, args.protocol), indent=2))


if __name__ == "__main__":
    main()
