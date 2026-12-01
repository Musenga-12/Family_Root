/* Platform settings. Only what is safe to change from a web page: secrets and infrastructure (database, keys, email
   provider, storage) stay in the server's environment and aren't shown here. Every change goes in the audit log. */
import { useId, useState } from "react";
import { useModal } from "../../components/modalContext";
import { useToast } from "../../components/toastContext";
import { Button, Check, Field, Input, PageHeader, Select, Switch, Textarea } from "../../components/ui";
import { usePlatform } from "../../lib/platform";
import { sysadminApi } from "../../lib/sysadminApi";
import { ago, useLoad } from "./lib";
import { ConfirmAction, Loaded, Section } from "./parts";

const LANGS = [["en", "English"], ["fr", "Français"], ["rw", "Kinyarwanda"], ["sw", "Kiswahili"]];
const KEYS = ["platform_name", "registration", "maintenance_enabled", "maintenance_message", "languages", "default_language", "admin_invite_days", "failed_login_alert"];

function Changed({ info }) {
  return info ? <span className="text-xsmall text-muted">Changed {ago(info.at)}{info.by ? ` by ${info.by}` : ""}</span> : null;
}

function Form({ initial, onSaved }) {
  const id = useId();
  const { open } = useModal();
  const toast = useToast();
  const [f, setF] = useState(() => Object.fromEntries(KEYS.map((k) => [k, initial[k]])));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF({ ...f, [k]: v });
  const changes = Object.fromEntries(KEYS.filter((k) => JSON.stringify(f[k]) !== JSON.stringify(initial[k])).map((k) => [k, f[k]]));
  const dirty = Object.keys(changes).length > 0;

  const save = async () => {
    setError("");
    if (!f.platform_name.trim() || !f.maintenance_message.trim()) { setError("The platform name and maintenance message can't be empty."); return; }
    if (!f.languages.includes(f.default_language)) { setError("The default language has to be one of the available languages."); return; }
    setBusy(true);
    try {
      const saved = await sysadminApi.saveSettings({ ...changes, admin_invite_days: Number(f.admin_invite_days), failed_login_alert: Number(f.failed_login_alert) });
      onSaved(saved);
      toast("Settings saved", { sub: `${Object.keys(changes).length} change(s), recorded in the audit log`, icon: "check_circle" });
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  // Turning maintenance mode on changes who can use the platform: confirm it first.
  const submit = () => (changes.maintenance_enabled === true
    ? open(<ConfirmAction title="Turn maintenance mode on?" confirmLabel="Turn on and save" danger
      message="Members will see the maintenance message instead of their archive until it is turned off. System Administrators keep full access, and everyone can still sign in."
      onConfirm={save} />)
    : save());

  return (
    <form onSubmit={(e) => { e.preventDefault(); submit(); }} className="grid gap-5">
      <Section title="Maintenance mode" icon="construction">
        <Switch id={`${id}-m`} checked={f.maintenance_enabled} onChange={(v) => set("maintenance_enabled", v)} label="Maintenance mode"
          help="Members see the message below instead of their archive. System Administrators are never locked out." />
        <Field id={`${id}-mm`} label="Message for members"><Textarea id={`${id}-mm`} rows={2} maxLength={300} value={f.maintenance_message} onChange={(e) => set("maintenance_message", e.target.value)} /></Field>
        <Changed info={initial.updated.maintenance_enabled} />
      </Section>
      <Section title="Platform" icon="badge">
        <Field id={`${id}-n`} label="Platform name" help="Used in the administration console and platform notices.">
          <Input id={`${id}-n`} maxLength={60} value={f.platform_name} onChange={(e) => set("platform_name", e.target.value)} />
        </Field>
        <Field id={`${id}-r`} label="Registration">
          <Select id={`${id}-r`} value={f.registration} onChange={(e) => set("registration", e.target.value)}>
            <option value="open">Open: anyone can start a family or join one</option>
            <option value="invitation_only">Invitation only: join a family by invitation or family code; no new families</option>
            <option value="closed">Closed: no new accounts</option>
          </Select>
        </Field>
        <p className="text-xsmall text-muted">Someone holding a System Administrator invitation can always create the ordinary account it needs.</p>
      </Section>
      <Section title="Languages" icon="translate">
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-small font-semibold">Available languages</legend>
          {LANGS.map(([code, name]) => (
            <Check key={code} checked={f.languages.includes(code)} disabled={code === "en"}
              onChange={() => set("languages", f.languages.includes(code) ? f.languages.filter((l) => l !== code) : LANGS.map(([c]) => c).filter((c) => c === code || f.languages.includes(c)))}>
              {name}{code === "en" && <span className="text-xsmall text-muted"> (always available: every screen falls back to it)</span>}
            </Check>
          ))}
        </fieldset>
        <Field id={`${id}-dl`} label="Default language">
          <Select id={`${id}-dl`} value={f.default_language} onChange={(e) => set("default_language", e.target.value)}>
            {LANGS.filter(([c]) => f.languages.includes(c)).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
          </Select>
        </Field>
      </Section>
      <Section title="Security" icon="shield">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field id={`${id}-d`} label="Administrator invitations work for (days)">
            <Input id={`${id}-d`} type="number" min={1} max={30} value={f.admin_invite_days} onChange={(e) => set("admin_invite_days", e.target.value)} />
          </Field>
          <Field id={`${id}-a`} label="Flag as suspicious after this many failed sign-ins" help="Per account or address, in the period shown on the Security page.">
            <Input id={`${id}-a`} type="number" min={2} max={100} value={f.failed_login_alert} onChange={(e) => set("failed_login_alert", e.target.value)} />
          </Field>
        </div>
        <p className="text-xsmall text-muted">Sign-in token lifetime, attempt limits, the database, keys and email delivery are set in the server's environment (DEPLOY.md), not here.</p>
      </Section>
      {error && <p role="alert" className="text-small text-rose">{error}</p>}
      <div className="sticky bottom-3 flex flex-wrap items-center justify-end gap-2.5 rounded-[14px] border border-line bg-surface/95 p-3 shadow-pop backdrop-blur">
        <span className="mr-auto text-small text-muted">{dirty ? "You have unsaved changes." : "No changes."}</span>
        <Button variant="ghost" disabled={!dirty || busy} onClick={() => setF(Object.fromEntries(KEYS.map((k) => [k, initial[k]])))}>Discard</Button>
        <Button type="submit" variant="primary" icon="save" busy={busy} disabled={!dirty}>Save settings</Button>
      </div>
    </form>
  );
}

export default function Settings() {
  const result = useLoad(() => sysadminApi.settings(), []);
  const { refresh } = usePlatform();
  return (
    <div className="grid gap-5">
      <PageHeader icon="settings" eyebrow="System Administration" title="Settings"
        description="Platform-wide choices. Every change is recorded in the audit log with its old and new value." />
      <Loaded result={result} label="Loading settings…">
        {/* key: after saving, the form starts again from what the server stored. */}
        {(s) => <Form key={JSON.stringify(s)} initial={s} onSaved={(saved) => { result.setData(saved); refresh(); }} />}
      </Loaded>
    </div>
  );
}
