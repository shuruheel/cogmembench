"""Representation-neutral cognitive-substrate contracts."""

from .ablations import (
    ABLATION_SPECS,
    AblatedSubstrateAdapter,
    AblationFeature,
    AblationSpec,
    ablation_manifest,
)
from .adapter import (
    CapabilityManifest,
    ClockMode,
    ClockOrderError,
    EvidenceMode,
    IsolationError,
    RetrievalBudget,
    RetrievalBudgetError,
    RetrievalRepresentation,
    RetrievalResult,
    RetrievedArtifact,
    SnapshotResult,
    SubstrateAdapter,
    SubstrateError,
    UnsupportedCapabilityError,
    UsageFidelity,
    UsageReport,
)
from .baselines import (
    DeterministicHashEmbeddingProvider,
    EmbeddingProvider,
    HybridSubstrateAdapter,
    SummarySubstrateAdapter,
    VectorSubstrateAdapter,
)
from .conditions import (
    COGNITIVE_V2_CONDITIONS,
    DIAGNOSTIC_CONDITIONS,
    CaptureMode,
    CognitiveCondition,
    RetrievalPolicy,
)
from .external import ExternalRecord, ExternalRecordStore, MappedJournalSubstrateAdapter
from .flat import ContentSearchAdapter, FlatSubstrateAdapter
from .mem0_natural import Mem0NaturalAdapter, Mem0NaturalSettings
from .mindgraph_natural import MindGraphNaturalAdapter, NaturalSettings
from .reference import ReferenceSubstrateAdapter
from .rendering import render_canonical_artifact, render_retrieved_artifact
from .schema import (
    ArtifactKind,
    AuditReceipt,
    CognitiveArtifact,
    CognitiveRelation,
    EpistemicStatus,
    RelationKind,
    TimeInterval,
    Visibility,
)
from .supermemory_natural import SupermemoryNaturalAdapter, SupermemoryNaturalSettings
from .vendors import (
    CogneeRecordStore,
    Mem0OSSRecordStore,
    MindGraphNativeSearchRecordStore,
    MindGraphRecordStore,
    ZepCloudRecordStore,
)
from .zep_natural import ZepNaturalAdapter, ZepNaturalSettings

__all__ = [
    "ABLATION_SPECS",
    "COGNITIVE_V2_CONDITIONS",
    "DIAGNOSTIC_CONDITIONS",
    "AblatedSubstrateAdapter",
    "AblationFeature",
    "AblationSpec",
    "ArtifactKind",
    "MindGraphNaturalAdapter",
    "NaturalSettings",
    "AuditReceipt",
    "CapabilityManifest",
    "CaptureMode",
    "ClockMode",
    "ClockOrderError",
    "CogneeRecordStore",
    "CognitiveArtifact",
    "CognitiveCondition",
    "CognitiveRelation",
    "DeterministicHashEmbeddingProvider",
    "EmbeddingProvider",
    "EpistemicStatus",
    "EvidenceMode",
    "ExternalRecord",
    "ExternalRecordStore",
    "ContentSearchAdapter",
    "FlatSubstrateAdapter",
    "HybridSubstrateAdapter",
    "IsolationError",
    "MappedJournalSubstrateAdapter",
    "Mem0NaturalAdapter",
    "Mem0NaturalSettings",
    "Mem0OSSRecordStore",
    "MindGraphNativeSearchRecordStore",
    "MindGraphRecordStore",
    "ReferenceSubstrateAdapter",
    "RelationKind",
    "RetrievalBudget",
    "RetrievalBudgetError",
    "RetrievalPolicy",
    "RetrievalRepresentation",
    "RetrievalResult",
    "RetrievedArtifact",
    "SnapshotResult",
    "SubstrateAdapter",
    "SubstrateError",
    "SummarySubstrateAdapter",
    "SupermemoryNaturalAdapter",
    "SupermemoryNaturalSettings",
    "TimeInterval",
    "UnsupportedCapabilityError",
    "UsageFidelity",
    "UsageReport",
    "VectorSubstrateAdapter",
    "Visibility",
    "ZepCloudRecordStore",
    "ZepNaturalAdapter",
    "ZepNaturalSettings",
    "ablation_manifest",
    "render_canonical_artifact",
    "render_retrieved_artifact",
]
