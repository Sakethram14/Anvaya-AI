import { useCallback, useEffect, useState } from "react";
import { Eye, EyeOff, GitBranch, KeyRound, Layers, LayoutDashboard, ListChecks, UserPlus, X } from "lucide-react";
import { api, getStoredApiKey, setStoredApiKey } from "./api";
import BatchIngestTab from "./components/BatchIngestTab";
import ExplorerTab from "./components/ExplorerTab";
import MatchIngestTab from "./components/MatchIngestTab";
import Modal from "./components/Modal";
import OverviewTab from "./components/OverviewTab";
import ReviewQueueTab from "./components/ReviewQueueTab";
import { PiiProvider, usePii } from "./pii";
import { useRoute } from "./router";
import { loadActivity, pushActivity } from "./utils";

const NAV = [
  { tab: "overview", label: "Overview", icon: LayoutDashboard },
  { tab: "reviews", label: "Review Queue", icon: ListChecks },
  { tab: "match", label: "Match & Ingest", icon: UserPlus },
  { tab: "batch", label: "Batch Ingest", icon: Layers },
  { tab: "explorer", label: "Entity Explorer", icon: GitBranch },
];

// One status for the header, from three independent calls. Each failure names the hop that is
// down: browser -> console server (Vite or nginx) -> API -> database. A failing review call (for
// example a 401 because no API key is set) must not be reported as an outage.
function summariseStatus(healthRes, reasonsRes) {
  if (healthRes.status === "rejected") {
    const err = healthRes.reason;
    // fetch itself failed: the server that served this page is gone (dev server stopped)
    if (err?.status === 0) return { kind: "offline", label: "Console server offline" };
    // the API answered and says its database is down
    if (err?.payload?.database === "unreachable") return { kind: "db", label: "Database unreachable" };
    // the console's server answered but could not reach the API (Vite answers 500, nginx 502/504)
    if ([500, 502, 503, 504].includes(err?.status)) return { kind: "api_down", label: "API unreachable" };
    return { kind: "error", label: "API error" };
  }
  if (reasonsRes.status === "rejected") {
    if (reasonsRes.reason?.status === 401) return { kind: "auth", label: "API key required" };
    return { kind: "error", label: "Review API error" };
  }
  return { kind: "ok", label: "API & DB OK" };
}

const STATUS_HELP = {
  offline:
    "This page lost its connection to the server that serves the console. If you started it with " +
    "`npm run dev`, keep that terminal open (run Docker in a second terminal). With Docker Compose, " +
    "open http://localhost:8080 instead. Then reload.",
  api_down:
    "The console is running but cannot reach the Anvaya API. After `docker compose up`, the API starts " +
    "only when the init step has finished (about 8–9 minutes the first time). Without Docker, start it " +
    "with `make serve` on port 8000. This page checks again every 30 seconds.",
  db: "The API is up but PostgreSQL is unreachable. Check DATABASE_URL and that the database is running.",
};

function PiiToggle() {
  const { reveal, setReveal } = usePii();
  return (
    <button
      type="button"
      className="topbar-btn"
      aria-pressed={reveal}
      title="Phone, email, address and insurance numbers are masked by default"
      onClick={() => setReveal(!reveal)}
    >
      {reveal ? <EyeOff size={13} /> : <Eye size={13} />}
      {reveal ? "Hide PII" : "Show PII"}
    </button>
  );
}

export default function App() {
  return (
    <PiiProvider>
      <Console />
    </PiiProvider>
  );
}

