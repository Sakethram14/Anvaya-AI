import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, CheckCircle2, Minus, RefreshCw, ShieldAlert, Undo2, X, XCircle } from "lucide-react";
import { api } from "../api";
import { Pii } from "../pii";
import { compareFieldValues, formatScore, sourceClass } from "../utils";

// Accepting a review merges two patient entities; there is no one-click "unmerge" (only a
// per-record detach). So every decision waits a few seconds and can be undone before it is sent.
const UNDO_MS = 5000;

function isTypingTarget(el) {
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

function parseScore(text) {
  if (text === "") return { value: undefined, ok: true };
  const n = Number(text);
  return Number.isFinite(n) && n >= 0 && n <= 1 ? { value: n, ok: true } : { value: undefined, ok: false };
}

function useDebounced(value, ms) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}

function RecordHeader({ rec, onOpenRecord, onOpenEntity }) {
  const stop = (fn) => (e) => {
    e.stopPropagation();
    fn();
  };
  return (
    <th scope="col">
      <div className="person-chip">
        <button type="button" className="link-btn mono" onClick={stop(() => onOpenRecord(rec.record_id))}>
          {rec.record_id}
        </button>
        <span className={sourceClass(rec.source_system)}>{rec.source_system}</span>
        {rec.entity_id && (
          <button type="button" className="link-btn mono muted" onClick={stop(() => onOpenEntity(rec.entity_id))}>
            {rec.entity_id}
          </button>
        )}
      </div>
    </th>
  );
}

