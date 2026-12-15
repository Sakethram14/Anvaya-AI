import { createContext, useContext, useMemo, useState } from "react";

// Contact details are masked by default and revealed only on demand (header toggle).
// Names and dates of birth stay visible because reviewers need them to decide a match;
// match/conflict indicators are always computed on the full values.
const PiiContext = createContext({ reveal: false, setReveal: () => {} });

export function PiiProvider({ children }) {
  const [reveal, setReveal] = useState(false);
  const value = useMemo(() => ({ reveal, setReveal }), [reveal]);
  return <PiiContext.Provider value={value}>{children}</PiiContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function usePii() {
  return useContext(PiiContext);
}

// eslint-disable-next-line react-refresh/only-export-components
export function maskValue(kind, value) {
  if (value === null || value === undefined || value === "") return value;
  const s = String(value);
  if (kind === "phone") {
    const digits = s.replace(/\D/g, "");
    return digits.length > 4 ? `•••••• ${digits.slice(-4)}` : "••••";
  }
  if (kind === "email") {
    const [user, domain] = s.split("@");
    return domain ? `${user.slice(0, 1)}•••@${domain}` : "•••";
  }
  if (kind === "insurance") return s.length > 2 ? `••••${s.slice(-2)}` : "••";
  return "•••";
}

// Field names that carry contact details, across the five source formats.
const PII_KEYS = {
  phone: "phone",
  mobile: "phone",
  contact: "phone",
  contact_no: "phone",
  email: "email",
  member_email: "email",
  address: "address",
  address_line: "address",
  locality: "address",
  insurance: "insurance",
  insurance_no: "insurance",
  insurance_partial: "insurance",
  policy_ref: "insurance",
  policy_no: "insurance",
};

// eslint-disable-next-line react-refresh/only-export-components
export function maskPayload(payload) {
  if (!payload || typeof payload !== "object") return payload;
  return Object.fromEntries(
    Object.entries(payload).map(([k, v]) => [k, PII_KEYS[k] && v ? maskValue(PII_KEYS[k], v) : v])
  );
}

export function Pii({ kind, value, className = "mono" }) {
  const { reveal } = usePii();
  if (value === null || value === undefined || value === "") {
    return <span className="muted">—</span>;
  }
  return (
    <span className={className} title={reveal ? undefined : "Hidden. Use “Show PII” in the header to reveal."}>
      {reveal ? value : maskValue(kind, value)}
    </span>
  );
}
