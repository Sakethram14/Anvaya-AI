import { useState } from "react";
import { Layers, Play, Plus, Trash2 } from "lucide-react";
import { api } from "../api";
import { actionBadgeClass, formatScore, localToday, newSourceRecordId } from "../utils";

const SAMPLE_SAME_PERSON = [
  {
    source_system: "hospital",
    source_record_id: "HSP-BATCH-101",
    full_name: "Karthik Subramanian",
    date_of_birth: "1991-04-22",
    gender: "M",
    phone: "9840122334",
    address: "45 Besant Nagar, Chennai",
    pincode: "600090",
    insurance_partial: "441209",
    record_date: "2026-12-10",
  },
  {
    source_system: "clinic",
    source_record_id: "CLN-BATCH-102",
    full_name: "Karthik S.",
    date_of_birth: "22/04/1991",
    gender: "M",
    phone: "98401 22334",
    pincode: "600090",
    insurance_partial: "441209",
    record_date: "2026-12-12",
  },
  {
    source_system: "pharmacy",
    source_record_id: "PHR-BATCH-103",
    full_name: "Subramanian, Karthik",
    age: 35,
    phone: "9840122334",
    pincode: "600090",
    record_date: "2026-12-15",
  },
];

const SAMPLE_TWINS = [
  {
    source_system: "hospital",
    source_record_id: "HSP-TWIN-201",
    full_name: "Rohan Verma",
    date_of_birth: "2004-08-11",
    gender: "M",
    phone: "9811100222",
    pincode: "110016",
    record_date: "2026-12-11",
  },
  {
    source_system: "lab",
    source_record_id: "LAB-TWIN-202",
    full_name: "Rahul Verma",
    date_of_birth: "11/08/2004",
    gender: "M",
    phone: "9811100222",
    pincode: "110016",
    record_date: "2026-12-13",
  },
];

// Fresh source ids every time, so a demo batch never collides with an earlier run
// (the API is idempotent on source_system + source_record_id and would answer "existing").
function withFreshIds(template) {
  return template.map((r) => ({ ...r, source_record_id: newSourceRecordId(r.source_system) }));
}

function cleanBatchRecord(row) {
  const out = {
    source_system: (row.source_system || "clinic").trim(),
    source_record_id: (row.source_record_id || "").trim(),
  };
  ["full_name", "date_of_birth", "gender", "phone", "pincode", "address", "insurance_partial", "email", "record_date"].forEach(
    (k) => {
      const v = row[k];
      if (v !== undefined && v !== null && String(v).trim() !== "") {
        out[k] = String(v).trim();
      }
    }
  );
  if (row.age !== undefined && row.age !== null && row.age !== "") {
    out.age = Number(row.age);
  }
  return out;
}

