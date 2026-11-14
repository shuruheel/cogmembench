"""Single-flight provider gateway for the sealed subject-resolution experiment.

Run only on loopback. The server and reader receive this URL and a disposable token;
only this process holds the upstream credential. Every upstream request reserves its
worst-case price first. Unknown models, streaming and unbounded completions fail closed.
There are no implicit network retries. A failed dispatch keeps its full reservation.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable

from .subject_resolution import (
    SpendLedger,
    PreflightError,
    BudgetViolation,
    cost_bound,
    digest,
    HELDOUT_SEEDS,
)


class MeteredGateway:
    def __init__(
        self,
        config: dict[str, Any],
        ledger: SpendLedger,
        trace: Path,
        send: Callable[[str, dict[str, Any]], dict[str, Any]],
    ):
        self.config, self.ledger, self.trace, self.send = config, ledger, trace, send
        self.lock = threading.Lock()
        self.stopped = False

    def dispatch(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._dispatch(path, dict(body))
        except Exception as exc:
            self.stopped = True
            self.ledger.stop("gateway refusal or dispatch failure")
            self._trace({"state": "refused", "kind": type(exc).__name__})
            raise

    def _dispatch(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.ledger.assert_running()
            if self.stopped:
                raise BudgetViolation("gateway stopped after a failed request")
            if path not in {"/v1/chat/completions", "/v1/embeddings"}:
                raise PreflightError("unsupported provider operation")
            model = body.get("model")
            rates = self.config["models"].get(model)
            if rates is None or body.get("stream") or body.get("n", 1) != 1:
                raise PreflightError("unfrozen model or unbounded response")
            # Frozen routing includes a price ceiling, so provider selection cannot
            # invalidate the pre-dispatch bound. Account for this envelope too.
            if "provider_preferences" in rates:
                body["provider"] = rates["provider_preferences"]
            embedding = path.endswith("/embeddings")
            output = 0 if embedding else body.get("max_completion_tokens", body.get("max_tokens"))
            if (
                not isinstance(output, int)
                or not 0 <= output <= rates["max_output_tokens"]
                or (not embedding and output == 0)
            ):
                raise PreflightError("missing or excessive output bound")
            # UTF-8 byte count upper-bounds ordinary tokenizers. The frozen model-specific
            # framing allowance covers the provider's fixed chat wrapper, not hidden tools.
            if body.get("tools") or body.get("functions"):
                raise PreflightError("tool schemas are outside this frozen provider contract")
            input_bound = (
                len(json.dumps(body, ensure_ascii=False).encode())
                + rates["framing_token_allowance"]
            )
            if input_bound > rates["max_input_tokens"]:
                raise PreflightError("input exceeds frozen provider bound")
            world = body.pop("_experiment_world", self.config.get("world"))
            phase = body.pop("_experiment_phase", self.config["phase"])
            if world not in HELDOUT_SEEDS or phase != self.config["phase"]:
                raise PreflightError("gateway world/phase mismatch")
            if phase != "answer" and world != self.config["world"]:
                raise PreflightError("gateway world mismatch")
            category = (
                "extraction" if phase == "extraction" else ("embedding" if embedding else phase)
            )
            cache = self.ledger.path.parent / "embedding-cache" / f"{world}-{digest(body)}.json"
            if embedding and cache.exists():
                response = json.loads(cache.read_text())
                self._trace(
                    {
                        "state": "embedding_cache_hit",
                        "world": world,
                        "vector_sha256": digest(response.get("data")),
                    }
                )
                return response
            if category not in {"extraction", "answer", "sentinel", "embedding"}:
                raise PreflightError("invalid gateway phase")
            bound = cost_bound(
                input_bound, output, rates["input_per_million"], rates["output_per_million"]
            )
            call_id = self.ledger.reserve_call(category, max(1, bound), world)
            self._trace(
                {
                    "id": call_id,
                    "state": "dispatch",
                    "body_sha256": digest(body),
                    "model": model,
                    "path": path,
                    "input_bound": input_bound,
                    "output_bound": output,
                }
            )
            try:
                response = self.send(path, body)
                usage = response.get("usage", {})
                used_in, used_out = (
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens", 0 if embedding else None),
                )
                if (
                    not isinstance(used_in, int)
                    or not isinstance(used_out, int)
                    or min(used_in, used_out) < 0
                ):
                    raise PreflightError("missing provider usage; reservation retained")
                actual = cost_bound(
                    used_in, used_out, rates["input_per_million"], rates["output_per_million"]
                )
                # Provider-reported dollar charge, when available, may be larger than token pricing.
                if usage.get("cost") is not None:
                    from decimal import Decimal, ROUND_CEILING

                    charge = Decimal(str(usage["cost"]))
                    if not charge.is_finite() or charge < 0:
                        raise PreflightError("invalid provider cost")
                    actual = max(
                        actual, int((charge * 1_000_000).to_integral_value(rounding=ROUND_CEILING))
                    )
                self.ledger.settle(call_id, actual)
                if used_in > input_bound or used_out > output:
                    raise BudgetViolation("provider exceeded frozen token bound")
                if embedding:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    with cache.open("x") as f:
                        json.dump(response, f)
                        f.flush()
                        os.fsync(f.fileno())
                self._trace(
                    {
                        "id": call_id,
                        "state": "settled",
                        "usage": usage,
                        "response_sha256": digest(response),
                    }
                )
                return response
            except Exception:
                self.stopped = True
                self.ledger.stop("gateway dispatch failed; no further paid work")
                self._trace({"id": call_id, "state": "failed", "reservation_retained": True})
                # No server-side automatic retry can reach the upstream after this point.
                raise

    def _trace(self, row: dict[str, Any]) -> None:
        self.trace.parent.mkdir(parents=True, exist_ok=True)
        with self.trace.open("a") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())


def serve(config: dict[str, Any], directory: Path, port: int) -> None:
    if config["phase"] not in {"extraction", "read", "answer", "sentinel"}:
        raise PreflightError("invalid gateway phase")
    # Never log either credential or upstream exception text.
    upstream_key = os.environ[config["upstream_key_env"]]
    local_token = os.environ[config["local_token_env"]]
    upstream = config["upstream_url"].rstrip("/")
    if not upstream.startswith("https://"):
        raise PreflightError("upstream requires HTTPS")

    def send(path, body):
        request = urllib.request.Request(
            upstream + path,
            json.dumps(body).encode(),
            {"Authorization": "Bearer " + upstream_key, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.load(response)

    if (
        directory.resolve() != Path(config["run_directory"]).resolve()
        or Path(config["ledger_path"]).resolve() != directory.resolve() / "spend.jsonl"
    ):
        raise PreflightError("gateway must use the single frozen run ledger")
    gateway = MeteredGateway(
        config,
        SpendLedger(Path(config["ledger_path"]), config["reserve_microdollars"]),
        directory / "provider-trace.jsonl",
        send,
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if (
                self.path != "/status"
                or self.headers.get("Authorization") != "Bearer " + local_token
            ):
                self.send_error(401)
                return
            data = json.dumps(
                {
                    "phase": config["phase"],
                    "world": config.get("world"),
                    "ledger_path": config["ledger_path"],
                    "models_sha256": digest(config["models"]),
                    "stopped": gateway.stopped
                    or any(r["kind"] == "stop" for r in gateway.ledger.rows),
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer " + local_token:
                self.send_error(401)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2_000_000:
                    raise PreflightError("request size")
                body = json.loads(self.rfile.read(length))
                result = gateway.dispatch(self.path, body)
                data = json.dumps(result).encode()
                self.send_response(200)
            except Exception:
                data = b'{"error":{"message":"experiment gateway refused request; inspect local ledger"}}'
                self.send_response(400)  # nonretryable; never leak upstream text or keys
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
