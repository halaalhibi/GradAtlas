"""Application-specific exception hierarchy for structured error handling across CLI and Web layers."""


class GradAtlasError(Exception):
    """Base exception for all expected operational and domain errors in GradAtlas."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(self, message: str, *, details: dict[str, object] | None = None) -> None:
        """Initialize domain error with human-readable message and optional structured context."""
        super().__init__(message)
        self.message = message
        self.details: dict[str, object] = dict(details) if details is not None else {}

    def to_payload(self) -> dict[str, object]:
        """Serialize exception into the canonical JSON API error envelope."""
        return {
            "error": {
                "code": self.error_code,
                "message": self.message,
                "details": self.details,
            }
        }


class ValidationError(GradAtlasError):
    """Raised when user query parameters, filter bounds, or model invariants are invalid."""

    status_code = 422
    error_code = "validation_error"


class NotFoundError(GradAtlasError):
    """Raised when a requested country ISO code, audit run, or career entity does not exist."""

    status_code = 404
    error_code = "not_found"


class DatasetNotReadyError(GradAtlasError):
    """Raised when analytical queries execute before raw datasets have been ingested."""

    status_code = 503
    error_code = "dataset_not_ready"


class ForbiddenError(GradAtlasError):
    """Raised when a web request may not trigger a state-changing operation."""

    status_code = 403
    error_code = "forbidden"


class IngestionInProgressError(GradAtlasError):
    """Raised when an ingestion is requested while another one is still running."""

    status_code = 409
    error_code = "ingestion_in_progress"


class DataFetchError(GradAtlasError):
    """Raised when downloading or verifying upstream raw datasets fails."""

    status_code = 502
    error_code = "data_fetch_error"


class PipelineIntegrityError(GradAtlasError):
    """Raised when hard data-cleaning reconciliation or reference join contracts fail."""

    status_code = 500
    error_code = "pipeline_integrity_error"


class StorageError(GradAtlasError):
    """Raised when DuckDB transactions or Parquet persistence operations fail."""

    status_code = 500
    error_code = "storage_error"
