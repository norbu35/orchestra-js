import { Badge } from "./Badge";
import { IconAlertTriangle, IconActivity, IconInfo } from "../lib/icons";
import { formatTimestamp } from "../lib/format";
import type { Incident } from "../lib/types";

type IncidentPanelProps = {
  incidents: Incident[];
  onAcknowledge: (incidentId: string) => void;
  onClearAll: () => void;
  onNavigateToEvent: (eventId: string) => void;
  onFilterByTask: (taskId: string) => void;
};

export const IncidentPanel = ({
  incidents,
  onAcknowledge,
  onClearAll,
  onNavigateToEvent,
  onFilterByTask
}: IncidentPanelProps) => {
  const sortedIncidents = [...incidents].sort(
    (a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime()
  );

  const criticalCount = incidents.filter(i => i.severity === "critical").length;
  const highCount = incidents.filter(i => i.severity === "high").length;
  const unacknowledgedCount = incidents.filter(i => !i.acknowledged).length;

  return (
    <section className="panel incident-panel" id="incidents">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <h2 style={{ margin: 0 }}>Incidents</h2>
          <Badge variant="outline">{incidents.length}</Badge>
          {criticalCount > 0 && (
            <Badge variant="error" icon={<IconAlertTriangle />}>{criticalCount} Critical</Badge>
          )}
          {highCount > 0 && (
            <Badge variant="warning" icon={<IconAlertTriangle />}>{highCount} High</Badge>
          )}
          {unacknowledgedCount > 0 && (
            <Badge variant="info" icon={<IconActivity />}>{unacknowledgedCount} New</Badge>
          )}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          {incidents.length > 0 && (
            <button className="danger" onClick={onClearAll} type="button">
              Clear All
            </button>
          )}
        </div>
      </div>

      {sortedIncidents.length === 0 ? (
        <div className="notice" style={{ marginTop: 12 }}>
          No incidents recorded. System is healthy.
        </div>
      ) : (
        <div className="incident-list">
          {sortedIncidents.map((incident) => (
            <div
              key={incident.id}
              className={`incident-card severity-${incident.severity} ${incident.acknowledged ? "acknowledged" : ""}`}
            >
              <div className="incident-header">
                <span className="incident-title">{incident.type.charAt(0).toUpperCase() + incident.type.slice(1)}</span>
                <Badge
                   variant={incident.severity === "critical" ? "error" : incident.severity === "high" ? "warning" : "info"}
                   icon={<IconAlertTriangle />}
                >
                  {incident.severity}
                </Badge>
                <span className="timestamp">{formatTimestamp(incident.ts)}</span>
              </div>

              <div className="incident-meta">
                <Badge variant="outline" icon={<IconActivity />}>{incident.source}</Badge>
                {incident.taskId && (
                  <a
                    href="#"
                    className="task-id-link"
                    onClick={(e) => {
                      e.preventDefault();
                      onFilterByTask(incident.taskId!);
                    }}
                  >
                    Task {incident.taskId}
                  </a>
                )}
              </div>

              <div className="incident-message">
                {incident.message}
              </div>

              <div className="incident-actions">
                {!incident.acknowledged && (
                  <button
                    className="acknowledge-button"
                    onClick={() => onAcknowledge(incident.id)}
                    type="button"
                  >
                    Acknowledge
                  </button>
                )}
                {incident.relatedEventIds.length > 0 && (
                  <button
                    className="acknowledge-button"
                    onClick={() => onNavigateToEvent(incident.relatedEventIds[0])}
                    type="button"
                  >
                    View Source Event
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
};
