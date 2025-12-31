import type { AgentLogFilterMeta, Log } from "./types";
import { tryParseJson } from "./jsonUtils";

export const getAgentLogTokenSummary = (log: Log) => {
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
  const parsedResult = tryParseJson(log.message);
  const defaultSource = log.source || "agent";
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
