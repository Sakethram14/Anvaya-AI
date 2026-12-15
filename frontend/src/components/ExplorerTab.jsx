import { useCallback, useEffect, useState } from "react";
import { Copy, GitBranch, Search, Unlink } from "lucide-react";
import { api } from "../api";
import { maskPayload, Pii, usePii } from "../pii";
import { formatScore, sourceClass } from "../utils";
import Modal from "./Modal";

const SOURCE_FILL = {
  hospital: "#1d4ed8",
  clinic: "#047857",
  lab: "#6d28d9",
  pharmacy: "#b45309",
  tpa: "#be185d",
};

// Sample ids from the seeded dataset, offered when nothing is open yet.
const SAMPLE_IDS = ["E-R0000324", "E-R0072190", "R0075889"];
const MAX_GRAPH_NODES = 12;

function inferType(id, fallback) {
  if (id.startsWith("E-")) return "entity";
  if (/^(R\d{7}|A[0-9a-f]{12})$/.test(id)) return "record";
  return fallback;
}

function EntityClusterGraph({ entity, onSelectRecord }) {
  const all = entity.records || [];
  if (all.length === 0) return null;
  const recs = all.slice(0, MAX_GRAPH_NODES);

  const width = Math.max(680, recs.length * 175);
  const height = 238;
  const cx = width / 2;
  const cy = 46;

  return (
    <figure className="cluster-canvas">
      <figcaption className="cluster-caption">
        Records linked to this entity, with the score that linked each one
        {all.length > recs.length && ` (first ${recs.length} of ${all.length}; all are in the table)`}
      </figcaption>
      <svg width="100%" viewBox={`0 0 ${width} ${height}`} style={{ maxHeight: 238, display: "block" }}>
        {recs.map((r, i) => {
          const x = ((i + 0.5) / recs.length) * width;
          const y = 172;
          const midX = (cx + x) / 2;
          const midY = (cy + y) / 2 - 4;
          const color = SOURCE_FILL[r.source_system] || "#334155";
          const select = () => onSelectRecord(r.record_id);
          return (
            <g key={r.record_id}>
              <path
                d={`M ${cx} ${cy + 19} C ${cx} ${midY}, ${x} ${midY}, ${x} ${y - 26}`}
                fill="none"
                stroke="#cbd5e1"
                strokeWidth="1.5"
              />
              <rect x={midX - 38} y={midY - 10} width="76" height="20" rx="4" fill="#ffffff" stroke="#cbd5e1" />
              <text x={midX} y={midY + 4} textAnchor="middle" fontSize="10.5" fontFamily="var(--font-mono)" fill="#334155">
                {r.match_score !== null && r.match_score !== undefined ? r.match_score.toFixed(3) : r.decided_by}
              </text>

              <g
                className="graph-node"
                role="button"
                tabIndex={0}
                aria-label={`Open record ${r.record_id} (${r.source_system})`}
                onClick={select}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    select();
                  }
                }}
              >
                <rect x={x - 74} y={y - 26} width="148" height="56" rx="6" fill="#ffffff" stroke="#cbd5e1" />
                <rect x={x - 74} y={y - 26} width="3" height="56" fill={color} />
                <text x={x} y={y - 5} textAnchor="middle" fontSize="11.5" fontWeight="600" fontFamily="var(--font-mono)" fill="#0f172a">
                  {r.record_id}
                </text>
                <text x={x} y={y + 13} textAnchor="middle" fontSize="11" fill="#475569">
                  {r.source_system} · {(r.full_name || "").slice(0, 16)}
                </text>
              </g>
            </g>
          );
        })}
        <rect x={cx - 94} y={cy - 19} width="188" height="38" rx="6" fill="#0f3d4c" />
        <text x={cx} y={cy + 4} textAnchor="middle" fontSize="12.5" fontWeight="600" fontFamily="var(--font-mono)" fill="#ffffff">
          {entity.merged_into || entity.entity_id}
        </text>
      </svg>
    </figure>
  );
}

