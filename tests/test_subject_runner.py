import json
import pytest
from cogmembench.experiments.subject_resolution import (
    generate_world,
    DEVELOPMENT_SEEDS,
    BUDGET,
    PRIOR_ONLY,
    PreflightError,
)
from cogmembench.experiments.subject_runner import (
    controls,
    score_answer,
    audit_mask,
    checked_manifest,
    write_new,
)


def test_controls_and_scorer_use_exact_bytes_and_five_fields():
    world = generate_world(DEVELOPMENT_SEEDS[0])
    c = controls(world)
    assert c["K"]["tokens"] <= BUDGET and c["F"]["tokens"] > 3600
    import re

    full_units = c["F"]["context_text"].split("\n\n")
    selected = re.split(r"\n\n(?=\[2030-)", c["K"]["context_text"])
    assert selected and all(unit in full_units for unit in selected)
    assert len(selected) < len(full_units)
    perfect = dict(world.evaluator.expected_answer, later_evidence_excluded=True)
    score = score_answer(world, json.dumps(perfect))
    assert score["metrics"]["answer_accuracy"] == 1
    assert score["subject_discriminating_accuracy"] == 1
    floor = score_answer(world, json.dumps(PRIOR_ONLY))
    assert (
        floor["metrics"]["answer_accuracy"] == 0.4 and floor["subject_discriminating_accuracy"] == 0
    )


def test_mask_audit_refuses_mixed_provenance_survivor():
    before = {"node_sources": [["mixed", "removed-source"]]}
    masked = {
        "removed_nodes": ["removed-source"],
        "removed_edges": [],
        "mask_documents": ["removed-source"],
        "after": {"nodes": [], "edges": [], "aliases": [], "names": []},
    }
    with pytest.raises(PreflightError, match="mixed-provenance"):
        audit_mask(before, masked)
    masked["removed_nodes"].append("mixed")
    audit_mask(before, masked)


def test_manifest_and_artifact_write_fail_closed(tmp_path):
    path = tmp_path / "manifest.json"
    write_new(path, {"qualified": False})
    with pytest.raises(PreflightError):
        checked_manifest(path)
    with pytest.raises(FileExistsError):
        write_new(path, {})


def test_worlds_and_prior_causal_inputs_are_disjoint():
    from cogmembench.experiments.subject_resolution import audit_overlap

    worlds = [generate_world(seed) for seed in DEVELOPMENT_SEEDS]
    result = audit_overlap(worlds)
    assert len(result["world_hashes"]) == 3
    with pytest.raises(PreflightError, match="causal overlap"):
        audit_overlap([worlds[0]], set(result["causal_signatures"]))
    with pytest.raises(PreflightError, match="repeated public"):
        audit_overlap([worlds[0], worlds[0]])


def test_bridge_leak_check_allows_separate_payloads_but_rejects_joined_identity():
    from cogmembench.experiments.subject_runner import leak_audit

    world = generate_world(DEVELOPMENT_SEEDS[0])
    target = world.hidden_world["subjects"][0]
    a, b = target["handles"][:2]
    canonical = target["incident"]["world_id"]
    store = {"nodes": [], "edges": [], "aliases": []}
    assert leak_audit(world, store, a + " decision.\n" + b + " action.", "missing_bridge")["passed"]
    assert not leak_audit(world, store, a + " is called " + b, "missing_bridge")["passed"]
    store["nodes"] = [{"uid": "root", "label": canonical}]
    store["aliases"] = [[a, "root"]]
    assert not leak_audit(world, store, "", "missing_bridge")["passed"]


def test_source_coverage_counts_rendered_complete_source_not_fetched_metadata():
    from cogmembench.experiments.subject_runner import source_coverage

    world = generate_world(DEVELOPMENT_SEEDS[0])
    sid = next(
        k
        for k, v in world.hidden_world["subject_sources"].items()
        if v["subject"] == 0 and v["role"] == "decision"
    )
    store = {
        "nodes": [
            {"uid": "d", "label": sid, "node_type": "Document", "props": {}},
            {
                "uid": "c",
                "label": "chunk",
                "node_type": "Chunk",
                "props": {"content": "Exact complete evidence."},
            },
        ],
        "edges": [{"edge_type": "ChunkOf", "from_uid": "c", "to_uid": "d"}],
    }
    fetched = {"context_text": "No source shown", "response": {"chunks": store["nodes"][1:]}}
    assert source_coverage(world, fetched, store)["source_recall"] == 0
    partial = {"context_text": f"[transcript · 2030 · {sid}]\nExact …"}
    assert source_coverage(world, partial, store)["source_recall"] == 0.2
    assert source_coverage(world, partial, store)["complete_anchor_coverage"] == 0
    assert (
        source_coverage(world, {"context_text": "Exact complete evidence."}, store)[
            "complete_anchor_coverage"
        ]
        == 0.2
    )


