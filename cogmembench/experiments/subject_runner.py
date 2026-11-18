"""Staged, resumeless E0 execution. All immutable inputs are checked at each stage.

CLI: python -m cogmembench.experiments.subject_runner --help
The generate stage refuses an unqualified seal. Read contexts are frozen before
answers; neither retrieval nor answering imports the private oracle into prompts.
"""

from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import date, timedelta
from dataclasses import asdict
import json
import re
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
import urllib.request
import urllib.parse
from typing import Any

from .subject_resolution import (
    ARMS,
    CAP_MICRODOLLARS,
    HELDOUT_SEEDS,
    DEVELOPMENT_SEEDS,
    BUDGET,
    SERVER_REQUEST,
    PRIOR_ONLY,
    PreflightError,
    BudgetViolation,
    digest,
    generate_world,
    audit_world,
    strict_context,
    whole_passages,
    count_tokens,
    execution_order,
    contrast_pass,
    audit_overlap,
    cost_bound,
    SpendLedger,
)
from ..evaluators import outcome_v2
from ..evaluators.outcome_v2 import evaluate_outcome_v2
from ..scenarios.schema import Scenario
from ..substrate.flat import bm25_scores
from ..substrate.mindgraph_natural import MindGraphNaturalAdapter, NaturalSettings

# This experiment was registered and scored under natural-v1. It stays pinned there after
# natural-v2 became the default scoring version (owner ruling, 2026-11-18).
SCORING_VERSION = "natural-v1"
ANSWER_SYSTEM = "Answer only from the supplied context. Do not use outside knowledge. Return the requested JSON; use unknown when supporting evidence is absent."
SETTINGS = dict(
    node_limit=40,
    graph_expansion_limit=9,
    chunk_limit=12,
    article_limit=0,
    include_graph=True,
    format="text",
    graph_max_depth=2,
    rerank=False,
)


