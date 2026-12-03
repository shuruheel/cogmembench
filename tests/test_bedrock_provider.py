"""Unit tests for Amazon Bedrock Converse provider, routing, and configs in CogMemBench."""

from __future__ import annotations

import hashlib
import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from cogmembench.config import ROOT, load_config
from cogmembench.evaluators.judge_budget import build_judge_provider, load_judge_config
from cogmembench.providers.bedrock import (
    BedrockConverseProvider,
    resolve_model_route,
    rewrite_server_env_for_bedrock,
)
from cogmembench.providers.openai_compatible import OpenAICompatibleProvider
from cogmembench.runners.cognitive_v2 import CognitiveV2Runner


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *_: Any) -> None:
        return None


def test_bedrock_route_resolution_hybrid() -> None:
    env_br = {"MINDGRAPH_BEDROCK_API_KEY": "ABSK-test"}
    assert resolve_model_route("anthropic/claude-sonnet-5.5", env=env_br).platform == "bedrock"
    assert (
        resolve_model_route("anthropic/claude-sonnet-5.5", env=env_br).platform_model
        == "us.anthropic.claude-sonnet-5-5"
    )
    assert resolve_model_route("anthropic/claude-sonnet-5.5", env={}).platform == "openrouter"
    assert resolve_model_route("bedrock:anthropic/claude-haiku-5.5", env={}).platform == "bedrock"
    assert resolve_model_route("openai/gpt-5.4-mini", env=env_br).platform == "openrouter"
    assert resolve_model_route("qwen/qwen3-32b", env=env_br).platform == "openrouter"


def test_bedrock_converse_provider_request_tools_and_400_heal(monkeypatch) -> None:
    seen: list[tuple[str, str, dict[str, Any]]] = []

    def fake_urlopen(req, timeout=None):  # noqa: ANN001
        body = json.loads(req.data.decode("utf-8"))
        seen.append((req.full_url, req.headers["Authorization"], body))
        if len(seen) == 1:
            raise urllib.error.HTTPError(
                req.full_url,
                400,
                "Bad Request",
                hdrs={},  # type: ignore[arg-type]
                fp=io.BytesIO(b"temperature is not supported for this model"),
            )
        return _FakeHTTPResponse(
            {
                "output": {
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"text": "Checking memory."},
                            {"toolUse": {"toolUseId": "t1", "name": "recall", "input": {"query": "gate"}}},
                        ],
                    }
                },
                "stopReason": "tool_use",
                "usage": {
                    "inputTokens": 200,
                    "cacheReadInputTokens": 50,
                    "outputTokens": 30,
                },
            }
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    provider = BedrockConverseProvider(
        "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        api_key="ABSK-secret",
        base_url="https://bedrock.example.test",
    )
    resp = provider.complete(
        [
            {"role": "system", "content": "You are an agent."},
            {"role": "user", "content": "What is the gate?"},
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "recall",
                    "description": "Search memory",
                    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
                },
            }
        ],
        temperature=0.0,
        max_output_tokens=512,
    )
    assert len(seen) == 2
    assert seen[0][0] == "https://bedrock.example.test/model/us.anthropic.claude-haiku-4-5-20251001-v1%3A0/converse"
    assert seen[0][1] == "Bearer ABSK-secret"
    assert seen[0][2]["inferenceConfig"] == {"maxTokens": 512, "temperature": 0.0}
    assert seen[1][2]["inferenceConfig"] == {"maxTokens": 512}
    assert resp.content == "Checking memory."
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "recall"
    assert resp.tool_calls[0].arguments == {"query": "gate"}
    assert resp.input_tokens == 250
    assert resp.output_tokens == 30
    assert resp.cost_usd is not None and resp.cost_usd > 0


