import { useState } from "react";
import { formatTimestamp, formatDuration, formatTitle } from "../lib/format";
import type { TaskTimelineEvent } from "../lib/types";

type TimelineViewProps = {
  taskId: string;
  taskTitle: string;
  events: TaskTimelineEvent[];
  onClose: () => void;
};

export const TimelineView = ({ taskId, taskTitle, events, onClose }: TimelineViewProps) => {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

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
                <span className="badge status-pill status-phase">{formatTitle(phase)}</span>
                <span style={{ color: "var(--muted)", fontSize: 12 }}>
                  {phaseEvents.length} events
                </span>
              </div>
              <div className="timeline-events">
                {phaseEvents.map((event, idx) => {
                  const isExpanded = expanded[event.id];
                  const prevEvent = phaseEvents[idx - 1];
                  const timeSincePrev = prevEvent
                    ? new Date(event.ts).getTime() - new Date(prevEvent.ts).getTime()
                    : null;

                  return (
                    <div key={event.id} className={`timeline-event type-${event.type}`}>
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
                          {event.duration !== undefined && (
                            <span>Duration: {formatDuration(event.duration)}</span>
                          )}
                          {event.type && (
                            <span className="badge">{event.type}</span>
                          )}
                        </div>
                        {(event.type === "error" || event.type === "warning") && !isExpanded && (
                          <button
                            className="expand-toggle"
                            onClick={() => toggleExpand(event.id)}
                            type="button"
                          >
                            + Details
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};