export default function ExplorerTab({ target, onOpenRecord, onOpenEntity, onNotify, onRecordActivity }) {
  const { reveal } = usePii();
  const [mode, setMode] = useState(target?.type || "entity");
  const [queryId, setQueryId] = useState(target?.id || "");
  const [recentIds, setRecentIds] = useState(SAMPLE_IDS);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [entityData, setEntityData] = useState(null);
  const [recordData, setRecordData] = useState(null);

  const [detachTarget, setDetachTarget] = useState(null);
  const [detachReason, setDetachReason] = useState("");
  const [detaching, setDetaching] = useState(false);
  const [detachResult, setDetachResult] = useState(null);

  const runLookup = useCallback(async (lookupMode, id) => {
    const clean = (id || "").trim();
    if (!clean) return;
    setLoading(true);
    setError("");
    try {
      if (lookupMode === "entity") {
        const res = await api.getEntityRecords(clean);
        setEntityData(res);
        setRecordData(null);
      } else {
        const res = await api.getRecord(clean);
        setRecordData(res);
        setEntityData(null);
      }
      setRecentIds((prev) => [clean, ...prev.filter((x) => x !== clean)].slice(0, 6));
    } catch (err) {
      // never show an error next to the previous, unrelated result
      setEntityData(null);
      setRecordData(null);
      setError(err.status === 404 ? `No ${lookupMode} with id ${clean}.` : err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  // The URL is the source of truth: /explorer/entity/:id or /explorer/record/:id.
  const targetType = target?.type;
  const targetId = target?.id;
  useEffect(() => {
    if (!targetId) {
      setEntityData(null);
      setRecordData(null);
      setError("");
      return;
    }
    setMode(targetType);
    setQueryId(targetId);
    setDetachResult(null);
    runLookup(targetType, targetId);
  }, [targetType, targetId, runLookup]);

  function open(type, id) {
    if (type === targetType && id === targetId) {
      runLookup(type, id); // same URL: refresh in place
    } else if (type === "entity") {
      onOpenEntity(id);
    } else {
      onOpenRecord(id);
    }
  }

  function handleSearch(e) {
    e.preventDefault();
    const trimmed = queryId.trim();
    if (!trimmed) return;
    open(inferType(trimmed, mode), trimmed);
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      onNotify?.(`Copied ${text}`, "ok");
    } catch {
      onNotify?.("Copy failed: clipboard not available", "danger");
    }
  }

  async function submitDetach(e) {
    e.preventDefault();
    if (!detachTarget) return;
    setDetaching(true);
    try {
      const res = await api.detachRecord(detachTarget, detachReason.trim());
      setDetachResult(res);
      setDetachTarget(null);
      setDetachReason("");
      const msg = `Detached ${res.record_id} into ${res.to_entity}`;
      onNotify?.(msg, "ok");
      onRecordActivity?.({ summary: msg, entityId: res.to_entity, recordId: res.record_id });
      // refresh what is on screen (not whatever is typed in the search box)
      if (entityData) await runLookup("entity", entityData.entity_id);
      else if (recordData) await runLookup("record", recordData.record_id);
    } catch (err) {
      onNotify?.(err.message, "danger");
      setError(err.message);
    } finally {
      setDetaching(false);
    }
  }

  return (
    <div className="stack-md">
      <div className="card">
        <div className="card-body stack-sm">
          <form onSubmit={handleSearch} className="search-row" role="search">
            <label htmlFor="ex-mode" className="sr-only">
              Look up
            </label>
            <select id="ex-mode" className="select" style={{ width: 135 }} value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="entity">Entity ID</option>
              <option value="record">Record ID</option>
            </select>
            <label htmlFor="ex-id" className="sr-only">
              Identifier
            </label>
            <input
              id="ex-id"
              className="input mono"
              style={{ flex: 1, minWidth: 220 }}
              value={queryId}
              onChange={(e) => setQueryId(e.target.value)}
              placeholder="E-R0000324 or R0000324"
              autoComplete="off"
            />
            <button type="submit" className="btn btn-primary" disabled={loading || !queryId.trim()}>
              <Search size={14} aria-hidden="true" /> {loading ? "Loading…" : "Open"}
            </button>
          </form>

          <div className="preset-row" style={{ alignItems: "center" }}>
            <span className="muted" style={{ fontSize: 12 }}>
              {recentIds === SAMPLE_IDS ? "Examples:" : "Recent:"}
            </span>
            {recentIds.map((id) => (
              <button key={id} type="button" className="chip-btn mono" onClick={() => open(inferType(id, "record"), id)}>
                {id}
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && (
        <div className="banner danger" role="alert">
          <span>{error}</span>
        </div>
      )}

      {detachResult && (
        <div className="banner ok" role="status">
          <span>
            Detached <strong className="mono">{detachResult.record_id}</strong> from{" "}
            <strong className="mono">{detachResult.from_entity}</strong> into new entity{" "}
            <button type="button" className="link-btn mono" onClick={() => open("entity", detachResult.to_entity)}>
              {detachResult.to_entity}
            </button>
            .
          </span>
          <button type="button" className="btn btn-ghost btn-xs" onClick={() => setDetachResult(null)}>
            Dismiss
          </button>
        </div>
      )}

      {!targetId && !loading && (
        <div className="card">
          <div className="empty-state">Open an entity to see its linked records, or a record to see its raw payload.</div>
        </div>
      )}

      {loading && !entityData && !recordData && (
        <div className="card" style={{ padding: 18 }}>
          <div className="skeleton" style={{ height: 220, width: "100%" }} />
        </div>
      )}

      {entityData && (
        <div className="card">
          <div className="card-header">
            <div className="header-row">
              <h2 className="card-title">
                <GitBranch size={15} aria-hidden="true" /> Entity <span className="mono">{entityData.entity_id}</span>
              </h2>
              <button
                type="button"
                className="btn btn-ghost btn-xs"
                onClick={() => copyText(entityData.entity_id)}
                aria-label="Copy entity ID"
              >
                <Copy size={12} />
              </button>
              <span className={`badge ${entityData.status === "active" ? "ok" : "warn"}`}>{entityData.status}</span>
              <span className="muted mono" style={{ fontSize: 12 }}>
                {entityData.records.length} records
              </span>
            </div>
          </div>

          <div className="card-body stack-md">
            {entityData.merged_into && (
              <div className="banner info">
                <span>
                  This entity was merged into{" "}
                  <button type="button" className="link-btn mono" onClick={() => open("entity", entityData.merged_into)}>
                    {entityData.merged_into}
                  </button>
                  . The records below belong to that surviving entity.
                </span>
              </div>
            )}

            <EntityClusterGraph entity={entityData} onSelectRecord={(rid) => open("record", rid)} />

            <div className="table-wrap bordered">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">Record ID</th>
                    <th scope="col">Source</th>
                    <th scope="col">Source record ID</th>
                    <th scope="col">Normalised name</th>
                    <th scope="col">Date of birth</th>
                    <th scope="col" className="num">
                      Link score
                    </th>
                    <th scope="col">Decided by</th>
                    <th scope="col" className="num">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {entityData.records.map((r) => (
                    <tr key={r.record_id}>
                      <td>
                        <button type="button" className="link-btn mono" onClick={() => open("record", r.record_id)}>
                          {r.record_id}
                        </button>
                      </td>
                      <td>
                        <span className={sourceClass(r.source_system)}>{r.source_system}</span>
                      </td>
                      <td className="mono">{r.source_record_id}</td>
                      <td>{r.full_name || "—"}</td>
                      <td className="mono">{r.dob || "—"}</td>
                      <td className="mono num">{formatScore(r.match_score)}</td>
                      <td>{r.decided_by}</td>
                      <td className="num">
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={entityData.records.length <= 1}
                          title={
                            entityData.records.length <= 1
                              ? "This is the entity's only record"
                              : "Move this record into a new entity of its own"
                          }
                          onClick={() => {
                            setDetachTarget(r.record_id);
                            setDetachReason("");
                          }}
                        >
                          <Unlink size={13} aria-hidden="true" /> Detach
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {recordData && (
        <div className="grid-2">
          <div className="card">
            <div className="card-header">
              <div className="header-row">
                <h2 className="card-title">
                  Record <span className="mono">{recordData.record_id}</span>
                </h2>
                <button
                  type="button"
                  className="btn btn-ghost btn-xs"
                  onClick={() => copyText(recordData.record_id)}
                  aria-label="Copy record ID"
                >
                  <Copy size={12} />
                </button>
              </div>
              <div className="header-row">
                <span className={sourceClass(recordData.source_system)}>{recordData.source_system}</span>
                {recordData.entity_id && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setDetachTarget(recordData.record_id);
                      setDetachReason("");
                    }}
                  >
                    <Unlink size={13} aria-hidden="true" /> Detach
                  </button>
                )}
              </div>
            </div>
            <div className="card-body">
              <table className="kv-table">
                <tbody>
                  <tr>
                    <th scope="row">Entity</th>
                    <td>
                      {recordData.entity_id ? (
                        <button type="button" className="link-btn mono" onClick={() => open("entity", recordData.entity_id)}>
                          {recordData.entity_id}
                        </button>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">Source record ID</th>
                    <td className="mono">{recordData.source_record_id}</td>
                  </tr>
                  <tr>
                    <th scope="row">Record date</th>
                    <td className="mono">{recordData.record_date || "—"}</td>
                  </tr>
                  <tr>
                    <th scope="row">Linked by</th>
                    <td>
                      {recordData.decided_by || "—"}
                      {recordData.match_score !== null && (
                        <span className="mono muted"> · score {formatScore(recordData.match_score)}</span>
                      )}
                      {recordData.model_version && <span className="mono muted"> · {recordData.model_version}</span>}
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">Name</th>
                    <td>
                      {recordData.full_name_norm || "—"}
                      {recordData.name_tokens?.length > 0 && (
                        <span className="mono muted"> [{recordData.name_tokens.join(", ")}]</span>
                      )}
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">Date of birth</th>
                    <td className="mono">
                      {recordData.dob || "—"}
                      {recordData.dob_alt ? ` (alt ${recordData.dob_alt})` : ""}
                      {recordData.dob_is_placeholder ? " · placeholder" : ""}
                      {!recordData.dob && recordData.birth_year ? ` · born ${recordData.birth_year}` : ""}
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">Gender</th>
                    <td>{recordData.gender}</td>
                  </tr>
                  <tr>
                    <th scope="row">Phone</th>
                    <td>
                      <Pii kind="phone" value={recordData.phone} />
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">PIN code</th>
                    <td className="mono">{recordData.pincode || "—"}</td>
                  </tr>
                  <tr>
                    <th scope="row">Address</th>
                    <td>
                      <Pii kind="address" value={recordData.address_norm} className="" />
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">Insurance</th>
                    <td>
                      <Pii kind="insurance" value={recordData.insurance_partial} />
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">Email</th>
                    <td>
                      <Pii kind="email" value={recordData.email} className="" />
                    </td>
                  </tr>
                  <tr>
                    <th scope="row">Normalisation</th>
                    <td className="mono">{recordData.normalization_version}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <h3 className="card-title">Raw payload as received</h3>
              <span className="mono muted" style={{ fontSize: 12 }}>
                {new Date(recordData.ingested_at).toLocaleString()}
              </span>
            </div>
            <div className="card-body">
              <pre className="pre-json">
                {JSON.stringify(reveal ? recordData.raw_payload : maskPayload(recordData.raw_payload), null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}

      {detachTarget && (
        <Modal
          title={
            <>
              Detach record <span className="mono">{detachTarget}</span>
            </>
          }
          busy={detaching}
          onClose={() => setDetachTarget(null)}
        >
          <form className="card-body stack-sm" onSubmit={submitDetach}>
            <p style={{ margin: 0, fontSize: 13 }}>
              Moves <strong className="mono">{detachTarget}</strong> into a new entity of its own. The other records stay
              where they are. The reason is written to the audit log.
            </p>
            <div className="field">
              <label htmlFor="detach-reason">Reason (at least 3 characters)</label>
              <input
                id="detach-reason"
                className="input"
                required
                minLength={3}
                maxLength={300}
                value={detachReason}
                onChange={(e) => setDetachReason(e.target.value)}
                placeholder="e.g. twin sibling linked on a shared phone"
              />
            </div>
            <div className="modal-actions">
              <button type="button" className="btn" onClick={() => setDetachTarget(null)} disabled={detaching}>
                Cancel
              </button>
              <button type="submit" className="btn btn-danger" disabled={detaching || detachReason.trim().length < 3}>
                {detaching ? "Detaching…" : "Detach record"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