def test_cognitive_v2_runner_uses_bedrock_profile_and_preserves_openrouter(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MINDGRAPH_BEDROCK_API_KEY", "ABSK-test")
    monkeypatch.setenv("MINDGRAPH_BEDROCK_REGION", "us-east-1")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    runner = CognitiveV2Runner(
        model="claude-sonnet-5.5",
        adapter="reference",
        results_root=tmp_path,
        model_config="models-bedrock.yaml",
    )
    provider, label = runner._provider()
    assert label == "bedrock"
    assert isinstance(provider, BedrockConverseProvider)
    assert provider.model_id == "us.anthropic.claude-sonnet-5-5"
    assert runner._base_url() == "https://bedrock-runtime.us-east-1.amazonaws.com"

    # Frozen OpenRouter model profiles still route to OpenRouter.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    or_runner = CognitiveV2Runner(model="strong-model", adapter="reference", results_root=tmp_path)
    or_provider, or_label = or_runner._provider()
    assert or_label == "openrouter"
    assert isinstance(or_provider, OpenAICompatibleProvider)


def test_build_judge_provider_supports_bedrock_and_keeps_frozen_judge_yaml(monkeypatch) -> None:
    # Frozen configs/judge.yaml still loads and validates against natural-v1.
    frozen = load_judge_config()
    assert frozen["judge"]["model"] == "openai/gpt-5.5"

    # Opt-in Bedrock judge config builds BedrockConverseProvider.
    monkeypatch.setenv("MINDGRAPH_BEDROCK_API_KEY", "ABSK-test")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    bedrock_cfg = load_config("judge-bedrock.yaml")
    provider = build_judge_provider(bedrock_cfg)
    assert isinstance(provider, BedrockConverseProvider)
    assert provider.model_id == "us.anthropic.claude-sonnet-5-5"


def test_campaign_server_env_rewrites_claude_seats_to_bedrock() -> None:
    rewritten = rewrite_server_env_for_bedrock(
        {
            "MINDGRAPH_LLM_MODEL_REALITY": "anthropic/claude-haiku-5.5",
            "MINDGRAPH_LLM_MODEL_EPISTEMIC": "qwen/qwen3.6-plus",
        },
        env={"MINDGRAPH_BEDROCK_API_KEY": "ABSK-test"},
    )
    assert rewritten["MINDGRAPH_LLM_MODEL_REALITY"] == "bedrock:anthropic/claude-haiku-5.5"
    assert rewritten["MINDGRAPH_LLM_MODEL_EPISTEMIC"] == "qwen/qwen3.6-plus"
    assert rewritten["MINDGRAPH_BEDROCK_REGION"] == "us-east-1"


def test_frozen_protocol_lock_files_untouched() -> None:
    lock = json.loads((ROOT / "configs" / "protocols" / "development-mvp-v2.json").read_text("utf-8"))
    for rel in (
        "cogmembench/providers/openai_compatible.py",
        "cogmembench/runners/run.py",
        "configs/models.yaml",
    ):
        actual = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
        assert actual == lock["files"][rel], f"protocol-locked file drifted: {rel}"


def test_contract_review_regressions(tmp_path, monkeypatch) -> None:
    from cogmembench.runners.campaign_cost import read_usage_ledger

    # Finding #1: campaign_cost.read_usage_ledger meters Bedrock server calls with null provider_cost_usd.
    log = tmp_path / "llm-usage.jsonl"
    log.write_text(
        json.dumps(
            {
                "kind": "chat",
                "model": "bedrock:anthropic/claude-haiku-5.5",
                "prompt_tokens": 1_000_000,
                "completion_tokens": 100_000,
                "cached_prompt_tokens": 0,
                "provider_cost_usd": None,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    ledger = read_usage_ledger(log)
    assert ledger is not None
    assert ledger["calls"] == 1
    assert ledger["usd"] == pytest.approx(0.15)

    # Finding #2: Python-only Claude aliases emit Bedrock profile IDs for mindgraph-server.
    rewritten = rewrite_server_env_for_bedrock(
        {"MINDGRAPH_LLM_MODEL": "anthropic/claude-sonnet-5"},
        env={"MINDGRAPH_BEDROCK_API_KEY": "ABSK-test"},
    )
    assert rewritten["MINDGRAPH_LLM_MODEL"] == "bedrock:us.anthropic.claude-sonnet-5"

    # Finding #3: PROVIDER_BASE_URL must not hijack Bedrock runtime URL; non-Bedrock model rejected;
    # openrouter: prefix stripped when building OpenAICompatibleProvider.
    monkeypatch.setenv("MINDGRAPH_BEDROCK_API_KEY", "ABSK-test")
    monkeypatch.setenv("PROVIDER_BASE_URL", "https://openrouter.ai/api/v1")
    runner = CognitiveV2Runner(
        model="claude-sonnet-5.5",
        adapter="reference",
        results_root=tmp_path,
        model_config="models-bedrock.yaml",
    )
    assert runner._base_url() == "https://bedrock-runtime.us-east-1.amazonaws.com"

    with pytest.raises(ValueError, match="does not resolve to an Amazon Bedrock"):
        BedrockConverseProvider("openai/gpt-5.5", api_key="ABSK-test")

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    or_judge = build_judge_provider(
        {
            "judge": {
                "provider": "openrouter",
                "model": "openrouter:anthropic/claude-sonnet-5.5",
                "base_url": "https://openrouter.ai/api/v1",
            }
        }
    )
    assert isinstance(or_judge, OpenAICompatibleProvider)
    assert or_judge.model_id == "anthropic/claude-sonnet-5.5"

    # Finding #6: 400 capability heals do not exhaust transient retry budget.
    calls = 0

    def fake_urlopen(req, timeout=None):  # noqa: ANN001
        nonlocal calls
        calls += 1
        if calls == 1:
            raise urllib.error.HTTPError(
                req.full_url, 400, "Bad Request", hdrs={}, fp=io.BytesIO(b"temperature unsupported")  # type: ignore[arg-type]
            )
        if calls == 2:
            raise urllib.error.HTTPError(
                req.full_url, 429, "Too Many Requests", hdrs={}, fp=io.BytesIO(b"throttled")  # type: ignore[arg-type]
            )
        return _FakeHTTPResponse(
            {
                "output": {"message": {"role": "assistant", "content": [{"text": "ok"}]}},
                "stopReason": "end_turn",
                "usage": {"inputTokens": 10, "outputTokens": 2},
            }
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    p = BedrockConverseProvider(
        "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        api_key="ABSK-test",
        base_url="https://bedrock.example.test",
        max_retries=1,
        retry_backoff_seconds=0.0,
    )
    resp = p.complete([{"role": "user", "content": "hi"}], temperature=0.0, max_output_tokens=64)
    assert resp.content == "ok"
    assert calls == 3
