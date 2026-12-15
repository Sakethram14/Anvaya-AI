import { ArrowRight, GitBranch, Layers, ListChecks, UserPlus } from "lucide-react";

function fmt(n) {
  return n === null || n === undefined ? "—" : n.toLocaleString();
}

// Score axis with the two live thresholds marked where they really are.
function ThresholdAxis({ thresholds }) {
  if (!thresholds) {
    return <div className="muted" style={{ fontSize: 13 }}>Thresholds load from GET /version.</div>;
  }
  const { t_review: tr, t_merge: tm } = thresholds;
  const pct = (v) => `${Math.min(100, Math.max(0, v * 100))}%`;
  return (
    <div className="axis">
      <div className="axis-bar" aria-hidden="true">
        <span className="axis-seg new" style={{ left: 0, width: pct(tr) }} />
        <span className="axis-seg review" style={{ left: pct(tr), width: pct(tm - tr) }} />
        <span className="axis-seg attach" style={{ left: pct(tm), width: pct(1 - tm) }} />
      </div>
      <div className="axis-ticks mono">
        <span style={{ left: 0 }}>0</span>
        <span style={{ left: pct(tr) }}>{tr.toFixed(2)}</span>
        <span style={{ left: pct(tm) }}>{tm.toFixed(2)}</span>
        <span style={{ left: "100%" }}>1</span>
      </div>
      <dl className="axis-legend">
        <div>
          <dt><span className="swatch new" />New entity</dt>
          <dd className="mono">score &lt; {tr.toFixed(2)}</dd>
        </div>
        <div>
          <dt><span className="swatch review" />Human review</dt>
          <dd className="mono">{tr.toFixed(2)} – {tm.toFixed(2)}</dd>
        </div>
        <div>
          <dt><span className="swatch attach" />Auto-attach</dt>
          <dd className="mono">≥ {tm.toFixed(2)}</dd>
        </div>
      </dl>
    </div>
  );
}

export default function OverviewTab({
  status,
  version,
  reasons,
  activity,
  onNavigateTab,
  onFilterReason,
  onOpenRecord,
  onOpenEntity,
}) {
  const totalPending = reasons ? reasons.reduce((acc, r) => acc + (r.pending || 0), 0) : null;
  const maxReason = reasons ? Math.max(1, ...reasons.map((r) => r.pending || 0)) : 1;
  const thresholds = version?.thresholds || null;

  return (
    <div className="stack-lg">
      <header className="page-header">
        <div>
          <h1 className="page-title">Overview</h1>
          <p className="page-sub">Review workload and the live matching configuration.</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn" onClick={() => onNavigateTab("match")}>
            <UserPlus size={14} /> New record
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigateTab("reviews")}
            disabled={!totalPending}
          >
            <ListChecks size={14} /> Open review queue
          </button>
        </div>
      </header>

      <section className="stat-row" aria-label="Key figures">
        <button type="button" className="stat stat-link" onClick={() => onNavigateTab("reviews")}>
          <span className="stat-label">Pending reviews</span>
          <span className="stat-value mono">{fmt(totalPending)}</span>
          <span className="stat-foot">
            {reasons ? `${reasons.length} reasons` : status.kind === "auth" ? "API key required" : "unavailable"}
            <ArrowRight size={12} aria-hidden="true" />
          </span>
        </button>
        <div className="stat">
          <span className="stat-label">Model</span>
          <span className="stat-value mono">{version?.model_version || "—"}</span>
          <span className="stat-foot">
            normalisation <span className="mono">{version?.normalization_version || "—"}</span>
          </span>
        </div>
        <div className="stat">
          <span className="stat-label">Review band</span>
          <span className="stat-value mono">
            {thresholds ? `${thresholds.t_review.toFixed(2)}–${thresholds.t_merge.toFixed(2)}` : "—"}
          </span>
          <span className="stat-foot">pairwise score sent to a person</span>
        </div>
        <div className="stat">
          <span className="stat-label">Service</span>
          <span className={`stat-value stat-status ${status.kind}`}>{status.label}</span>
          <span className="stat-foot">
            build <span className="mono">{version?.commit_sha?.slice(0, 7) || "unknown"}</span>
          </span>
        </div>
      </section>

      <div className="grid-overview">
        <section className="card">
          <div className="card-header">
            <h2 className="card-title">Pending reviews by reason</h2>
            <span className="muted mono" style={{ fontSize: 12 }}>{fmt(totalPending)} total</span>
          </div>
          <div className="card-body">
            {reasons === null ? (
              <div className="empty-state">
                {status.kind === "auth" ? "Set the API key to load the review queue." : "Review data is unavailable."}
              </div>
            ) : reasons.length === 0 ? (
              <div className="empty-state">No pending reviews. Every pair was decided automatically.</div>
            ) : (
              <ul className="reason-bars">
                {reasons.map((item) => {
                  const share = totalPending ? ((item.pending / totalPending) * 100).toFixed(1) : "0.0";
                  return (
                    <li key={item.reason}>
                      <button
                        type="button"
                        className="reason-bar"
                        onClick={() => onFilterReason(item.reason)}
                        title="Open these cases in the review queue"
                      >
                        <span className="reason-bar-label">{item.reason}</span>
                        <span className="reason-bar-value mono">
                          {item.pending.toLocaleString()} <span className="muted">({share}%)</span>
                        </span>
                        <span className="reason-bar-track" aria-hidden="true">
                          <span style={{ width: `${(item.pending / maxReason) * 100}%` }} />
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </section>

        <div className="stack-lg">
          <section className="card">
            <div className="card-header">
              <h2 className="card-title">Decision thresholds</h2>
            </div>
            <div className="card-body">
              <ThresholdAxis thresholds={thresholds} />
              <div className="quick-links">
                <button type="button" className="btn btn-sm" onClick={() => onNavigateTab("batch")}>
                  <Layers size={13} /> Batch ingest
                </button>
                <button type="button" className="btn btn-sm" onClick={() => onNavigateTab("explorer")}>
                  <GitBranch size={13} /> Entity explorer
                </button>
              </div>
            </div>
          </section>

          <section className="card">
            <div className="card-header">
              <h2 className="card-title">Recent activity</h2>
              <span className="muted" style={{ fontSize: 12 }}>this browser session</span>
            </div>
            <div className="card-body">
              {activity.length === 0 ? (
                <div className="muted" style={{ fontSize: 13 }}>
                  Matches, ingests, review decisions and detaches you make will be listed here.
                </div>
              ) : (
                <ul className="activity-list">
                  {activity.map((ev) => (
                    <li key={ev.id}>
                      <div>
                        <div>{ev.summary}</div>
                        <div className="activity-links">
                          {ev.entityId && !ev.entityId.startsWith("(") && (
                            <button type="button" className="link-btn mono" onClick={() => onOpenEntity(ev.entityId)}>
                              {ev.entityId}
                            </button>
                          )}
                          {ev.recordId && !ev.recordId.startsWith("(") && (
                            <button type="button" className="link-btn mono" onClick={() => onOpenRecord(ev.recordId)}>
                              {ev.recordId}
                            </button>
                          )}
                        </div>
                      </div>
                      <time className="mono muted" dateTime={ev.ts}>
                        {new Date(ev.ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                      </time>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
