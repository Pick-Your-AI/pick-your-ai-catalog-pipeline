"""CP-04.01 connector SDK (synthetic draft). No retrieval, no publication."""
from src.connectors.manifest import ManifestError, load_manifest, manifest_errors
from src.connectors.runtime import (
    CANDIDATE_STATE,
    Adapter,
    CandidateObservation,
    ConnectorConfigError,
    Failure,
    FetchRequest,
    FetchResponse,
    RequestReceipt,
    RunResult,
    ScopeView,
    run_connector,
)

__all__ = [
    "CANDIDATE_STATE", "Adapter", "CandidateObservation", "ConnectorConfigError", "Failure",
    "FetchRequest", "FetchResponse", "ManifestError", "RequestReceipt", "RunResult",
    "ScopeView", "load_manifest", "manifest_errors", "run_connector",
]
