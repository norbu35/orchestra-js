import { Fragment } from "react";

import { Badge } from "./Badge";
import { IconPlay, IconCheck, IconBlock, IconUser } from "../lib/icons";
import { formatStatusLabel, formatTimestamp, formatTitle, statusClass } from "../lib/format";
import type { Task } from "../lib/types";

type ActiveTaskCard = {
  id: string;
  title: string;
  agent: string;
  phaseStatus: string;
  summary: string;
  lastUpdatedAt: string;
  lastUpdatedAgo: string;
  elapsed: string;
  progress: number;
};

type TaskBoardSectionProps = {
  tasks: Task[];
  activeTaskCards: ActiveTaskCard[];
  expandedTasks: Record<string, boolean>;
  toggleTaskDetails: (taskId: string) => void;
  retryTask: (taskId: string) => void;
  viewLogsForTask: (taskId: string) => void;
  viewTimelineForTask: (taskId: string) => void;
  viewBlockedDetails: (taskId: string) => void;
  blockedEventIdByTask: Record<string, string | null>;
};

const renderTaskList = (value: unknown, emptyLabel = "None") => {
  const items = Array.isArray(value) ? value : [];
  if (!items.length) {
    return <span className="muted">{emptyLabel}</span>;
  }
  return (
    <div className="task-pill-row">
      {items.map((item, index) => (
        <Badge key={`${String(item)}-${index}`} variant="outline">
          {String(item)}
        </Badge>
      ))}
    </div>
  );
};

