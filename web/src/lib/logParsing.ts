import type { AgentLogFilterMeta, Log } from "./types";
import { tryParseJson } from "./jsonUtils";

export const getAgentLogTokenSummary = (log: Log) => {
  // Check for new backend fields first
  if (log.tokens_in !== undefined || log.tokens_out !== undefined) {
    const hasInput = log.tokens_in !== undefined && log.tokens_in !== null;
    const hasOutput = log.tokens_out !== undefined && log.tokens_out !== null;
    if (!hasInput && !hasOutput) return null;
    return {
      input: hasInput ? log.tokens_in : null,
      output: hasOutput ? log.tokens_out : null
    };
  }

  // Fall back to parsing from message for backward compatibility
  const parsedResult = tryParseJson(log.message);
  if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") return null;
  const data = parsedResult.value as Record<string, unknown>;
  const response = (data.response && typeof data.response === "object")
    ? (data.response as Record<string, unknown>)
    : null;
  const tokensObj =
    (response?.info && typeof response.info === "object"
      ? (response.info as Record<string, unknown>).tokens
      : null)
    || (response?.tokens as Record<string, unknown> | null)
    || null;
  if (!tokensObj || typeof tokensObj !== "object") return null;
  const input = (tokensObj as Record<string, unknown>).input ?? (tokensObj as Record<string, unknown>).prompt;
  const output = (tokensObj as Record<string, unknown>).output ?? (tokensObj as Record<string, unknown>).completion;
  const hasInput = input !== undefined && input !== null;
  const hasOutput = output !== undefined && output !== null;
  if (!hasInput && !hasOutput) return null;
  return {
    input: hasInput ? input : null,
    output: hasOutput ? output : null
  };
};

export const getAgentLogFilterMeta = (log: Log): AgentLogFilterMeta => {
  const defaultSource = log.source || "agent";

  // Check for new backend fields first
  if (log.agent_name || log.model_provider || log.model_id) {
    const agentName = log.agent_name || "";
    const providerId = log.model_provider || "";
    const modelId = log.model_id || "";
    const modelLabel = [providerId, modelId].filter(Boolean).join("/") || "Unknown";
    return {
      source: defaultSource,
      agent: agentName || "Unknown",
      model: modelLabel || "Unknown"
    };
  }

  // Fall back to parsing from message for backward compatibility
  const parsedResult = tryParseJson(log.message);
  if (!parsedResult || !parsedResult.value || typeof parsedResult.value !== "object") {
    return { source: defaultSource, agent: "Unknown", model: "Unknown" };
  }
  const data = parsedResult.value as Record<string, unknown>;
  const response = (data.response && typeof data.response === "object")
    ? (data.response as Record<string, unknown>)
    : null;
  const agentName = (typeof data.agent === "string" && data.agent)
    || (typeof response?.info === "object" && response?.info
      ? ((response.info as Record<string, unknown>).agent as string | undefined)
      : "")
    || "";
  const model = (data.model && typeof data.model === "object") ? (data.model as Record<string, unknown>) : null;
  const providerId = typeof model?.providerID === "string" ? model.providerID : null;
  const modelId = typeof model?.modelID === "string" ? model.modelID : null;
  const modelLabel = [providerId, modelId].filter(Boolean).join("/") || "Unknown";
  return {
    source: defaultSource,
    agent: agentName || "Unknown",
    model: modelLabel || "Unknown"
  };
};

export const formatDuration = (ms: number | null | undefined): string => {
  if (ms === null || ms === undefined) return "-";
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
  const minutes = Math.floor(ms / 60000);
  const seconds = ((ms % 60000) / 1000).toFixed(0);
  return `${minutes}m ${seconds}s`;
};

export const formatErrorCategory = (category: string | null | undefined): { label: string; className: string } => {
  if (!category) return { label: "-", className: "" };

  const mapping: Record<string, { label: string; className: string }> = {
    transient: { label: "Transient", className: "error-category-transient" },
    permanent: { label: "Permanent", className: "error-category-permanent" },
    artifact: { label: "Artifact", className: "error-category-artifact" },
    business_logic: { label: "Logic", className: "error-category-business" },
    timeout: { label: "Timeout", className: "error-category-timeout" },
    validation: { label: "Validation", className: "error-category-validation" },
    permission: { label: "Permission", className: "error-category-permission" },
    network: { label: "Network", className: "error-category-network" },
    unknown: { label: "Unknown", className: "error-category-unknown" },
  };

  return mapping[category] || { label: category, className: "error-category-other" };
};

export const formatRetryable = (retryable: boolean | null | undefined): { label: string; className: string } => {
  if (retryable === null || retryable === undefined) return { label: "-", className: "" };
  return {
    label: retryable ? "Yes" : "No",
    className: retryable ? "retryable-yes" : "retryable-no",
  };
};

export const truncateCorrelationId = (correlationId: string | null | undefined): string => {
  if (!correlationId) return "-";
  if (correlationId.length <= 12) return correlationId;
  return `${correlationId.slice(0, 8)}...${correlationId.slice(-4)}`;
};

export const formatPhaseName = (phase: string | null | undefined): string => {
  if (!phase) return "-";
  const mapping: Record<string, string> = {
    plan: "Plan",
    implement: "Implement",
    review: "Review",
    patch: "Patch",
    qa: "QA",
    docs: "Docs",
    integrate: "Integrate",
    mediate: "Integrate",
  };
  return mapping[phase] || phase;
};

export const getAgentLogMetadata = (log: Log) => {
  return {
    duration: formatDuration(log.duration_ms),
    phase: formatPhaseName(log.phase),
    attempt: log.attempt ?? null,
    correlationId: truncateCorrelationId(log.correlation_id),
    errorCategory: formatErrorCategory(log.error_category),
    retryable: formatRetryable(log.retryable),
    isTimeout: log.is_timeout ?? false,
  };
};
