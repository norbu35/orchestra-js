"""Performance metrics tracking and aggregation."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any


@dataclass
class PerformanceMetrics:
    """Aggregated performance metrics."""
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    timeout_requests: int = 0
    total_duration_ms: int = 0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    avg_duration_ms: float = 0.0
    avg_tokens_in: float = 0.0
    avg_tokens_out: float = 0.0
    success_rate: float = 0.0
    error_rate: float = 0.0
    timeout_rate: float = 0.0


@dataclass
class AgentMetrics:
    """Metrics per agent."""
    agent_name: str
    total_requests: int = 0
    successful_requests: int = 0
    avg_duration_ms: float = 0.0
    avg_tokens_in: float = 0.0
    avg_tokens_out: float = 0.0


@dataclass
class PhaseMetrics:
    """Metrics per phase."""
    phase: str
    total_attempts: int = 0
    successful_attempts: int = 0
    failed_attempts: int = 0
    retried_attempts: int = 0
    avg_duration_ms: float = 0.0


def calculate_performance_metrics(logs: list[dict[str, Any]]) -> PerformanceMetrics:
    """Calculate performance metrics from agent logs."""
    metrics = PerformanceMetrics()

    if not logs:
        return metrics

    total_requests = len(logs)
    successful_requests = 0
    failed_requests = 0
    timeout_requests = 0
    total_duration_ms = 0
    total_tokens_in = 0
    total_tokens_out = 0

    for log in logs:
        total_duration_ms += log.get("duration_ms") or 0
        total_tokens_in += log.get("tokens_in") or 0
        total_tokens_out += log.get("tokens_out") or 0

        if log.get("source") == "opencode_error":
            failed_requests += 1
        elif log.get("source") == "opencode_warn":
            failed_requests += 1

        if log.get("is_timeout"):
            timeout_requests += 1

    successful_requests = total_requests - failed_requests

    metrics.total_requests = total_requests
    metrics.successful_requests = successful_requests
    metrics.failed_requests = failed_requests
    metrics.timeout_requests = timeout_requests
    metrics.total_duration_ms = total_duration_ms
    metrics.total_tokens_in = total_tokens_in
    metrics.total_tokens_out = total_tokens_out
    metrics.avg_duration_ms = total_duration_ms / total_requests if total_requests > 0 else 0.0
    metrics.avg_tokens_in = total_tokens_in / total_requests if total_requests > 0 else 0.0
    metrics.avg_tokens_out = total_tokens_out / total_requests if total_requests > 0 else 0.0
    metrics.success_rate = (successful_requests / total_requests * 100) if total_requests > 0 else 0.0
    metrics.error_rate = (failed_requests / total_requests * 100) if total_requests > 0 else 0.0
    metrics.timeout_rate = (timeout_requests / total_requests * 100) if total_requests > 0 else 0.0

    return metrics


def calculate_agent_metrics(logs: list[dict[str, Any]]) -> dict[str, AgentMetrics]:
    """Calculate metrics per agent."""
    agent_metrics = {}

    for log in logs:
        agent_name = log.get("agent_name") or "unknown"
        if agent_name not in agent_metrics:
            agent_metrics[agent_name] = AgentMetrics(agent_name=agent_name)

        metrics = agent_metrics[agent_name]
        metrics.total_requests += 1

        if log.get("source") not in ["opencode_error", "opencode_warn"]:
            metrics.successful_requests += 1

        metrics.avg_duration_ms += log.get("duration_ms") or 0
        metrics.avg_tokens_in += log.get("tokens_in") or 0
        metrics.avg_tokens_out += log.get("tokens_out") or 0

    for metrics in agent_metrics.values():
        if metrics.total_requests > 0:
            successful_count = metrics.successful_requests
            total_count = metrics.total_requests
            metrics.avg_duration_ms = metrics.avg_duration_ms / total_count
            metrics.avg_tokens_in = metrics.avg_tokens_in / total_count
            metrics.avg_tokens_out = metrics.avg_tokens_out / total_count

    return agent_metrics


def calculate_phase_metrics(task_runs: list[dict[str, Any]]) -> dict[str, PhaseMetrics]:
    """Calculate metrics per phase."""
    phase_metrics = {}

    for run in task_runs:
        phase = run.get("phase") or "unknown"
        status = run.get("status") or "unknown"
        attempt = run.get("attempt") or 1

        if phase not in phase_metrics:
            phase_metrics[phase] = PhaseMetrics(phase=phase)

        metrics = phase_metrics[phase]
        metrics.total_attempts += 1

        if status == "done":
            metrics.successful_attempts += 1
        elif status == "blocked":
            metrics.failed_attempts += 1

        if attempt > 1:
            metrics.retried_attempts += 1

        if run.get("started_at") and run.get("completed_at"):
            try:
                start = datetime.fromisoformat(run["started_at"])
                end = datetime.fromisoformat(run["completed_at"])
                duration_ms = int((end - start).total_seconds() * 1000)
                metrics.avg_duration_ms += duration_ms
            except (ValueError, TypeError):
                pass

    for metrics in phase_metrics.values():
        if metrics.total_attempts > 0:
            metrics.avg_duration_ms = metrics.avg_duration_ms / metrics.total_attempts

    return phase_metrics


def format_metrics_summary(performance_metrics: PerformanceMetrics) -> dict[str, Any]:
    """Format metrics for API response."""
    return {
        "total_requests": performance_metrics.total_requests,
        "successful_requests": performance_metrics.successful_requests,
        "failed_requests": performance_metrics.failed_requests,
        "timeout_requests": performance_metrics.timeout_requests,
        "total_duration_ms": performance_metrics.total_duration_ms,
        "avg_duration_ms": round(performance_metrics.avg_duration_ms, 2),
        "total_tokens_in": performance_metrics.total_tokens_in,
        "total_tokens_out": performance_metrics.total_tokens_out,
        "avg_tokens_in": round(performance_metrics.avg_tokens_in, 2),
        "avg_tokens_out": round(performance_metrics.avg_tokens_out, 2),
        "success_rate": round(performance_metrics.success_rate, 2),
        "error_rate": round(performance_metrics.error_rate, 2),
        "timeout_rate": round(performance_metrics.timeout_rate, 2),
    }
