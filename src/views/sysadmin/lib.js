/* Helpers for the System Administration screens (components are in parts.jsx): loading data, filters kept in the
   address, formatting, permission names and the console's pages. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

/* ---------- data ---------- */

/** Runs `load()` now and whenever `deps` change; `reload()` runs it again. While a different query loads, its old
 *  answer isn't shown (no flash of the previous account); reloading the same one keeps it on screen meanwhile.
 *  `setData(value | (old) => new)` replaces the answer after a change the server confirmed; pass a function when the
 *  change may arrive after a newer answer (e.g. from a dialog opened earlier). */
export function useLoad(load, deps) {
  const key = JSON.stringify(deps);
  const loadRef = useRef(load);
  useLayoutEffect(() => { loadRef.current = load; });
  const [nonce, setNonce] = useState(0);
  const [state, setState] = useState({ key: null, nonce: -1, data: null, error: null });
  useEffect(() => {
    let live = true;
    loadRef.current().then(
      (data) => { if (live) setState({ key, nonce, data, error: null }); },
      (error) => { if (live) setState((s) => ({ key, nonce, data: s.key === key ? s.data : null, error })); },
    );
    return () => { live = false; };
  }, [key, nonce]);
  const reload = useCallback(() => setNonce((n) => n + 1), []);
  const setData = useCallback((data) => setState((s) => ({ ...s, data: typeof data === "function" ? data(s.data) : data })), []);
  const same = state.key === key;
  return { data: same ? state.data : null, error: same ? state.error : null, loading: !same || state.nonce !== nonce, reload, setData };
}

/* ---------- formatting ---------- */

export const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");
export const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString([], { dateStyle: "medium" }) : "—");
export function ago(iso) {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
export const num = (n) => (n ?? 0).toLocaleString();

/** Turns "user.suspend" into "User suspend" for people reading the log. */
export const actionLabel = (a) => (a ? a.replace(/[._]/g, " ").replace(/^./, (c) => c.toUpperCase()) : "");

/* ---------- permissions ---------- */

export const PERMISSION_LABELS = {
  "dashboard.view": "Dashboard", "users.view": "View users", "users.manage": "Manage users",
  "families.view": "View families", "families.manage": "Manage families", "audit.view": "Audit log",
  "security.view": "Security", "announcements.manage": "Announcements", "settings.manage": "Settings",
  "health.view": "System health", "admins.manage": "Manage administrators",
};

/* ---------- filters and paging, kept in the address so a view can be shared or reloaded ---------- */

export function useQueryState(defaults) {
  const [params, setParams] = useSearchParams();
  const values = Object.fromEntries(Object.entries(defaults).map(([k, d]) => [k, params.get(k) ?? d]));
  const set = useCallback((changes, { keepPage } = {}) => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      for (const [k, v] of Object.entries(changes)) {
        if (v === "" || v === null || v === undefined || v === defaults[k]) next.delete(k); else next.set(k, v);
      }
      if (!keepPage && !("page" in changes)) next.delete("page");
      return next;
    }, { replace: true });
  }, [setParams, defaults]);
  return [values, set];
}

/* ---------- pages ---------- */

/** [path, label, icon, permission] of the console's pages. The first one an administrator may open is their start page. */
export const SA_NAV = [
  ["", "Overview", "dashboard", "dashboard.view"],
  ["users", "Users", "group", "users.view"],
  ["families", "Families", "family_restroom", "families.view"],
  ["administrators", "Administrators", "shield_person", "admins.manage"],
  ["permissions", "Permissions", "key", null],
  ["audit-logs", "Audit log", "receipt_long", "audit.view"],
  ["security", "Security", "security", "security.view"],
  ["announcements", "Announcements", "campaign", "announcements.manage"],
  ["settings", "Settings", "settings", "settings.manage"],
  ["health", "System health", "monitor_heart", "health.view"],
];
