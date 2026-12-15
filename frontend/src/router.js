import { useCallback, useEffect, useState } from "react";

// Minimal History-API router: every screen has a real URL, so links can be shared,
// the page survives a reload, and the browser Back button works.
//   /                              overview
//   /reviews?reason=...            review queue (optionally filtered)
//   /match  /batch                 intake screens
//   /explorer/entity/:id           entity lineage
//   /explorer/record/:id           one source record
export const TABS = ["overview", "reviews", "match", "batch", "explorer"];

export function parseLocation(loc = window.location) {
  const parts = loc.pathname.split("/").filter(Boolean).map(decodeURIComponent);
  const params = new URLSearchParams(loc.search);
  const tab = TABS.includes(parts[0]) ? parts[0] : "overview";
  let target = null;
  if (tab === "explorer" && (parts[1] === "entity" || parts[1] === "record") && parts[2]) {
    target = { type: parts[1], id: parts[2] };
  }
  return { tab, target, reason: tab === "reviews" ? params.get("reason") || "" : "" };
}

export function buildPath({ tab = "overview", target = null, reason = "" }) {
  if (tab === "overview") return "/";
  if (tab === "explorer" && target?.id) {
    return `/explorer/${target.type}/${encodeURIComponent(target.id)}`;
  }
  if (tab === "reviews" && reason) return `/reviews?reason=${encodeURIComponent(reason)}`;
  return `/${tab}`;
}

export function useRoute() {
  const [route, setRoute] = useState(() => parseLocation());

  useEffect(() => {
    const onPop = () => setRoute(parseLocation());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = useCallback((next, { replace = false } = {}) => {
    const path = buildPath(next);
    const current = window.location.pathname + window.location.search;
    if (path !== current) {
      window.history[replace ? "replaceState" : "pushState"](null, "", path);
      window.scrollTo(0, 0);
    }
    setRoute(parseLocation());
  }, []);

  return [route, navigate];
}
