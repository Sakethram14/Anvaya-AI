import { useState } from "react";
import { ArrowRight, Play, RotateCcw, Search, UserPlus } from "lucide-react";
import { api } from "../api";
import {
  actionBadgeClass,
  BAND_BADGE,
  formatScore,
  localToday,
  newSourceRecordId,
  scoreBand,
  sourceClass,
} from "../utils";

const EMPTY_FORM = {
  source_system: "clinic",
  source_record_id: "",
  full_name: "",
  date_of_birth: "",
  age: "",
  gender: "",
  phone: "",
  pincode: "",
  address: "",
  insurance_partial: "",
  email: "",
  record_date: "",
};

// Presets get a fresh source_record_id each time, so re-running a demo creates a new record
// instead of silently hitting the idempotent "existing" path.
function freshForm(data) {
  return { ...data, source_record_id: newSourceRecordId(data.source_system), record_date: localToday() };
}

const PRESETS = [
  {
    label: "Ayesha Mishra (live match)",
    data: {
      source_system: "clinic",
      source_record_id: "CLN-900102",
      full_name: "Ayesha Mishra",
      date_of_birth: "18/02/1985",
      age: "",
      gender: "F",
      phone: "6484663583",
      pincode: "700022",
      address: "Kolkata",
      insurance_partial: "822401",
      email: "",
      record_date: "2026-12-15",
    },
  },
  {
    label: "Divya (pharmacy age-only)",
    data: {
      source_system: "pharmacy",
      source_record_id: "PHR-900205",
      full_name: "Divya Sakshea",
      date_of_birth: "",
      age: "69",
      gender: "F",
      phone: "9465254950",
      pincode: "695008",
      address: "",
      insurance_partial: "331801",
      email: "",
      record_date: "2026-12-15",
    },
  },
  {
    label: "Sreenivas K Reddy (new patient)",
    data: {
      source_system: "clinic",
      source_record_id: "CLN-900001",
      full_name: "Sreenivas K Reddy",
      date_of_birth: "15/06/1987",
      age: "",
      gender: "M",
      phone: "98450 12345",
      pincode: "600040",
      address: "12, Gandhi Road, Anna Nagar, Chennai",
      insurance_partial: "019301",
      email: "",
      record_date: "2026-12-15",
    },
  },
];

const EVIDENCE_METRICS = [
  { key: "name_similarity", label: "Name JW" },
  { key: "token_set_similarity", label: "Token Set" },
  { key: "address_similarity", label: "Address" },
  { key: "dob_exact", label: "DOB Exact" },
  { key: "phone_exact", label: "Phone Exact" },
  { key: "pincode_match", label: "PIN Match" },
  { key: "gender_agree", label: "Gender" },
  { key: "insurance_distance", label: "Insurance edits" },
  { key: "email_exact", label: "Email" },
];

// insurance_distance is an edit distance capped at 3 by the backend (0 = identical); the bar
// shows agreement, so it is inverted.
const INS_DIST_CAP = 3;

function buildPayload(form) {
  const payload = {
    source_system: form.source_system.trim(),
    source_record_id: form.source_record_id.trim(),
  };
  [
    "full_name",
    "date_of_birth",
    "gender",
    "phone",
    "pincode",
    "address",
    "insurance_partial",
    "email",
    "record_date",
  ].forEach((k) => {
    const val = (form[k] ?? "").trim();
    if (val) payload[k] = val;
  });
  if (form.age !== "" && form.age !== null && form.age !== undefined) {
    payload.age = Number(form.age);
  }
  return payload;
}

