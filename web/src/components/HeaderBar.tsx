type OrchestrationStatus = {
  label: string;
  tone: string;
  detail?: string | null;
};

type HeaderBarProps = {
  status: OrchestrationStatus;
};

export const HeaderBar = ({ status }: HeaderBarProps) => (
  <header className="header">
    <div className="title">
      <span>Orchestra Control</span>
      <h1>Agent Orchestration Console</h1>
    </div>
    <div className={`status-pill header-status ${status.tone}`}>
      <span className="dot" />
      <span>Status: {status.label}</span>
      {status.detail && <span className="status-detail">{status.detail}</span>}
    </div>
  </header>
);
