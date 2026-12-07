"""Amazon Bedrock Converse provider for CogMemBench (stdlib HTTP, zero extra deps).

Matches ``mindgraph-rs/src/bedrock_chat.rs`` and ``mindgraph_benchmarks/bedrock.py``:
  * Bearer token: ``MINDGRAPH_BEDROCK_API_KEY`` -> ``AWS_BEARER_TOKEN_BEDROCK``.
  * Region: ``MINDGRAPH_BEDROCK_REGION`` -> ``AWS_REGION`` -> ``us-east-1``.
  * Optional base URL override: ``MINDGRAPH_BEDROCK_BASE_URL``.
  * Explicit ``inferenceConfig.maxTokens`` on every call; omits ``temperature`` for
    Claude 5+ models (mandatory adaptive reasoning) and self-heals bounded HTTP 400
    capability rejections (``temperature``, ``cachePoint``, ``maxTokens`` ceiling).
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .base import ProviderResponse, ToolCall

DEFAULT_BEDROCK_REGION = "us-east-1"
MIN_EXPLICIT_CACHE_SYSTEM_BYTES = 4_096

BEDROCK_MODEL_IDS: dict[str, str] = {
    "anthropic/claude-opus-5.5": "us.anthropic.claude-opus-5-5",
    "anthropic/claude-sonnet-5.5": "us.anthropic.claude-sonnet-5-5",
    "anthropic/claude-haiku-5.5": "us.anthropic.claude-haiku-5-5",
    "anthropic/claude-opus-5": "us.anthropic.claude-opus-5",
    "anthropic/claude-sonnet-5": "us.anthropic.claude-sonnet-5",
    "anthropic/claude-haiku-5": "us.anthropic.claude-haiku-5",
    "anthropic/claude-opus-4.6": "us.anthropic.claude-opus-4-6-v1",
    "anthropic/claude-sonnet-4.6": "us.anthropic.claude-sonnet-4-6",
    "anthropic/claude-haiku-4.5": "us.anthropic.claude-haiku-4-5-20251001-v1:0",
    "anthropic/claude-haiku-4-5-20251001": "us.anthropic.claude-haiku-4-5-20251001-v1:0",
}

_RUST_BEDROCK_STANDARD_SLUGS: frozenset[str] = frozenset(
    {
        "anthropic/claude-opus-5.5",
        "anthropic/claude-sonnet-5.5",
        "anthropic/claude-haiku-5.5",
        "anthropic/claude-opus-4.6",
        "anthropic/claude-sonnet-4.6",
        "anthropic/claude-haiku-4.5",
    }
)

_BEDROCK_ID_TO_STANDARD: dict[str, str] = {
    bedrock_id.lower(): slug for slug, bedrock_id in BEDROCK_MODEL_IDS.items()
}
for _slug, _bid in list(BEDROCK_MODEL_IDS.items()):
    _bare = _bid.lower()
    for _geo in ("us.", "eu.", "apac.", "global."):
        if _bare.startswith(_geo):
            _tail = _bare[len(_geo) :]
            _BEDROCK_ID_TO_STANDARD.setdefault(_tail, _slug)
            for _alt in ("us.", "eu.", "apac.", "global."):
                _BEDROCK_ID_TO_STANDARD.setdefault(f"{_alt}{_tail}", _slug)

BEDROCK_PRICING_USD_PER_M: dict[str, dict[str, float]] = {
    "anthropic/claude-opus-5.5": {"input": 5.00, "output": 25.00, "cached": 0.50, "cache_write": 6.25},
    "anthropic/claude-sonnet-5.5": {"input": 3.00, "output": 15.00, "cached": 0.30, "cache_write": 3.75},
    "anthropic/claude-haiku-5.5": {"input": 0.10, "output": 0.50, "cached": 0.01, "cache_write": 0.125},
    "anthropic/claude-opus-5": {"input": 5.00, "output": 25.00, "cached": 0.50, "cache_write": 6.25},
    "anthropic/claude-sonnet-5": {"input": 3.00, "output": 15.00, "cached": 0.30, "cache_write": 3.75},
    "anthropic/claude-haiku-5": {"input": 0.10, "output": 0.50, "cached": 0.01, "cache_write": 0.125},
    "anthropic/claude-opus-4.6": {"input": 5.00, "output": 25.00, "cached": 0.50, "cache_write": 6.25},
    "anthropic/claude-sonnet-4.6": {"input": 3.00, "output": 15.00, "cached": 0.30, "cache_write": 3.75},
    "anthropic/claude-haiku-4.5": {"input": 1.00, "output": 5.00, "cached": 0.10, "cache_write": 1.25},
    "anthropic/claude-haiku-4-5-20251001": {"input": 1.00, "output": 5.00, "cached": 0.10, "cache_write": 1.25},
}

_BEDROCK_PREFIXES = (
    "us.",
    "eu.",
    "apac.",
    "global.",
    "anthropic.",
    "amazon.",
    "meta.",
    "mistral.",
    "cohere.",
    "deepseek.",
    "ai21.",
    "stability.",
)

_SERVER_ROUTED_MODEL_ENV_EXACT = frozenset(
    {
        "MINDGRAPH_LLM_MODEL",
        "MINDGRAPH_W1_TRIAGE_MODEL",
        "MINDGRAPH_W1_CONFIRM_MODEL",
    }
)
_SERVER_ROUTED_MODEL_ENV_PREFIX = "MINDGRAPH_LLM_MODEL_"


@dataclass(frozen=True)
class ModelRoute:
    platform: str  # "bedrock" | "openrouter"
    platform_model: str
    explicit: bool
    original: str


def resolve_bedrock_api_key(env: Mapping[str, str] | None = None) -> str | None:
    source = os.environ if env is None else env
    for key in ("MINDGRAPH_BEDROCK_API_KEY", "AWS_BEARER_TOKEN_BEDROCK"):
        val = source.get(key, "").strip()
        if val:
            return val
    return None


def resolve_bedrock_region(env: Mapping[str, str] | None = None) -> str:
    source = os.environ if env is None else env
    for key in ("MINDGRAPH_BEDROCK_REGION", "AWS_REGION"):
        val = source.get(key, "").strip()
        if val:
            return val
    return DEFAULT_BEDROCK_REGION


def resolve_bedrock_base_url(
    region: str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    source = os.environ if env is None else env
    override = source.get("MINDGRAPH_BEDROCK_BASE_URL", "").strip()
    if override:
        return override.rstrip("/")
    eff_region = (region or resolve_bedrock_region(source)).strip() or DEFAULT_BEDROCK_REGION
    return f"https://bedrock-runtime.{eff_region}.amazonaws.com"


def build_converse_url(
    model_id: str,
    *,
    region: str | None = None,
    base_url: str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    trimmed = model_id.strip()
    if not trimmed:
        raise ValueError("Bedrock model_id must not be empty")
    base = base_url.rstrip("/") if base_url else resolve_bedrock_base_url(region=region, env=env)
    encoded = urllib.parse.quote(trimmed, safe="-_.~")
    return f"{base}/model/{encoded}/converse"


def prefer_bedrock_enabled(env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get("MINDGRAPH_PREFER_BEDROCK", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    return resolve_bedrock_api_key(source) is not None


def is_bedrock_model_id(model: str) -> bool:
    trimmed = model.strip()
    if not trimmed:
        return False
    lower = trimmed.lower()
    if lower.startswith("bedrock:") or lower.startswith("arn:aws:bedrock:"):
        return True
    if "/" in lower:
        return False
    return any(lower.startswith(prefix) for prefix in _BEDROCK_PREFIXES)


def canonical_model_name(model: str) -> str:
    trimmed = model.strip()
    lower = trimmed.lower()
    for prefix in ("bedrock:", "openrouter:"):
        if lower.startswith(prefix):
            trimmed = trimmed[len(prefix) :].strip()
            lower = trimmed.lower()
            break
    if lower.startswith("arn:aws:bedrock:") and "/" in trimmed:
        trimmed = trimmed.rsplit("/", 1)[-1].strip()
        lower = trimmed.lower()
    return _BEDROCK_ID_TO_STANDARD.get(lower, trimmed)


def resolve_model_route(
    model: str,
    *,
    prefer_bedrock: bool | None = None,
    env: Mapping[str, str] | None = None,
) -> ModelRoute:
    trimmed = model.strip()
    lower = trimmed.lower()
    if lower.startswith("openrouter:"):
        rest = trimmed[len("openrouter:") :].strip()
        if not rest:
            raise ValueError(f"model {model!r} names no model after 'openrouter:'")
        return ModelRoute(platform="openrouter", platform_model=rest, explicit=True, original=model)
    if lower.startswith("bedrock:"):
        rest = trimmed[len("bedrock:") :].strip()
        if not rest:
            raise ValueError(f"model {model!r} names no model after 'bedrock:'")
        rest_lower = rest.lower()
        if "/" in rest and not rest_lower.startswith("arn:"):
            mapped = BEDROCK_MODEL_IDS.get(rest_lower)
            if mapped is None:
                raise ValueError(
                    f"no Bedrock ID is known for {rest!r} (model {model!r}): "
                    "add it to BEDROCK_MODEL_IDS or pass the Bedrock ID directly"
                )
            platform_model = mapped
        else:
            platform_model = rest
        return ModelRoute(platform="bedrock", platform_model=platform_model, explicit=True, original=model)
    if is_bedrock_model_id(trimmed):
        return ModelRoute(platform="bedrock", platform_model=trimmed, explicit=False, original=model)

    use_bedrock = prefer_bedrock_enabled(env) if prefer_bedrock is None else prefer_bedrock
    if use_bedrock and lower in BEDROCK_MODEL_IDS:
        return ModelRoute(
            platform="bedrock",
            platform_model=BEDROCK_MODEL_IDS[lower],
            explicit=False,
            original=model,
        )
    return ModelRoute(platform="openrouter", platform_model=trimmed, explicit=False, original=model)


def rewrite_server_env_for_bedrock(
    server_env: Mapping[str, str],
    *,
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Promote Bedrock-eligible Claude seats in ``mindgraph-server`` env to ``bedrock:``."""
    source = os.environ if env is None else env
    out = {str(k): str(v) for k, v in server_env.items()}
    merged = {**source, **out}
    if not prefer_bedrock_enabled(merged) or resolve_bedrock_api_key(merged) is None:
        return out
    promoted = False
    for key, raw_val in list(out.items()):
        if not (key in _SERVER_ROUTED_MODEL_ENV_EXACT or key.startswith(_SERVER_ROUTED_MODEL_ENV_PREFIX)):
            continue
        val = raw_val.strip()
        lower = val.lower()
        if not val or lower.startswith(("bedrock:", "openrouter:")):
            continue
        if lower in BEDROCK_MODEL_IDS:
            if lower in _RUST_BEDROCK_STANDARD_SLUGS:
                out[key] = f"bedrock:{val}"
            else:
                out[key] = f"bedrock:{BEDROCK_MODEL_IDS[lower]}"
            promoted = True
    if promoted:
        out.setdefault("MINDGRAPH_BEDROCK_REGION", resolve_bedrock_region(merged))
    return out


