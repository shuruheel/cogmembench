from __future__ import annotations

import hashlib
import json
import os
import random
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..agents import (
    OBSERVATION_TURNS,
    RECURSIVE_LIFECYCLE_POLICIES,
    RECURSIVE_SELECTION_POLICIES,
    SYSTEM_PROMPTS,
    CognitiveAgentTrialExecutor,
    CognitiveVerticalSliceExecutor,
    DecisionLineageOracleExecutor,
    RecursiveInvestigationOracleExecutor,
)
from ..config import ROOT, load_config
from ..evaluators import (
    evaluate_cognitive_v2,
    evaluate_decision_lineage_v2,
    evaluate_outcome_v2,
    evaluate_recursive_v2,
)
from ..evaluators.outcome_v2 import SCORING_VERSION, SCORING_VERSIONS
from ..memory import OpenAIEmbeddingProvider
from ..providers import BedrockConverseProvider, DeterministicProvider, OpenAICompatibleProvider
from ..providers.bedrock import (
    resolve_bedrock_api_key,
    resolve_bedrock_base_url,
    resolve_model_route,
)
from ..providers.openai_reasoning import ReasoningOpenAICompatibleProvider
from ..reports import build_steering_report, render_steering_markdown
from ..scenarios.schema import Scenario, load_jsonl
from ..substrate import (
    ABLATION_SPECS,
    AblatedSubstrateAdapter,
    AblationFeature,
    CogneeRecordStore,
    ContentSearchAdapter,
    DeterministicHashEmbeddingProvider,
    FlatSubstrateAdapter,
    HybridSubstrateAdapter,
    MappedJournalSubstrateAdapter,
    Mem0OSSRecordStore,
    MindGraphNativeSearchRecordStore,
    MindGraphNaturalAdapter,
    MindGraphRecordStore,
    ReferenceSubstrateAdapter,
    SummarySubstrateAdapter,
    SupermemoryNaturalAdapter,
    UnsupportedCapabilityError,
    VectorSubstrateAdapter,
    ZepCloudRecordStore,
    ablation_manifest,
)
from ..substrate.conditions import COGNITIVE_V2_CONDITIONS, CaptureMode, RetrievalPolicy
from ..substrate.dense_content import build_dense_content_adapter
from ..substrate.natural_vendors import NATURAL_VENDOR_ADAPTERS, build_natural_vendor_adapter
from ..telemetry import EventLog
from ..telemetry.tokens import DEFAULT_COUNTER, active_counter
from ..validation import audit_adapter_portability
from ..validation.reader_qualification import (
    DEFAULT_POLICY,
    QUALIFICATION_DIR,
    QUALIFICATION_POLICIES,
    check_qualification,
    endpoint_of,
    reader_config,
    suite_answer_schema,
)
from .run import _repo_state

# The cost guard's conservative bound on one request. UTF-8 bytes stand in for input tokens
# (deliberately high), plus a fixed allowance for chat framing and provider wrappers, at the
# catalog prices, times a safety multiplier.
GUARD_FRAMING_TOKENS = 4_096
GUARD_SAFETY_MULTIPLIER = 2.0
# The agents' ``max_output_tokens`` (``agents.base`` and ``cognitive_agent_v2`` default).
AGENT_MAX_OUTPUT_TOKENS = 1024
# UTF-8 bytes per model token assumed when a request is known only by its token count.
BYTES_PER_TOKEN = 4


def conservative_request_usd(
    input_bytes: int,
    max_output_tokens: int,
    *,
    input_cost_per_million: float,
    output_cost_per_million: float,
    safety_multiplier: float = GUARD_SAFETY_MULTIPLIER,
) -> float:
    """The guard's upper bound, in USD, on a request of ``input_bytes`` serialized bytes."""
    input_token_upper_bound = input_bytes + GUARD_FRAMING_TOKENS
    catalog_cost = (
        input_token_upper_bound * input_cost_per_million
        + max_output_tokens * output_cost_per_million
    ) / 1_000_000
    return catalog_cost * safety_multiplier


def call_headroom_usd(
    input_tokens: int, *, input_cost_per_million: float, output_cost_per_million: float
) -> float:
    """The guard's bound on one call of about ``input_tokens`` input tokens; 0 when unpriced.

    The guard refuses a call whose bound would cross the run's cap, so a cap equal to the
    run's estimate refuses its last calls even when every call costs its estimate. A run's
    cap needs this much on top of its estimate for its largest request
    (``controls.run_headroom_usd``). Bytes are taken as ``BYTES_PER_TOKEN`` per token.
    """
    if input_cost_per_million <= 0 or output_cost_per_million <= 0:
        return 0.0
    return conservative_request_usd(
        BYTES_PER_TOKEN * max(int(input_tokens), 0),
        AGENT_MAX_OUTPUT_TOKENS,
        input_cost_per_million=input_cost_per_million,
        output_cost_per_million=output_cost_per_million,
    )


