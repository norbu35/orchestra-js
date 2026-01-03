import { useRef, useState } from "react";
import { ActivityStreamPanel } from "../components/ActivityStreamPanel";
import { IncidentPanel } from "../components/IncidentPanel";
import { useActivityLogic } from "../hooks/useActivityLogic";
import { useAutoScroll } from "../hooks/useAutoScroll";
import type { FeedFilterId } from "../lib/constants";
import { DEFAULT_FEED_FILTERS, FEED_FILTERS } from "../lib/constants";
import { formatLiveMessage } from "../lib/logRenderers";
import type { Incident, Log, OpencodeEvent } from "../lib/types";

type ActivityViewProps = {
  incidents: Incident[];
  onAcknowledgeIncident: (incidentId: string) => void;
  onClearAllIncidents: () => void;
  onNavigateToEvent: (eventId: string) => void;
  onFilterByTask: (taskId: string) => void;
  streamConnected: boolean;
  pollHealthy: boolean;
  clearStream: () => void;
  logs: Log[];
  agentLogs: Log[];
  opencodeEvents: OpencodeEvent[];
  lastPollAt: number | null;
};

export const ActivityView = ({
  incidents,
  onAcknowledgeIncident,
  onClearAllIncidents,
  onNavigateToEvent,
  onFilterByTask,
  streamConnected,
  pollHealthy,
  clearStream,
  logs,
  agentLogs,
  opencodeEvents,
  lastPollAt
}: ActivityViewProps) => {
  const [feedFilter, setFeedFilter] = useState("");
  const [feedFilters, setFeedFilters] = useState<Record<FeedFilterId, boolean>>(
    () => ({ ...DEFAULT_FEED_FILTERS })
  );
  const [followFeed, setFollowFeed] = useState(true);
  const liveFeedRef = useRef<HTMLDivElement | null>(null);

  const { liveEvents, filteredLiveEvents, feedCounts, activitySummary } = useActivityLogic(
    logs,
    agentLogs,
    opencodeEvents,
    feedFilters,
    feedFilter,
    followFeed,
    lastPollAt
  );

  useAutoScroll(liveFeedRef, [filteredLiveEvents.length], followFeed, "top");

  const setAllFeedFilters = (enabled: boolean) => {
    setFeedFilters(
      FEED_FILTERS.reduce((acc, filter) => {
        acc[filter.id] = enabled;
        return acc;
      }, {} as Record<FeedFilterId, boolean>)
    );
  };

  const setOpenCodeOnlyFilters = () => {
    setFeedFilters(
      FEED_FILTERS.reduce((acc, filter) => {
        acc[filter.id] = !["system", "agent"].includes(filter.id);
        return acc;
      }, {} as Record<FeedFilterId, boolean>)
    );
  };

  return (
    <>
      <IncidentPanel
        incidents={incidents}
        onAcknowledge={onAcknowledgeIncident}
        onClearAll={onClearAllIncidents}
        onNavigateToEvent={onNavigateToEvent}
        onFilterByTask={onFilterByTask}
      />
      <ActivityStreamPanel
        streamConnected={streamConnected}
        pollHealthy={pollHealthy}
        activitySummary={activitySummary}
        feedFilter={feedFilter}
        setFeedFilter={setFeedFilter}
        feedFilters={feedFilters}
        setFeedFilters={setFeedFilters}
        feedCounts={feedCounts}
        setAllFeedFilters={setAllFeedFilters}
        setOpenCodeOnlyFilters={setOpenCodeOnlyFilters}
        clearStream={clearStream}
        filteredLiveEvents={filteredLiveEvents}
        liveFeedRef={liveFeedRef}
        followFeed={followFeed}
        setFollowFeed={setFollowFeed}
        formatLiveMessage={formatLiveMessage}
      />
    </>
  );
};
