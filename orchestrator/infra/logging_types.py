"""Logging type definitions and constants."""
from enum import Enum


class ErrorType(str, Enum):
    TIMEOUT = "timeout"
    NETWORK = "network"
    RATE_LIMIT = "rate_limit"
    VALIDATION = "validation"
    SCHEMA = "schema"
    BUSINESS_LOGIC = "business_logic"
    ARTIFACT = "artifact"
    UNKNOWN = "unknown"


class ErrorCategory(str, Enum):
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    CONFIG = "config"


class LogLevel(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARN = "warn"
    ERROR = "error"
    FATAL = "fatal"


EVENT_SCHEMA_VERSION = "2.0"