class _CostGuardedProvider:
    """Sequential provider wrapper that refuses requests which could cross a USD ceiling."""

    def __init__(
        self,
        provider: Any,
        *,
        budget_usd: float,
        input_cost_per_million: float,
        output_cost_per_million: float,
        safety_multiplier: float = GUARD_SAFETY_MULTIPLIER,
    ) -> None:
        if budget_usd <= 0:
            raise ValueError("inference cost limit must be positive")
        if input_cost_per_million <= 0 or output_cost_per_million <= 0:
            raise ValueError("cost-guarded real models require positive configured token prices")
        if safety_multiplier < 1:
            raise ValueError("cost guard safety multiplier must be at least one")
        self.provider = provider
        self.model_id = provider.model_id
        self.budget_usd = budget_usd
        self.input_cost_per_million = input_cost_per_million
        self.output_cost_per_million = output_cost_per_million
        self.safety_multiplier = safety_multiplier
        self.spent_usd = 0.0
        self.completed_requests = 0
        self.refused_requests = 0
        self.provider_cost_observations = 0

    def _request_upper_bound(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        max_output_tokens: int,
    ) -> float:
        # UTF-8 byte count is deliberately conservative relative to model token
        # count. The fixed allowance covers chat framing and provider wrappers.
        serialized = json.dumps(
            {"messages": messages, "tools": tools or []},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        return conservative_request_usd(
            len(serialized),
            max_output_tokens,
            input_cost_per_million=self.input_cost_per_million,
            output_cost_per_million=self.output_cost_per_million,
            safety_multiplier=self.safety_multiplier,
        )

    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0,
        max_output_tokens: int = 1024,
    ) -> Any:
        upper_bound = self._request_upper_bound(messages, tools, max_output_tokens)
        if self.spent_usd + upper_bound > self.budget_usd:
            self.refused_requests += 1
            raise RuntimeError(
                "inference_cost_limit_exceeded: refusing request whose conservative "
                f"upper bound ${upper_bound:.6f} exceeds remaining budget "
                f"${self.budget_usd - self.spent_usd:.6f}"
            )
        response = self.provider.complete(
            messages,
            tools=tools,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
        request_cost = response.cost_usd
        if request_cost is None:
            input_tokens = response.input_tokens
            output_tokens = response.output_tokens
            if input_tokens is None or output_tokens is None:
                raise RuntimeError(
                    "cost-guarded provider response omitted both USD cost and token usage"
                )
            request_cost = (
                input_tokens * self.input_cost_per_million
                + output_tokens * self.output_cost_per_million
            ) / 1_000_000
            response.cost_usd = request_cost
        else:
            self.provider_cost_observations += 1
        self.spent_usd += float(request_cost)
        self.completed_requests += 1
        if self.spent_usd > self.budget_usd:
            raise RuntimeError(
                "inference_cost_limit_exceeded: provider-reported spend crossed the run ceiling"
            )
        return response

    def report(self) -> dict[str, Any]:
        return {
            "limit_usd": self.budget_usd,
            "spent_usd": self.spent_usd,
            "remaining_usd": self.budget_usd - self.spent_usd,
            "completed_requests": self.completed_requests,
            "refused_requests": self.refused_requests,
            "provider_cost_observations": self.provider_cost_observations,
            "safety_multiplier": self.safety_multiplier,
            "price_assumption_per_million": {
                "input": self.input_cost_per_million,
                "output": self.output_cost_per_million,
            },
        }


# Every adapter ``CognitiveV2Runner`` accepts, in the order ``run-cognitive-v2 --adapter`` lists.
COGNITIVE_V2_ADAPTERS: tuple[str, ...] = (
    "reference",
    "flat",
    "bm25-content",
    "dense-content",
    "summary",
    "vector",
    "hybrid",
    "mindgraph-v2",
    "mindgraph-native-v2",
    "mindgraph-natural",
    "supermemory-natural",
    "mem0-natural",
    "zep-natural",
    "mem0-oss",
    "zep-cloud",
    "cognee",
)
MINDGRAPH_ADAPTERS = {"mindgraph-v2", "mindgraph-native-v2", "mindgraph-natural"}


def unsupported_capability(condition_id: str, manifest: Any) -> str | None:
    """Why ``condition_id`` cannot run on an adapter with this manifest, or ``None``.

    A treatment the substrate cannot perform is reported as absent. Running it anyway would
    record a runner error, or worse a zero, for something the substrate never claimed to do.
    """
    condition = COGNITIVE_V2_CONDITIONS[condition_id]
    required = {
        CaptureMode.AUTOMATIC: "automatic_capture",
        CaptureMode.AGENT_DIRECTED: "agent_directed_capture",
        CaptureMode.ORACLE: "oracle_capture",
    }.get(condition.capture_mode)
    if required is None or bool(getattr(manifest, required)):
        return None
    return f"adapter does not expose {required}"


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "value"):
        return value.value
    return value


def replicate_trial(trial: dict[str, Any], k: int) -> dict[str, Any]:
    """Shallow copy of ``trial`` whose answers are agent replicate ``k`` (1-based).

    Replicate ``k`` is the ``k``-th extra answer the agent gave on the same context at each
    checkpoint (``answer_replicates``). The final ``answer`` is the last checkpoint's.
    """
    replicates = trial.get("answer_replicates") or {}
    if k < 1:
        raise ValueError("replicate index starts at 1; replicate 0 is the primary trial")
    answers = dict(trial.get("answers") or {})
    for checkpoint, values in replicates.items():
        if len(values) < k:
            raise ValueError(f"checkpoint {checkpoint!r} has {len(values)} replicates, not {k}")
        answers[checkpoint] = values[k - 1]
    copy = dict(trial)
    copy["answers"] = answers
    if answers:
        copy["answer"] = answers[list(answers)[-1]]
    return copy


@dataclass
class RunState:
    """An open run: what ``run_trial`` needs and ``close_run`` finishes."""

    scenario_path: Path
    scenarios: list[Scenario]
    provider: Any
    provider_name: str
    trace: EventLog
    schedule: list[tuple[Scenario, str]]
    manifest: dict[str, Any]
    adapter_manifest: Any
    evaluated_rows: list[dict[str, Any]] = field(default_factory=list)


