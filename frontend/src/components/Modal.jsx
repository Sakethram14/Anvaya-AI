import { useEffect, useId, useRef } from "react";

const FOCUSABLE = "input, select, textarea, button:not([disabled]), a[href]";

// Accessible dialog: role="dialog", labelled by its title, Escape closes, focus moves into the
// dialog on open, Tab stays inside it, and focus returns to the opener on close.
export default function Modal({ title, onClose, children, busy = false }) {
  const titleId = useId();
  const panelRef = useRef(null);
  const latest = useRef({ onClose, busy });
  latest.current = { onClose, busy };

  useEffect(() => {
    const opener = document.activeElement;
    const panel = panelRef.current;
    const first = panel?.querySelector(FOCUSABLE);
    (first || panel)?.focus();

    function onKeyDown(e) {
      if (e.key === "Escape" && !latest.current.busy) {
        e.preventDefault();
        latest.current.onClose();
        return;
      }
      if (e.key !== "Tab" || !panel) return;
      const items = [...panel.querySelectorAll(FOCUSABLE)];
      if (items.length === 0) return;
      const firstEl = items[0];
      const lastEl = items[items.length - 1];
      if (e.shiftKey && document.activeElement === firstEl) {
        e.preventDefault();
        lastEl.focus();
      } else if (!e.shiftKey && document.activeElement === lastEl) {
        e.preventDefault();
        firstEl.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      if (opener && typeof opener.focus === "function") opener.focus();
    };
  }, []);

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !latest.current.busy) latest.current.onClose();
      }}
    >
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby={titleId} ref={panelRef} tabIndex={-1}>
        <div className="card-header">
          <h3 className="card-title" id={titleId}>
            {title}
          </h3>
        </div>
        {children}
      </div>
    </div>
  );
}