function ScoreRing({ score, size = 46, thresholds }) {
  const val = score === null || score === undefined || Number.isNaN(score) ? 0 : Math.max(0, Math.min(1, Number(score)));
  const stroke = 4.5;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const dash = val * c;
  const band = scoreBand(score, thresholds);
  const color = band === "attach" ? "#047857" : band === "review" ? "#b45309" : "#64748b";
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} style={{ flexShrink: 0 }} aria-hidden="true">
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#e2e8f0" strokeWidth={stroke} />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        stroke={color}
        strokeWidth={stroke}
        strokeDasharray={`${dash} ${c}`}
        strokeLinecap="round"
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
      />
      <text
        x={size / 2}
        y={size / 2 + 4}
        textAnchor="middle"
        fontSize="10.5"
        fontWeight="700"
        fontFamily="IBM Plex Mono, monospace"
        fill="#0f172a"
      >
        {score === null || score === undefined ? "—" : val.toFixed(2)}
      </text>
    </svg>
  );
}

export default function MatchIngestTab({ thresholds, onOpenRecord, onOpenEntity, onNotify, onRecordActivity }) {
  const [form, setForm] = useState(() => freshForm(PRESETS[0].data));
  const [lastRunKey, setLastRunKey] = useState("");
  const [limit, setLimit] = useState(10);
  const [loadingMode, setLoadingMode] = useState("");
  const [error, setError] = useState("");
  const [matchResult, setMatchResult] = useState(null);
  const [ingestResult, setIngestResult] = useState(null);

  function setField(key, value) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  const hasMinIdentity = Boolean(
    form.full_name.trim() || form.phone.trim() || form.date_of_birth.trim() || form.insurance_partial.trim()
  );

  function simulateTypo() {
    if (!form.full_name.trim()) return;
    const chars = form.full_name.trim().split("");
    if (chars.length > 4) {
      const i = Math.floor(chars.length / 2);
      [chars[i - 1], chars[i]] = [chars[i], chars[i - 1]];
      setField("full_name", chars.join(""));
    }
  }

  function simulateInitialFormat() {
    const parts = form.full_name.trim().split(/\s+/).filter(Boolean);
    if (parts.length >= 2) {
      setField("full_name", `${parts[parts.length - 1]}, ${parts[0][0]}.`);
    }
  }

  async function runDryMatch(e) {
    e.preventDefault();
    setLoadingMode("match");
    setError("");
    setIngestResult(null);
    try {
      const payload = buildPayload(form);
      const res = await api.matchRecord(payload, limit);
      setMatchResult(res);
      setLastRunKey(JSON.stringify(payload));
      onRecordActivity?.({
        summary: `Dry-run match (${form.full_name || form.source_record_id}) → ${res.would_decide.action}`,
        entityId: res.would_decide.entity_id,
      });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoadingMode("");
    }
  }

  async function runIngest() {
    setLoadingMode("ingest");
    setError("");
    try {
      const res = await api.ingestRecord(buildPayload(form));
      setIngestResult({ httpStatus: res.status, decision: res.data });
      const msg = `Ingested ${res.data.record_id} → ${res.data.action} (${res.data.entity_id})`;
      onNotify?.(msg, "ok");
      onRecordActivity?.({
        summary: msg,
        entityId: res.data.entity_id,
        recordId: res.data.record_id,
      });
    } catch (err) {
      setError(err.message);
      onNotify?.(err.message, "danger");
    } finally {
      setLoadingMode("");
    }
  }

  const activeDecision = ingestResult?.decision || matchResult?.would_decide;
  const isStale = Boolean(matchResult) && !ingestResult && lastRunKey !== JSON.stringify(buildPayload(form));

  return (
    <div className="workspace-split">
      {/* Intake Form */}
      <section className="card">
        <div className="card-header">
          <h2 className="card-title">
            <UserPlus size={15} /> Patient Record Intake
          </h2>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => {
              setForm(freshForm(EMPTY_FORM));
              setMatchResult(null);
              setIngestResult(null);
              setError("");
            }}
          >
            <RotateCcw size={13} /> Clear
          </button>
        </div>

        <form id="match-form" className="card-body" onSubmit={runDryMatch} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div>
            <div style={{ fontSize: 11.5, fontWeight: 700, color: "var(--text-muted)", marginBottom: 6 }}>
              Demo presets
            </div>
            <div className="preset-row">
              {PRESETS.map((p) => (
                <button
                  key={p.label}
                  type="button"
                  className="chip-btn"
                  onClick={() => {
                    setForm(freshForm(p.data));
                    setError("");
                  }}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          <div className="form-section-title">Source &amp; Provenance</div>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="mi-source_system">Source system</label>
              <select id="mi-source_system"
                className="select"
                value={form.source_system}
                onChange={(e) => setField("source_system", e.target.value)}
              >
                <option value="hospital">hospital</option>
                <option value="clinic">clinic</option>
                <option value="lab">lab</option>
                <option value="pharmacy">pharmacy</option>
                <option value="tpa">tpa</option>
              </select>
            </div>

            <div className="field">
              <label htmlFor="mi-source_record_id">
                Source record ID
                <button
                  type="button"
                  className="link-btn"
                  style={{ fontSize: 11 }}
                  onClick={() =>
                    setField("source_record_id", newSourceRecordId(form.source_system))
                  }
                >
                  new id
                </button>
              </label>
              <input id="mi-source_record_id"
                className="input mono"
                required
                value={form.source_record_id}
                onChange={(e) => setField("source_record_id", e.target.value)}
                placeholder="CLN-900001"
              />
            </div>
          </div>

          <div className="form-section-title">Patient Identity</div>
          <div className="form-grid">
            <div className="field full">
              <label htmlFor="mi-full_name">
                Full name
                <span style={{ display: "inline-flex", gap: 8 }}>
                  <button type="button" className="link-btn" style={{ fontSize: 11 }} onClick={simulateTypo}>
                    add typo
                  </button>
                  <button type="button" className="link-btn" style={{ fontSize: 11 }} onClick={simulateInitialFormat}>
                    surname, init
                  </button>
                </span>
              </label>
              <input id="mi-full_name"
                className="input"
                value={form.full_name}
                onChange={(e) => setField("full_name", e.target.value)}
                placeholder="e.g. Sreenivas K Reddy"
              />
            </div>

            <div className="field">
              <label htmlFor="mi-date_of_birth">
                Date of birth <span>DD/MM/YYYY or ISO</span>
              </label>
              <input id="mi-date_of_birth"
                className="input mono"
                value={form.date_of_birth}
                onChange={(e) => setField("date_of_birth", e.target.value)}
                placeholder="15/06/1987"
              />
            </div>

            <div className="field">
              <label htmlFor="mi-age">
                Age <span>if DOB missing</span>
              </label>
              <input id="mi-age"
                className="input mono"
                type="number"
                min="0"
                max="120"
                value={form.age}
                onChange={(e) => setField("age", e.target.value)}
                placeholder="39"
              />
            </div>

            <div className="field">
              <label htmlFor="mi-gender">Gender</label>
              <select id="mi-gender" className="select" value={form.gender} onChange={(e) => setField("gender", e.target.value)}>
                <option value="">Unspecified</option>
                <option value="M">M</option>
                <option value="F">F</option>
                <option value="O">O</option>
              </select>
            </div>

            <div className="field">
              <label htmlFor="mi-insurance_partial">Insurance partial</label>
              <input id="mi-insurance_partial"
                className="input mono"
                value={form.insurance_partial}
                onChange={(e) => setField("insurance_partial", e.target.value)}
                placeholder="019301"
              />
            </div>
          </div>

          <div className="form-section-title">Contact &amp; Location</div>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="mi-phone">Phone</label>
              <input id="mi-phone"
                className="input mono"
                value={form.phone}
                onChange={(e) => setField("phone", e.target.value)}
                placeholder="98450 12345"
              />
            </div>

            <div className="field">
              <label htmlFor="mi-pincode">PIN code</label>
              <input id="mi-pincode"
                className="input mono"
                value={form.pincode}
                onChange={(e) => setField("pincode", e.target.value)}
                placeholder="600040"
              />
            </div>

            <div className="field full">
              <label htmlFor="mi-address">Address</label>
              <input id="mi-address"
                className="input"
                value={form.address}
                onChange={(e) => setField("address", e.target.value)}
                placeholder="12, Gandhi Road, Anna Nagar, Chennai"
              />
            </div>

            <div className="field">
              <label htmlFor="mi-email">Email</label>
              <input id="mi-email"
                className="input"
                value={form.email}
                onChange={(e) => setField("email", e.target.value)}
                placeholder="patient@example.in"
              />
            </div>

            <div className="field">
              <label htmlFor="mi-record_date">Record date</label>
              <input id="mi-record_date"
                className="input mono"
                type="date"
                value={form.record_date}
                onChange={(e) => setField("record_date", e.target.value)}
              />
            </div>
          </div>

          {!hasMinIdentity && (
            <div className="banner warn">
              <span>Provide at least one of Full Name, Phone, DOB, or Insurance Partial.</span>
            </div>
          )}

          <div
            style={{
              display: "flex",
              gap: 8,
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              paddingTop: 4,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--text-muted)" }}>
              <label htmlFor="mi-limit">Top candidates:</label>
              <select
                id="mi-limit"
                className="select"
                style={{ width: 68, padding: "4px 6px" }}
                value={limit}
                onChange={(e) => setLimit(Number(e.target.value))}
              >
                <option value={5}>5</option>
                <option value={10}>10</option>
                <option value={25}>25</option>
              </select>
            </div>

            <div style={{ display: "flex", gap: 8 }}>
              <button type="submit" className="btn" disabled={!!loadingMode || !hasMinIdentity}>
                <Search size={14} />
                {loadingMode === "match" ? "Scoring..." : "Dry-Run Match"}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!!loadingMode || !hasMinIdentity}
                onClick={runIngest}
              >
                <Play size={14} />
                {loadingMode === "ingest" ? "Ingesting..." : "Ingest & Link"}
              </button>
            </div>
          </div>
        </form>
      </section>

      {/* Match / Decision Results */}
      <section style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {error && (
          <div className="banner danger">
            <span>{error}</span>
          </div>
        )}

        {activeDecision && (
          <div className="card">
            <div className="card-header">
              <h3 className="card-title">
                {ingestResult
                  ? `Ingested Record (HTTP ${ingestResult.httpStatus})`
                  : "Dry-Run Resolution Preview"}
              </h3>
              <span className={`badge ${actionBadgeClass(activeDecision.action)}`}>
                {activeDecision.action}
              </span>
            </div>
            <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 22, fontSize: 13 }}>
                <ScoreRing score={activeDecision.score} size={52} thresholds={thresholds} />
                <div>
                  <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>Entity</div>
                  {activeDecision.entity_id.startsWith("(") ? (
                    <span className="mono">{activeDecision.entity_id}</span>
                  ) : (
                    <button
                      type="button"
                      className="link-btn mono"
                      onClick={() => onOpenEntity(activeDecision.entity_id)}
                    >
                      {activeDecision.entity_id}
                    </button>
                  )}
                </div>
                <div>
                  <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>Record ID</div>
                  {activeDecision.record_id.startsWith("(") ? (
                    <span className="mono">{activeDecision.record_id}</span>
                  ) : (
                    <button
                      type="button"
                      className="link-btn mono"
                      onClick={() => onOpenRecord(activeDecision.record_id)}
                    >
                      {activeDecision.record_id}
                    </button>
                  )}
                </div>
                <div>
                  <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>Top Score</div>
                  <span className="mono" style={{ fontWeight: 700 }}>
                    {formatScore(activeDecision.score)}
                  </span>
                </div>
                <div>
                  <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>Model</div>
                  <span className="mono">{activeDecision.model_version}</span>
                </div>
              </div>

              <div className="banner info">
                <span>
                  <strong>Reason:</strong> {activeDecision.reason}
                </span>
              </div>

              {activeDecision.reviews?.length > 0 && (
                <div>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6 }}>
                    Review cases queued ({activeDecision.reviews.length})
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {activeDecision.reviews.map((r) => (
                      <div key={r.other_record_id} className="banner warn">
                        <span>
                          Against{" "}
                          <button
                            type="button"
                            className="link-btn mono"
                            onClick={() => onOpenRecord(r.other_record_id)}
                          >
                            {r.other_record_id}
                          </button>{" "}
                          — {r.reason}
                        </span>
                        <span className="badge warn mono">{formatScore(r.score)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {isStale && (
          <div className="banner warn" role="status">
            <span>The form changed after this dry run. These results are for the previous input.</span>
            <button type="submit" form="match-form" className="btn btn-sm">
              Run again
            </button>
          </div>
        )}

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Ranked Candidate Matches</h3>
            <span className="badge mono">{matchResult ? matchResult.candidates.length : 0} shown</span>
          </div>
          <div className="card-body" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {loadingMode === "match" ? (
              [0, 1].map((n) => <div key={n} className="skeleton" style={{ height: 110, width: "100%" }} />)
            ) : !matchResult ? (
              <div className="empty-state">
                Run <strong>Dry-Run Match</strong> to inspect blocked candidates and LightGBM feature evidence without writing to PostgreSQL.
              </div>
            ) : matchResult.candidates.length === 0 ? (
              <div className="empty-state">
                No blocking candidates found in the database — ingesting this record will create a new entity.
              </div>
            ) : (
              matchResult.candidates.map((cand, rank) => (
                <div
                  key={cand.record_id}
                  className={`candidate-card ${rank === 0 ? "top-rank" : ""}`}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 12,
                      flexWrap: "wrap",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                      <ScoreRing score={cand.score} size={42} thresholds={thresholds} />
                      <span className="badge mono">#{rank + 1}</span>
                      <span style={{ fontWeight: 700, fontSize: 13.5 }}>
                        {cand.full_name || "(no normalized name)"}
                      </span>
                      <span className={sourceClass(cand.source_system)}>{cand.source_system}</span>
                      <button
                        type="button"
                        className="link-btn mono"
                        style={{ fontSize: 12 }}
                        onClick={() => onOpenRecord(cand.record_id)}
                      >
                        {cand.record_id}
                      </button>
                      {cand.entity_id && (
                        <>
                          <ArrowRight size={12} color="var(--text-muted)" />
                          <button
                            type="button"
                            className="link-btn mono"
                            style={{ fontSize: 12 }}
                            onClick={() => onOpenEntity(cand.entity_id)}
                          >
                            {cand.entity_id}
                          </button>
                        </>
                      )}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <span className="badge">{cand.evidence.rule_reason}</span>
                      <span className={`badge ${BAND_BADGE[scoreBand(cand.score, thresholds)]} mono`}>
                        {formatScore(cand.score)}
                      </span>
                    </div>
                  </div>

                  <div className="evidence-grid">
                    {EVIDENCE_METRICS.map(({ key, label }) => {
                      const val = cand.evidence[key];
                      if (val === null || val === undefined) return null;
                      const pct =
                        key === "insurance_distance"
                          ? Math.max(0, Math.min(100, (1 - Math.min(val, INS_DIST_CAP) / INS_DIST_CAP) * 100))
                          : Math.max(0, Math.min(100, val * 100));
                      return (
                        <div key={key} className="evidence-chip">
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <span style={{ color: "var(--text-muted)" }}>{label}</span>
                            <span className="mono" style={{ fontWeight: 600 }}>
                              {key === "insurance_distance" ? Number(val).toFixed(0) : Number(val).toFixed(2)}
                            </span>
                          </div>
                          <div className="evidence-bar-track">
                            <div className="evidence-bar-fill" style={{ width: `${pct}%` }} />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