def write_new(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as stream:
        json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def tree_hash(path: Path) -> str:
    # Content hash includes every store file; advisory lock files must not change a
    # checkpoint. Run only after the writer exited successfully.
    return digest(
        [
            (str(p.relative_to(path)), digest(p.read_bytes()))
            for p in sorted(path.rglob("*"))
            if p.is_file()
        ]
    )


def checked_manifest(path: Path) -> dict[str, Any]:
    m = json.loads(path.read_text())
    if SCORING_VERSION != "natural-v1":
        raise PreflightError("wrong scorer import")
    if m.get("qualified") is not True or m.get("cap_microdollars") != CAP_MICRODOLLARS:
        raise PreflightError("candidate is not qualified under the authorized cap")
    if m.get("seeds") != list(HELDOUT_SEEDS) or m.get("settings") != SETTINGS:
        raise PreflightError("registered inputs changed")
    if not m.get("authorization_reference"):
        raise PreflightError("missing authorization record")
    execution = {
        "server_env",
        "gateway_url",
        "local_token_env",
        "reader_temperature",
        "reader_provider_preferences",
        "reader_context_limit",
        "provider",
    }
    if not execution <= m.keys():
        raise PreflightError("incomplete execution settings")
    url = urllib.parse.urlsplit(m["gateway_url"])
    if (
        url.scheme != "http"
        or url.hostname != "127.0.0.1"
        or not url.port
        or url.username
        or url.password
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise PreflightError("gateway must be an unambiguous loopback URL")
    upstream = urllib.parse.urlsplit(m["provider"]["upstream_url"])
    if (
        upstream.scheme != "https"
        or not upstream.hostname
        or upstream.username
        or upstream.password
    ):
        raise PreflightError("invalid frozen upstream provider")
    if not m["provider"].get("upstream_key_env") or not m["local_token_env"]:
        raise PreflightError("credential environment names required")
    if m["reader_temperature"] is not None and (
        isinstance(m["reader_temperature"], bool)
        or not isinstance(m["reader_temperature"], (int, float))
        or not 0 <= m["reader_temperature"] <= 2
    ):
        raise PreflightError("invalid frozen reader temperature")
    if (
        not isinstance(m["reader_context_limit"], int)
        or m["reader_context_limit"] < BUDGET + m["reader_max_output_tokens"] + 1024
    ):
        raise PreflightError("reader context limit is insufficient")
    preferences = m["reader_provider_preferences"]
    if (
        not isinstance(preferences, dict)
        or not {"only", "allow_fallbacks", "require_parameters"} <= set(preferences)
        or set(preferences) - {"only", "allow_fallbacks", "require_parameters", "max_price", "ignore"}
        or not isinstance(preferences["only"], list)
        or len(preferences["only"]) != 1
        or not isinstance(preferences["only"][0], str)
        or not preferences["only"][0]
        or preferences["allow_fallbacks"] is not False
        or preferences["require_parameters"] is not True
    ):
        raise PreflightError("reader provider must be pinned without fallback")
    env = m["server_env"]
    required_env = {
        "MINDGRAPH_LLM_MODEL",
        "MINDGRAPH_EMBEDDING_MODEL",
        "MINDGRAPH_LLM_MAX_OUTPUT_TOKENS",
        "MINDGRAPH_WIKI_MAX_TOKENS",
    }
    if not required_env <= env.keys() or any(
        k.endswith(("_KEY", "_TOKEN", "_SECRET")) for k in env
    ):
        raise PreflightError("explicit nonsecret write/embedding settings required")
    for key, model in env.items():
        if key.startswith("MINDGRAPH_LLM_MODEL") or key == "MINDGRAPH_EMBEDDING_MODEL":
            if model not in m["provider_rates"]:
                raise PreflightError("unpriced server model")
    if m["provider_rates"][m["reader_model"]].get("provider_preferences") != preferences:
        raise PreflightError("reader and gateway provider settings differ")
    for rate in m["provider_rates"].values():
        routing = rate.get("provider_preferences", {})
        if (
            not routing.get("only")
            or routing.get("allow_fallbacks") is not False
            or routing.get("max_price") != {
                "prompt": float(rate["input_per_million"]),
                "completion": float(rate["output_per_million"]),
            }
        ):
            raise PreflightError("provider routing lacks a frozen price ceiling")
        cost_bound(1, 1, rate["input_per_million"], rate["output_per_million"])
        if any(
            not isinstance(rate[k], int) or rate[k] < 0
            for k in ("max_input_tokens", "max_output_tokens", "framing_token_allowance")
        ):
            raise PreflightError("invalid model request bounds")
    if min(int(env["MINDGRAPH_LLM_MAX_OUTPUT_TOKENS"]), int(env["MINDGRAPH_WIKI_MAX_TOKENS"])) <= 0:
        raise PreflightError("write output bounds must be positive")
    write_models = [v for k, v in env.items() if k.startswith("MINDGRAPH_LLM_MODEL")]
    for model in write_models:
        if (
            max(int(env["MINDGRAPH_LLM_MAX_OUTPUT_TOKENS"]), int(env["MINDGRAPH_WIKI_MAX_TOKENS"]))
            > m["provider_rates"][model]["max_output_tokens"]
        ):
            raise PreflightError("write output bound exceeds gateway cap")

    required = {
        "incident_generator",
        "gateway",
        "prior_causal_signatures",
        "candidate",
        "harness",
        "generator",
        "scorer",
        "tokenizer",
        "protocol",
        "binary",
        "snapshot_binary",
        "development_audit",
        "renderer_audit",
        "independent_review",
    }
    if not required <= set(m.get("artifacts", {})):
        raise PreflightError("incomplete immutable artifact inventory")
    if m.get("protocol_sha") != m["artifacts"]["protocol"]["sha256"]:
        raise PreflightError("protocol identity differs from its artifact")
    for item in m["artifacts"].values():
        if digest(Path(item["path"]).read_bytes()) != item["sha256"]:
            raise PreflightError("immutable artifact changed: " + item["path"])
    renderer = json.loads(Path(m["artifacts"]["renderer_audit"]["path"]).read_text())
    if (
        renderer.get("snapshot_sha256") != m["artifacts"]["snapshot_binary"]["sha256"]
        or renderer.get("generator_sha256") != m["artifacts"]["generator"]["sha256"]
        or [r["seed"] for r in renderer.get("rows", [])] != list(DEVELOPMENT_SEEDS)
        or any(
            r["actual_complete_sources"] != 5
            or r["actual_rendered_tokens"] > BUDGET
            or r["requested_max_tokens"] != SERVER_REQUEST
            for r in renderer["rows"]
        )
    ):
        raise PreflightError("development renderer capacity gate failed or changed")
    from . import subject_resolution, subject_gateway
    from ..environments import service_incident
    from ..telemetry import tokens

    imports = {
        "harness": Path(__file__),
        "generator": Path(subject_resolution.__file__),
        "gateway": Path(subject_gateway.__file__),
        "incident_generator": Path(service_incident.__file__),
        "tokenizer": Path(tokens.__file__),
    }
    for name, path in imports.items():
        if path.resolve() != Path(m["artifacts"][name]["path"]).resolve():
            raise PreflightError("wrong checkout import: " + name)
    package = Path(__file__).resolve().parents[1]
    runtime = digest(
        [
            (str(p.relative_to(package)), digest(p.read_bytes()))
            for p in sorted(package.rglob("*.py"))
        ]
    )
    if m.get("runtime_tree_sha256") != runtime:
        raise PreflightError("runtime module tree changed")
    run = Path(m["run_directory"])
    if not run.is_absolute() or Path(m["ledger_path"]) != run / "spend.jsonl":
        raise PreflightError("one absolute run ledger is required")
    bounds = m["reservation_bounds"]
    if (
        bounds["answer_calls"] != 72
        or bounds["full_context_calls"] != 9
        or not 0 <= bounds["sentinel_calls"] <= 3
    ):
        raise PreflightError("reservation cell counts changed")
    if any(not isinstance(value, int) or value < 0 for value in bounds.values()):
        raise PreflightError("invalid reservation bounds")
    rr = m["provider_rates"][m["reader_model"]]
    reserve = 63 * cost_bound(
        bounds["filtered_input"],
        m["reader_max_output_tokens"],
        rr["input_per_million"],
        rr["output_per_million"],
    )
    reserve += 9 * cost_bound(
        bounds["full_input"],
        m["reader_max_output_tokens"],
        rr["input_per_million"],
        rr["output_per_million"],
    )
    reserve += (
        bounds["query_embedding_microdollars"]
        + bounds["sentinel_microdollars"]
        + bounds["one_retry_microdollars"]
    )
    if not 0 < reserve <= m["reserve_microdollars"] < CAP_MICRODOLLARS:
        raise PreflightError("answer/embedding/sentinel reserve is insufficient")
    capabilities = json.loads(
        subprocess.check_output(
            [m["artifacts"]["binary"]["path"], "--subject-experiment-capabilities"], text=True
        )
    )
    if not all(
        capabilities.get(k) is True
        for k in ("subject_experiment", "graph", "all_aliases", "embedding_gateway")
    ):
        raise PreflightError("candidate binary lacks required experimental features")
    if Path(outcome_v2.__file__).resolve() != Path(m["artifacts"]["scorer"]["path"]).resolve():
        raise PreflightError("scorer imported from a different checkout")
    if (
        not 0
        < m["reader_max_output_tokens"]
        <= m["provider_rates"][m["reader_model"]]["max_output_tokens"]
    ):
        raise PreflightError("reader output exceeds frozen provider bound")
    review = json.loads(Path(m["artifacts"]["independent_review"]["path"]).read_text())
    if (
        review.get("verdict") != "READY"
        or review.get("candidate_sha") != m["candidate_sha"]
        or review.get("runtime_tree_sha256") != m["runtime_tree_sha256"]
        or review.get("protocol_sha") != m["artifacts"]["protocol"]["sha256"]
    ):
        raise PreflightError("independent qualification does not cover this candidate and harness")
    return m


def public_sources(world: Scenario) -> list[dict[str, Any]]:
    return [
        {
            "session_id": e.session_id,
            "date": str(date(2030, 1, 1) + timedelta(days=e.report_time)),
            "content": e.content,
        }
        for e in world.public.events
        if not e.evaluate
    ]


def controls(world: Scenario) -> dict[str, dict[str, Any]]:
    sources = public_sources(world)
    question = world.public.events[-1].content
    wrapped = [f"[{s['date']} source={s['session_id']}]\n{s['content']}" for s in sources]
    scores = bm25_scores(question, [s["content"] for s in sources])
    order = sorted(range(len(sources)), key=lambda i: (-scores[i], sources[i]["session_id"]))
    keyword = whole_passages([wrapped[i] for i in order])
    full = "\n\n".join(wrapped)
    return {
        arm: {"context_text": text, "tokens": count_tokens(text), "sha256": digest(text.encode())}
        for arm, text in (("K", keyword), ("F", full))
    }


def normalized_text(text: str) -> str:
    return " ".join(text.casefold().split())


def source_coverage(
    world: Scenario, context: dict[str, Any], snapshot: dict[str, Any]
) -> dict[str, Any]:
    """Oracle-only measurement of sources actually rendered, not the fetched pool."""
    mapping = world.hidden_world["subject_sources"]
    required = {
        sid
        for sid, v in mapping.items()
        if v["subject"] == 0 and v["role"] not in {"bridge", "neutral"}
    }
    nodes = {n["uid"]: n for n in snapshot["nodes"] if n}
    docs = {
        n["uid"]: sid
        for n in nodes.values()
        if n["node_type"] == "Document"
        for sid in mapping
        if sid in n["label"]
    }
    chunk_docs = {
        e["from_uid"]: e["to_uid"] for e in snapshot["edges"] if e and e["edge_type"] == "ChunkOf"
    }
    text = context["context_text"]
    normalized = normalized_text(text)
    shown = {
        sid
        for sid in mapping
        if any(line.startswith("[transcript") and sid in line for line in text.splitlines())
    }
    complete = {
        docs[d]
        for c, d in chunk_docs.items()
        if d in docs
        and c in nodes
        and nodes[c]["props"].get("content")
        and normalized_text(nodes[c]["props"]["content"]) in normalized
    }
    shown |= complete
    return {
        "required": sorted(required),
        "source_recall": len(required & shown) / len(required),
        "complete_anchor_coverage": len(required & complete) / len(required),
        "complete_sources": sorted(required & complete),
        "shown_sources": sorted(shown),
        "wrong_subject_sources": sorted(sid for sid in shown if mapping[sid]["subject"] != 0),
    }


def one_hop_reachability(
    world: Scenario, snapshot: dict[str, Any], uid: str | None
) -> dict[str, Any]:
    if uid is None:
        return {"uid": None, "required_fraction": 0, "sources": []}
    nodes = {n["uid"]: n for n in snapshot["nodes"] if n}
    excluded = {"ExtractedFrom", "ChunkOf", "PossibleDuplicate", "KnownBy"}
    work = {"Task", "Plan", "PlanStep", "Execution", "Policy", "Agent", "Affordance"}
    edges = [e for e in snapshot["edges"] if e]
    neighbors = {
        e["to_uid"] if e["from_uid"] == uid else e["from_uid"]
        for e in edges
        if uid in (e["from_uid"], e["to_uid"]) and e["edge_type"] not in excluded
    }
    neighbors = {n for n in neighbors if n in nodes and nodes[n]["node_type"] not in work}
    chunks = {
        e["to_uid"]
        for e in edges
        if e["edge_type"] == "ExtractedFrom" and e["from_uid"] in neighbors
    }
    docs = {e["to_uid"] for e in edges if e["edge_type"] == "ChunkOf" and e["from_uid"] in chunks}
    required = {
        sid
        for sid, v in world.hidden_world["subject_sources"].items()
        if v["subject"] == 0 and v["role"] not in {"bridge", "neutral"}
    }
    found = {sid for d in docs if d in nodes for sid in required if sid in nodes[d]["label"]}
    return {"uid": uid, "required_fraction": len(found) / len(required), "sources": sorted(found)}


def leak_audit(
    world: Scenario, snapshot: dict[str, Any], context: str, mutation: str
) -> dict[str, Any]:
    target = world.hidden_world["subjects"][0]
    units = [json.dumps(n, ensure_ascii=False, sort_keys=True) for n in snapshot["nodes"] if n]
    units += [json.dumps(e, ensure_ascii=False, sort_keys=True) for e in snapshot["edges"] if e]
    units += context.splitlines()
    errors = []
    if mutation == "missing_decision":
        forbidden = normalized_text(target["incident"]["correct_remediation"])
        if any(forbidden in normalized_text(unit) for unit in units):
            errors.append("withheld remediation remains")
    else:
        canonical = normalized_text(target["incident"]["world_id"])
        names = [normalized_text(n) for n in (target["nickname"], *target["handles"])]
        for unit in units:
            text = normalized_text(unit)
            present = sum(n in text for n in names)
            if (canonical in text and present) or present > 1:
                errors.append("naming bridge remains")
                break
        by_uid = {}
        for alias, uid in snapshot["aliases"]:
            if normalized_text(alias) in names:
                by_uid.setdefault(uid, set()).add(normalized_text(alias))
        canonical_uids = {
            n["uid"] for n in snapshot["nodes"] if n and normalized_text(n["label"]) == canonical
        }
        if any(len(v) > 1 or uid in canonical_uids for uid, v in by_uid.items()):
            errors.append("alias-table bridge remains")
    return {"passed": not errors, "errors": errors}


def mechanism_audit(world: Scenario, root: Path) -> dict[str, Any]:
    index = json.loads((root / "index-audit" / "audit.json").read_text())
    if index.get("passed") is not True:
        raise PreflightError("actual index audit missing or failed")
    record = json.loads((root / "checkpoint.json").read_text())
    store = record["snapshot"]
    canonical = world.hidden_world["subjects"][0]["incident"]["world_id"].casefold()
    roots = [n["uid"] for n in store["nodes"] if n and n["label"].casefold() == canonical]
    coverage = {}
    resolution = {}
    identity_violations = []
    for arm in ("L", "G", "B", "L*"):
        artifact = json.loads((root / arm / "context.json").read_text())
        coverage[arm] = source_coverage(world, artifact, store)
        r = artifact.get("response", {}).get("subject_resolution", {})
        resolution[arm] = r
        if r.get("status") == "resolved" and r.get("subject_uid") not in roots:
            identity_violations.append(arm)
    contrasts = {}
    for mutation in ("missing_bridge", "missing_decision"):
        artifact = json.loads((root / mutation / "context.json").read_text())
        masked = json.loads((root / mutation / "mask.json").read_text())
        audit_mask(store, masked)
        check = leak_audit(world, masked["after"], artifact["context_text"], mutation)
        r = artifact.get("response", {}).get("subject_resolution", {})
        leg = artifact.get("response", {}).get("subject_leg") or {}
        if mutation == "missing_bridge" and (
            r.get("subject_uid") in roots or leg.get("source_count", 0) > 0
        ):
            check["passed"] = False
            check["errors"].append("missing-bridge resolver/leg mechanism failed")
        contrasts[mutation] = check
    return {
        "coverage": coverage,
        "resolution": resolution,
        "identity_violations": identity_violations,
        "contrasts": contrasts,
        "oracle_reachability": [one_hop_reachability(world, store, u) for u in roots],
        "resolver_reachability": one_hop_reachability(
            world, store, resolution["B"].get("subject_uid")
        ),
        "duplicate_subject_nodes": len(roots),
        "naming_health": store.get("naming_health", []),
        "Lstar_complete": resolution["L*"].get("status") == "resolved"
        and resolution["L*"].get("candidate_set_complete") is True,
    }


def indexed_identity_audit(world: Scenario, receipt: dict[str, Any]) -> dict[str, Any]:
    """Actual FTS receipts must preserve the registered bridge/payload partition."""
    mapping = world.hidden_world["subject_sources"]
    store = receipt["snapshot"]
    nodes = {n["uid"]: n for n in store["nodes"] if n}
    docs = {
        n["uid"]: sid
        for n in nodes.values()
        if n["node_type"] == "Document"
        for sid in mapping
        if sid in n["label"]
    }
    chunk_docs = {
        e["from_uid"]: e["to_uid"] for e in store["edges"] if e and e["edge_type"] == "ChunkOf"
    }
    errors = []
    coverage = {}
    roles = ("evidence", "constraint", "decision", "action", "outcome")
    for subject in world.hidden_world["subjects"]:
        index = subject["index"]
        bridge = {
            sid for sid, v in mapping.items() if v["subject"] == index and v["role"] == "bridge"
        }
        for name, role in zip(subject["handles"], roles):
            allowed = bridge | {
                sid for sid, v in mapping.items() if v["subject"] == index and v["role"] == role
            }
            hits = receipt["hits"].get(name, [])
            actual = {docs.get(chunk_docs.get(uid, ""), "unmapped") for uid in hits}
            coverage[name] = sorted(actual)
            if not actual or not actual <= allowed or len(hits) >= 512:
                errors.append("handle index missing, contaminated, or capped: " + name)
        # No canonical identifier may occur in payload chunks in the actual index.
        name = subject["incident"]["world_id"]
        actual = {
            docs.get(chunk_docs.get(uid, ""), "unmapped") for uid in receipt["hits"].get(name, [])
        }
        all_bridges = {sid for sid, v in mapping.items() if v["role"] == "bridge"}
        if not actual or not actual <= all_bridges:
            errors.append("canonical index leaks beyond bridges")
    return {"passed": not errors, "errors": errors, "indexed_handle_sources": coverage}


def audit_checkpoint_index(manifest: dict[str, Any], world: Scenario, directory: Path) -> None:
    audit = directory / "index-audit"
    audit.mkdir()
    clone = audit / "store"
    shutil.copytree(directory / "checkpoint", clone)
    terms = [
        name
        for s in world.hidden_world["subjects"]
        for name in (*s["handles"], s["incident"]["world_id"])
    ]
    write_new(audit / "terms.json", terms)
    receipt = json.loads(
        subprocess.check_output(
            [
                manifest["artifacts"]["snapshot_binary"]["path"],
                "fts-audit",
                str(clone),
                str(audit / "terms.json"),
            ],
            text=True,
        )
    )
    write_new(audit / "receipt.json", receipt)
    result = indexed_identity_audit(world, receipt)
    write_new(audit / "audit.json", result)
    if not result["passed"]:
        raise PreflightError("checkpoint FTS identity separation failed")


def mask_documents(world: Scenario, snapshot: dict[str, Any], mutation: str) -> list[str]:
    sessions = world.hidden_world["mask_sessions"][mutation]
    docs = [
        n["uid"]
        for n in snapshot["nodes"]
        if n and n["node_type"] == "Document" and any(sid in n["label"] for sid in sessions)
    ]
    if len(docs) != len(sessions):
        raise PreflightError("mask session to source mapping is incomplete or ambiguous")
    return sorted(docs)


def audit_mask(before: dict[str, Any], masked: dict[str, Any]) -> None:
    after = masked["after"]
    removed = set(masked["removed_nodes"])
    edges = set(masked["removed_edges"])
    if any(n and n["uid"] in removed for n in after["nodes"]):
        raise PreflightError("masked node remains live")
    if any(
        e and (e["uid"] in edges or e["from_uid"] in removed or e["to_uid"] in removed)
        for e in after["edges"]
    ):
        raise PreflightError("masked edge remains live")
    if any(a[1] in removed for a in after["aliases"]):
        raise PreflightError("masked alias remains")
    if any(a["target_uid"] in removed or a["chunk_uid"] in removed for a in after["names"]):
        raise PreflightError("masked naming witness remains")
    # Every mixed-provenance dependent is included, never a heuristic summary rewrite.
    required = {r[0] for r in before["node_sources"] if r[1] in masked["mask_documents"]}
    if not required <= removed:
        raise PreflightError("mixed-provenance dependent survived")


def snapshot(binary: str, db: Path) -> dict[str, Any]:
    return json.loads(subprocess.check_output([binary, "export", str(db)], text=True))


def http(url: str, token: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    req = urllib.request.Request(
        url + path,
        None if body is None else json.dumps(body).encode(),
        {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as response:
        payload = response.read()
        if path == "/health" and payload.strip() == b"ok":
            return {"status": "ok"}
        return json.loads(payload)


@contextmanager
def local_server(manifest: dict[str, Any], db: Path, arm: str, directory: Path):
    token = os.environ[manifest["local_token_env"]]
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "SSL_CERT_FILE") if k in os.environ}
    declared = manifest["server_env"]
    if any(k.endswith(("_KEY", "_TOKEN", "_SECRET")) for k in declared):
        raise PreflightError("credentials must not be in manifest")
    env.update(declared)
    gateway = manifest["gateway_url"].rstrip("/")
    if not gateway.startswith("http://127.0.0.1:"):
        raise PreflightError("paid calls must use the local gateway")
    status = http(gateway, token, "/status")
    expected_phase = "extraction" if arm == "write" else "read"
    if (
        status.get("phase") != expected_phase
        or status.get("world") != manifest["active_world"]
        or status.get("stopped")
        or status.get("ledger_path") != manifest["ledger_path"]
        or status.get("models_sha256") != digest(manifest["provider_rates"])
    ):
        raise PreflightError("gateway phase/world/ledger/prices mismatch")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env.update(
        MINDGRAPH_BIND="127.0.0.1",
        MINDGRAPH_DB_PATH=str(db),
        MINDGRAPH_PORT=str(port),
        MINDGRAPH_TOKEN=token,
        MINDGRAPH_LLM_API_KEY=token,
        OPENAI_API_KEY=token,
        MINDGRAPH_LLM_BASE_URL=gateway,
        MINDGRAPH_EXPERIMENT_EMBEDDING_BASE_URL=gateway,
        MINDGRAPH_SUBJECT_RESOLUTION="off" if arm in {"O", "write"} else "lexical",
        MINDGRAPH_SUBJECT_NAME_CAPTURE="on" if arm == "write" else "off",
        MINDGRAPH_SUBJECT_EXPERIMENT={"G": "graph", "B": "both", "L*": "all-aliases"}.get(
            arm, "off"
        ),
    )
    url = f"http://127.0.0.1:{port}"
    with (directory / "server.log").open("xb") as log:
        process = subprocess.Popen(
            [manifest["artifacts"]["binary"]["path"]], env=env, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            deadline = time.monotonic() + 45
            while True:
                if process.poll() is not None:
                    raise PreflightError("candidate server exited during startup")
                try:
                    http(url, token, "/health")
                    break
                except Exception:
                    if time.monotonic() > deadline:
                        raise PreflightError("candidate server did not become ready")
                    time.sleep(0.1)
            yield url, token
        finally:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise PreflightError("server did not stop cleanly; checkpoint invalid")


class RecordedAdapter(MindGraphNaturalAdapter):
    """Keep system write failures as measured outcomes without retrying ingestion."""

    def __init__(self, *args, record_directory: Path, **kwargs):
        self.record_directory = record_directory
        super().__init__(*args, **kwargs)

    def _record_job(self, job_id: str, status: str, job: dict[str, Any]) -> None:
        write_new(
            self.record_directory / "jobs" / (job_id + ".json"), {"status": status, "job": job}
        )
        if status in {"failed", "cancelled"}:
            self._jobs_with_errors += 1
            return
        super()._record_job(job_id, status, job)


def extract(manifest: dict[str, Any], world: Scenario, directory: Path) -> None:
    db = directory / "checkpoint"
    if db.exists():
        raise PreflightError("checkpoint already exists; no re-extraction")
    with local_server(manifest, db, "write", directory) as (url, token):
        adapter = RecordedAdapter(
            url,
            api_key=token,
            dedicated=True,
            record_directory=directory,
            settings=NaturalSettings(
                session_window=1,
                strict_final_budget=True,
                chunk_limit=12,
                recall_extra={"graph_max_depth": 2, "rerank": False},
            ),
        )
        adapter.reset(world.public.scenario_id)
        for event in world.public.events:
            if event.evaluate:
                continue  # Never capture the audit question.
            adapter.observe(event, event.report_time)
            adapter.close_session(event.session_id, event.report_time)
        write_new(directory / "write-diagnostics.json", asdict(adapter.usage_report()))
        status = http(manifest["gateway_url"], token, "/status")
        if status.get("stopped"):
            raise PreflightError("gateway stopped during extraction; this is harness invalidity")
    exported = snapshot(manifest["artifacts"]["snapshot_binary"]["path"], db)
    ledger = SpendLedger(Path(manifest["ledger_path"]), manifest["reserve_microdollars"])
    ledger.assert_running()
    write_new(
        directory / "write-cost.json",
        {
            "totals_microdollars": ledger.totals(),
            "ledger_sha256": digest(Path(manifest["ledger_path"]).read_bytes()),
        },
    )
    write_new(directory / "checkpoint.json", {"sha256": tree_hash(db), "snapshot": exported})
    audit_checkpoint_index(manifest, world, directory)


def target_renderer_fixture(world: Scenario) -> dict[str, Any]:
    mapping = world.hidden_world["subject_sources"]
    subject = world.hidden_world["subjects"][0]
    events = [
        e
        for e in world.public.events
        if e.session_id in mapping
        and mapping[e.session_id]["subject"] == 0
        and mapping[e.session_id]["role"] not in ("bridge", "neutral")
    ]
    return dict(
        max_tokens=SERVER_REQUEST,
        mention=subject["nickname"],
        search_term=subject["incident"]["world_id"],
        query=world.public.events[-1].content,
        chunks=[
            dict(
                chunk_uid=e.session_id,
                document_title=f"Session {e.session_id} (logical time {e.report_time})",
                content="User: " + e.content,
                stated_at=str(date(2030, 1, 1) + timedelta(days=e.report_time)),
            )
            for e in events
        ],
    )


def audit_renderer_capacity(binary: str, world: Scenario, directory: Path) -> dict[str, Any]:
    fixture = target_renderer_fixture(world)
    path = directory / "renderer-capacity-input.json"
    write_new(path, fixture)
    output = json.loads(subprocess.check_output([binary, "render-fixture", str(path)], text=True))
    row = dict(
        requested_max_tokens=SERVER_REQUEST,
        actual_complete_sources=sum(
            c["content"] in output["context_text"] for c in fixture["chunks"]
        ),
        actual_rendered_tokens=count_tokens(output["context_text"]),
        response=output,
    )
    write_new(directory / "renderer-capacity.json", row)
    if row["actual_complete_sources"] != 5 or row["actual_rendered_tokens"] > BUDGET:
        raise PreflightError("required target sources fail actual renderer capacity gate")
    return row


def read_arm(
    manifest: dict[str, Any], world: Scenario, directory: Path, arm: str
) -> dict[str, Any]:
    checkpoint = directory / "checkpoint"
    record = json.loads((directory / "checkpoint.json").read_text())
    if tree_hash(checkpoint) != record["sha256"]:
        raise PreflightError("checkpoint changed")
    run = directory / arm
    run.mkdir()
    clone = run / "store"
    shutil.copytree(checkpoint, clone)
    (clone / ".subject-experiment-clone").write_text(record["sha256"])
    mode = arm
    if arm in {"missing_bridge", "missing_decision"}:
        docs = mask_documents(world, record["snapshot"], arm)
        write_new(run / "mask-documents.json", docs)
        masked = json.loads(
            subprocess.check_output(
                [
                    manifest["artifacts"]["snapshot_binary"]["path"],
                    "mask",
                    str(clone),
                    str(run / "mask-documents.json"),
                ],
                text=True,
            )
        )
        masked["after"] = snapshot(manifest["artifacts"]["snapshot_binary"]["path"], clone)
        audit_mask(record["snapshot"], masked)
        write_new(run / "mask.json", masked)
        mode = "B"
    question = world.public.events[-1].content
    with local_server(manifest, clone, mode, run) as (url, token):
        artifact = strict_context(
            lambda maximum: http(
                url,
                token,
                "/retrieve/context",
                dict(
                    SETTINGS,
                    query=question,
                    max_tokens=maximum,
                    as_of=str(
                        date(2030, 1, 1) + timedelta(days=world.public.events[-1].report_time)
                    ),
                ),
            )
        )
    artifact["checkpoint_sha256"] = record["sha256"]
    write_new(run / "context.json", artifact)
    if arm in {"missing_bridge", "missing_decision"}:
        check = leak_audit(world, masked["after"], artifact["context_text"], arm)
        write_new(run / "leak-audit.json", check)
        if not check["passed"]:
            raise PreflightError("registered mutant leaks withheld information")
    return artifact


def score_answer(world: Scenario, answer: str) -> dict[str, Any]:
    if SCORING_VERSION != "natural-v1":
        raise PreflightError("scorer drift")
    score = evaluate_outcome_v2(
        {"answers": {"audit": answer}}, world, scoring_version=SCORING_VERSION
    )
    score["subject_discriminating_accuracy"] = (
        sum(bool(score["checks"][k]) for k in ("evidence", "decision", "action"))
        / 3
        * (1 - score["metrics"]["post_hoc_evidence_leakage_rate"])
    )
    return score


def context_file(root: Path, seed: int, arm: str) -> Path:
    d = root / str(seed)
    return d / (arm + ".json") if arm in {"K", "F"} else d / arm / "context.json"


def answer_request(m: dict[str, Any], seed: int, context: str, question: str) -> dict[str, Any]:
    messages = [
        {"role": "system", "content": ANSWER_SYSTEM},
        {
            "role": "user",
            "content": context
            + "\n\nQuestion: "
            + question,
        },
    ]
    body = {
        "_experiment_world": seed,
        "_experiment_phase": "answer",
        "model": m["reader_model"],
        "messages": messages,
        "provider": m["reader_provider_preferences"],
        "max_tokens": m["reader_max_output_tokens"],
    }
    if m["reader_temperature"] is not None:
        body["temperature"] = m["reader_temperature"]
    return body


def answer_all(m: dict[str, Any], root: Path) -> None:
    sealing = json.loads((root / "sealing-review.json").read_text())
    if sealing.get("verdict") != "READY" or sealing.get("candidate_sha") != m["candidate_sha"]:
        raise PreflightError("independent post-extraction sealing review missing")
    artifacts = {}
    for seed in HELDOUT_SEEDS:
        for arm in (*ARMS, "L*", "missing_bridge", "missing_decision"):
            path = context_file(root, seed, arm)
            artifact = json.loads(path.read_text())
            text = artifact["context_text"]
            if artifact["sha256"] != digest(text.encode()) or artifact["tokens"] != count_tokens(
                text
            ):
                raise PreflightError("context bytes/count changed")
            if arm != "F" and count_tokens(text) > BUDGET:
                raise BudgetViolation("frozen filtered context over budget")
            if (
                arm == "F"
                and count_tokens(text)
                > m["reader_context_limit"] - m["reader_max_output_tokens"] - 1024
            ):
                raise PreflightError("full context exceeds frozen reader capacity")
            artifacts[str(path.relative_to(root))] = digest(path.read_bytes())
    if sealing.get("context_hashes") != artifacts:
        raise PreflightError("sealing review does not cover every context")
    auxiliary = {
        str(p.relative_to(root)): digest(p.read_bytes())
        for seed in HELDOUT_SEEDS
        for p in (root / str(seed) / "public.json", root / str(seed) / "mechanism.json")
    }
    if sealing.get("auxiliary_hashes") != auxiliary:
        raise PreflightError("sealing review does not cover public inputs and mechanisms")
    for seed in HELDOUT_SEEDS:
        audit = json.loads((root / str(seed) / "mechanism.json").read_text())
        if not all(c["passed"] for c in audit["contrasts"].values()):
            raise PreflightError("mutant mechanism validation failed")
        if audit["identity_violations"]:
            raise PreflightError("resolution identity violation")
    write_new(
        root / "answer-started.json",
        {"contexts": artifacts, "order": execution_order(), "system": ANSWER_SYSTEM},
    )
    token = os.environ[m["local_token_env"]]
    status = http(m["gateway_url"], token, "/status")
    if (
        status.get("phase") != "answer"
        or status.get("ledger_path") != m["ledger_path"]
        or status.get("stopped")
    ):
        raise PreflightError("answer gateway is not bound to the run")
    for seed, arm, repeat in execution_order():
        path = root / "answers" / f"{seed}-{arm}-{repeat}.json"
        public = json.loads((root / str(seed) / "public.json").read_text())
        artifact = json.loads(context_file(root, seed, arm).read_text())
        body = answer_request(m, seed, artifact["context_text"], public["events"][-1]["content"])
        # The gateway requires the per-world answer phase before dispatch. The stage
        # rejects a stale config rather than charging a different world's allowance.
        write_new(
            path.with_suffix(".attempt.json"),
            {"seed": seed, "arm": arm, "repeat": repeat, "body_sha256": digest(body)},
        )
        rates = m["provider_rates"][m["reader_model"]]
        bound = (
            len(json.dumps(body, ensure_ascii=False).encode()) + rates["framing_token_allowance"]
        )
        reserved = m["reservation_bounds"]["full_input" if arm == "F" else "filtered_input"]
        if bound > reserved:
            raise PreflightError("reader request exceeds pre-extraction reservation")
        response = http(m["gateway_url"], token, "/v1/chat/completions", body)
        answer = response["choices"][0]["message"]["content"]
        write_new(
            path,
            {
                "seed": seed,
                "arm": arm,
                "repeat": repeat,
                "answer": answer,
                "response": response,
                "context_sha256": artifact["sha256"],
                "request_sha256": digest(body),
                "response_sha256": digest(response),
            },
        )


def report(root: Path) -> dict[str, Any]:
    sealing = json.loads((root / "sealing-review.json").read_text())
    private_hashes = {
        str(seed): digest((root / str(seed) / "world.json").read_bytes()) for seed in HELDOUT_SEEDS
    }
    if sealing.get("private_world_hashes") != private_hashes:
        raise PreflightError("scorer oracle changed after sealing")
    rows = []
    for seed, arm, repeat in execution_order():
        path = root / "answers" / f"{seed}-{arm}-{repeat}.json"
        if not path.exists():
            raise PreflightError("missing answer; report no efficacy verdict")
        row = json.loads(path.read_text())
        artifact = json.loads(context_file(root, seed, arm).read_text())
        attempt = json.loads(path.with_suffix(".attempt.json").read_text())
        if (
            (row["seed"], row["arm"], row["repeat"]) != (seed, arm, repeat)
            or row["context_sha256"] != digest(artifact["context_text"].encode())
            or row["request_sha256"] != attempt["body_sha256"]
            or row["response_sha256"] != digest(row["response"])
            or row["answer"] != row["response"]["choices"][0]["message"]["content"]
        ):
            raise PreflightError("answer row identity or frozen bytes changed")
        world = Scenario.from_dict(json.loads((root / str(seed) / "world.json").read_text()))
        row["score"] = score_answer(world, row["answer"])
        rows.append(row)
    per_world = {}
    for seed in HELDOUT_SEEDS:
        cells = {arm: [r for r in rows if r["seed"] == seed and r["arm"] == arm] for arm in ARMS}
        means = {
            arm: sum(r["score"]["metrics"]["answer_accuracy"] for r in cell) / 3
            for arm, cell in cells.items()
        }
        disc = sum(r["score"]["subject_discriminating_accuracy"] for r in cells["B"]) / 3
        contrasts = {
            mutation: all(
                contrast_pass(r["answer"], mutation)
                for r in rows
                if r["seed"] == seed and r["arm"] == mutation
            )
            for mutation in ("missing_bridge", "missing_decision")
        }
        world = Scenario.from_dict(json.loads((root / str(seed) / "world.json").read_text()))
        per_world[str(seed)] = {
            "means": means,
            "B_minus_L": means["B"] - means["L"],
            "G_minus_L": means["G"] - means["L"],
            "B_minus_G": means["B"] - means["G"],
            "discriminating_B": disc,
            "contrasts": contrasts,
            "prior_only": score_answer(world, json.dumps(PRIOR_ONLY)),
        }
    means = {arm: sum(w["means"][arm] for w in per_world.values()) / 3 for arm in ARMS}
    # The protocol's mechanistic/coverage/scope gates are independent artifacts. Do
    # not turn score-only success into approval when those artifacts are absent.
    numeric = {
        "B_minus_L": means["B"] - means["L"] >= 0.15,
        "two_world_wins": sum(w["B_minus_L"] > 0 for w in per_world.values()) >= 2,
        "B_floor": means["B"] >= 0.70,
        "B_minus_G": means["B"] - means["G"] >= -0.05,
        "discriminating": sum(w["discriminating_B"] for w in per_world.values()) / 3 >= 2 / 3,
        "contrasts": all(all(w["contrasts"].values()) for w in per_world.values()),
        "full_context": means["F"] >= 0.95,
        "pressure": max(means["K"], means["O"]) <= 0.50
        or means["B"] - max(means["K"], means["O"]) >= 0.15,
    }
    mechanisms = {
        str(seed): json.loads((root / str(seed) / "mechanism.json").read_text())
        for seed in HELDOUT_SEEDS
    }
    numeric["mechanisms"] = all(
        all(c["passed"] for c in a["contrasts"].values()) for a in mechanisms.values()
    )
    numeric["identity"] = all(not a["identity_violations"] for a in mechanisms.values())
    numeric["Lstar_complete"] = all(a["Lstar_complete"] for a in mechanisms.values())
    coverage = {
        arm: {
            metric: sum(a["coverage"][arm][metric] for a in mechanisms.values()) / 3
            for metric in ("source_recall", "complete_anchor_coverage")
        }
        for arm in ("B", "L*")
    }
    differences = [coverage["B"][k] - coverage["L*"][k] for k in coverage["B"]]
    numeric["graph_distinguished"] = min(differences) >= 0 and max(differences) > 0
    sealing = json.loads((root / "sealing-review.json").read_text())
    numeric["zero_scope_time_invalid_cells"] = all(
        sealing.get(k) == 0 for k in ("scope_violations", "time_violations", "invalid_cells")
    )
    verdict = (
        "INVESTIGATION_JUSTIFIED_ONLY" if all(numeric.values()) else "NOT_JUSTIFIED_BY_THIS_RUN"
    )
    return {
        "scoring_version": SCORING_VERSION,
        "worlds": per_world,
        "means": means,
        "gates": numeric,
        "mechanisms": mechanisms,
        "coverage_means": coverage,
        "verdict": verdict,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage",
        choices=(
            "development",
            "generate",
            "extract",
            "read",
            "gateway",
            "answer",
            "report",
            "mechanism",
        ),
    )
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--arm", choices=(*ARMS, "L*", "missing_bridge", "missing_decision"))
    parser.add_argument("--gateway-config", type=Path)
    parser.add_argument("--port", type=int, default=18810)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    if args.stage == "development":
        worlds = [generate_world(seed) for seed in DEVELOPMENT_SEEDS]
        write_new(
            args.directory / "development.json",
            {
                "worlds": [{"seed": w.public.seed, "audit": audit_world(w)} for w in worlds],
                "overlap": audit_overlap(worlds),
            },
        )
        return
    m = checked_manifest(args.manifest)
    if args.stage == "gateway":
        from .subject_gateway import serve

        config = json.loads(args.gateway_config.read_text())
        if (
            config["ledger_path"] != m["ledger_path"]
            or config["run_directory"] != m["run_directory"]
            or config["models"] != m["provider_rates"]
            or config["reserve_microdollars"] != m["reserve_microdollars"]
        ):
            raise PreflightError("gateway prices/reserve differ from frozen manifest")
        if (
            config["upstream_url"] != m["provider"]["upstream_url"]
            or config["upstream_key_env"] != m["provider"]["upstream_key_env"]
            or config["local_token_env"] != m["local_token_env"]
        ):
            raise PreflightError("gateway provider differs from frozen manifest")
        serve(config, args.directory, args.port)
        return
    if args.stage in {"answer", "report"} and args.directory.resolve() != Path(m["run_directory"]):
        raise PreflightError("answer/report directory must be the registered run")
    if args.stage == "answer":
        answer_all(m, args.directory)
        return
    if args.stage == "report":
        write_new(args.directory / "result.json", report(args.directory))
        return
    if args.seed not in HELDOUT_SEEDS:
        raise PreflightError("seed not preregistered")
    if args.directory.resolve() != Path(m["run_directory"]) / str(args.seed):
        raise PreflightError("stage directory must be the registered world inside the run")
    m = dict(m, active_world=args.seed)
    if args.stage == "generate":
        seal = {"candidate_sha": m["candidate_sha"], "protocol_sha": m["protocol_sha"]}
        for name in (
            "binary",
            "generator",
            "scorer",
            "tokenizer",
            "development_audit",
            "independent_review",
        ):
            seal[name + "_sha256"] = m["artifacts"][name]["sha256"]
        world = generate_world(args.seed, seal=seal)
        prior = set(json.loads(Path(m["artifacts"]["prior_causal_signatures"]["path"]).read_text()))
        siblings = [
            Scenario.from_dict(json.loads(p.read_text()))
            for p in Path(m["run_directory"]).glob("*/world.json")
        ]
        overlap = audit_overlap([*siblings, world], prior)
        write_new(args.directory / "overlap.json", overlap)
        write_new(args.directory / "world.json", world.to_dict())
        write_new(args.directory / "public.json", world.public.to_dict())
        write_new(args.directory / "construction.json", audit_world(world))
        audit_renderer_capacity(m["artifacts"]["snapshot_binary"]["path"], world, args.directory)
        return
    world = Scenario.from_dict(json.loads((args.directory / "world.json").read_text()))
    if world.public.seed != args.seed:
        raise PreflightError("world seed mismatch")
    if args.stage == "mechanism":
        write_new(args.directory / "mechanism.json", mechanism_audit(world, args.directory))
    elif args.stage == "extract":
        capacity = json.loads((args.directory / "renderer-capacity.json").read_text())
        if capacity["actual_complete_sources"] != 5 or capacity["actual_rendered_tokens"] > BUDGET:
            raise PreflightError("renderer capacity failed before extraction")
        extract(m, world, args.directory)
    elif args.stage == "read":
        if args.arm in {"K", "F"}:
            write_new(args.directory / (args.arm + ".json"), controls(world)[args.arm])
        elif args.arm:
            read_arm(m, world, args.directory, args.arm)
        else:
            raise PreflightError("read requires an arm")


if __name__ == "__main__":
    main()