def model_supports_temperature(model_id: str) -> bool:
    """Claude 5+ models on Bedrock reject ``temperature`` (adaptive reasoning is mandatory)."""
    lower = model_id.strip().lower()
    tail = lower.rsplit("/", 1)[-1]
    pos = tail.find("claude-")
    if pos < 0:
        return True
    rest = tail[pos + len("claude-") :]
    for seg in re.split(r"[-.]", rest):
        if seg and len(seg) <= 2 and seg.isdigit():
            return int(seg) < 5
    return True


def estimate_bedrock_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    *,
    cached_tokens: int = 0,
    cache_write_tokens: int = 0,
    input_cost_per_million: float | None = None,
    output_cost_per_million: float | None = None,
) -> float | None:
    if input_cost_per_million is not None and output_cost_per_million is not None:
        return (
            input_tokens * float(input_cost_per_million)
            + output_tokens * float(output_cost_per_million)
        ) / 1_000_000.0
    entry = BEDROCK_PRICING_USD_PER_M.get(canonical_model_name(model).lower())
    if entry is None:
        return None
    uncached = max(0, input_tokens - cached_tokens - cache_write_tokens)
    return (
        uncached * entry["input"]
        + cached_tokens * entry.get("cached", entry["input"])
        + cache_write_tokens * entry.get("cache_write", entry["input"])
        + output_tokens * entry["output"]
    ) / 1_000_000.0


