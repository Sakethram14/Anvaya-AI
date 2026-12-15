export function sourceClass(source) {
  const s = (source || "").toLowerCase();
  if (["hospital", "clinic", "lab", "pharmacy", "tpa"].includes(s)) {
    return `source-badge source-${s}`;
  }
  return "source-badge source-default";
}

export function formatScore(score) {
  if (score === null || score === undefined || Number.isNaN(score)) return "—";
  // same 0–1 scale as the thresholds (t_review / t_merge), never a percentage
  return Number(score).toFixed(3);
}

// Band of a pairwise score under the live thresholds from GET /version (never hard-coded:
// the thresholds are calibrated per model and change when the model does).
export function scoreBand(score, thresholds) {
  if (score === null || score === undefined || !thresholds) return "none";
  if (score >= thresholds.t_merge) return "attach";
  if (score >= thresholds.t_review) return "review";
  return "new";
}

export const BAND_BADGE = { attach: "ok", review: "warn", new: "", none: "" };

// Today's date in the user's time zone (toISOString() is UTC, which is "yesterday" in India
// until 05:30).
export function localToday() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

const SOURCE_PREFIX = { hospital: "HSP", clinic: "CLN", lab: "LAB", pharmacy: "PHR", tpa: "TPA" };

export function newSourceRecordId(source) {
  const prefix = SOURCE_PREFIX[source] || (source || "ui").slice(0, 3).toUpperCase();
  const rand = crypto.getRandomValues(new Uint32Array(1))[0].toString(36).toUpperCase().padStart(6, "0");
  return `${prefix}-${rand.slice(-6)}`;
}

export function actionBadgeClass(action) {
  if (action === "attach") return "ok";
  if (action === "new_entity") return "info";
  return "warn";
}

export function compareFieldValues(a, b) {
  const na = (a ?? "").toString().trim().toLowerCase();
  const nb = (b ?? "").toString().trim().toLowerCase();
  if (!na || !nb || na === "u" || nb === "u") return "neutral";
  return na === nb ? "match" : "conflict";
}

const ACTIVITY_KEY = "anvaya_session_activity";

export function loadActivity() {
  try {
    const raw = sessionStorage.getItem(ACTIVITY_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

export function pushActivity(entry) {
  const item = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    ts: new Date().toISOString(),
    ...entry,
  };
  const next = [item, ...loadActivity()].slice(0, 25);
  try {
    sessionStorage.setItem(ACTIVITY_KEY, JSON.stringify(next));
  } catch {
    // ignore storage limits
  }
  return next;
}