def _scenario_stratum(scenario: Scenario) -> dict[str, Any]:
    hidden = scenario.hidden_world
    incident = hidden.get("incident_world", {})
    metadata: dict[str, Any] = {
        "scenario_seed": scenario.public.seed,
        "scenario_variant": scenario.public.variant,
        "difficulty_tier": hidden.get("difficulty_tier")
        or incident.get("difficulty_tier", "unspecified"),
        "realization_pattern": hidden.get("realization_pattern")
        or incident.get("realization_pattern", "unspecified"),
    }
    if scenario.public.family == "recursive_investigation":
        metadata.update(
            {
                "derivation_depth": hidden["derivation_depth"],
                "derivation_breadth": hidden["derivation_breadth"],
                "premise_count": hidden["rederivability_control"]["premise_session_count"],
            }
        )
    elif scenario.public.family == "decision_lineage":
        metadata["decision_context_count"] = len(hidden["decision_context_ids"])
    elif scenario.public.family == "bitemporal_belief_revision":
        metadata["event_count"] = len(scenario.public.events)
    return metadata


class CognitiveV2Runner:
    """Balanced, manifest-producing runner for cognitive-v2 treatment cells."""

    def __init__(
        self,
        *,
        model: str = "deterministic-v1",
        conditions: list[str] | None = None,
        adapter: str = "reference",
        base_seed: int = 42,
        run_id: str | None = None,
        results_root: Path | None = None,
        provider_base_url: str | None = None,
        retrieval_k: int = 8,
        retrieval_tokens: int = 1200,
        operating_mode: str = "matched-budget",
        scaffold_version: str = "canonical-v1",
        recursive_lifecycle_policy: str = "baseline",
        recursive_selection_policy: str = "adapter-default",
        observation_turns: str = "silent",
        ablation: str | None = None,
        max_inference_cost_usd: float | None = None,
        model_config: str = "models.yaml",
        capture_repository_state: bool | None = None,
        scoring_version: str = SCORING_VERSION,
        reader_qualification: str = DEFAULT_POLICY,
        reader_qualification_record: Path | None = None,
        extraction_index: int | None = None,
        agent_trials: int = 1,
        graph_saver: Any | None = None,
    ) -> None:
        self.conditions = conditions or list(COGNITIVE_V2_CONDITIONS)
        unknown = set(self.conditions) - set(COGNITIVE_V2_CONDITIONS)
        if unknown:
            raise ValueError(f"unknown cognitive-v2 conditions: {sorted(unknown)}")
        if extraction_index is not None and (
            isinstance(extraction_index, bool)
            or not isinstance(extraction_index, int)
            or extraction_index < 0
        ):
            raise ValueError("extraction_index must be a non-negative integer")
        if isinstance(agent_trials, bool) or not isinstance(agent_trials, int) or agent_trials < 1:
            raise ValueError("agent_trials must be a positive integer")
        if agent_trials > 1 and any(
            condition == "oracle-passive"
            or COGNITIVE_V2_CONDITIONS[condition].retrieval_policy is RetrievalPolicy.ACTIVE_PULL
            for condition in self.conditions
        ):
            raise ValueError(
                "agent trials per context need a context that does not depend on the answer"
            )
        self.extraction_index = extraction_index
        self.agent_trials = agent_trials
        if adapter not in COGNITIVE_V2_ADAPTERS:
            raise ValueError(f"unknown cognitive-v2 adapter: {adapter}")
        self.model = model
        config_root = (ROOT / "configs").resolve()
        self.model_config_path = (config_root / model_config).resolve()
        if not self.model_config_path.is_relative_to(config_root):
            raise ValueError("model config must resolve within configs/")
        self.model_config_name = self.model_config_path.relative_to(config_root).as_posix()
        self.model_config = load_config(self.model_config_name).get(model, {})
        self.adapter_name = adapter
        self.base_seed = base_seed
        self.provider_base_url = provider_base_url
        if retrieval_k <= 0 or retrieval_tokens <= 0:
            raise ValueError("retrieval_k and retrieval_tokens must be positive")
        if operating_mode not in {"matched-budget", "natural"}:
            raise ValueError(f"unknown operating mode: {operating_mode}")
        if scaffold_version not in SYSTEM_PROMPTS:
            raise ValueError(f"unknown scaffold version: {scaffold_version}")
        if recursive_lifecycle_policy not in RECURSIVE_LIFECYCLE_POLICIES:
            raise ValueError(f"unknown recursive lifecycle policy: {recursive_lifecycle_policy}")
        if recursive_selection_policy not in RECURSIVE_SELECTION_POLICIES:
            raise ValueError(f"unknown recursive selection policy: {recursive_selection_policy}")
        self.retrieval_k = retrieval_k
        self.retrieval_tokens = retrieval_tokens
        self.operating_mode = operating_mode
        self.scaffold_version = scaffold_version
        self.recursive_lifecycle_policy = recursive_lifecycle_policy
        self.recursive_selection_policy = recursive_selection_policy
        if observation_turns not in OBSERVATION_TURNS:
            raise ValueError(f"unknown observation turn mode: {observation_turns}")
        self.observation_turns = observation_turns
        if scoring_version not in SCORING_VERSIONS:
            raise ValueError(f"unknown scoring version: {scoring_version}")
        if reader_qualification not in QUALIFICATION_POLICIES:
            raise ValueError(f"unknown reader qualification policy: {reader_qualification}")
        self.scoring_version = scoring_version
        self.reader_qualification = reader_qualification
        self.reader_qualification_record = (
            Path(reader_qualification_record) if reader_qualification_record else None
        )
        self.ablation = AblationFeature(ablation) if ablation else None
        if max_inference_cost_usd is not None and max_inference_cost_usd <= 0:
            raise ValueError("max inference cost must be positive")
        self.max_inference_cost_usd = max_inference_cost_usd
        self.graph_saver = graph_saver
        self._inference_cost_guard: _CostGuardedProvider | None = None
        self.run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-cognitive-v2")
        self.results_root = results_root or ROOT / "results"
        self.capture_repository_state = (
            results_root is None if capture_repository_state is None else capture_repository_state
        )
        self.raw_path = self.results_root / "raw" / f"{self.run_id}.jsonl"
        self.evaluated_path = self.results_root / "evaluated" / f"{self.run_id}.jsonl"
        self.trace_path = self.results_root / "traces" / f"{self.run_id}.jsonl"
        self.manifest_path = self.results_root / "raw" / f"{self.run_id}.manifest.json"
        self.steering_path = self.results_root / "aggregated" / f"{self.run_id}-steering.json"
        self.steering_markdown_path = (
            self.results_root / "aggregated" / f"{self.run_id}-steering.md"
        )

    def _uses_bedrock(self) -> bool:
        if self.model == "deterministic-v1":
            return False
        config = self.model_config
        provider_name = str(config.get("provider") or "").strip().lower()
        model_id = str(config.get("model", self.model))
        if provider_name == "bedrock":
            return True
        if provider_name == "deterministic":
            return False
        if provider_name == "openrouter":
            route = resolve_model_route(model_id, prefer_bedrock=False)
            return route.platform == "bedrock"
        return resolve_model_route(model_id).platform == "bedrock"

    def _base_url(self) -> str | None:
        if self._uses_bedrock():
            config = self.model_config
            return self.provider_base_url or resolve_bedrock_base_url(region=config.get("region"))
        base = self.provider_base_url or os.getenv("PROVIDER_BASE_URL")
        if os.getenv("OPENROUTER_API_KEY") and not base:
            base = "https://openrouter.ai/api/v1"
        return base

    def reader_config(self) -> dict[str, Any]:
        """The reader config the qualification gate hashes, endpoint included."""
        endpoint = None if self.model == "deterministic-v1" else endpoint_of(self._base_url())
        return reader_config(
            self.model,
            self.model_config,
            self.scaffold_version,
            self.observation_turns,
            endpoint=endpoint,
        )

    def _repetition_fields(self) -> dict[str, Any]:
        """Row and manifest keys for repeated extractions, agent trials and the budget counter,
        only when set (the word counter is the default and is not written)."""
        counter = active_counter()
        return {
            **({"budget_counter": counter} if counter != DEFAULT_COUNTER else {}),
            **(
                {"extraction_index": self.extraction_index}
                if self.extraction_index is not None
                else {}
            ),
            **({"agent_trials": self.agent_trials} if self.agent_trials > 1 else {}),
        }

    def _provider(self) -> tuple[Any, str]:
        if self.model == "deterministic-v1":
            return DeterministicProvider(), "deterministic"
        config = self.model_config
        model_id = str(config.get("model", self.model))
        if self._uses_bedrock():
            key = resolve_bedrock_api_key() or os.getenv("PROVIDER_API_KEY")
            if not key:
                raise RuntimeError(
                    "Bedrock model requires MINDGRAPH_BEDROCK_API_KEY or AWS_BEARER_TOKEN_BEDROCK"
                )
            base = self._base_url()
            provider: Any = BedrockConverseProvider(
                model_id,
                api_key=key,
                region=config.get("region"),
                base_url=base,
                timeout=float(os.getenv("COGMEMBENCH_PROVIDER_TIMEOUT_SECONDS", "180")),
                omit_temperature=bool(config.get("omit_temperature", False)),
                input_cost_per_million=config.get("input_cost_per_million"),
                output_cost_per_million=config.get("output_cost_per_million"),
            )
            if self.max_inference_cost_usd is not None:
                provider = _CostGuardedProvider(
                    provider,
                    budget_usd=self.max_inference_cost_usd,
                    input_cost_per_million=float(config.get("input_cost_per_million", 0)),
                    output_cost_per_million=float(config.get("output_cost_per_million", 0)),
                )
                self._inference_cost_guard = provider
            return provider, "bedrock"
        base = self._base_url()
        key = (
            os.getenv("OPENROUTER_API_KEY")
            or os.getenv("PROVIDER_API_KEY")
            or os.getenv("OPENAI_API_KEY")
        )
        if not base or not key:
            raise RuntimeError("real model requires a provider base URL and API key")
        openrouter = "openrouter.ai" in base
        configured_provider = config.get("provider_only")
        provider_preferences = None
        if openrouter and configured_provider:
            only = (
                [item.strip() for item in configured_provider.split(",") if item.strip()]
                if isinstance(configured_provider, str)
                else list(configured_provider)
            )
            provider_preferences = {
                "only": only,
                "allow_fallbacks": False,
                "require_parameters": True,
            }
            # Tags inside an allowed provider to skip (e.g. a cheaper flex tier). Only profiles
            # that set it send the key, so every other request body is unchanged.
            if config.get("provider_ignore"):
                provider_preferences["ignore"] = list(config["provider_ignore"])
        # Only a profile that sets ``reasoning_effort`` gets the subclass that sends it; every
        # other profile is built exactly as before.
        effort = config.get("reasoning_effort")
        or_model_id = resolve_model_route(model_id, prefer_bedrock=False).platform_model
        provider = (
            ReasoningOpenAICompatibleProvider if effort else OpenAICompatibleProvider
        )(
            or_model_id,
            base,
            key,
            timeout=float(os.getenv("COGMEMBENCH_PROVIDER_TIMEOUT_SECONDS", "180")),
            provider_preferences=provider_preferences,
            omit_temperature=bool(config.get("omit_temperature", False)),
            **({"reasoning_effort": str(effort)} if effort else {}),
        )
        if self.max_inference_cost_usd is not None:
            provider = _CostGuardedProvider(
                provider,
                budget_usd=self.max_inference_cost_usd,
                input_cost_per_million=float(config.get("input_cost_per_million", 0)),
                output_cost_per_million=float(config.get("output_cost_per_million", 0)),
            )
            self._inference_cost_guard = provider
        return provider, "openrouter" if openrouter else "openai-compatible"

    def _base_adapter(self):
        if self.adapter_name == "reference":
            return ReferenceSubstrateAdapter()
        if self.adapter_name == "flat":
            return FlatSubstrateAdapter()
        if self.adapter_name == "bm25-content":
            return ContentSearchAdapter()
        if self.adapter_name == "dense-content":
            return build_dense_content_adapter(self.model)
        if self.adapter_name == "summary":
            return SummarySubstrateAdapter(summary_tokens=self.retrieval_tokens)
        if self.adapter_name == "vector":
            return VectorSubstrateAdapter(self._embedding_provider())
        if self.adapter_name == "hybrid":
            return HybridSubstrateAdapter(self._embedding_provider())
        if self.adapter_name == "mindgraph-v2":
            return MappedJournalSubstrateAdapter(
                MindGraphRecordStore(
                    os.getenv("MINDGRAPH_BASE_URL", "http://127.0.0.1:18790"),
                    api_key=os.getenv("MINDGRAPH_API_KEY"),
                )
            )
        if self.adapter_name == "mindgraph-native-v2":
            return MappedJournalSubstrateAdapter(
                MindGraphNativeSearchRecordStore(
                    os.getenv("MINDGRAPH_BASE_URL", "http://127.0.0.1:18790"),
                    api_key=os.getenv("MINDGRAPH_API_KEY"),
                )
            )
        if self.adapter_name == "mindgraph-natural":
            return MindGraphNaturalAdapter.from_env()
        if self.adapter_name == "supermemory-natural":
            return SupermemoryNaturalAdapter.from_env()
        if self.adapter_name in NATURAL_VENDOR_ADAPTERS:
            return build_natural_vendor_adapter(self.adapter_name)
        if self.adapter_name == "mem0-oss":
            return MappedJournalSubstrateAdapter(
                Mem0OSSRecordStore(
                    os.getenv("MEM0_BASE_URL", "http://127.0.0.1:8000"),
                    api_key=os.getenv("MEM0_API_KEY"),
                )
            )
        if self.adapter_name == "cognee":
            return MappedJournalSubstrateAdapter(
                CogneeRecordStore(
                    os.getenv("COGNEE_BASE_URL", "http://127.0.0.1:8000"),
                    api_key=os.getenv("COGNEE_API_KEY"),
                )
            )
        api_key = os.getenv("ZEP_API_KEY")
        if not api_key:
            raise RuntimeError("zep-cloud adapter requires ZEP_API_KEY")
        return MappedJournalSubstrateAdapter(
            ZepCloudRecordStore(
                api_key,
                base_url=os.getenv("ZEP_API_URL", "https://api.getzep.com"),
            )
        )

    def _adapter(self):
        adapter = self._base_adapter()
        if self.ablation is not None:
            return AblatedSubstrateAdapter(adapter, self.ablation)
        return adapter

    def _disabled_tools(self) -> set[str]:
        if self.ablation is AblationFeature.NO_ACTIVE_RETRIEVAL:
            return {"substrate_retrieve"}
        if self.ablation is AblationFeature.NO_AUDIT_RECEIPT:
            return {"substrate_audit"}
        return set()

    def _ablation_status(self, scenario: Scenario, condition_id: str) -> str:
        if self.ablation is None:
            return "none"
        if condition_id == "oracle-passive" or condition_id in {
            "stateless",
            "transcript",
            "transcript-full",
        }:
            return "unablated-control"
        spec = ABLATION_SPECS[self.ablation]
        if condition_id not in spec.opportunity_conditions:
            return "no-condition-opportunity"
        if scenario.public.family not in spec.opportunity_families:
            return "no-scenario-opportunity"
        return "applied"

    def _embedding_provider(self):
        if self.model == "deterministic-v1":
            return DeterministicHashEmbeddingProvider()
        api_key = os.getenv("COGMEMBENCH_EMBEDDING_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "vector and hybrid baselines require COGMEMBENCH_EMBEDDING_API_KEY "
                "or OPENAI_API_KEY for non-deterministic runs"
            )
        return OpenAIEmbeddingProvider(
            api_key,
            model=os.getenv("COGMEMBENCH_EMBEDDING_MODEL", "text-embedding-3-small"),
            base_url=os.getenv("COGMEMBENCH_EMBEDDING_BASE_URL", "https://api.openai.com/v1"),
        )

    def _schedule(self, scenarios: list[Scenario]) -> list[tuple[Scenario, str]]:
        ordered = list(scenarios)
        random.Random(self.base_seed).shuffle(ordered)
        schedule = []
        for index, scenario in enumerate(ordered):
            offset = index % len(self.conditions)
            rotated = self.conditions[offset:] + self.conditions[:offset]
            schedule.extend((scenario, condition) for condition in rotated)
        return schedule

    def _oracle(self, scenario: Scenario) -> tuple[dict[str, Any], dict[str, Any]]:
        adapter = self._base_adapter()
        family = scenario.public.family
        if family == "bitemporal_belief_revision":
            trial = CognitiveVerticalSliceExecutor(adapter).run(scenario)
            evaluation = evaluate_cognitive_v2(trial, scenario)
        elif family == "recursive_investigation":
            trial = RecursiveInvestigationOracleExecutor(adapter).run(scenario)
            evaluation = evaluate_recursive_v2(trial, scenario)
        elif family == "decision_lineage":
            trial = DecisionLineageOracleExecutor(adapter).run(scenario)
            evaluation = evaluate_decision_lineage_v2(trial, scenario)
        else:
            raise ValueError(f"unsupported cognitive-v2 family: {family}")
        trial["condition"] = "oracle-passive"
        trial.setdefault("capabilities", asdict(adapter.capability_manifest()))
        return trial, evaluation

    def run(self, scenario_path: Path) -> dict[str, Any]:
        state = self.open_run(scenario_path)
        for scenario, condition_id in state.schedule:
            self.run_trial(state, scenario, condition_id)
        return self.close_run(state)

    def open_run(
        self, scenario_path: Path, *, portability_audit: dict[str, Any] | None = None
    ) -> RunState:
        """Checks, provider preflight and the first manifest; nothing is ingested yet.

        ``portability_audit`` replaces the adapter preflight when the caller ran it already
        (the budget sweep's shared ingestion audits each server it starts).
        """
        scenarios = load_jsonl(scenario_path)
        if not scenarios or any(row.public.schema_version != 2 for row in scenarios):
            raise ValueError("cognitive-v2 runner requires a non-empty schema-v2 suite")
        # Before the provider exists and before any earlier output is removed: under
        # "require" an unqualified reader spends nothing and deletes nothing.
        qualification = check_qualification(
            policy=self.reader_qualification,
            operating_mode=self.operating_mode,
            model=self.model,
            config=self.reader_config(),
            scoring_version=self.scoring_version,
            directory=self.results_root / QUALIFICATION_DIR,
            record=self.reader_qualification_record,
            answer_schema=suite_answer_schema(scenarios),
        )
        for path in (
            self.raw_path,
            self.evaluated_path,
            self.trace_path,
            self.manifest_path,
            self.steering_path,
            self.steering_markdown_path,
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
        self.raw_path.unlink(missing_ok=True)
        self.evaluated_path.unlink(missing_ok=True)
        self.trace_path.unlink(missing_ok=True)
        provider, provider_name = self._provider()
        if provider_name != "deterministic":
            # One tiny request before anything is ingested. A dead key otherwise surfaces at
            # the first checkpoint, after a substrate has already spent on extraction.
            try:
                provider.complete(
                    [{"role": "user", "content": "Reply with the single word: ready"}],
                    tools=None,
                    temperature=float(self.model_config.get("temperature", 0)),
                    max_output_tokens=16,
                )
            except Exception as exc:  # noqa: BLE001 - any provider failure blocks the run
                raise RuntimeError(
                    f"model provider preflight failed for {self.model} via {provider_name}; "
                    f"nothing was run: {type(exc).__name__}: {exc}"
                ) from exc
        trace = EventLog(self.trace_path)
        schedule = self._schedule(scenarios)
        if self.adapter_name != "reference" and portability_audit is None:
            portability_audit = audit_adapter_portability(self._base_adapter())
            if not portability_audit["passed"]:
                raise RuntimeError(
                    "external adapter portability preflight failed: "
                    + json.dumps(portability_audit, sort_keys=True, default=str)
                )
        manifest = {
            "run_id": self.run_id,
            "protocol": "cognitive-v2",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "scenario_file": str(scenario_path.resolve()),
            "scenario_sha256": hashlib.sha256(scenario_path.read_bytes()).hexdigest(),
            "scenario_count": len(scenarios),
            "trial_count": len(schedule),
            "difficulty_tier_counts": dict(
                sorted(
                    Counter(_scenario_stratum(row)["difficulty_tier"] for row in scenarios).items()
                )
            ),
            "realization_pattern_counts": dict(
                sorted(
                    Counter(
                        _scenario_stratum(row)["realization_pattern"] for row in scenarios
                    ).items()
                )
            ),
            "model": self.model,
            "model_config": {
                "path": f"configs/{self.model_config_name}",
                "sha256": hashlib.sha256(self.model_config_path.read_bytes()).hexdigest(),
            },
            "provider_model_id": getattr(provider, "model_id", self.model),
            "repetition": self.base_seed,
            "provider": provider_name,
            "provider_routing": {
                "only": self.model_config.get("provider_only"),
                "allow_fallbacks": False
                if self.model_config.get("provider_only") and provider_name == "openrouter"
                else None,
                "require_parameters": True
                if self.model_config.get("provider_only") and provider_name == "openrouter"
                else None,
                **(
                    {"ignore": list(self.model_config["provider_ignore"])}
                    if self.model_config.get("provider_ignore") and provider_name == "openrouter"
                    else {}
                ),
                **(
                    {"reasoning_effort": self.model_config["reasoning_effort"]}
                    if self.model_config.get("reasoning_effort")
                    else {}
                ),
            },
            "adapter": self.adapter_name,
            "operating_mode": self.operating_mode,
            "scoring_version": self.scoring_version,
            "scaffold": {
                "version": self.scaffold_version,
                "sha256": hashlib.sha256(
                    SYSTEM_PROMPTS[self.scaffold_version].encode()
                ).hexdigest(),
            },
            **self._repetition_fields(),
            "recursive_lifecycle_policy": self.recursive_lifecycle_policy,
            "recursive_selection_policy": self.recursive_selection_policy,
            "observation_turns": self.observation_turns,
            "ablation": (ablation_manifest(self.ablation) if self.ablation is not None else None),
            "conditions": self.conditions,
            "condition_contracts": {
                key: _jsonable(value)
                for key, value in COGNITIVE_V2_CONDITIONS.items()
                if key in self.conditions
            },
            "budgets": {
                "retrieval_max_items": self.retrieval_k,
                "repair_candidate_max_items": (
                    32
                    if self.recursive_selection_policy == "revision-evidence-aware-v1"
                    else self.retrieval_k
                ),
                "matched_context_tokens": self.retrieval_tokens,
                "full_transcript_tokens": None,
                "checkpoint_overrides": "scenario-declared",
                "max_inference_cost_usd": self.max_inference_cost_usd,
            },
            "schedule_sha256": hashlib.sha256(
                json.dumps(
                    [(row.public.scenario_id, condition) for row, condition in schedule],
                    separators=(",", ":"),
                ).encode()
            ).hexdigest(),
            "adapter_manifest": _jsonable(self._adapter().capability_manifest()),
            "portability_audit": _jsonable(portability_audit),
            "condition_backends": {
                condition: (
                    "none"
                    if condition in {"stateless", "transcript", "transcript-full"}
                    else self.adapter_name
                )
                for condition in self.conditions
            },
            "repository_states": (
                {
                    "benchmark": _repo_state(ROOT),
                    **(
                        {"mindgraph-rs": _repo_state(ROOT.parent / "mindgraph-rs")}
                        if self.adapter_name in MINDGRAPH_ADAPTERS
                        else {}
                    ),
                }
                if self.capture_repository_state
                else {}
            ),
            "adapter_runtime": {
                "mindgraph": (
                    {
                        "base_url": os.getenv("MINDGRAPH_BASE_URL", "http://127.0.0.1:18790"),
                        "server_version": os.getenv("MINDGRAPH_SERVER_VERSION"),
                        "source_sha": os.getenv("MINDGRAPH_SERVER_SOURCE_SHA"),
                        "binary_sha256": os.getenv("MINDGRAPH_SERVER_BINARY_SHA256"),
                        "wiki_autocompile": os.getenv("MINDGRAPH_WIKI_AUTOCOMPILE"),
                        "biblio_enrichment": os.getenv("MINDGRAPH_BIBLIO_ENRICHMENT"),
                    }
                    if self.adapter_name in MINDGRAPH_ADAPTERS
                    else None
                )
            },
        }
        if self.operating_mode == "natural":
            manifest["reader_qualified"] = qualification.pop("qualified")
            manifest["reader_qualification"] = qualification
        self.manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        return RunState(
            scenario_path=scenario_path,
            scenarios=scenarios,
            provider=provider,
            provider_name=provider_name,
            trace=trace,
            schedule=schedule,
            manifest=manifest,
            adapter_manifest=self._adapter().capability_manifest(),
        )

    def run_trial(
        self,
        state: RunState,
        scenario: Scenario,
        condition_id: str,
        *,
        adapter_override: Any | None = None,
        row_extra: dict[str, Any] | Callable[[], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """One trial: execute, evaluate, append its raw and evaluated rows; returns the latter.

        ``adapter_override`` is the substrate a persistent condition uses instead of a new
        ``_adapter()``; ``row_extra`` (or what it returns, called after the trial) adds keys to the
        row, valid or not.
        """
        provider, provider_name, trace = state.provider, state.provider_name, state.trace
        adapter_manifest = state.adapter_manifest
        evaluation_replicates: list[dict[str, Any]] | None = None
        trial_id = hashlib.sha256(
            (
            f"{scenario.public.scenario_id}\0{condition_id}\0{self.model}\0"
            f"{self.adapter_name}\0{self.ablation.value if self.ablation else 'none'}\0"
            f"{self.recursive_lifecycle_policy}\0{self.recursive_selection_policy}\0"
            f"{self.scaffold_version}\0"
            f"{self.retrieval_k}"
            + ("" if self.observation_turns == "respond" else f"\0{self.observation_turns}")
            + ("" if self.extraction_index is None else f"\0x{self.extraction_index}")
            ).encode()
        ).hexdigest()[:24]
        absent = (
            unsupported_capability(condition_id, adapter_manifest)
            if COGNITIVE_V2_CONDITIONS[condition_id].persistent
            else None
        )
        try:
            if absent is not None:
                raise UnsupportedCapabilityError(absent)
            if condition_id == "oracle-passive":
                trial, evaluation = self._oracle(scenario)
            else:
                condition = COGNITIVE_V2_CONDITIONS[condition_id]
                adapter = (
                    (adapter_override if adapter_override is not None else self._adapter())
                    if condition.persistent
                    else None
                )
                trial = CognitiveAgentTrialExecutor(
                    provider,
                    condition,
                    trace,
                    adapter=adapter,
                    retrieval_k=self.retrieval_k,
                    retrieval_tokens=self.retrieval_tokens,
                    transcript_tokens=self.retrieval_tokens,
                    temperature=float(self.model_config.get("temperature", 0)),
                    max_output_tokens=int(self.model_config.get("max_output_tokens", 1024)),
                    scaffold_version=self.scaffold_version,
                    recursive_lifecycle_policy=self.recursive_lifecycle_policy,
                    recursive_selection_policy=self.recursive_selection_policy,
                    observation_turns=self.observation_turns,
                    disabled_tools=(
                        self._disabled_tools()
                        if self._ablation_status(scenario, condition_id) == "applied"
                        else set()
                    ),
                    **({"agent_trials": self.agent_trials} if self.agent_trials > 1 else {}),
                ).run(scenario)
                evaluation = evaluate_outcome_v2(
                    trial, scenario, scoring_version=self.scoring_version
                )
                if trial.get("answer_replicates"):
                    evaluation_replicates = [
                        evaluate_outcome_v2(
                            replicate_trial(trial, k),
                            scenario,
                            scoring_version=self.scoring_version,
                        )
                        for k in range(1, self.agent_trials)
                    ]
            trial.update(
                {
                    "trial_id": trial_id,
                    "model": self.model,
                    "repetition": self.base_seed,
                    "provider": provider_name,
                    "backend": (
                        "none"
                        if condition_id in {"stateless", "transcript", "transcript-full"}
                        else self.adapter_name
                    ),
                    "scenario_public_hash": scenario.public_hash(),
                    "ablation": self.ablation.value if self.ablation is not None else None,
                    "ablation_status": self._ablation_status(scenario, condition_id),
                    "ablation_applied": self._ablation_status(scenario, condition_id)
                    == "applied",
                    "recursive_lifecycle_policy": self.recursive_lifecycle_policy,
                    "recursive_selection_policy": self.recursive_selection_policy,
                    "observation_turns": self.observation_turns,
                    **self._repetition_fields(),
                    "operating_mode": self.operating_mode,
                    **_scenario_stratum(scenario),
                    "valid": True,
                    "error": None,
                }
            )
            if self.graph_saver is not None and condition_id != "oracle-passive":
                saved = self.graph_saver.after_trial(
                    runner=self,
                    scenario=scenario,
                    condition_id=condition_id,
                    trial_id=trial_id,
                    adapter=adapter,
                    trial=trial,
                    evaluation=evaluation,
                )
                if saved is not None:
                    trial["saved_graph"] = saved
        except Exception as exc:  # noqa: BLE001 - invalid trials retain runner failures
            trial = {
                "trial_id": trial_id,
                "scenario_id": scenario.public.scenario_id,
                "family": scenario.public.family,
                "condition": condition_id,
                "model": self.model,
                "repetition": self.base_seed,
                "provider": provider_name,
                "backend": self.adapter_name,
                "scenario_public_hash": scenario.public_hash(),
                "ablation": self.ablation.value if self.ablation is not None else None,
                "ablation_status": self._ablation_status(scenario, condition_id),
                "ablation_applied": self._ablation_status(scenario, condition_id) == "applied",
                "recursive_lifecycle_policy": self.recursive_lifecycle_policy,
                "recursive_selection_policy": self.recursive_selection_policy,
                **self._repetition_fields(),
                "operating_mode": self.operating_mode,
                **_scenario_stratum(scenario),
                "valid": False,
                "capability_absent": absent is not None,
                "error": f"{type(exc).__name__}: {exc}",
            }
            evaluation = {"metrics": {}, "checks": {}}
            evaluation_replicates = None
        extra = row_extra() if callable(row_extra) else row_extra
        if extra:
            trial.update(extra)
        raw = _jsonable(trial)
        evaluated = {**raw, "evaluation": _jsonable(evaluation)}
        if evaluation_replicates:
            evaluated["evaluation_replicates"] = _jsonable(evaluation_replicates)
        with self.raw_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(raw, sort_keys=True) + "\n")
        with self.evaluated_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(evaluated, sort_keys=True) + "\n")
        state.evaluated_rows.append(evaluated)
        return evaluated

    def close_run(
        self, state: RunState, *, manifest_extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """The steering report and the final manifest, with ``manifest_extra`` merged last."""
        manifest, evaluated_rows = state.manifest, state.evaluated_rows
        steering = build_steering_report(evaluated_rows)
        self.steering_path.write_text(json.dumps(steering, indent=2, sort_keys=True) + "\n")
        self.steering_markdown_path.write_text(render_steering_markdown(steering))
        manifest.update(
            {
                "completed_trials": sum(row["valid"] for row in evaluated_rows),
                "invalid_trials": sum(not row["valid"] for row in evaluated_rows),
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "inference_cost": (
                    self._inference_cost_guard.report()
                    if self._inference_cost_guard is not None
                    else None
                ),
                "artifacts": {
                    "raw": str(self.raw_path),
                    "evaluated": str(self.evaluated_path),
                    "trace": str(self.trace_path),
                    "steering_json": str(self.steering_path),
                    "steering_markdown": str(self.steering_markdown_path),
                },
                **(
                    {"saved_graphs": self.graph_saver.finish()}
                    if self.graph_saver is not None
                    else {}
                ),
                **(manifest_extra or {}),
            }
        )
        self.manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        return manifest
