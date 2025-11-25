class PipelineError(Exception):
    """Base exception for pipeline errors."""
    pass


class DatabaseConnectionError(PipelineError):
    """Raised when database connection fails."""
    pass


class SchemaError(PipelineError):
    """Raised when schema operations fail."""
    pass


class DataLoadError(PipelineError):
    """Raised when data loading fails."""
    pass


class ValidationError(PipelineError):
    """Raised when file validation fails."""
    pass


class DownloadError(PipelineError):
    """Raised when file download fails."""
    pass


class ExtractionError(PipelineError):
    """Raised when archive extraction fails."""
    pass


class QueryError(PipelineError):
    """Raised when query execution fails."""
    pass