def _serialize_content_blocks(content: Any) -> list[dict[str, Any]]:
    if content is None:
        return []
    if isinstance(content, str):
        return [{"text": content}] if content else []
    if isinstance(content, list):
        blocks: list[dict[str, Any]] = []
        for item in content:
            if isinstance(item, str) and item:
                blocks.append({"text": item})
            elif isinstance(item, dict) and item.get("text"):
                blocks.append({"text": str(item["text"])})
        return blocks
    text = str(content)
    return [{"text": text}] if text else []


def _serialize_tool_config(tools: Sequence[Mapping[str, Any]] | None) -> dict[str, Any] | None:
    if not tools:
        return None
    converse_tools: list[dict[str, Any]] = []
    for tool in tools:
        fn = tool.get("function") if isinstance(tool, Mapping) and "function" in tool else tool
        if not isinstance(fn, Mapping):
            continue
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        spec: dict[str, Any] = {
            "name": name,
            "inputSchema": {"json": fn.get("parameters") or {"type": "object", "properties": {}}},
        }
        if fn.get("description"):
            spec["description"] = str(fn["description"])
        converse_tools.append({"toolSpec": spec})
    if not converse_tools:
        return None
    return {"tools": converse_tools, "toolChoice": {"auto": {}}}


def _parse_max_tokens_ceiling(body_text: str, sent: int) -> int | None:
    low = body_text.lower()
    if "maxtokens" not in low and "max_tokens" not in low:
        return None
    if not any(tok in low for tok in ("maximum", "exceed", "less than", "<=", "at most", "limit")):
        return None
    candidates = [int(tok) for tok in re.findall(r"\d+", body_text) if 1024 <= int(tok) < sent]
    if candidates:
        return max(candidates)
    return 64_000 if sent > 64_000 else None


