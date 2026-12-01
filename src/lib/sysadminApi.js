/* System administration API (backend/app/routers/sysadmin*.py). Every call is checked again by the server: hiding a
   button here is a convenience, never the protection. Paths are written out at each call so
   backend/tests/test_frontend_contract.py can match every one to a real route. */
import { api } from "./api";

/** { q: "x", page: 2, empty: "" } -> "q=x&page=2" (empty values left out). */
export function qs(params = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, v);
  return p.toString();
}

export const sysadminApi = {
  overview: () => api("/system-admin/overview"),
  trends: (days) => api(`/system-admin/trends?${qs({ days })}`),

  users: (params) => api(`/system-admin/users?${qs(params)}`),
  user: (id) => api(`/system-admin/users/${id}`),
  suspendUser: (id, reason) => api(`/system-admin/users/${id}/suspend`, { method: "POST", body: { reason } }),
  reactivateUser: (id) => api(`/system-admin/users/${id}/reactivate`, { method: "POST" }),
  deactivateUser: (id, reason) => api(`/system-admin/users/${id}/deactivate`, { method: "POST", body: { reason } }),

  families: (params) => api(`/system-admin/families?${qs(params)}`),
  family: (id) => api(`/system-admin/families/${id}`),
  suspendFamily: (id, reason) => api(`/system-admin/families/${id}/suspend`, { method: "POST", body: { reason } }),
  reactivateFamily: (id) => api(`/system-admin/families/${id}/reactivate`, { method: "POST" }),

  permissions: () => api("/system-admin/permissions"),
  admins: (includeRevoked) => api(`/system-admin/administrators?${qs({ include_revoked: includeRevoked || "" })}`),
  setPermissions: (id, permissions) => api(`/system-admin/administrators/${id}`, { method: "PATCH", body: { permissions } }),
  suspendAdmin: (id, reason) => api(`/system-admin/administrators/${id}/suspend`, { method: "POST", body: { reason } }),
  reactivateAdmin: (id) => api(`/system-admin/administrators/${id}/reactivate`, { method: "POST" }),
  revokeAdmin: (id, reason) => api(`/system-admin/administrators/${id}/revoke`, { method: "POST", body: { reason } }),

  invitations: () => api("/system-admin/invitations"),
  invite: (email, permissions) => api("/system-admin/invitations", { method: "POST", body: { email, permissions } }),
  revokeInvitation: (id) => api(`/system-admin/invitations/${id}/revoke`, { method: "POST" }),

  audit: (params) => api(`/system-admin/audit-logs?${qs(params)}`),
  auditActions: () => api("/system-admin/audit-logs/actions"),
  auditEvent: (id) => api(`/system-admin/audit-logs/${encodeURIComponent(id)}`),

  security: (hours) => api(`/system-admin/security/summary?${qs({ hours })}`),
  securityEvents: (params) => api(`/system-admin/security/events?${qs(params)}`),

  settings: () => api("/system-admin/settings"),
  saveSettings: (changes) => api("/system-admin/settings", { method: "PATCH", body: changes }),

  announcements: () => api("/system-admin/announcements"),
  createAnnouncement: (body) => api("/system-admin/announcements", { method: "POST", body }),
  updateAnnouncement: (id, body) => api(`/system-admin/announcements/${id}`, { method: "PATCH", body }),
  publishAnnouncement: (id) => api(`/system-admin/announcements/${id}/publish`, { method: "POST" }),
  archiveAnnouncement: (id) => api(`/system-admin/announcements/${id}/archive`, { method: "POST" }),

  health: () => api("/system-admin/health"),
};

/** For everyone: the platform's public status, live announcements, email confirmation and invitations. */
export const platformApi = {
  status: () => api("/platform/status", { auth: false }),
  announcements: () => api("/announcements"),
  sendVerification: () => api("/me/email-verification", { method: "POST" }),
  verifyEmail: (token) => api("/auth/verify-email", { method: "POST", body: { token }, auth: false }),
  invitation: (token) => api(`/admin-invitations/lookup?${qs({ token })}`, { auth: false }),
  acceptInvitation: (token) => api("/admin-invitations/accept", { method: "POST", body: { token } }),
};
