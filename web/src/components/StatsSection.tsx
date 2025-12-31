type Stats = {
  total: number;
  pending: number;
  running: number;
  done: number;
  retry: number;
  stopped: number;
  blocked: number;
};

type TokenTotals = {
  input: number;
  output: number;
  total: number;
};

type StatsSectionProps = {
  stats: Stats;
  tokenTotals: TokenTotals;
};

export const StatsSection = ({ stats, tokenTotals }: StatsSectionProps) => {
  const statItems = [
    { label: "Total", value: stats.total, className: "stat-total" },
    { label: "Pending", value: stats.pending, className: "status-pending" },
    { label: "Running", value: stats.running, className: "status-running" },
    { label: "Done", value: stats.done, className: "status-done" },
    { label: "Retry", value: stats.retry, className: "status-pending" },
    { label: "Stopped", value: stats.stopped, className: "status-blocked" }
  ];
  return (
    <section className="stats compact">
      <div className="stats-grid">
        {statItems.map((item) => (
          <div className={`stat-pill ${item.className}`} key={item.label}>
            <span>{item.label}</span>
            <strong>{item.value}</strong>
          </div>
        ))}
        <div className="stat-pill stat-tokens">
          <span>Tokens</span>
          <strong>{tokenTotals.total}</strong>
        </div>
      </div>
      <div className="stats-bar" aria-label="Task distribution">
        {[
          { key: "pending", value: stats.pending, className: "segment-pending" },
          { key: "running", value: stats.running, className: "segment-running" },
          { key: "done", value: stats.done, className: "segment-done" },
          { key: "retry", value: stats.retry, className: "segment-retry" },
          { key: "stopped", value: stats.stopped, className: "segment-stopped" }
        ].map((segment) => {
          const total = Math.max(stats.total, 1);
          const width = (segment.value / total) * 100;
          return (
            <span
              key={segment.key}
              className={`stats-segment ${segment.className}`}
              style={{ width: `${width}%` }}
              title={`${segment.key}: ${segment.value}`}
            />
          );
        })}
      </div>
      <div className="stats-meta">
        <div className="stats-meta-row">
          <span>Token flow</span>
          <strong>
            In {tokenTotals.input} · Out {tokenTotals.output}
          </strong>
        </div>
      </div>
    </section>
  );
};