export default function BatchIngestTab({ onOpenRecord, onOpenEntity, onNotify, onRecordActivity }) {
  const [editorMode, setEditorMode] = useState("table");
  const [rows, setRows] = useState(() => withFreshIds(SAMPLE_SAME_PERSON));
  const [rawJson, setRawJson] = useState("[]");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  function switchMode(next) {
    setError("");
    if (next === "json" && editorMode === "table") {
      setRawJson(JSON.stringify(rows.map(cleanBatchRecord), null, 2));
    } else if (next === "table" && editorMode === "json") {
      try {
        const parsed = JSON.parse(rawJson);
        if (!Array.isArray(parsed) || parsed.some((r) => !r || typeof r !== "object" || Array.isArray(r))) {
          throw new Error("JSON must be an array of record objects");
        }
        setRows(parsed);
      } catch (err) {
        setError(`Cannot switch to Table Builder: ${err.message}`);
        return;
      }
    }
    setEditorMode(next);
  }

  function loadPreset(template) {
    const cloned = withFreshIds(template);
    setRows(cloned);
    setRawJson(JSON.stringify(cloned, null, 2));
    setError("");
  }

  function updateRow(idx, key, val) {
    setRows((prev) => prev.map((r, i) => (i === idx ? { ...r, [key]: val } : r)));
  }

  function addRow() {
    const id = newSourceRecordId("clinic");
    setRows((prev) => [
      ...prev,
      {
        source_system: "clinic",
        source_record_id: id,
        full_name: "",
        date_of_birth: "",
        phone: "",
        pincode: "",
        record_date: localToday(),
      },
    ]);
  }

  function removeRow(idx) {
    setRows((prev) => prev.filter((_, i) => i !== idx));
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    let payload;
    try {
      payload = editorMode === "json" ? JSON.parse(rawJson) : rows.map(cleanBatchRecord);
      if (!Array.isArray(payload) || payload.some((r) => !r || typeof r !== "object" || Array.isArray(r))) {
        throw new Error("The batch must be a JSON array of record objects.");
      }
      if (payload.length === 0 || payload.length > 1000) {
        throw new Error("Batch must contain between 1 and 1000 records.");
      }
    } catch (err) {
      setError(err.message);
      return;
    }

    setLoading(true);
    try {
      const res = await api.ingestBatch(payload);
      setResult(res);
      const msg = `Batch processed: ${res.decisions.length} records`;
      onNotify?.(msg, "ok");
      onRecordActivity?.({
        summary: msg,
        entityId: res.decisions[0]?.entity_id,
      });
    } catch (err) {
      setError(err.message);
      onNotify?.(err.message, "danger");
    } finally {
      setLoading(false);
    }
  }

  const totalReviews = result ? result.decisions.reduce((sum, d) => sum + (d.reviews?.length || 0), 0) : 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <h2 className="card-title">
              <Layers size={15} /> Late Batch Ingestion
            </h2>
            <div className="seg-control">
              <button
                type="button"
                className={`seg-btn ${editorMode === "table" ? "active" : ""}`}
                onClick={() => switchMode("table")}
              >
                Table Builder
              </button>
              <button
                type="button"
                className={`seg-btn ${editorMode === "json" ? "active" : ""}`}
                onClick={() => switchMode("json")}
              >
                JSON Editor
              </button>
            </div>
          </div>

          <div className="preset-row">
            <button type="button" className="chip-btn" onClick={() => loadPreset(SAMPLE_SAME_PERSON)}>
              Same person, 3 sources
            </button>
            <button type="button" className="chip-btn" onClick={() => loadPreset(SAMPLE_TWINS)}>
              Twins
            </button>
          </div>
        </div>

        <form className="card-body" onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
            Records are ordered chronologically by <code className="mono">record_date</code> and linked one transaction at a time against existing entities and earlier batch rows.
          </div>

          {editorMode === "table" ? (
            <div className="table-wrap" style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)" }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Source</th>
                    <th>Source ID</th>
                    <th>Full Name</th>
                    <th>DOB</th>
                    <th>Age</th>
                    <th>Phone</th>
                    <th>PIN</th>
                    <th>Record Date</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, idx) => (
                    <tr key={idx}>
                      <td>
                        <select
                          className="select"
                          style={{ minWidth: 105, padding: "5px 7px" }}
                          value={r.source_system || "clinic"}
                          onChange={(e) => updateRow(idx, "source_system", e.target.value)}
                          aria-label={`Row ${idx + 1} source`}
                        >
                          <option value="hospital">hospital</option>
                          <option value="clinic">clinic</option>
                          <option value="lab">lab</option>
                          <option value="pharmacy">pharmacy</option>
                          <option value="tpa">tpa</option>
                        </select>
                      </td>
                      <td>
                        <input
                          className="input mono"
                          style={{ minWidth: 125, padding: "5px 7px" }}
                          value={r.source_record_id || ""}
                          onChange={(e) => updateRow(idx, "source_record_id", e.target.value)}
                          aria-label={`Row ${idx + 1} source record ID`}
                        />
                      </td>
                      <td>
                        <input
                          className="input"
                          style={{ minWidth: 165, padding: "5px 7px" }}
                          value={r.full_name || ""}
                          onChange={(e) => updateRow(idx, "full_name", e.target.value)}
                          aria-label={`Row ${idx + 1} full name`}
                        />
                      </td>
                      <td>
                        <input
                          className="input mono"
                          style={{ width: 112, padding: "5px 7px" }}
                          value={r.date_of_birth || ""}
                          placeholder="DD/MM/YYYY"
                          onChange={(e) => updateRow(idx, "date_of_birth", e.target.value)}
                          aria-label={`Row ${idx + 1} date of birth`}
                        />
                      </td>
                      <td>
                        <input
                          className="input mono"
                          type="number"
                          style={{ width: 66, padding: "5px 7px" }}
                          value={r.age ?? ""}
                          onChange={(e) => updateRow(idx, "age", e.target.value)}
                          aria-label={`Row ${idx + 1} age`}
                        />
                      </td>
                      <td>
                        <input
                          className="input mono"
                          style={{ width: 115, padding: "5px 7px" }}
                          value={r.phone || ""}
                          onChange={(e) => updateRow(idx, "phone", e.target.value)}
                          aria-label={`Row ${idx + 1} phone`}
                        />
                      </td>
                      <td>
                        <input
                          className="input mono"
                          style={{ width: 82, padding: "5px 7px" }}
                          value={r.pincode || ""}
                          onChange={(e) => updateRow(idx, "pincode", e.target.value)}
                          aria-label={`Row ${idx + 1} PIN code`}
                        />
                      </td>
                      <td>
                        <input
                          className="input mono"
                          type="date"
                          style={{ padding: "5px 7px" }}
                          value={r.record_date || ""}
                          onChange={(e) => updateRow(idx, "record_date", e.target.value)}
                          aria-label={`Row ${idx + 1} record date`}
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-ghost btn-xs"
                          disabled={rows.length <= 1}
                          onClick={() => removeRow(idx)}
                          title="Remove row"
                          aria-label={`Remove row ${idx + 1}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <textarea
              className="textarea"
              rows={15}
              value={rawJson}
              onChange={(e) => setRawJson(e.target.value)}
              spellCheck={false}
            />
          )}

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
            {editorMode === "table" ? (
              <button type="button" className="btn btn-sm" onClick={addRow}>
                <Plus size={14} /> Add record row
              </button>
            ) : (
              <span />
            )}
            <button type="submit" className="btn btn-primary" disabled={loading}>
              <Play size={14} />
              {loading ? "Processing batch..." : "Ingest Batch"}
            </button>
          </div>
        </form>
      </section>

      {error && (
        <div className="banner danger">
          <span>{error}</span>
        </div>
      )}

      {result && (
        <section className="card">
          <div className="card-header">
            <h3 className="card-title">Batch Decisions</h3>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <span className="badge mono">total: {result.decisions.length}</span>
              {Object.entries(result.counts).map(([action, count]) => (
                <span key={action} className={`badge ${actionBadgeClass(action)} mono`}>
                  {action}: {count}
                </span>
              ))}
              <span className="badge warn mono">reviews queued: {totalReviews}</span>
            </div>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Source record</th>
                  <th>Record ID</th>
                  <th>Action</th>
                  <th>Entity ID</th>
                  <th>Score</th>
                  <th>Reason</th>
                  <th>Reviews</th>
                </tr>
              </thead>
              <tbody>
                {result.decisions.map((d) => (
                  <tr key={`${d.record_id}-${d.entity_id}`}>
                    <td className="mono">
                      {d.source_system ? `${d.source_system} · ` : ""}
                      {d.source_record_id || "—"}
                    </td>
                    <td>
                      <button type="button" className="link-btn mono" onClick={() => onOpenRecord(d.record_id)}>
                        {d.record_id}
                      </button>
                    </td>
                    <td>
                      <span className={`badge ${actionBadgeClass(d.action)}`}>{d.action}</span>
                    </td>
                    <td>
                      <button type="button" className="link-btn mono" onClick={() => onOpenEntity(d.entity_id)}>
                        {d.entity_id}
                      </button>
                    </td>
                    <td className="mono">{formatScore(d.score)}</td>
                    <td>{d.reason}</td>
                    <td className="mono">{d.reviews?.length || 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