class BedrockConverseProvider:
    """``ModelProvider`` backed by Amazon Bedrock Converse REST API."""

    def __init__(
        self,
        model: str,
        *,
        api_key: str | None = None,
        region: str | None = None,
        base_url: str | None = None,
        timeout: float = 90.0,
        omit_temperature: bool = False,
        max_retries: int = 3,
        retry_backoff_seconds: float = 1.0,
        input_cost_per_million: float | None = None,
        output_cost_per_million: float | None = None,
        prompt_cache: bool = False,
    ) -> None:
        route = resolve_model_route(model, prefer_bedrock=True)
        if route.platform != "bedrock":
            raise ValueError(
                f"model {model!r} does not resolve to an Amazon Bedrock model ID"
            )
        self.configured_model = model
        self.model_id = route.platform_model
        resolved_key = (api_key or resolve_bedrock_api_key() or "").strip()
        if not resolved_key:
            raise RuntimeError(
                "Bedrock provider requires MINDGRAPH_BEDROCK_API_KEY or AWS_BEARER_TOKEN_BEDROCK"
            )
        self.api_key = resolved_key
        self.region = (region or resolve_bedrock_region()).strip() or DEFAULT_BEDROCK_REGION
        self.base_url = (
            base_url.rstrip("/")
            if base_url
            else resolve_bedrock_base_url(region=self.region)
        )
        self.timeout = timeout
        self.omit_temperature = omit_temperature or not model_supports_temperature(self.model_id)
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds
        self.input_cost_per_million = input_cost_per_million
        self.output_cost_per_million = output_cost_per_million
        self.prompt_cache = prompt_cache

    def request_body(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0,
        max_output_tokens: int = 1024,
    ) -> tuple[dict[str, Any], dict[str, bool]]:
        system_blocks: list[dict[str, Any]] = []
        emitted_cache_point = False
        converse_messages: list[tuple[str, list[dict[str, Any]]]] = []

        def append_msg(role: str, blocks: list[dict[str, Any]]) -> None:
            if not blocks:
                return
            if converse_messages and converse_messages[-1][0] == role:
                converse_messages[-1][1].extend(blocks)
            else:
                converse_messages.append((role, list(blocks)))

        for msg in messages:
            role = str(msg.get("role") or "user").strip().lower()
            if role == "system":
                for blk in _serialize_content_blocks(msg.get("content")):
                    system_blocks.append(blk)
                    if (
                        self.prompt_cache
                        and len(blk.get("text", "").encode("utf-8")) >= MIN_EXPLICIT_CACHE_SYSTEM_BYTES
                    ):
                        system_blocks.append({"cachePoint": {"type": "default"}})
                        emitted_cache_point = True
                continue
            if role == "tool":
                tool_use_id = str(msg.get("tool_call_id") or msg.get("id") or "tool_call")
                text = str(msg.get("content") or "")
                append_msg(
                    "user",
                    [{"toolResult": {"toolUseId": tool_use_id, "content": [{"text": text}]}}],
                )
                continue
            if role == "assistant":
                blocks = _serialize_content_blocks(msg.get("content"))
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    raw_args = fn.get("arguments", "{}")
                    if isinstance(raw_args, str):
                        try:
                            parsed = json.loads(raw_args) if raw_args.strip() else {}
                        except json.JSONDecodeError:
                            parsed = {"_malformed": raw_args}
                    elif isinstance(raw_args, Mapping):
                        parsed = dict(raw_args)
                    else:
                        parsed = {}
                    blocks.append(
                        {
                            "toolUse": {
                                "toolUseId": str(tc.get("id") or "tool_call"),
                                "name": str(fn.get("name") or ""),
                                "input": parsed,
                            }
                        }
                    )
                append_msg("assistant", blocks)
                continue
            append_msg("user", _serialize_content_blocks(msg.get("content")))

        if not converse_messages:
            raise ValueError("Bedrock Converse requires at least one non-system message")

        body: dict[str, Any] = {
            "messages": [{"role": r, "content": c} for r, c in converse_messages],
            "inferenceConfig": {"maxTokens": int(max_output_tokens)},
        }
        if system_blocks:
            body["system"] = system_blocks
        emitted_temperature = False
        if not self.omit_temperature:
            body["inferenceConfig"]["temperature"] = float(temperature)
            emitted_temperature = True
        tool_cfg = _serialize_tool_config(tools)
        if tool_cfg is not None:
            body["toolConfig"] = tool_cfg
        return body, {"cache_point": emitted_cache_point, "temperature": emitted_temperature}

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0,
        max_output_tokens: int = 1024,
    ) -> ProviderResponse:
        body, flags = self.request_body(
            messages, tools=tools, temperature=temperature, max_output_tokens=max_output_tokens
        )
        endpoint = build_converse_url(self.model_id, region=self.region, base_url=self.base_url)
        retry_attempts = 0
        total_attempts = 0
        heals = 0
        while True:
            total_attempts += 1
            request = urllib.request.Request(
                endpoint,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.loads(response.read())
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode(errors="replace")
                if exc.code == 400 and heals < 3:
                    low = detail.lower()
                    if flags.get("cache_point") and (
                        "cachepoint" in low or "cache_point" in low or "prompt cach" in low
                    ):
                        body["system"] = [b for b in body.get("system", []) if "cachePoint" not in b]
                        flags["cache_point"] = False
                        heals += 1
                        continue
                    if flags.get("temperature") and "temperature" in low:
                        body["inferenceConfig"].pop("temperature", None)
                        flags["temperature"] = False
                        self.omit_temperature = True
                        heals += 1
                        continue
                    sent_max = int(body["inferenceConfig"].get("maxTokens") or 0)
                    clamped = _parse_max_tokens_ceiling(detail, sent_max) if sent_max else None
                    if clamped is not None and clamped < sent_max:
                        body["inferenceConfig"]["maxTokens"] = clamped
                        heals += 1
                        continue
                retryable = exc.code in (408, 429) or 500 <= exc.code < 600
                retry_attempts += 1
                if not retryable or retry_attempts > self.max_retries:
                    raise RuntimeError(
                        f"Bedrock HTTP {exc.code} after {total_attempts} attempt(s): {detail[:500]}"
                    ) from exc
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    delay = float(retry_after) if retry_after else 0.0
                except ValueError:
                    delay = 0.0
                time.sleep(max(delay, self.retry_backoff_seconds * (2 ** (retry_attempts - 1))))
            except (urllib.error.URLError, TimeoutError) as exc:
                retry_attempts += 1
                if retry_attempts > self.max_retries:
                    raise RuntimeError(
                        f"Bedrock transport error after {total_attempts} attempt(s): {exc}"
                    ) from exc
                time.sleep(self.retry_backoff_seconds * (2 ** (retry_attempts - 1)))

        output = data.get("output") or {}
        message = output.get("message") or {}
        blocks = message.get("content") or []
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in blocks:
            if not isinstance(block, Mapping):
                continue
            if isinstance(block.get("text"), str):
                text_parts.append(block["text"])
            tool_use = block.get("toolUse")
            if isinstance(tool_use, Mapping):
                raw_input = tool_use.get("input")
                args = dict(raw_input) if isinstance(raw_input, Mapping) else {}
                calls.append(
                    ToolCall(
                        id=str(tool_use.get("toolUseId") or ""),
                        name=str(tool_use.get("name") or ""),
                        arguments=args,
                    )
                )

        usage = data.get("usage") or {}
        uncached = int(usage.get("inputTokens") or 0)
        cached = int(usage.get("cacheReadInputTokens") or 0)
        cache_write = int(usage.get("cacheWriteInputTokens") or 0)
        total_input = uncached + cached + cache_write
        output_tokens = int(usage.get("outputTokens") or 0)
        cost_usd = estimate_bedrock_cost(
            self.model_id,
            total_input,
            output_tokens,
            cached_tokens=cached,
            cache_write_tokens=cache_write,
            input_cost_per_million=self.input_cost_per_million,
            output_cost_per_million=self.output_cost_per_million,
        )
        return ProviderResponse(
            content="".join(text_parts),
            tool_calls=calls,
            input_tokens=total_input,
            output_tokens=output_tokens,
            reasoning_tokens=None,
            cost_usd=cost_usd,
            model=self.model_id,
            raw={
                "stopReason": data.get("stopReason"),
                "usage": usage,
                "attempts": total_attempts,
                "provider": "bedrock",
            },
        )
