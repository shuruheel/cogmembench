from __future__ import annotations

import json

from cogmembench.providers import OpenAICompatibleProvider


def test_openrouter_request_is_pinned_and_does_not_duplicate_v1(monkeypatch):
    captured = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps(
                {
                    "id": "generation-1",
                    "model": "qwen/qwen3-32b",
                    "choices": [{"message": {"content": "{}"}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 1, "cost": 0.00001},
                }
            ).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider(
        "qwen/qwen3-32b",
        "https://openrouter.ai/api/v1",
        "test-key",
        provider_preferences={"only": ["deepinfra"], "allow_fallbacks": False},
        disable_reasoning=True,
    )
    response = provider.complete([{"role": "user", "content": "test"}])
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["body"]["provider"]["only"] == ["deepinfra"]
    assert captured["body"]["reasoning"]["enabled"] is False
    assert response.cost_usd == 0.00001
