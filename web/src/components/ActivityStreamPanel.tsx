import type { RefObject } from 'react'
import React from 'react'

import type { FeedFilterId } from '../lib/constants'
import { EVENT_TYPE_LABELS, FEED_FILTERS } from '../lib/constants'
import { formatTimestamp } from '../lib/format'
import { IconActivity } from '../lib/icons'
import type { LiveEvent } from '../lib/types'
import { Badge } from './Badge'

type ActivityStreamPanelProps = {
  streamConnected: boolean
  pollHealthy: boolean
  activitySummary?: string
  feedFilter: string
  setFeedFilter: (value: string) => void
  feedFilters: Record<FeedFilterId, boolean>
  setFeedFilters: (
    value:
      | Record<FeedFilterId, boolean>
      | ((prev: Record<FeedFilterId, boolean>) => Record<FeedFilterId, boolean>)
  ) => void
  feedCounts: Record<FeedFilterId, number>
  setAllFeedFilters: (enabled: boolean) => void
  setOpenCodeOnlyFilters: () => void
  clearStream: () => void
  filteredLiveEvents: LiveEvent[]
  liveFeedRef: RefObject<HTMLDivElement | null>
  followFeed: boolean
  setFollowFeed: (value: boolean | ((prev: boolean) => boolean)) => void
  formatLiveMessage: (raw: string) => React.ReactElement
}

export const ActivityStreamPanel = ({
  streamConnected,
  pollHealthy,
  activitySummary,
  feedFilter,
  setFeedFilter,
  feedFilters,
  setFeedFilters,
  feedCounts,
  setAllFeedFilters,
  setOpenCodeOnlyFilters,
  clearStream,
  filteredLiveEvents,
  liveFeedRef,
  followFeed,
  setFollowFeed,
  formatLiveMessage,
}: ActivityStreamPanelProps) => (
  <section className="panel resizable live-feed-panel activity-stream-panel" id="activity-stream">
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 12,
        flexWrap: 'wrap',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <h2 style={{ margin: 0 }}>Activity Stream</h2>
          <span className={`live-indicator ${streamConnected ? 'on' : 'off'}`}>
            <span className="live-dot" />
            OpenCode
          </span>
          <span className={`live-indicator ${pollHealthy ? 'on' : 'off'}`}>
            <span className="live-dot" />
            Orchestrator
          </span>
        </div>
        {activitySummary && (
          <span style={{ color: 'var(--muted)', fontSize: 12 }}>{activitySummary}</span>
        )}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <div className="chip-group">
          <button className="chip" type="button" onClick={() => setAllFeedFilters(true)}>
            All
          </button>
          <button className="chip" type="button" onClick={setOpenCodeOnlyFilters}>
            OpenCode
          </button>
          <button className="chip" type="button" onClick={() => setAllFeedFilters(false)}>
            None
          </button>
        </div>
        <input
          className="filter-input"
          placeholder="Search activity..."
          value={feedFilter}
          onChange={e => setFeedFilter(e.target.value)}
        />
        <div className="chip-group">
          {FEED_FILTERS.map(filter => (
            <button
              key={filter.id}
              className={`chip ${feedFilters[filter.id] ? 'active' : ''}`}
              onClick={() => setFeedFilters(prev => ({ ...prev, [filter.id]: !prev[filter.id] }))}
              type="button"
            >
              {filter.label}
              <span className="chip-count">{feedCounts[filter.id]}</span>
            </button>
          ))}
        </div>
        <button className="danger" onClick={clearStream}>
          <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
            <path
              fill="currentColor"
              d="M9 3h6l1 2h5v2H3V5h5l1-2zm1 6h2v9h-2V9zm4 0h2v9h-2V9zM7 9h2v9H7V9z"
            />
          </svg>
          Clear OpenCode Events
        </button>
      </div>
    </div>
    <div className="live-feed-scroll" ref={liveFeedRef}>
      {filteredLiveEvents.length === 0 && (
        <div className="notice">No recent activity from selected sources.</div>
      )}
      {filteredLiveEvents.map(event => {
        const eventLabel =
          event.kind === 'opencode' ? EVENT_TYPE_LABELS[event.label] || event.label : event.label
        return (
          <div
            key={event.id}
            style={{
              display: 'grid',
              gap: 6,
              padding: '10px 12px',
              borderRadius: 14,
              border: '1px solid var(--line)',
              background: 'rgba(12, 17, 29, 0.7)',
            }}
          >
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
              <Badge variant="outline" icon={<IconActivity />}>
                {event.kind}
              </Badge>
              <Badge title={eventLabel}>{eventLabel}</Badge>
              <span className="timestamp">{formatTimestamp(event.ts)}</span>
              <span style={{ color: 'var(--muted)', fontSize: 12 }}>Task: {event.task}</span>
            </div>
            <div style={{ fontFamily: '"IBM Plex Mono", monospace', fontSize: 12 }}>
              {formatLiveMessage(event.message)}
            </div>
          </div>
        )
      })}
    </div>
    <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 10 }}>
      <button
        className={`chip ${followFeed ? 'active' : ''}`}
        onClick={() => {
          setFollowFeed(prev => {
            const next = !prev
            if (next) {
              requestAnimationFrame(() => {
                if (liveFeedRef.current) {
                  liveFeedRef.current.scrollTop = 0
                }
              })
            }
            return next
          })
        }}
        type="button"
      >
        Follow
      </button>
    </div>
  </section>
)
