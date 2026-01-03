"""Error classification system for orchestrator."""
from enum import Enum


class ErrorCategory(Enum):
    """Error categories for classification."""
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    ARTIFACT = "artifact"
    BUSINESS_LOGIC = "business_logic"
    TIMEOUT = "timeout"
    VALIDATION = "validation"
    PERMISSION = "permission"
    NETWORK = "network"
    UNKNOWN = "unknown"


class ErrorType(Enum):
    """Specific error types."""
    NETWORK_TIMEOUT = "network_timeout"
    CONNECTION_REFUSED = "connection_refused"
    RATE_LIMIT = "rate_limit"
    SERVICE_UNAVAILABLE = "service_unavailable"
    MISSING_ARTIFACT = "missing_artifact"
    INVALID_ARTIFACT = "invalid_artifact"
    ARTIFACT_VALIDATION_FAILED = "artifact_validation_failed"
    MISSING_DEPENDENCY = "missing_dependency"
    INVALID_INPUT = "invalid_input"
    PERMISSION_DENIED = "permission_denied"
    AGENT_TIMEOUT = "agent_timeout"
    LLM_TIMEOUT = "llm_timeout"
    LLM_ERROR = "llm_error"
    SCHEMA_VALIDATION = "schema_validation"
    PLAN_VALIDATION = "plan_validation"
    UNKNOWN_ERROR = "unknown_error"


ERROR_PATTERNS = {
    # Transient errors
    ErrorType.NETWORK_TIMEOUT: ["timeout", "timed out"],
    ErrorType.CONNECTION_REFUSED: ["connection refused", "connection error"],
    ErrorType.RATE_LIMIT: ["rate limit", "rate-limit"],
    ErrorType.SERVICE_UNAVAILABLE: ["unavailable", "temporarily unavailable"],

    # Artifact errors
    ErrorType.MISSING_ARTIFACT: ["missing artifact", "artifact not found"],
    ErrorType.INVALID_ARTIFACT: ["invalid artifact", "artifact is invalid"],
    ErrorType.ARTIFACT_VALIDATION_FAILED: ["artifact validation failed"],

    # Business logic errors
    ErrorType.MISSING_DEPENDENCY: ["missing dependency", "dependency not found"],
    ErrorType.INVALID_INPUT: ["invalid input", "validation failed"],

    # Permission errors
    ErrorType.PERMISSION_DENIED: ["permission denied", "access denied", "forbidden"],

    # Agent errors
    ErrorType.AGENT_TIMEOUT: ["agent timeout", "agent timed out"],
    ErrorType.LLM_TIMEOUT: ["llm timeout"],
    ErrorType.LLM_ERROR: ["llm error", "model error"],

    # Validation errors
    ErrorType.SCHEMA_VALIDATION: ["schema validation", "schema error"],
    ErrorType.PLAN_VALIDATION: ["plan validation", "plan error"],
}


ERROR_CATEGORIES = {
    ErrorCategory.TRANSIENT: [
        ErrorType.NETWORK_TIMEOUT,
        ErrorType.CONNECTION_REFUSED,
        ErrorType.RATE_LIMIT,
        ErrorType.SERVICE_UNAVAILABLE,
    ],
    ErrorCategory.PERMANENT: [
        ErrorType.PERMISSION_DENIED,
        ErrorType.INVALID_INPUT,
    ],
    ErrorCategory.ARTIFACT: [
        ErrorType.MISSING_ARTIFACT,
        ErrorType.INVALID_ARTIFACT,
        ErrorType.ARTIFACT_VALIDATION_FAILED,
    ],
    ErrorCategory.BUSINESS_LOGIC: [
        ErrorType.MISSING_DEPENDENCY,
    ],
    ErrorCategory.TIMEOUT: [
        ErrorType.AGENT_TIMEOUT,
        ErrorType.LLM_TIMEOUT,
    ],
    ErrorCategory.VALIDATION: [
        ErrorType.SCHEMA_VALIDATION,
        ErrorType.PLAN_VALIDATION,
    ],
}


def classify_error(message: str) -> tuple[ErrorType, ErrorCategory, bool]:
    """
    Classify an error based on its message.

    Returns:
        tuple of (error_type, error_category, retryable)
    """
    if not message:
        return ErrorType.UNKNOWN_ERROR, ErrorCategory.UNKNOWN, False

    lower_msg = message.lower()

    # Check against known error patterns
    for error_type, patterns in ERROR_PATTERNS.items():
        for pattern in patterns:
            if pattern in lower_msg:
                # Find category for this error type
                category = ErrorCategory.UNKNOWN
                retryable = False

                for cat, types in ERROR_CATEGORIES.items():
                    if error_type in types:
                        category = cat
                        retryable = category in [
                            ErrorCategory.TRANSIENT,
                            ErrorCategory.TIMEOUT,
                            ErrorCategory.ARTIFACT,
                        ]
                        break

                return error_type, category, retryable

    # Default to unknown
    return ErrorType.UNKNOWN_ERROR, ErrorCategory.UNKNOWN, False


def get_error_type_name(error_type: ErrorType) -> str:
    """Get the string representation of error type."""
    return error_type.value


def get_error_category_name(category: ErrorCategory) -> str:
    """Get the string representation of error category."""
    return category.value


def is_retryable(category: ErrorCategory) -> bool:
    """Check if an error category is retryable."""
    return category in [
        ErrorCategory.TRANSIENT,
        ErrorCategory.TIMEOUT,
        ErrorCategory.ARTIFACT,
    ]