function Console() {
  const [route, navigate] = useRoute();
  const [status, setStatus] = useState({ kind: "checking", label: "Connecting…" });
  const [health, setHealth] = useState(null);
  const [version, setVersion] = useState(null);
  const [reasons, setReasons] = useState(null); // null = not loaded / not allowed
  const [pendingCount, setPendingCount] = useState(null);
  const [activity, setActivity] = useState(loadActivity);
  const [toasts, setToasts] = useState([]);
  const [keyModalOpen, setKeyModalOpen] = useState(false);
  const [apiKeyDraft, setApiKeyDraft] = useState("");
  const [hasKey, setHasKey] = useState(() => Boolean(getStoredApiKey()));

  const notify = useCallback((message, kind = "ok") => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => [...prev, { id, message, kind }]);
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), kind === "danger" ? 8000 : 4000);
  }, []);

  const recordActivity = useCallback((entry) => setActivity(pushActivity(entry)), []);

  const fetchStatus = useCallback(async () => {
    const [h, v, r] = await Promise.allSettled([api.health(), api.version(), api.reviewReasons()]);
    setHealth(h.status === "fulfilled" ? h.value : h.reason?.payload || null);
    if (v.status === "fulfilled") setVersion(v.value);
    if (r.status === "fulfilled") {
      setReasons(r.value);
      setPendingCount(r.value.reduce((acc, item) => acc + (item.pending || 0), 0));
    } else {
      setReasons(null);
      setPendingCount(null);
    }
    setStatus(summariseStatus(h, r));
  }, []);

  useEffect(() => {
    fetchStatus();
    const timer = setInterval(fetchStatus, 30000);
    return () => clearInterval(timer);
  }, [fetchStatus]);

  const openRecord = useCallback((id) => navigate({ tab: "explorer", target: { type: "record", id } }), [navigate]);
  const openEntity = useCallback((id) => navigate({ tab: "explorer", target: { type: "entity", id } }), [navigate]);
  const goTab = useCallback((tab) => navigate({ tab }), [navigate]);
  const filterReviews = useCallback((reason) => navigate({ tab: "reviews", reason }), [navigate]);
  const setReviewReason = useCallback(
    (reason) => navigate({ tab: "reviews", reason }, { replace: true }),
    [navigate]
  );

  function saveKey(e) {
    e.preventDefault();
    setStoredApiKey(apiKeyDraft.trim());
    setHasKey(Boolean(apiKeyDraft.trim()));
    setKeyModalOpen(false);
    fetchStatus();
    notify(apiKeyDraft.trim() ? "API key set for this browser tab" : "API key cleared", "ok");
  }

  const thresholds = version?.thresholds || null;
  const statusClass = status.kind === "ok" ? "ok" : status.kind === "checking" ? "" : status.kind === "auth" ? "warn" : "bad";

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <div className="topbar-inner">
          <a
            className="brand"
            href="/"
            onClick={(e) => {
              e.preventDefault();
              goTab("overview");
            }}
          >
            <span className="brand-mark" aria-hidden="true">
              अ
            </span>
            <span className="brand-title">Anvaya</span>
            {version?.model_version && <span className="brand-version mono">{version.model_version}</span>}
          </a>

          <nav className="nav-tabs" aria-label="Primary">
            {NAV.map(({ tab, label, icon: Icon }) => (
              <a
                key={tab}
                href={tab === "overview" ? "/" : `/${tab}`}
                className={`nav-tab ${route.tab === tab ? "active" : ""}`}
                aria-current={route.tab === tab ? "page" : undefined}
                onClick={(e) => {
                  if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return; // allow new tab
                  e.preventDefault();
                  goTab(tab);
                }}
              >
                <Icon size={15} aria-hidden="true" />
                {label}
                {tab === "reviews" && pendingCount !== null && (
                  <span className="nav-count mono">{pendingCount.toLocaleString()}</span>
                )}
              </a>
            ))}
          </nav>

          <div className="topbar-meta">
            <span
              className={`status-pill ${statusClass}`}
              role="status"
              title={
                thresholds
                  ? `Model ${version.model_version} · t_review ${thresholds.t_review} · t_merge ${thresholds.t_merge}`
                  : undefined
              }
            >
              <span className="dot" aria-hidden="true" />
              {status.label}
            </span>
            <PiiToggle />
            <button
              type="button"
              className={`topbar-btn ${status.kind === "auth" ? "attention" : ""}`}
              onClick={() => {
                setApiKeyDraft(getStoredApiKey());
                setKeyModalOpen(true);
              }}
            >
              <KeyRound size={13} aria-hidden="true" />
              {hasKey ? "API key set" : "API key"}
            </button>
          </div>
        </div>
      </header>

      <main className="main-content" id="main">
        {status.kind === "auth" && (
          <div className="banner warn" style={{ marginBottom: 16 }}>
            <span>
              The API requires an <code className="mono">X-API-Key</code>. Review and record endpoints will fail until
              you set it.
            </span>
            <button type="button" className="btn btn-sm" onClick={() => setKeyModalOpen(true)}>
              Set API key
            </button>
          </div>
        )}
        {STATUS_HELP[status.kind] && (
          <div className="banner danger" role="alert" style={{ marginBottom: 16 }}>
            <span>{STATUS_HELP[status.kind]}</span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={status.kind === "offline" ? () => window.location.reload() : fetchStatus}
            >
              {status.kind === "offline" ? "Reload" : "Retry"}
            </button>
          </div>
        )}

        {route.tab === "overview" && (
          <OverviewTab
            health={health}
            status={status}
            version={version}
            reasons={reasons}
            activity={activity}
            onNavigateTab={goTab}
            onFilterReason={filterReviews}
            onOpenRecord={openRecord}
            onOpenEntity={openEntity}
          />
        )}
        {route.tab === "reviews" && (
          <ReviewQueueTab
            reason={route.reason}
            onReasonChange={setReviewReason}
            onOpenRecord={openRecord}
            onOpenEntity={openEntity}
            onPendingCountChange={setPendingCount}
            onNotify={notify}
            onRecordActivity={recordActivity}
          />
        )}
        {route.tab === "match" && (
          <MatchIngestTab
            thresholds={thresholds}
            onOpenRecord={openRecord}
            onOpenEntity={openEntity}
            onNotify={notify}
            onRecordActivity={recordActivity}
          />
        )}
        {route.tab === "batch" && (
          <BatchIngestTab
            onOpenRecord={openRecord}
            onOpenEntity={openEntity}
            onNotify={notify}
            onRecordActivity={recordActivity}
          />
        )}
        {route.tab === "explorer" && (
          <ExplorerTab
            target={route.target}
            onOpenRecord={openRecord}
            onOpenEntity={openEntity}
            onNotify={notify}
            onRecordActivity={recordActivity}
          />
        )}
      </main>

      <footer className="app-footer">
        <div className="app-footer-inner">
          <div>
            Anvaya · patient record matching
            {version && (
              <span className="mono" style={{ marginLeft: 10 }}>
                {version.model_version} · {version.normalization_version} · build{" "}
                {version.commit_sha?.slice(0, 7) || "unknown"}
              </span>
            )}
          </div>
          <a href="/docs" target="_blank" rel="noreferrer">
            API reference
          </a>
        </div>
      </footer>

      {keyModalOpen && (
        <Modal title="API key" onClose={() => setKeyModalOpen(false)}>
          <form className="card-body" onSubmit={saveKey} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <p className="muted" style={{ margin: 0, fontSize: 13 }}>
              Needed only when the backend sets <code className="mono">API_KEY</code>. It is kept for this browser tab
              only and sent as <code className="mono">X-API-Key</code>.
            </p>
            <div className="field">
              <label htmlFor="api-key-input">X-API-Key</label>
              <input
                id="api-key-input"
                className="input mono"
                type="password"
                autoComplete="off"
                value={apiKeyDraft}
                onChange={(e) => setApiKeyDraft(e.target.value)}
              />
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn" onClick={() => setKeyModalOpen(false)}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary">
                Save
              </button>
            </div>
          </form>
        </Modal>
      )}

      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind === "danger" ? "danger" : ""}`} role={t.kind === "danger" ? "alert" : "status"}>
            <span>{t.message}</span>
            <button
              type="button"
              className="btn btn-ghost btn-xs toast-close"
              aria-label="Dismiss notification"
              onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))}
            >
              <X size={13} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
