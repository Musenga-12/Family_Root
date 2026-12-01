/* System Administrators and invitations. The owner can do everything here; an administrator with admins.manage only
   what the server allows them (never themselves, never the owner, never more than they hold). */
import { useId, useState } from "react";
import { CancelButton, Dialog } from "../../components/Modal";
import { useCloseModal, useModal } from "../../components/modalContext";
import { useToast } from "../../components/toastContext";
import { Button, Check, Field, Input, PageHeader, Switch } from "../../components/ui";
import { copyText, emailOk } from "../../lib/format";
import { useSession } from "../../lib/session";
import { sysadminApi } from "../../lib/sysadminApi";
import { PERMISSION_LABELS, ago, fmtDateTime, useLoad } from "./lib";
import { ConfirmAction, DataTable, Loaded, ReasonDialog, Section, StatusTag } from "./parts";

/** What the signed-in administrator may hand out: everything for the owner; otherwise what they hold, minus owner-only ones. */
function grantable(me, catalogue) {
  const owner = me.platform.role === "owner";
  return new Set(catalogue.filter((p) => owner || (!p.owner_only && me.platform.permissions.includes(p.key))).map((p) => p.key));
}

function PermissionChecks({ catalogue, allowed, value, onChange }) {
  return (
    <fieldset className="grid gap-2 rounded-xl border border-line p-3">
      <legend className="px-1 text-small font-semibold">Permissions</legend>
      {catalogue.map((p) => {
        const on = value.includes(p.key);
        return (
          <Check key={p.key} checked={on} disabled={!allowed.has(p.key)}
            onChange={() => onChange(on ? value.filter((x) => x !== p.key) : [...value, p.key])}>
            <strong>{PERMISSION_LABELS[p.key] || p.key}</strong> <code className="text-xsmall text-muted">{p.key}</code>
            <span className="block text-xsmall text-muted">{p.description}{!allowed.has(p.key) && " — you can't give this one."}</span>
          </Check>
        );
      })}
    </fieldset>
  );
}

