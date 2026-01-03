import { useEffect, useMemo, useState } from "react";
import { formatAgentFilterLabel, sortFilterEntries } from "../lib/format";
import { getAgentLogFilterMeta, getAgentLogTokenSummary } from "../lib/logParsing";
import { renderAgentLogMessage, renderSystemLogMessage } from "../lib/logRenderers";
import type { AgentLogFilterMeta, Log } from "../lib/types";

export function useLogFiltering(
  logs: Log[],
  agentLogs: Log[],
  agentLogFilter: string,
  logFilter: string,
  logLevelFilter: string,
  onlyAlerts: boolean,
  logLimit: number,
  agentLogLimit: number,
  agentTypeFilters: Record<string, boolean>,
  setAgentTypeFilters: (value: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>)) => void,
  agentNameFilters: Record<string, boolean>,
  setAgentNameFilters: (value: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>)) => void,
  agentModelFilters: Record<string, boolean>,
  setAgentModelFilters: (value: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>)) => void
) {
  const filteredLogs = useMemo(() => {
    const needle = logFilter.trim().toLowerCase();
    let base = onlyAlerts
      ? logs.filter((l) => ["warn", "error"].includes((l.level || "").toLowerCase()))
      : logs;
    if (logLevelFilter !== "all") {
      base = base.filter((l) => (l.level || "info").toLowerCase() === logLevelFilter);
    }
    if (!needle) return base;
    return base.filter((l) =>
      `${l.ts} ${l.task_id ?? ""} ${l.level ?? ""} ${l.message}`.toLowerCase().includes(needle)
    );
  }, [logs, logFilter, onlyAlerts, logLevelFilter]);

  const agentLogMetaMap = useMemo(() => {
    const map = new Map<string, AgentLogFilterMeta>();
    agentLogs.forEach((log) => {
      map.set(String(log.id), getAgentLogFilterMeta(log));
    });
    return map;
  }, [agentLogs]);

  const agentFilterCounts = useMemo(() => {
    const typeCounts: Record<string, number> = {};
    const agentCounts: Record<string, number> = {};
    const modelCounts: Record<string, number> = {};
    agentLogs.forEach((log) => {
      const meta = agentLogMetaMap.get(String(log.id)) ?? { source: "Unknown", agent: "Unknown", model: "Unknown" };
      const typeKey = meta.source || "Unknown";
      const agentKey = meta.agent || "Unknown";
      const modelKey = meta.model || "Unknown";
      typeCounts[typeKey] = (typeCounts[typeKey] || 0) + 1;
      agentCounts[agentKey] = (agentCounts[agentKey] || 0) + 1;
      modelCounts[modelKey] = (modelCounts[modelKey] || 0) + 1;
    });
    return { typeCounts, agentCounts, modelCounts };
  }, [agentLogs, agentLogMetaMap]);

  useEffect(() => {
    const sync = (prev: Record<string, boolean>, keys: string[]) => {
      let next = { ...prev };
      let changed = false;
      keys.forEach((key) => {
        if (!(key in next)) {
          next[key] = true;
          changed = true;
        }
      });
      Object.keys(next).forEach((key) => {
        if (!keys.includes(key)) {
          delete next[key];
          changed = true;
        }
      });
      return changed ? next : prev;
    };

    setAgentTypeFilters((prev) => sync(prev, Object.keys(agentFilterCounts.typeCounts)));
    setAgentNameFilters((prev) => sync(prev, Object.keys(agentFilterCounts.agentCounts)));
    setAgentModelFilters((prev) => sync(prev, Object.keys(agentFilterCounts.modelCounts)));
  }, [agentFilterCounts, setAgentTypeFilters, setAgentNameFilters, setAgentModelFilters]);

  const setAllAgentFilters = (value: boolean) => {
    setAgentTypeFilters(
      Object.fromEntries(Object.keys(agentFilterCounts.typeCounts).map((key) => [key, value]))
    );
    setAgentNameFilters(
      Object.fromEntries(Object.keys(agentFilterCounts.agentCounts).map((key) => [key, value]))
    );
    setAgentModelFilters(
      Object.fromEntries(Object.keys(agentFilterCounts.modelCounts).map((key) => [key, value]))
    );
  };

  const filteredAgentLogs = useMemo(() => {
    const needle = agentLogFilter.trim().toLowerCase();
    const base = onlyAlerts
      ? agentLogs.filter((l) =>
          ["warn", "error"].some((level) => (l.source || "").toLowerCase().includes(level))
        )
      : agentLogs;
    const typeKeys = Object.keys(agentTypeFilters);
    const agentKeys = Object.keys(agentNameFilters);
    const modelKeys = Object.keys(agentModelFilters);
    const selectedTypes = typeKeys.filter((key) => agentTypeFilters[key]);
    const selectedAgents = agentKeys.filter((key) => agentNameFilters[key]);
    const selectedModels = modelKeys.filter((key) => agentModelFilters[key]);
    const anySelected = selectedTypes.length + selectedAgents.length + selectedModels.length > 0;
    const hasFilters = typeKeys.length + agentKeys.length + modelKeys.length > 0;
    return base.filter((l) => {
      const meta = agentLogMetaMap.get(String(l.id)) ?? { source: "Unknown", agent: "Unknown", model: "Unknown" };
      const typeKey = meta.source || "Unknown";
      const agentKey = meta.agent || "Unknown";
      const modelKey = meta.model || "Unknown";
      if (hasFilters && !anySelected) return false;
      if (anySelected) {
        const matchType = selectedTypes.length > 0 && selectedTypes.includes(typeKey);
        const matchAgent = selectedAgents.length > 0 && selectedAgents.includes(agentKey);
        const matchModel = selectedModels.length > 0 && selectedModels.includes(modelKey);
        if (!matchType && !matchAgent && !matchModel) return false;
      }
      if (!needle) return true;
      return `${l.ts} ${l.task_id ?? ""} ${l.source ?? ""} ${l.message}`.toLowerCase().includes(needle);
    });
  }, [agentLogs, agentLogFilter, onlyAlerts, agentLogMetaMap, agentTypeFilters, agentNameFilters, agentModelFilters]);

  const orderedAgentLogs = useMemo(
    () => [...filteredAgentLogs].slice(0, agentLogLimit),
    [filteredAgentLogs, agentLogLimit]
  );

  return {
    filteredLogs,
    filteredAgentLogs,
    orderedAgentLogs,
    agentFilterCounts,
    setAllAgentFilters,
    agentLogMetaMap
  };
}
