import type { RefObject } from "react";
import React, { Fragment } from "react";
import { useState, useCallback } from "react";

import { Badge } from "./Badge";
import { IconTerminal, IconAlertTriangle, IconClock, IconX, IconCheck } from "../lib/icons";
import { formatTimestamp } from "../lib/format";
import type { Log } from "../lib/types";
import {
  formatDuration,
  formatErrorCategory,
  formatRetryable,
  truncateCorrelationId,
  formatPhaseName,
  getAgentLogMetadata,
  formatAgentFilterLabel,
} from "../lib/logParsing";

type AgentLogsPanelProps = {
  agentLogFilter: string;
  setAgentLogFilter: (value: string) => void;
  agentLogLimit: number;
  setAgentLogLimit: (value: number) => void;
  clearLogs: () => void;
  agentFilterCounts: {
    typeCounts: Record<string, number>;
    agentCounts: Record<string, number>;
    modelCounts: Record<string, number>;
  };
  agentTypeFilters: Record<string, boolean>;
  setAgentTypeFilters: (value: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>)) => void;
  agentNameFilters: Record<string, boolean>;
  setAgentNameFilters: (value: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>)) => void;
  agentModelFilters: Record<string, boolean>;
  setAgentModelFilters: (value: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>)) => void;
  setAllAgentFilters: (value: boolean) => void;
  sortFilterEntries: (counts: Record<string, number>) => Array<[string, number]>;
  formatAgentFilterLabel: (value: string, kind: "type" | "agent" | "model") => string;
  orderedAgentLogs: Log[];
  getAgentLogTokenSummary: (log: Log) => { input: unknown; output: unknown } | null;
  renderAgentLogMessage: (log: Log) => React.ReactElement;
  agentLogsRef: RefObject<HTMLDivElement | null>;
  followAgentLogs: boolean;
  setFollowAgentLogs: (value: boolean | ((prev: boolean) => boolean)) => void;
  onExport: () => void;
  onTaskClick: (taskId: string) => void;
  showAdvanced: boolean;
  setShowAdvanced: (value: boolean) => void;
  highlightedLogRef?: string | null;
};

