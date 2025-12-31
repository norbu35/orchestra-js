type ControlsBarProps = {
  view: "overview" | "activity";
  setView: (view: "overview" | "activity") => void;
  status: string;
  toggleRun: () => void;
  pause: () => void;
  resetStore: () => void;
  scrollToSection: (id: string) => void;
};

export const ControlsBar = ({
  view,
  setView,
  status,
  toggleRun,
  pause,
  resetStore,
  scrollToSection
}: ControlsBarProps) => (
  <section className="controls">
    <div className="toggle">
      <button
        className={view === "overview" ? "active" : undefined}
        onClick={() => setView("overview")}
      >
        Task Board
      </button>
      <button
        className={view === "activity" ? "active" : undefined}
        onClick={() => setView("activity")}
      >
        Activity
      </button>
    </div>
    {view === "activity" && (
      <div className="page-nav">
        <button className="chip" type="button" onClick={() => scrollToSection("system-logs")}>
          System Logs
        </button>
        <button className="chip" type="button" onClick={() => scrollToSection("agent-logs")}>
          Agent Logs
        </button>
        <button className="chip" type="button" onClick={() => scrollToSection("activity-stream")}>
          Activity Stream
        </button>
      </div>
    )}
    <div className="actions">
      <button
        className={status === "running" || status === "starting" ? "stop" : "start"}
        onClick={toggleRun}
      >
        {status === "paused"
          ? "Resume"
          : (status === "running" || status === "starting" ? "Stop" : "Start")}
      </button>
      <button
        className="pause"
        onClick={pause}
        disabled={status !== "running"}
      >
        Pause
      </button>
      <button className="reset" onClick={resetStore}>
        Reset Store
      </button>
    </div>
  </section>
);
