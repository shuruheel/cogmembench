"""Opt-in, network-isolated probe of the actual candidate binary and gateway.

SUBJECT_CANDIDATE_BINARY points to the locally compiled experimental server.
Every provider response is a deterministic fixture; no external socket is opened.
"""

import json
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import subprocess
import threading

import pytest
from cogmembench.experiments.subject_gateway import MeteredGateway
from cogmembench.experiments.subject_resolution import (
    SpendLedger,
    HELDOUT_SEEDS,
    digest,
    count_tokens,
)
from cogmembench.experiments.subject_runner import local_server, http
from cogmembench.substrate.mindgraph_natural import MindGraphNaturalAdapter, NaturalSettings
from cogmembench.scenarios.schema import Event


@pytest.mark.skipif(
    not os.environ.get("SUBJECT_CANDIDATE_BINARY"),
    reason="requires explicitly selected local candidate binary",
)
def test_actual_server_write_and_read_use_metered_gateway(tmp_path, monkeypatch):
    binary = Path(os.environ["SUBJECT_CANDIDATE_BINARY"]).resolve()
    capabilities = json.loads(
        subprocess.check_output([str(binary), "--subject-experiment-capabilities"], text=True)
    )
    assert all(capabilities.get(k) for k in ("graph", "all_aliases", "embedding_gateway"))
    monkeypatch.setenv("SUBJECT_OFFLINE_TOKEN", "offline-fixture-token")
    rates = {
        name: {
            "max_output_tokens": 32768,
            "max_input_tokens": 200000,
            "framing_token_allowance": 512,
            "input_per_million": "0",
            "output_per_million": "0",
        }
        for name in ("fixture", "text-embedding-3-small")
    }
    config = {"world": HELDOUT_SEEDS[0], "phase": "extraction", "models": rates}
    requests = []

    def send(path, body):
        requests.append((path, body))
        if path.endswith("/embeddings"):
            inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
            return {
                "usage": {"prompt_tokens": 7},
                "data": [{"index": i, "embedding": [0.01] * 1536} for i in range(len(inputs))],
            }
        # Valid empty extraction is intentional: this checks transport/accounting,
        # while the Rust fixtures exercise alias capture and retrieval semantics.
        content = json.dumps(
            {
                "nodes": [],
                "edges": [],
                "title": "Offline fixture",
                "summary": "Fixture",
                "occurred_at": "2030-01-02",
                "content": "Offline fixture article.",
                "questions": [],
            }
        )
        return {
            "id": "fixture",
            "model": "fixture",
            "choices": [
                {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12},
        }

    ledger = SpendLedger(tmp_path / "spend.jsonl", 300000)
    gateway = MeteredGateway(config, ledger, tmp_path / "trace.jsonl", send)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.reply(
                {
                    "phase": config["phase"],
                    "world": config["world"],
                    "ledger_path": str(ledger.path),
                    "models_sha256": digest(rates),
                    "stopped": gateway.stopped,
                }
            )

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                self.reply(gateway.dispatch(self.path, body))
            except Exception:
                self.reply({"error": {"message": "offline gateway refusal"}}, 400)

        def reply(self, value, status=200):
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    manifest = {
        "local_token_env": "SUBJECT_OFFLINE_TOKEN",
        "server_env": {
            "MINDGRAPH_LLM_MODEL": "fixture",
            "MINDGRAPH_LLM_MAX_OUTPUT_TOKENS": "4096",
            "MINDGRAPH_WIKI_MAX_TOKENS": "4096",
        },
        "gateway_url": f"http://127.0.0.1:{server.server_port}",
        "active_world": config["world"],
        "ledger_path": str(ledger.path),
        "provider_rates": rates,
        "artifacts": {"binary": {"path": str(binary)}},
    }
    try:
        write = tmp_path / "write"
        write.mkdir()
        with local_server(manifest, tmp_path / "db", "write", write) as (url, token):
            adapter = MindGraphNaturalAdapter(
                url,
                api_key=token,
                dedicated=True,
                settings=NaturalSettings(
                    session_window=1, base_date="2030-01-01"
                ),
            )
            adapter.reset("offline-gateway-contract")
            event = Event(
                "offline-source",
                1,
                "user",
                'incident-742 is called "Bluebird".',
                event_time=1,
                report_time=1,
            )
            adapter.observe(event, 1)
            adapter.close_session(event.session_id, 1)
            diagnostics = adapter.usage_report()
        assert any(path.endswith("/chat/completions") for path, _ in requests)
        assert any(path.endswith("/embeddings") for path, _ in requests)
        assert not gateway.stopped
        assert all(r["category"] == "extraction" for r in ledger.rows if r["kind"] == "reserve")
        config["phase"] = "read"
        read = tmp_path / "read"
        read.mkdir()
        with local_server(manifest, tmp_path / "db", "L", read) as (url, token):
            response = http(
                url,
                token,
                "/retrieve/context",
                {
                    "query": 'What happened to "Bluebird"?',
                    "format": "text",
                    "max_tokens": 1200,
                    "article_limit": 0,
                    "as_of": "2030-01-03",
                },
            )
        assert count_tokens(response["context_text"]) <= 1200
        assert response["subject_resolution"]["status"] == "unresolved"
        assert response["subject_resolution"]["reason"] == "not_found"
        assert not gateway.stopped
        assert any(r.get("category") == "embedding" for r in ledger.rows)
        (tmp_path / "qualification.json").write_text(
            json.dumps(
                {
                    "actual_server": str(binary),
                    "provider_calls": len(requests),
                    "paid_calls": 0,
                    "context_tokens": count_tokens(response["context_text"]),
                }
            )
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