def test_actual_fts_audit_rejects_payload_identity_shortcut():
    from cogmembench.experiments.subject_runner import indexed_identity_audit

    world = generate_world(DEVELOPMENT_SEEDS[0])
    mapping = world.hidden_world["subject_sources"]
    nodes = []
    edges = []
    hits = {}
    for sid in mapping:
        nodes.extend(
            [
                {"uid": sid, "node_type": "Document", "label": sid},
                {"uid": "c-" + sid, "node_type": "Chunk", "label": "chunk"},
            ]
        )
        edges.append({"edge_type": "ChunkOf", "from_uid": "c-" + sid, "to_uid": sid})
    for subject in world.hidden_world["subjects"]:
        bridge = next(
            sid
            for sid, v in mapping.items()
            if v["subject"] == subject["index"] and v["role"] == "bridge"
        )
        hits[subject["incident"]["world_id"]] = ["c-" + bridge]
        for handle, role in zip(
            subject["handles"], ("evidence", "constraint", "decision", "action", "outcome")
        ):
            payload = next(
                sid
                for sid, v in mapping.items()
                if v["subject"] == subject["index"] and v["role"] == role
            )
            hits[handle] = ["c-" + bridge, "c-" + payload]
    receipt = {"snapshot": {"nodes": nodes, "edges": edges}, "hits": hits}
    assert indexed_identity_audit(world, receipt)["passed"]
    subject = world.hidden_world["subjects"][0]
    hits[subject["handles"][0]].extend(hits[subject["handles"][1]])
    assert not indexed_identity_audit(world, receipt)["passed"]


def test_system_write_failure_is_recorded_without_resubmitting_or_excluding(tmp_path):
    from cogmembench.experiments.subject_runner import RecordedAdapter

    adapter = RecordedAdapter("http://127.0.0.1:1", dedicated=True, record_directory=tmp_path)
    adapter._record_job(
        "failed-job", "failed", {"status": "failed", "error": "fixture storage failure"}
    )
    assert adapter._jobs_with_errors == 1
    assert json.loads((tmp_path / "jobs" / "failed-job.json").read_text())["status"] == "failed"
    assert adapter._sessions_submitted == 0


