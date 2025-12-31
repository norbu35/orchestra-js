import type { RefObject } from "react";
import { Fragment } from "react";

import { formatTimestamp } from "../lib/format";
import type { Log } from "../lib/types";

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
  renderAgentLogMessage: (log: Log) => JSX.Element;
  agentLogsRef: RefObject<HTMLDivElement | null>;
  followAgentLogs: boolean;
  setFollowAgentLogs: (value: boolean | ((prev: boolean) => boolean)) => void;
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
  setFollowAgentLogs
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
          <button className="danger" onClick={clearLogs} type="button">
            <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="currentColor"
                d="M9 3h6l1 2h5v2H3V5h5l1-2zm1 6h2v9h-2V9zm4 0h2v9h-2V9zM7 9h2v9H7V9z"
              />
            </svg>
            Clear Logs
          </button>
        </div>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <div className="chip-group">
          <button className="chip" type="button" onClick={() => setAllAgentFilters(true)}>
            All
          </button>
          <button className="chip" type="button" onClick={() => setAllAgentFilters(false)}>
            None
          </button>
        </div>
        <div className="chip-group">
          <span className="chip-label">Type</span>
          {sortFilterEntries(agentFilterCounts.typeCounts).map(([key, count]) => (
            <button
              key={key}
              className={`chip ${agentTypeFilters[key] ? "active" : ""}`}
              onClick={() => setAgentTypeFilters((prev) => ({ ...prev, [key]: !prev[key] }))}
              type="button"
            >
              {formatAgentFilterLabel(key, "type")}
              <span className="chip-count">{count}</span>
            </button>
          ))}
        </div>
        <div className="chip-group">
          <span className="chip-label">Agent</span>
          {sortFilterEntries(agentFilterCounts.agentCounts).map(([key, count]) => (
            <button
              key={key}
              className={`chip ${agentNameFilters[key] ? "active" : ""}`}
              onClick={() => setAgentNameFilters((prev) => ({ ...prev, [key]: !prev[key] }))}
              type="button"
            >
              {formatAgentFilterLabel(key, "agent")}
              <span className="chip-count">{count}</span>
            </button>
          ))}
        </div>
        <div className="chip-group">
          <span className="chip-label">Model</span>
          {sortFilterEntries(agentFilterCounts.modelCounts).map(([key, count]) => (
            <button
              key={key}
              className={`chip ${agentModelFilters[key] ? "active" : ""}`}
              onClick={() => setAgentModelFilters((prev) => ({ ...prev, [key]: !prev[key] }))}
              type="button"
            >
              {formatAgentFilterLabel(key, "model")}
              <span className="chip-count">{count}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
    <div
      className="agent-logs-scroll"
      ref={agentLogsRef}
      onScroll={() => {
        const node = agentLogsRef.current;
        if (!node) return;
        const atBottom = node.scrollHeight - node.scrollTop - node.clientHeight < 40;
        setFollowAgentLogs(atBottom);
      }}
    >
      <table className="table agent-logs-table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Task</th>
            <th>Source</th>
            <th>Meta</th>
          </tr>
        </thead>
        <tbody>
          {orderedAgentLogs.map((l) => {
            const tokenMeta = getAgentLogTokenSummary(l);
            return (
              <Fragment key={l.id}>
                <tr className="agent-log-meta">
                  <td>{formatTimestamp(l.ts)}</td>
                  <td>{l.task_id || "-"}</td>
                  <td>{l.source || "-"}</td>
                  <td className="agent-log-meta-detail">
                    {tokenMeta ? (
                      <div className="token-pills">
                        {tokenMeta.input !== null && (
                          <span className="badge token-badge">In {tokenMeta.input}</span>
                        )}
                        {tokenMeta.output !== null && (
                          <span className="badge token-badge">Out {tokenMeta.output}</span>
                        )}
                      </div>
                    ) : (
                      "Details"
                    )}
                  </td>
                </tr>
                <tr className="agent-log-body">
                  <td colSpan={4} className="agent-log-body-cell">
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
              agentLogsRef.current.scrollTop = agentLogsRef.current.scrollHeight;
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