export const AgentLogsPanel = ({
  agentLogFilter,
  setAgentLogFilter,
  agentLogLimit,
  setAgentLogLimit,
  clearLogs,
  agentFilterCounts,
  agentTypeFilters,
  setAgentTypeFilters,
  agentNameFilters,
  setAgentNameFilters,
  agentModelFilters,
  setAgentModelFilters,
  setAllAgentFilters,
  sortFilterEntries,
  formatAgentFilterLabel,
  orderedAgentLogs,
  getAgentLogTokenSummary,
  renderAgentLogMessage,
  agentLogsRef,
  followAgentLogs,
  setFollowAgentLogs,
  onExport,
  onTaskClick,
  showAdvanced,
  setShowAdvanced,
  highlightedLogRef
}: AgentLogsPanelProps) => (
  <section className="panel agent-logs-panel" id="agent-logs">
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <h2>Agent Logs</h2>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <input
            className="filter-input"
            placeholder="Filter agent logs..."
            value={agentLogFilter}
            onChange={(e) => setAgentLogFilter(e.target.value)}
          />
          <select
            className="filter-input"
            value={agentLogLimit}
            onChange={(e) => setAgentLogLimit(Number(e.target.value))}
          >
            {[50, 120, 200].map((count) => (
              <option key={count} value={count}>
                Last {count}
              </option>
            ))}
          </select>
          <button
            className={`chip ${showAdvanced ? "active" : ""}`}
            onClick={() => setShowAdvanced(!showAdvanced)}
            type="button"
          >
            {showAdvanced ? "Simple" : "Advanced"}
          </button>
          <button className="danger" onClick={clearLogs} type="button">
            <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="currentColor"
                d="M9 3h6l1 2h5v2H3V5h5l1-2zm1 6h2v9h-2V9zm4 0h2v9h-2V9zM7 9h2v9H7V9z"
              />
            </svg>
            Clear Logs
          </button>
          <button className="chip" onClick={onExport} type="button">
            Export
          </button>
        </div>
      </div>
    </div>
    {showAdvanced && (
      <div style={{ display: "flex", gap: 8, padding: "10px 0", flexWrap: "wrap" }}>
        <span className="chip-label">Filters:</span>
        {["transient", "permanent", "artifact", "timeout"].map(cat => (
          <button
            key={cat}
            className={`chip ${agentTypeFilters[cat] ? "active" : ""}`}
            onClick={() => setAgentTypeFilters((prev: Record<string, boolean>) => ({ ...prev, [cat]: !prev[cat] }))}
            type="button"
          >
            {formatAgentFilterLabel(cat, "type")}
          </button>
        ))}
      </div>
    )}
    <div
      className="agent-logs-scroll"
      ref={agentLogsRef}
      onScroll={() => {
        const node = agentLogsRef.current;
        if (!node) return;
        const atTop = node.scrollTop < 40;
        setFollowAgentLogs(atTop);
      }}
    >
      <table className="table agent-logs-table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Task</th>
            <th>Source</th>
            {showAdvanced ? <th>Phase</th> : <th>Meta</th>}
            {showAdvanced && <th>Correlation ID</th>}
            {showAdvanced && <th>Error</th>}
            {showAdvanced && <th>Duration</th>}
          </tr>
        </thead>
        <tbody>
          {orderedAgentLogs.map((l) => {
            const tokenMeta = getAgentLogTokenSummary(l);
            const logMeta = getAgentLogMetadata(l);
            const isHighlighted = highlightedLogRef === `agent-${l.id}`;
            return (
              <Fragment key={l.id}>
                <tr
                  className={`agent-log-meta ${isHighlighted ? "log-highlight" : ""}`}
                  id={`agent-log-${l.id}`}
                >
                  <td>{formatTimestamp(l.ts)}</td>
                  <td>
                    {l.task_id ? (
                      <a
                        href="#"
                        className="task-id-link"
                        onClick={(e) => {
                          e.preventDefault();
                          onTaskClick(l.task_id!);
                        }}
                      >
                        {l.task_id}
                      </a>
                    ) : (
                      "-"
                    )}
                  </td>
                  <td>{l.source || "-"}</td>
                  {showAdvanced ? (
                    <td>{logMeta.phase}</td>
                  ) : (
                    <td className="agent-log-meta-detail">
                      {tokenMeta ? (
                        <div className="token-pills">
                          {tokenMeta.input !== null && (
                            <Badge variant="info" icon={<IconTerminal />}>In {String(tokenMeta.input)}</Badge>
                          )}
                          {tokenMeta.output !== null && (
                            <Badge variant="success" icon={<IconTerminal />}>Out {String(tokenMeta.output)}</Badge>
                          )}
                        </div>
                      ) : (
                        "Details"
                      )}
                    </td>
                  )}
                  {showAdvanced && (
                    <td className="agent-log-meta-detail">
                      <span className="correlation-id">{logMeta.correlationId}</span>
                    </td>
                  )}
                  {showAdvanced && (
                    <td className="agent-log-meta-detail">
                      <div style={{ display: "flex", gap: "4px", flexWrap: "wrap" }}>
                        {logMeta.errorCategory.label !== "-" && (
                          <Badge variant="error" icon={<IconAlertTriangle />}>
                            {logMeta.errorCategory.label}
                          </Badge>
                        )}
                        {logMeta.retryable.label !== "-" && (
                          <Badge variant={logMeta.retryable.label === "Retryable" ? "success" : "error"}>
                            {logMeta.retryable.label}
                          </Badge>
                        )}
                        {logMeta.isTimeout && (
                          <Badge variant="error" icon={<IconClock />}>Timeout</Badge>
                        )}
                        {l.attempt && (
                          <Badge variant="warning">Attempt {l.attempt}</Badge>
                        )}
                      </div>
                    </td>
                  )}
                  {showAdvanced && (
                    <td className="agent-log-meta-detail">
                      <span className="duration">{logMeta.duration}</span>
                    </td>
                  )}
                </tr>
                <tr className={`agent-log-body ${isHighlighted ? "log-highlight" : ""}`}>
                  <td colSpan={showAdvanced ? 6 : 4} className="agent-log-body-cell">
                    <div className="agent-log-body-label">Message</div>
                    <div className="agent-log-body-divider" aria-hidden="true" />
                    {renderAgentLogMessage(l)}
                  </td>
                </tr>
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
    <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 10 }}>
      <button
        className={`chip ${followAgentLogs ? "active" : ""}`}
        onClick={() => {
          setFollowAgentLogs((prev) => {
            const next = !prev;
            if (next && agentLogsRef.current) {
              agentLogsRef.current.scrollTop = 0;
            }
            return next;
          });
        }}
        type="button"
      >
        Follow
      </button>
    </div>
  </section>
);