def test_report_requires_graph_distinction_even_when_answer_score_gates_pass(tmp_path, monkeypatch):
    # Development-only synthetic result receipts; no held-out generation or provider calls.
    from cogmembench.experiments import subject_runner as runner
    from cogmembench.experiments.subject_resolution import digest, ARMS

    monkeypatch.setattr(runner, "HELDOUT_SEEDS", DEVELOPMENT_SEEDS)
    arms = (*ARMS, "missing_bridge", "missing_decision")
    order = [
        (seed, arm, repeat) for seed in DEVELOPMENT_SEEDS for arm in arms for repeat in range(3)
    ]
    monkeypatch.setattr(runner, "execution_order", lambda: order)
    hashes = {}
    for seed in DEVELOPMENT_SEEDS:
        world = generate_world(seed)
        write_new(tmp_path / str(seed) / "world.json", world.to_dict())
        hashes[str(seed)] = digest((tmp_path / str(seed) / "world.json").read_bytes())
        audit = {
            "contrasts": {a: {"passed": True} for a in arms[-2:]},
            "identity_violations": [],
            "Lstar_complete": True,
            "coverage": {
                a: {"source_recall": 0.6, "complete_anchor_coverage": 0.6} for a in ("B", "L*")
            },
        }
        write_new(tmp_path / str(seed) / "mechanism.json", audit)
        for arm in arms:
            write_new(
                runner.context_file(tmp_path, seed, arm), {"context_text": "synthetic context"}
            )
        for _, arm, repeat in (row for row in order if row[0] == seed):
            answer = json.dumps(
                dict(world.evaluator.expected_answer, later_evidence_excluded=True)
                if arm in ("B", "G", "F")
                else PRIOR_ONLY
            )
            response = {"choices": [{"message": {"content": answer}}]}
            path = tmp_path / "answers" / f"{seed}-{arm}-{repeat}.json"
            write_new(
                path,
                {
                    "seed": seed,
                    "arm": arm,
                    "repeat": repeat,
                    "answer": answer,
                    "response": response,
                    "request_sha256": "fixture",
                    "response_sha256": digest(response),
                    "context_sha256": digest(b"synthetic context"),
                },
            )
            write_new(path.with_suffix(".attempt.json"), {"body_sha256": "fixture"})
    write_new(
        tmp_path / "sealing-review.json",
        dict(private_world_hashes=hashes, scope_violations=0, time_violations=0, invalid_cells=0),
    )
    result = runner.report(tmp_path)
    assert (
        result["gates"]["B_minus_L"]
        and result["gates"]["full_context"]
        and result["gates"]["contrasts"]
    )
    assert not result["gates"]["graph_distinguished"]
    assert result["verdict"] == "NOT_JUSTIFIED_BY_THIS_RUN"
    path = tmp_path / "answers" / f"{DEVELOPMENT_SEEDS[0]}-B-0.json"
    row = json.loads(path.read_text())
    row["answer"] = "changed"
    path.write_text(json.dumps(row))
    with pytest.raises(PreflightError, match="frozen bytes"):
        runner.report(tmp_path)


def test_complete_manifest_binds_actual_imports_tree_and_review(tmp_path):
    from pathlib import Path
    from cogmembench.experiments import (
        subject_runner as runner,
        subject_resolution,
        subject_gateway,
    )
    from cogmembench.environments import service_incident
    from cogmembench.telemetry import tokens
    from cogmembench.evaluators import outcome_v2
    from cogmembench.experiments.subject_resolution import digest, HELDOUT_SEEDS

    binary = tmp_path / "fixture-binary"
    binary.write_text(
        "#!/usr/bin/env python3\nimport json\nprint(json.dumps(dict(subject_experiment=True,graph=True,all_aliases=True,embedding_gateway=True)))\n"
    )
    binary.chmod(0o700)
    protocol = tmp_path / "protocol"
    protocol.write_text("offline fixture protocol")
    package = Path(runner.__file__).resolve().parents[1]
    tree = digest(
        [
            (str(p.relative_to(package)), digest(p.read_bytes()))
            for p in sorted(package.rglob("*.py"))
        ]
    )
    review = tmp_path / "review.json"
    write_new(
        review,
        {
            "verdict": "READY",
            "candidate_sha": "fixture",
            "runtime_tree_sha256": tree,
            "protocol_sha": digest(protocol.read_bytes()),
        },
    )
    paths = {
        "candidate": protocol,
        "protocol": protocol,
        "development_audit": protocol,
        "prior_causal_signatures": protocol,
        "binary": binary,
        "snapshot_binary": binary,
        "independent_review": review,
        "harness": Path(runner.__file__),
        "generator": Path(subject_resolution.__file__),
        "gateway": Path(subject_gateway.__file__),
        "incident_generator": Path(service_incident.__file__),
        "scorer": Path(outcome_v2.__file__),
        "tokenizer": Path(tokens.__file__),
    }
    renderer = tmp_path / "renderer.json"
    write_new(
        renderer,
        dict(
            snapshot_sha256=digest(binary.read_bytes()),
            generator_sha256=digest(Path(subject_resolution.__file__).read_bytes()),
            rows=[
                dict(
                    seed=seed,
                    actual_complete_sources=5,
                    actual_rendered_tokens=1100,
                    requested_max_tokens=2000,
                )
                for seed in DEVELOPMENT_SEEDS
            ],
        ),
    )
    paths["renderer_audit"] = renderer
    manifest = {
        "qualified": True,
        "cap_microdollars": 3000000,
        "seeds": list(HELDOUT_SEEDS),
        "settings": runner.SETTINGS,
        "authorization_reference": "offline-fixture",
        "server_env": {
            "MINDGRAPH_LLM_MODEL": "fixture",
            "MINDGRAPH_EMBEDDING_MODEL": "fixture",
            "MINDGRAPH_LLM_MAX_OUTPUT_TOKENS": "512",
            "MINDGRAPH_WIKI_MAX_TOKENS": "512",
        },
        "gateway_url": "http://127.0.0.1:18810",
        "local_token_env": "FIXTURE_TOKEN",
        "reader_temperature": None,
        "reader_provider_preferences": {"only": ["OpenAI"], "allow_fallbacks": False, "require_parameters": True, "max_price": {"prompt": 0.1, "completion": 0.2}},
        "reader_context_limit": 128000,
        "provider": {
            "upstream_url": "https://example.invalid",
            "upstream_key_env": "FIXTURE_UPSTREAM_KEY",
        },
        "candidate_sha": "fixture",
        "runtime_tree_sha256": tree,
        "protocol_sha": digest(protocol.read_bytes()),
        "run_directory": str(tmp_path),
        "ledger_path": str(tmp_path / "spend.jsonl"),
        "reservation_bounds": {
            "answer_calls": 72,
            "full_context_calls": 9,
            "sentinel_calls": 0,
            "filtered_input": 10000,
            "full_input": 50000,
            "query_embedding_microdollars": 100,
            "sentinel_microdollars": 0,
            "one_retry_microdollars": 100,
        },
        "provider_rates": {
            "fixture": {
                "input_per_million": "0.1",
                "output_per_million": "0.2",
                "max_output_tokens": 512,
                "max_input_tokens": 100000,
                "framing_token_allowance": 512,
                "provider_preferences": {"only": ["OpenAI"], "allow_fallbacks": False, "require_parameters": True, "max_price": {"prompt": 0.1, "completion": 0.2}},
            }
        },
        "reader_model": "fixture",
        "reader_max_output_tokens": 256,
        "reserve_microdollars": 400000,
        "artifacts": {
            name: {"path": str(p), "sha256": digest(p.read_bytes())} for name, p in paths.items()
        },
    }
    path = tmp_path / "manifest.json"
    write_new(path, manifest)
    assert checked_manifest(path)["candidate_sha"] == "fixture"
    manifest["runtime_tree_sha256"] = "changed"
    path.write_text(json.dumps(manifest))
    with pytest.raises(PreflightError, match="module tree"):
        checked_manifest(path)


