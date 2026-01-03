import { useEffect, useState } from "react";
import { formatTimestamp, formatDuration, formatTitle } from "../lib/format";
import type { TaskTimelineEvent } from "../lib/types";

type TimelineViewProps = {
  taskId: string;
  taskTitle: string;
  events: TaskTimelineEvent[];
  onClose: () => void;
  onJumpToLog: (logRef: string, taskId: string) => void;
  highlightedEventId?: string | null;
};

export const TimelineView = ({ taskId, taskTitle, events, onClose, onJumpToLog, highlightedEventId }: TimelineViewProps) => {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [collapsedPhases, setCollapsedPhases] = useState<Record<string, boolean>>({});

  const sortedEvents = [...events].sort(
    (a, b) => new Date(a.ts).getTime() - new Date(b.ts).getTime()
  );

  const groupedByPhase = sortedEvents.reduce((acc, event) => {
    const phase = event.phase || "general";
    if (!acc[phase]) {
      acc[phase] = [];
    }
    acc[phase].push(event);
    return acc;
  }, {} as Record<string, TaskTimelineEvent[]>);

  const toggleExpand = (eventId: string) => {
    setExpanded(prev => ({ ...prev, [eventId]: !prev[eventId] }));
  };

  const togglePhase = (phase: string) => {
    setCollapsedPhases(prev => ({ ...prev, [phase]: !prev[phase] }));
  };

  useEffect(() => {
    if (!highlightedEventId) return;
    const node = document.getElementById(`timeline-event-${highlightedEventId}`);
    if (node) {
      node.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [highlightedEventId, events]);

  useEffect(() => {
    if (!highlightedEventId) return;
    const event = events.find((item) => item.id === highlightedEventId);
    if (event?.phase) {
      setCollapsedPhases(prev => ({ ...prev, [event.phase]: false }));
    }
  }, [highlightedEventId, events]);

  return (
    <section className="panel" id="timeline-view">
      <div className="timeline-header">
        <div>
          <h3 style={{ margin: 0, marginBottom: 4 }}>Timeline: {taskId}</h3>
          <div style={{ color: "var(--muted)", fontSize: 12 }}>{taskTitle}</div>
        </div>
        <button
          className="chip"
          onClick={onClose}
          type="button"
        >
          Close
        </button>
      </div>

      <div className="timeline-view">
        <div className="timeline-tasks">
          {Object.entries(groupedByPhase).map(([phase, phaseEvents]) => (
            <div key={phase} className="timeline-task">
              <div className="timeline-task-header">
                <button
                  className="timeline-collapse-toggle"
                  type="button"
                  onClick={() => togglePhase(phase)}
                  aria-expanded={!collapsedPhases[phase]}
                >
                  <span className="badge status-pill status-phase">{formatTitle(phase)}</span>
                  <span className="timeline-collapse-label">
                    {collapsedPhases[phase] ? "Show" : "Hide"}
                  </span>
                </button>
                <span className="timestamp">
                  {phaseEvents.length} events
                </span>
              </div>
              {!collapsedPhases[phase] && (
                <div className="timeline-events">
                  {phaseEvents.map((event, idx) => {
                    const isExpanded = expanded[event.id];
                    const isHighlighted = highlightedEventId === event.id;
                    const prevEvent = phaseEvents[idx - 1];
                    const timeSincePrev = prevEvent
                      ? new Date(event.ts).getTime() - new Date(prevEvent.ts).getTime()
                      : null;

                    return (
                      <div
                        key={event.id}
                        id={`timeline-event-${event.id}`}
                        className={`timeline-event type-${event.type} ${isHighlighted ? "highlighted" : ""}`}
                      >
                        <div className="timeline-event-dot" />
                        <div className="timeline-event-content">
                          <div className="timeline-event-time">
                            {formatTimestamp(event.ts)}
                            {timeSincePrev !== null && timeSincePrev > 0 && (
                              <span style={{ marginLeft: 8 }}>
                                (+{formatDuration(timeSincePrev)})
                              </span>
                            )}
                          </div>
                          {event.message && (
                            <div className="timeline-event-message">
                              {event.message}
                            </div>
                          )}
                          <div className="timeline-event-meta">
                            {event.agent && (
                              <span className="badge">{event.agent}</span>
                            )}
                            {event.event && (
                              <span className="badge">
                                {formatTitle(event.event.replaceAll(".", " ").replaceAll("_", " "))}
                              </span>
                            )}
                            {event.duration !== undefined && (
                              <span>Duration: {formatDuration(event.duration)}</span>
                            )}
                            {event.type && (
                              <span className="badge">{event.type}</span>
                            )}
                          </div>
                          <div className="timeline-event-actions">
                            {(event.type === "error" || event.type === "warning") && (
                              <button
                                className="expand-toggle"
                                onClick={() => toggleExpand(event.id)}
                                type="button"
                              >
                                {isExpanded ? "− Details" : "+ Details"}
                              </button>
                            )}
                            {event.logRef && (
                              <button
                                className="expand-toggle"
                                onClick={() => onJumpToLog(event.logRef!, event.taskId)}
                                type="button"
                              >
                                View log
                              </button>
                            )}
                          </div>
                          {isExpanded && (
                            <div className="timeline-event-details">
                              {event.logRef && <div>Log: {event.logRef}</div>}
                              {event.source && <div>Source: {event.source}</div>}
                              {event.phase && <div>Phase: {formatTitle(event.phase)}</div>}
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};