export const TaskBoardSection = ({
  tasks,
  activeTaskCards,
  expandedTasks,
  toggleTaskDetails,
  retryTask,
  viewLogsForTask,
  viewTimelineForTask,
  viewBlockedDetails,
  blockedEventIdByTask
}: TaskBoardSectionProps) => (
  <section className="panel">
    <h2>Task Board</h2>
    <div className="active-task-window">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
        <h3>Active Tasks</h3>
        <span className="badge">{activeTaskCards.length}</span>
      </div>
      {activeTaskCards.length === 0 ? (
        <div className="notice" style={{ marginTop: 10 }}>
          No active tasks right now.
        </div>
      ) : (
        <div className="active-task-grid">
          {activeTaskCards.map((task) => (
            <div className="active-task-card" key={task.id}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <Badge
                  variant={
                    task.phaseStatus === "blocked"
                      ? "error"
                      : task.phaseStatus === "done"
                      ? "success"
                      : "info"
                  }
                  icon={
                    task.phaseStatus === "blocked" ? (
                      <IconBlock />
                    ) : task.phaseStatus === "done" ? (
                      <IconCheck />
                    ) : (
                      <IconPlay />
                    )
                  }
                >
                  {task.phaseStatus === "blocked" ? "blocked" : task.phaseStatus === "done" ? "done" : "in progress"}
                </Badge>
                <Badge variant="outline" icon={<IconUser />}>
                  {task.agent}
                </Badge>
              </div>
              <div style={{ fontWeight: 600 }}>
                {task.id} — {task.title}
              </div>
                  <div className="task-meta">
                {task.lastUpdatedAt ? (
                  <>
                    <span>Updated {task.lastUpdatedAgo} ago</span>
                    {task.elapsed && <span>• Elapsed {task.elapsed}</span>}
                  </>
                ) : (
                  <span>Awaiting output</span>
                )}
                <button
                  className="link-button"
                  type="button"
                  onClick={() => viewLogsForTask(task.id)}
                >
                  View logs
                </button>
                <button
                  className="link-button"
                  type="button"
                  onClick={() => viewTimelineForTask(task.id)}
                >
                  Timeline
                </button>
              </div>
              <div className="progress-bar" aria-label={`Progress ${task.progress}%`}>
                <div
                  className={`progress-fill ${
                    task.phaseStatus === "blocked"
                      ? "progress-blocked"
                      : task.phaseStatus === "done"
                      ? "progress-done"
                      : "progress-running"
                  }`}
                  style={{ width: `${task.progress}%` }}
                />
              </div>
              <div className="summary-snippet">
                {task.summary}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
    <div className="task-list-scroll">
      <table className="table">
        <thead>
          <tr>
            <th>Task</th>
            <th>Status</th>
            <th>Depends On</th>
          </tr>
        </thead>
        <tbody>
          {tasks.map((t) => {
            const payload = t.payload || {};
            const expanded = Boolean(expandedTasks[t.id]);
            const acceptance = Array.isArray((payload as any).acceptance_criteria)
              ? (payload as any).acceptance_criteria
              : [];
            return (
              <Fragment key={t.id}>
                <tr>
                  <td>
                    <button
                      className="task-title-button"
                      type="button"
                      onClick={() => toggleTaskDetails(t.id)}
                      aria-expanded={expanded}
                    >
                      <span className="task-title-text">
                        {t.id} — {(payload as any).title || "Untitled"}
                      </span>
                      <span className="task-title-caret">
                        {expanded ? "-" : "+"}
                      </span>
                    </button>
                  </td>
                  <td className="task-status-cell">
                    <div style={{ display: "grid", gap: 4 }}>
                      {(() => {
                        const isRunning =
                          t.status === "in_progress" || t.current_phase_status === "in_progress";
                        const label = isRunning
                          ? (t.current_phase ? formatTitle(t.current_phase) : "In Progress")
                          : formatStatusLabel(t.status || "unknown");
                        
                        let variant: "default" | "success" | "warning" | "error" | "info" = "default";
                        const status = t.status || "pending";
                        if (status === "done") variant = "success";
                        else if (status === "blocked" || status === "stopped") variant = "error";
                        else if (status === "in_progress") variant = "info";
                        else if (status === "retry_scheduled") variant = "warning";
                        else variant = "warning"; // pending

                        return (
                          <Badge variant={variant}>
                            {label}
                          </Badge>
                        );
                      })()}
                      {t.retry_at && t.status === "retry_scheduled" && (
                        <span className="timestamp">
                          retry at {formatTimestamp(t.retry_at)}
                        </span>
                      )}
                      {t.blocked_reason && (
                        <span style={{ color: "var(--muted)", fontSize: 12 }}>
                          {t.blocked_reason}
                        </span>
                      )}
                      {(t.status === "blocked" || t.status === "retry_scheduled") && (
                        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                          <button
                            className="action-button"
                            type="button"
                            onClick={() => retryTask(t.id)}
                          >
                            Retry
                          </button>
                          {t.status === "blocked" && blockedEventIdByTask[t.id] && (
                            <button
                              className="link-button"
                              type="button"
                              onClick={() => viewBlockedDetails(t.id)}
                            >
                              View block log
                            </button>
                          )}
                          {t.status === "blocked" && !blockedEventIdByTask[t.id] && (
                            <button
                              className="link-button"
                              type="button"
                              onClick={() => viewTimelineForTask(t.id)}
                            >
                              Timeline
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </td>
                  <td>{(t.depends_on || []).join(", ") || "-"}</td>
                </tr>
                {expanded && (
                  <tr className="task-details-row">
                    <td colSpan={3}>
                      <div className="task-details">
                        <div className="task-details-header">
                          <div className="task-details-title">
                            {(payload as any).title || "Untitled"}
                          </div>
                          {(payload as any).area && (
                            <span className="badge">Area: {(payload as any).area}</span>
                          )}
                        </div>
                        {(payload as any).description && (
                          <p className="task-details-description">
                            {(payload as any).description}
                          </p>
                        )}
                        <div className="task-details-grid">
                          <div className="task-detail-card">
                            <div className="task-detail-label">Requirements</div>
                            {renderTaskList((payload as any).requirement_refs, "None listed")}
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Design Refs</div>
                            {renderTaskList((payload as any).design_refs, "None listed")}
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Dependencies</div>
                            {renderTaskList((payload as any).depends_on, "None")}
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Parallelizable</div>
                            {renderTaskList((payload as any).parallelizable_with, "None")}
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Estimate</div>
                            <span className="task-detail-value">
                              {(payload as any).estimate_days ?? "—"} day(s)
                            </span>
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Complexity</div>
                            <span className="task-detail-value">
                              {(payload as any).complexity ? formatTitle(String((payload as any).complexity)) : "—"}
                            </span>
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Risk</div>
                            <span className="task-detail-value">
                              {(payload as any).risk_level ? formatTitle(String((payload as any).risk_level)) : "—"}
                            </span>
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Critical Path</div>
                            <span className="task-detail-value">
                              {(payload as any).on_critical_path ? "Yes" : "No"}
                            </span>
                          </div>
                        </div>
                        <div className="task-detail-card">
                          <div className="task-detail-label">Acceptance Criteria</div>
                          {acceptance.length ? (
                            <ul className="task-criteria">
                              {acceptance.map((criterion: any, idx: number) => {
                                const verify = criterion?.verify || {};
                                const verifyText = [
                                  verify.type ? `(${verify.type})` : "",
                                  verify.value || verify.expect || ""
                                ]
                                  .filter(Boolean)
                                  .join(" ");
                                return (
                                  <li key={`${t.id}-criterion-${idx}`}>
                                    <div className="task-criteria-title">
                                      {criterion?.criterion || `Criterion ${idx + 1}`}
                                    </div>
                                    {verifyText && (
                                      <div className="task-criteria-verify">
                                        Verify: {verifyText}
                                      </div>
                                    )}
                                  </li>
                                );
                              })}
                            </ul>
                          ) : (
                            <span className="muted">No acceptance criteria listed.</span>
                          )}
                        </div>
                        <div className="task-details-grid">
                          <div className="task-detail-card">
                            <div className="task-detail-label">Tests Required</div>
                            {renderTaskList((payload as any).tests_required, "None")}
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Test Names</div>
                            {renderTaskList((payload as any).test_names, "None")}
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Deliverables</div>
                            {renderTaskList((payload as any).deliverables, "None")}
                          </div>
                          <div className="task-detail-card">
                            <div className="task-detail-label">Risk Notes</div>
                            <span className="task-detail-value">
                              {(payload as any).risk_notes || "None"}
                            </span>
                          </div>
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  </section>
);