export default function ReviewQueueTab({
  reason = "",
  onReasonChange,
  onOpenRecord,
  onOpenEntity,
  onPendingCountChange,
  onNotify,
  onRecordActivity,
}) {
  const [reasons, setReasons] = useState([]);
  const [status, setStatus] = useState("pending");
  const [sort, setSort] = useState("oldest");
  const [limit, setLimit] = useState(10);
  const [minScoreText, setMinScoreText] = useState("");
  const [maxScoreText, setMaxScoreText] = useState("");
  const [cases, setCases] = useState([]);
  const [focusedIdx, setFocusedIdx] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [queued, setQueued] = useState(null); // { reviewId, decision } waiting for the undo window
  const [committing, setCommitting] = useState(null);

  const queuedRef = useRef(null);
  const timerRef = useRef(null);
  const cardRefs = useRef(new Map());

  const minScore = parseScore(useDebounced(minScoreText, 350));
  const maxScore = parseScore(useDebounced(maxScoreText, 350));
  const rangeError =
    !minScore.ok || !maxScore.ok
      ? "Scores must be between 0 and 1."
      : minScore.value !== undefined && maxScore.value !== undefined && minScore.value > maxScore.value
      ? "Min score is above max score."
      : "";

  const loadData = useCallback(async () => {
    if (rangeError) return;
    setLoading(true);
    setError("");
    try {
      const [reasonRows, reviewRows] = await Promise.all([
        api.reviewReasons(),
        api.listReviews({
          limit,
          status,
          reason: reason || undefined,
          min_score: minScore.value,
          max_score: maxScore.value,
          sort,
        }),
      ]);
      setReasons(reasonRows);
      setCases(reviewRows);
      setFocusedIdx((idx) => Math.max(0, Math.min(idx, reviewRows.length - 1)));
      onPendingCountChange?.(reasonRows.reduce((acc, r) => acc + (r.pending || 0), 0));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [limit, status, reason, minScore.value, maxScore.value, sort, rangeError, onPendingCountChange]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // A new filter starts at the top of the list.
  useEffect(() => {
    setFocusedIdx(0);
  }, [reason, status, sort, minScore.value, maxScore.value]);

  const commit = useCallback(
    async ({ reviewId, decision }) => {
      setCommitting(reviewId);
      try {
        const res = await api.resolveReview(reviewId, decision);
        const msg =
          decision === "accept"
            ? `Review #${res.review_id} accepted: records now in ${res.entity_id}${res.merged ? ` (merged ${res.merged})` : ""}`
            : `Review #${res.review_id} rejected: records kept apart`;
        onNotify?.(msg, "ok");
        onRecordActivity?.({ summary: msg, entityId: res.entity_id });
        await loadData();
      } catch (err) {
        setError(err.message);
        onNotify?.(err.message, "danger");
      } finally {
        setCommitting(null);
      }
    },
    [loadData, onNotify, onRecordActivity]
  );

  const flushQueued = useCallback(() => {
    clearTimeout(timerRef.current);
    const q = queuedRef.current;
    queuedRef.current = null;
    setQueued(null);
    if (q) commit(q);
  }, [commit]);

  const queueDecision = useCallback(
    (reviewId, decision) => {
      if (queuedRef.current) flushQueued(); // a second decision sends the first one now
      const q = { reviewId, decision };
      queuedRef.current = q;
      setQueued(q);
      timerRef.current = setTimeout(() => {
        queuedRef.current = null;
        setQueued(null);
        commit(q);
      }, UNDO_MS);
    },
    [commit, flushQueued]
  );

  const undo = useCallback(() => {
    clearTimeout(timerRef.current);
    queuedRef.current = null;
    setQueued(null);
  }, []);

  // Leaving the screen sends a decision that is still waiting (the user did choose it).
  useEffect(
    () => () => {
      clearTimeout(timerRef.current);
      const q = queuedRef.current;
      if (q) api.resolveReview(q.reviewId, q.decision).catch(() => {});
    },
    []
  );

  // J/K move, A accept, R reject, U undo. Plain keys only: Ctrl/Cmd+A (select all) and
  // Ctrl/Cmd+R (reload) must never decide a case.
  useEffect(() => {
    function onKeyDown(e) {
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
      if (isTypingTarget(e.target) || document.querySelector("[aria-modal='true']")) return;
      const key = e.key.toLowerCase();
      if (key === "u" && queuedRef.current) {
        e.preventDefault();
        undo();
        return;
      }
      if (cases.length === 0 || committing !== null) return;
      const current = cases[focusedIdx];
      if (key === "j") {
        e.preventDefault();
        setFocusedIdx((idx) => Math.min(cases.length - 1, idx + 1));
      } else if (key === "k") {
        e.preventDefault();
        setFocusedIdx((idx) => Math.max(0, idx - 1));
      } else if (
        (key === "a" || key === "r") &&
        current?.status === "pending" &&
        current.review_id !== queuedRef.current?.reviewId
      ) {
        e.preventDefault();
        queueDecision(current.review_id, key === "a" ? "accept" : "reject");
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [cases, focusedIdx, committing, queueDecision, undo]);

  useEffect(() => {
    const id = cases[focusedIdx]?.review_id;
    cardRefs.current.get(id)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [focusedIdx, cases]);

  const totalPending = reasons.reduce((acc, r) => acc + (r.pending || 0), 0);

  return (
    <div className="split-layout">
      <aside className="card triage-sidebar" aria-label="Filter by reason">
        <div className="card-header">
          <h2 className="card-title">Pending by reason</h2>
          <span className="muted mono" style={{ fontSize: 12 }}>{totalPending.toLocaleString()}</span>
        </div>
        <div className="card-body">
          <div className="reason-list">
            <button
              type="button"
              className={`reason-item ${reason === "" ? "active" : ""}`}
              aria-pressed={reason === ""}
              onClick={() => onReasonChange("")}
            >
              <span>All reasons</span>
              <span className="mono">{totalPending.toLocaleString()}</span>
            </button>
            {reasons.map((item) => (
              <button
                type="button"
                key={item.reason}
                className={`reason-item ${reason === item.reason ? "active" : ""}`}
                aria-pressed={reason === item.reason}
                onClick={() => onReasonChange(item.reason)}
              >
                <span style={{ lineHeight: 1.3 }}>{item.reason}</span>
                <span className="mono">{item.pending.toLocaleString()}</span>
              </button>
            ))}
          </div>

          <div className="shortcut-help">
            <div className="shortcut-title">Keyboard</div>
            <div>
              <kbd className="kbd">J</kbd> <kbd className="kbd">K</kbd> next / previous
            </div>
            <div>
              <kbd className="kbd">A</kbd> accept · <kbd className="kbd">R</kbd> reject · <kbd className="kbd">U</kbd> undo
            </div>
            <div className="muted">Decisions are sent after {UNDO_MS / 1000} s.</div>
          </div>
        </div>
      </aside>

      <section className="stack-md" aria-label="Review cases">
        <div className="card">
          <div className="card-body filter-bar">
            <div className="field" style={{ minWidth: 128 }}>
              <label htmlFor="rq-status">Status</label>
              <select id="rq-status" className="select" value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="pending">Pending</option>
                <option value="accepted">Accepted</option>
                <option value="rejected">Rejected</option>
              </select>
            </div>
            <div className="field" style={{ minWidth: 160 }}>
              <label htmlFor="rq-sort">Sort</label>
              <select id="rq-sort" className="select" value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="oldest">Oldest first</option>
                <option value="score_desc">Highest score first</option>
                <option value="score_asc">Lowest score first</option>
              </select>
            </div>
            <div className="field" style={{ width: 96 }}>
              <label htmlFor="rq-min">Min score</label>
              <input
                id="rq-min"
                className="input mono"
                inputMode="decimal"
                placeholder="0.00"
                aria-invalid={!minScore.ok}
                value={minScoreText}
                onChange={(e) => setMinScoreText(e.target.value.trim())}
              />
            </div>
            <div className="field" style={{ width: 96 }}>
              <label htmlFor="rq-max">Max score</label>
              <input
                id="rq-max"
                className="input mono"
                inputMode="decimal"
                placeholder="1.00"
                aria-invalid={!maxScore.ok}
                value={maxScoreText}
                onChange={(e) => setMaxScoreText(e.target.value.trim())}
              />
            </div>
            <div className="field" style={{ width: 88 }}>
              <label htmlFor="rq-limit">Show</label>
              <select id="rq-limit" className="select" value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
                <option value={10}>10</option>
                <option value={20}>20</option>
                <option value={50}>50</option>
              </select>
            </div>
            <button type="button" className="btn" onClick={loadData} disabled={loading}>
              <RefreshCw size={14} aria-hidden="true" />
              {loading ? "Loading…" : "Refresh"}
            </button>
            {rangeError && <span className="field-error">{rangeError}</span>}
          </div>
        </div>

        {error && (
          <div className="banner danger" role="alert">
            <span>{error}</span>
          </div>
        )}

        {queued && (
          <div className="banner warn undo-bar" role="status">
            <span>
              {queued.decision === "accept" ? "Merging" : "Rejecting"} review #{queued.reviewId} in{" "}
              {UNDO_MS / 1000} s
            </span>
            <span className="undo-progress" aria-hidden="true" />
            <button type="button" className="btn btn-sm" onClick={undo}>
              <Undo2 size={13} aria-hidden="true" /> Undo
            </button>
          </div>
        )}

        {loading && cases.length === 0 ? (
          [0, 1].map((n) => (
            <div key={n} className="card" style={{ padding: 18 }}>
              <div className="skeleton" style={{ height: 22, width: "45%", marginBottom: 14 }} />
              <div className="skeleton" style={{ height: 150, width: "100%" }} />
            </div>
          ))
        ) : cases.length === 0 ? (
          <div className="card">
            <div className="empty-state">
              {status === "pending" && !reason ? "The queue is empty." : "No review cases match these filters."}
            </div>
          </div>
        ) : (
          cases.map((c, idx) => {
            const a = c.record_a_summary;
            const b = c.record_b_summary;
            const rows = [
              { label: "Full name", a: a.full_name, b: b.full_name },
              { label: "Date of birth", a: a.dob, b: b.dob },
              { label: "Birth year", a: a.birth_year, b: b.birth_year },
              { label: "Gender", a: a.gender, b: b.gender },
              { label: "Phone", a: a.phone, b: b.phone, pii: "phone" },
              { label: "PIN code", a: a.pincode, b: b.pincode },
              { label: "Insurance", a: a.insurance_partial, b: b.insurance_partial, pii: "insurance" },
              { label: "Email", a: a.email, b: b.email, pii: "email" },
            ].map((r) => ({ ...r, state: compareFieldValues(r.a, r.b) }));

            const agree = rows.filter((r) => r.state === "match").length;
            const differ = rows.filter((r) => r.state === "conflict").length;
            const isWaiting = queued?.reviewId === c.review_id;
            const isBusy = committing === c.review_id || isWaiting;
            const isFocused = idx === focusedIdx;
            const cell = (r, v) =>
              v === null || v === undefined || v === "" ? (
                <span className="muted">—</span>
              ) : r.pii ? (
                <Pii kind={r.pii} value={v} />
              ) : (
                v
              );

            return (
              <article
                key={c.review_id}
                ref={(el) => (el ? cardRefs.current.set(c.review_id, el) : cardRefs.current.delete(c.review_id))}
                className={`review-card ${isFocused ? "focused" : ""} ${isWaiting ? "waiting" : ""}`}
                aria-label={`Review ${c.review_id}`}
                onClick={() => setFocusedIdx(idx)}
              >
                <div className="review-card-head">
                  <div className="review-meta">
                    <span className="mono muted">#{c.review_id}</span>
                    <span className="badge">
                      {c.reason.includes("twin") ? <ShieldAlert size={12} /> : <AlertTriangle size={12} />}
                      {c.reason}
                    </span>
                    <span className="mono">score {formatScore(c.score)}</span>
                    <span className="muted">
                      {agree} fields agree · {differ} differ
                    </span>
                    {c.status !== "pending" && (
                      <span className={`badge ${c.status === "accepted" ? "ok" : "danger"}`}>{c.status}</span>
                    )}
                  </div>

                  {c.status === "pending" && (
                    <div className="review-actions">
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={isBusy}
                        onClick={(e) => {
                          e.stopPropagation();
                          queueDecision(c.review_id, "reject");
                        }}
                      >
                        <X size={14} aria-hidden="true" /> Keep separate
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={isBusy}
                        onClick={(e) => {
                          e.stopPropagation();
                          queueDecision(c.review_id, "accept");
                        }}
                      >
                        <Check size={14} aria-hidden="true" /> Same patient
                      </button>
                    </div>
                  )}
                </div>

                <div className="table-wrap">
                  <table className="align-table">
                    <thead>
                      <tr>
                        <th scope="col" style={{ width: 130 }}>
                          Field
                        </th>
                        <RecordHeader rec={a} onOpenRecord={onOpenRecord} onOpenEntity={onOpenEntity} />
                        <th scope="col" className="align-indicator">
                          <span className="sr-only">Agreement</span>
                        </th>
                        <RecordHeader rec={b} onOpenRecord={onOpenRecord} onOpenEntity={onOpenEntity} />
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.label} className={r.state === "conflict" ? "row-conflict" : ""}>
                          <th scope="row" className="align-field-label">
                            {r.label}
                          </th>
                          <td>{cell(r, r.a)}</td>
                          <td className="align-indicator">
                            {r.state === "match" ? (
                              <CheckCircle2 size={14} color="var(--ok)" aria-label="agree" />
                            ) : r.state === "conflict" ? (
                              <XCircle size={14} color="var(--danger)" aria-label="differ" />
                            ) : (
                              <Minus size={13} color="var(--text-muted)" aria-label="not comparable" />
                            )}
                          </td>
                          <td>{cell(r, r.b)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </article>
            );
          })
        )}
      </section>
    </div>
  );
}