function InviteDialog({ catalogue, onDone }) {
  const { me } = useSession();
  const close = useCloseModal();
  const id = useId();
  const allowed = grantable(me, catalogue);
  const [email, setEmail] = useState("");
  const [perms, setPerms] = useState(["dashboard.view"].filter((p) => allowed.has(p)));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(null);
  const toast = useToast();
  const submit = async () => {
    if (!emailOk(email.trim())) { setError("Enter a valid email address."); return; }
    if (!perms.length) { setError("Choose at least one permission."); return; }
    setBusy(true);
    setError("");
    try { const inv = await sysadminApi.invite(email.trim(), perms); setSent(inv); onDone(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  if (sent) {
    return (
      <Dialog title="Invitation created" footer={<Button variant="primary" onClick={close}>Done</Button>}>
        <p>{sent.emailed ? `The invitation was emailed to ${sent.email}.` : `This server couldn't email ${sent.email}. Send them the link another way.`}</p>
        <label htmlFor={`${id}-link`} className="text-small font-semibold">Invitation link (shown only now)</label>
        <input id={`${id}-link`} readOnly value={sent.link} onFocus={(e) => e.target.select()} className="w-full rounded-xl border border-line bg-surface-2 p-3 font-mono text-xsmall" />
        <Button icon="content_copy" onClick={() => copyText(sent.link).then((ok) => toast(ok ? "Link copied" : sent.link, { icon: "content_copy" }))}>Copy link</Button>
        <p className="text-xsmall text-muted">It works once, until {fmtDateTime(sent.expires_at)}, and only for {sent.email} after they confirm that address.</p>
      </Dialog>
    );
  }
  return (
    <Dialog title="Invite a System Administrator" sub="They accept with an account that uses this email address, once the address is confirmed."
      footer={<><CancelButton /><Button variant="primary" icon="send" busy={busy} onClick={submit}>Create invitation</Button></>}>
      <Field id={id} label="Email address" error={error}>
        <Input id={id} type="email" autoComplete="off" value={email} invalid={!!error} onChange={(e) => setEmail(e.target.value)} />
      </Field>
      <PermissionChecks catalogue={catalogue} allowed={allowed} value={perms} onChange={setPerms} />
    </Dialog>
  );
}

function EditPermissions({ admin, catalogue, onSaved }) {
  const { me } = useSession();
  const close = useCloseModal();
  const toast = useToast();
  const allowed = grantable(me, catalogue);
  const [perms, setPerms] = useState(admin.permissions);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { onSaved(await sysadminApi.setPermissions(admin.user_id, perms)); toast("Permissions updated", { sub: admin.name, icon: "key" }); close(); }
    catch (e) { setError(e.message); setBusy(false); }
  };
  return (
    <Dialog title={`Permissions for ${admin.name}`} sub="The change applies from their next request. It is recorded in the audit log."
      footer={<><CancelButton /><Button variant="primary" busy={busy} onClick={save}>Save</Button></>}>
      {error && <p role="alert" className="text-small text-rose">{error}</p>}
      <PermissionChecks catalogue={catalogue} allowed={allowed} value={perms} onChange={setPerms} />
    </Dialog>
  );
}

export default function Administrators() {
  const { me } = useSession();
  const { open } = useModal();
  const toast = useToast();
  const [showRevoked, setShowRevoked] = useState(false);
  const admins = useLoad(() => sysadminApi.admins(showRevoked), [showRevoked]);
  const invitations = useLoad(() => sysadminApi.invitations(), []);
  const catalogue = useLoad(() => sysadminApi.permissions(), []);
  const owner = me.platform.role === "owner";

  const replace = (a) => admins.setData((rows) => (rows || []).map((x) => (x.user_id === a.user_id ? a : x)));
  const act = (fn, done) => async (...args) => { const a = await fn(...args); replace(a); toast(done, { sub: a.name, icon: "check_circle" }); };
  const mayChange = (a) => !a.is_owner && !a.is_you && a.status !== "revoked" && (owner || !a.permissions.includes("admins.manage"));

  return (
    <div className="grid gap-5">
      <PageHeader icon="shield_person" eyebrow="System Administration" title="Administrators"
        description="Who helps run the platform, and what each of them may do. The owner always has every permission and can't be changed here."
        actions={catalogue.data && <Button variant="primary" icon="person_add" onClick={() => open(<InviteDialog catalogue={catalogue.data} onDone={invitations.reload} />)}>Invite an administrator</Button>} />
      <Section title="System Administrators" icon="shield_person"
        actions={<Switch id="show-revoked" label="Show revoked" checked={showRevoked} onChange={setShowRevoked} />}>
        <Loaded result={admins} label="Loading administrators…">
          {(rows) => (
            <DataTable caption="System Administrators" rows={rows} rowKey="user_id" columns={[
              { key: "name", label: "Name", render: (a) => <span><strong>{a.name}</strong>{a.is_you && " (you)"}<span className="block text-xsmall break-all text-muted">{a.email}</span></span> },
              { key: "role", label: "Role", render: (a) => <span className="flex flex-wrap gap-1"><StatusTag status={a.is_owner ? "owner" : "administrator"} />{a.status !== "active" && <StatusTag status={a.status} />}</span> },
              { key: "permissions", label: "Permissions", render: (a) => a.is_owner ? "All" : a.permissions.map((p) => PERMISSION_LABELS[p] || p).join(", ") || "None" },
              { key: "appointed", label: "Appointed", render: (a) => <span>{fmtDateTime(a.appointed_at)}{a.appointed_by && <span className="block text-xsmall text-muted">by {a.appointed_by}</span>}</span> },
              { key: "last_login", label: "Last sign-in", render: (a) => ago(a.last_login) },
              { key: "actions", label: "Actions", render: (a) => mayChange(a) && catalogue.data ? (
                <span className="flex flex-wrap gap-1.5">
                  <Button size="sm" icon="key" onClick={() => open(<EditPermissions admin={a} catalogue={catalogue.data} onSaved={replace} />)}>Permissions</Button>
                  {a.status === "suspended" ? (
                    <Button size="sm" icon="play_arrow" onClick={() => open(<ConfirmAction title={`Reactivate ${a.name}?`} confirmLabel="Reactivate"
                      message="Their administrator access works again, with the same permissions." onConfirm={act(() => sysadminApi.reactivateAdmin(a.user_id), "Administrator reactivated")} />)}>Reactivate</Button>
                  ) : (
                    <Button size="sm" icon="pause" onClick={() => open(<ReasonDialog title={`Suspend ${a.name}?`} confirmLabel="Suspend access" danger={false}
                      message="Their administrator access stops on their next request. Their ordinary account keeps working. You can reactivate it later."
                      onConfirm={act((r) => sysadminApi.suspendAdmin(a.user_id, r), "Administrator suspended")} />)}>Suspend</Button>
                  )}
                  <Button size="sm" variant="danger" icon="remove_moderator" onClick={() => open(<ReasonDialog title={`Revoke ${a.name}'s access?`} confirmLabel="Revoke access"
                    message="They stop being a System Administrator on their next request. Their ordinary account keeps working. Giving access again needs a new invitation."
                    onConfirm={act((r) => sysadminApi.revokeAdmin(a.user_id, r), "Administrator access revoked")} />)}>Revoke</Button>
                </span>
              ) : <span className="text-xsmall text-muted">{a.is_owner ? "Changed only by provisioning" : a.is_you ? "Your own access" : "—"}</span> },
            ]} />
          )}
        </Loaded>
      </Section>
      <Section title="Invitations" icon="forward_to_inbox">
        <Loaded result={invitations} label="Loading invitations…">
          {(rows) => (
            <DataTable caption="Invitations" rows={rows} empty="No invitations yet." columns={[
              { key: "email", label: "Email", className: "break-all" },
              { key: "status", label: "Status", render: (i) => <StatusTag status={i.status} /> },
              { key: "permissions", label: "Permissions", render: (i) => i.permissions.map((p) => PERMISSION_LABELS[p] || p).join(", ") },
              { key: "invited_by", label: "Invited by" },
              { key: "created_at", label: "Sent", render: (i) => fmtDateTime(i.created_at) },
              { key: "expires_at", label: "Expires", render: (i) => fmtDateTime(i.expires_at) },
              { key: "actions", label: "", render: (i) => i.status === "pending" && (
                <Button size="sm" icon="cancel" onClick={() => open(<ConfirmAction title={`Withdraw the invitation to ${i.email}?`} confirmLabel="Withdraw" danger
                  message="The link stops working at once." onConfirm={async () => {
                    const r = await sysadminApi.revokeInvitation(i.id);
                    invitations.setData((rows) => (rows || []).map((x) => (x.id === r.id ? r : x)));
                    toast("Invitation withdrawn", { sub: i.email, icon: "cancel" });
                  }} />)}>Withdraw</Button>
              ) },
            ]} />
          )}
        </Loaded>
      </Section>
    </div>
  );
}
