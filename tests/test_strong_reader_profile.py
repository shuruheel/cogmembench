"""The strong-reader profile: pinned, reasoning on with an explicit effort. Never called."""

from __future__ import annotations

import json

import pytest

from cogmembench.config import load_config
from cogmembench.providers import OpenAICompatibleProvider
from cogmembench.providers.openai_reasoning import ReasoningOpenAICompatibleProvider
from cogmembench.runners import CognitiveV2Runner

IGNORED = ["openai/flex", "openai/fast"]
READERS = "models-readers.yaml"


def _catalog(profile: str) -> str:
    return READERS if profile == "strong-reader" else "models.yaml"


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self):
        return json.dumps(
            {
                "choices": [{"message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }
        ).encode()


def _capture(monkeypatch) -> dict:
    captured: dict = {}

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data)
        return _Response()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("PROVIDER_BASE_URL", raising=False)
    return captured


def _body(monkeypatch, profile: str) -> dict:
    captured = _capture(monkeypatch)
    provider, name = CognitiveV2Runner(model=profile, model_config=_catalog(profile))._provider()
    assert name == "openrouter"
    provider.complete([{"role": "user", "content": "q"}], max_output_tokens=8)
    return captured["body"]


def test_strong_reader_is_pinned_with_explicit_reasoning() -> None:
    profile = load_config(READERS)["strong-reader"]
    assert profile == {
        "provider": "openrouter",
        "model": "openai/gpt-5.5",
        "provider_only": "openai",
        "provider_ignore": IGNORED,
        "temperature": 0,
        "omit_temperature": True,
        "reasoning_effort": "medium",
        "max_output_tokens": 8192,
        "input_cost_per_million": 5.00,
        "output_cost_per_million": 30.00,
    }


def test_reasoning_effort_reaches_the_request_body(monkeypatch) -> None:
    body = _body(monkeypatch, "strong-reader")
    assert body["model"] == "openai/gpt-5.5"
    assert body["reasoning"] == {"effort": "medium"}
    assert body["provider"] == {
        "only": ["openai"],
        "allow_fallbacks": False,
        "require_parameters": True,
        "ignore": IGNORED,
    }
    assert "temperature" not in body


def test_existing_profiles_send_the_same_body(monkeypatch) -> None:
    assert _body(monkeypatch, "strong-model") == {
        "model": "openai/gpt-5.4-mini",
        "messages": [{"role": "user", "content": "q"}],
        "max_tokens": 8,
        "provider": {"only": ["openai"], "allow_fallbacks": False, "require_parameters": True},
    }
    assert _body(monkeypatch, "open-model") == {
        "model": "qwen/qwen3-32b",
        "messages": [{"role": "user", "content": "q"}],
        "max_tokens": 8,
        "temperature": 0,
        "provider": {"only": ["deepinfra"], "allow_fallbacks": False, "require_parameters": True},
    }


def test_reasoning_effort_and_disable_reasoning_conflict() -> None:
    with pytest.raises(ValueError, match="cannot both"):
        ReasoningOpenAICompatibleProvider(
            "m", "https://x.test/v1", "k", reasoning_effort="low", disable_reasoning=True
        )
    with pytest.raises(ValueError, match="unknown reasoning effort"):
        ReasoningOpenAICompatibleProvider("m", "https://x.test/v1", "k", reasoning_effort="max")


class _RichResponse(_Response):
    def read(self):
        return json.dumps(
            {
                "id": "gen-1",
                "model": "openai/gpt-5.5",
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {"id": "c1", "function": {"name": "f", "arguments": "{bad"}}
                            ],
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 7,
                    "completion_tokens": 9,
                    "cost": 0.001,
                    "completion_tokens_details": {"reasoning_tokens": 5},
                },
            }
        ).encode()


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"omit_temperature": True},
        {"provider_preferences": {"only": ["openai"], "allow_fallbacks": False}},
    ],
)
def test_the_subclass_matches_the_locked_base_except_reasoning(monkeypatch, options) -> None:
    # openai_compatible.py is pinned by a protocol lock; the subclass repeats its send and
    # parse steps. This catches a base change that is not repeated.
    sent = []

    def fake_urlopen(request, timeout):
        sent.append((request.full_url, dict(request.header_items()), json.loads(request.data)))
        return _RichResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    args = ("openai/gpt-5.5", "https://openrouter.ai/api/v1", "k")
    call = {
        "tools": [{"type": "function", "function": {"name": "f"}}],
        "temperature": 0.3,
        "max_output_tokens": 64,
    }
    messages = [{"role": "user", "content": "q"}]
    base = OpenAICompatibleProvider(*args, **options).complete(messages, **call)
    effort = ReasoningOpenAICompatibleProvider(*args, reasoning_effort="high", **options).complete(
        messages, **call
    )
    (url_a, headers_a, body_a), (url_b, headers_b, body_b) = sent
    assert body_b.pop("reasoning") == {"effort": "high"}
    assert (url_a, headers_a, body_a) == (url_b, headers_b, body_b)
    assert base == effort
    assert effort.reasoning_tokens == 5 and effort.tool_calls[0].arguments == {"_malformed": "{bad"}


def test_the_qualification_config_hash_tells_the_readers_apart() -> None:
    from cogmembench.validation.reader_qualification import reader_config, reader_config_sha256

    models = {**load_config("models.yaml"), **load_config(READERS)}
    assert "strong-reader" not in load_config("models.yaml")  # protocol-locked; left alone
    strong = reader_config("strong-reader", models["strong-reader"], "canonical-v1", "silent")
    assert strong["reasoning_effort"] == "medium"
    assert strong["provider_ignore"] == IGNORED
    other = reader_config("strong-model", models["strong-model"], "canonical-v1", "silent")
    assert reader_config_sha256(strong) != reader_config_sha256(other)


class _FakeReader:
    model_id = "openai/gpt-5.5"

    def complete(self, messages, *, tools=None, temperature=0, max_output_tokens=1024):
        from cogmembench.providers import ProviderResponse

        return ProviderResponse(content="{}", input_tokens=1, output_tokens=1, model=self.model_id)


def _routing(tmp_path, monkeypatch, profile: str) -> dict:
    from cogmembench.scenarios.generators import generate_decision_lineage
    from cogmembench.scenarios.schema import save_jsonl

    suite = tmp_path / f"{profile}.jsonl"
    save_jsonl(suite, [generate_decision_lineage(42, variants=1)[0]])
    monkeypatch.setattr(CognitiveV2Runner, "_provider", lambda self: (_FakeReader(), "openrouter"))
    manifest = CognitiveV2Runner(
        model=profile,
        model_config=_catalog(profile),
        operating_mode="natural",
        conditions=["transcript-full"],
        run_id=profile,
        results_root=tmp_path,
    ).run(suite)
    return manifest["provider_routing"]


def test_the_manifest_records_ignore_and_effort_only_when_set(tmp_path, monkeypatch) -> None:
    assert _routing(tmp_path, monkeypatch, "strong-reader") == {
        "only": "openai",
        "allow_fallbacks": False,
        "require_parameters": True,
        "ignore": IGNORED,
        "reasoning_effort": "medium",
    }
    assert _routing(tmp_path, monkeypatch, "strong-model") == {
        "only": "openai",
        "allow_fallbacks": False,
        "require_parameters": True,
    }