def test_actual_renderer_capacity_rejects_underfill_and_overrun(tmp_path, monkeypatch):
    from cogmembench.experiments import subject_runner as runner

    world = generate_world(DEVELOPMENT_SEEDS[0])
    chunks = runner.target_renderer_fixture(world)["chunks"]
    for count, extra, passed in [(3, "", False), (5, "", True), (5, "word " * 1200, False)]:
        output = dict(context_text="\n".join(c["content"] for c in chunks[:count]) + extra)
        monkeypatch.setattr(runner.subprocess, "check_output", lambda *a, **k: json.dumps(output))
        directory = tmp_path / f"{count}-{bool(extra)}"
        if passed:
            assert (
                runner.audit_renderer_capacity("fixture", world, directory)[
                    "actual_complete_sources"
                ]
                == 5
            )
        else:
            with pytest.raises(PreflightError, match="capacity"):
                runner.audit_renderer_capacity("fixture", world, directory)
            assert (directory / "renderer-capacity.json").is_file()


def test_reader_request_preserves_provider_and_omits_temperature():
    from cogmembench.experiments.subject_runner import answer_request

    settings = dict(reader_model="openai/gpt-5.4-mini", reader_max_output_tokens=1024,
                    reader_temperature=None, reader_provider_preferences={
                        "only": ["OpenAI"], "allow_fallbacks": False, "require_parameters": True})
    body = answer_request(settings, 2026111301, "Source text", "Question")
    assert "temperature" not in body
    assert body["provider"] == settings["reader_provider_preferences"]
    assert body["max_tokens"] == 1024
    assert body["messages"][-1]["content"] == "Source text\n\nQuestion: Question"
    settings["reader_temperature"] = 0
    assert answer_request(settings, 2026111301, "S", "Q")["temperature"] == 0
