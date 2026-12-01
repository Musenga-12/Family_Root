/* Sign-in monitoring and security events. Sign-in tokens are stateless, so instead of a list of open sessions this
   shows the recent sign-ins whose token may still be in use. */
import { Link } from "react-router-dom";
import { useModal } from "../../components/modalContext";
import { Field, Input, PageHeader, Select, Tabs } from "../../components/ui";
import { sysadminApi } from "../../lib/sysadminApi";
import { ago, fmtDateTime, useLoad, useQueryState } from "./lib";
import { DataTable, EventDetail, EventTable, FilterBar, Loaded, Pager, Section, StatTile } from "./parts";

const DEFAULTS = { hours: "24", category: "", result: "", action: "", date_from: "", date_to: "", page: "1" };
const KIND = { account: "Account", address: "Address", unknown_email: "Address with no account" };

export default function Security() {
  const [f, setF] = useQueryState(DEFAULTS);
  const { open } = useModal();
  const summary = useLoad(() => sysadminApi.security(Number(f.hours)), [f.hours]);
  const events = useLoad(() => sysadminApi.securityEvents({ category: f.category, result: f.result, action: f.action, date_from: f.date_from,
    date_to: f.date_to, page: f.page, size: 25 }), [f.category, f.result, f.action, f.date_from, f.date_to, f.page]);
  const show = (e) => open(<EventDetail event={e} />);
  return (
    <div className="grid gap-5">
      <PageHeader icon="security" eyebrow="System Administration" title="Security"
        description="Sign-ins, failed attempts, refused requests and suspensions. Passwords and tokens are never recorded."
        actions={<Tabs label="Period" role="group" value={f.hours} onChange={(v) => setF({ hours: v }, { keepPage: true })}
          items={[["24", "24 hours"], ["168", "7 days"], ["720", "30 days"]]} />} />
      <Loaded result={summary} label="Loading security monitoring…">
        {(s) => (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
              <StatTile icon="login" label="Sign-ins" value={s.logins} />
              <StatTile icon="no_accounts" label="Failed sign-ins" value={s.failed_logins} />
              <StatTile icon="shield_person" label="Administrator sign-ins" value={s.admin_logins} />
              <StatTile icon="gpp_bad" label="Failed administrator sign-ins" value={s.admin_failed_logins} />
              <StatTile icon="lock" label="Refused admin requests" value={s.access_denied} />
            </div>
            <Section title="Suspicious activity" icon="warning">
              <p className="text-small text-muted">{s.threshold} or more failed sign-ins for one account or from one address in this period (Settings → Security).</p>
              <DataTable caption="Suspicious activity" rows={s.suspicious.map((x) => ({ ...x, id: `${x.kind}-${x.key}` }))} empty="Nothing suspicious in this period." columns={[
                { key: "kind", label: "What", render: (x) => KIND[x.kind] },
                { key: "label", label: "Who or where", className: "break-all", render: (x) => x.kind === "account" ? <Link to={`/system-admin/users/${x.key}`}>{x.label}</Link> : x.label },
                { key: "failures", label: "Failed attempts" },
                { key: "last_at", label: "Latest", render: (x) => `${fmtDateTime(x.last_at)} (${ago(x.last_at)})` },
              ]} />
            </Section>
            <div className="grid gap-5 lg:grid-cols-2">
              <Section title="Sign-ins that may still be active" icon="devices">
                <p className="text-small text-muted">Sign-ins whose token hasn't expired yet. Suspending an account or revoking administrator access ends them at once.</p>
                <DataTable caption="Recent sign-ins" rows={s.recent_sign_ins} onRow={show} empty="None." columns={[
                  { key: "actor_name", label: "Account" }, { key: "actor_role", label: "Role" },
                  { key: "at", label: "Signed in", render: (e) => ago(e.at) }, { key: "ip", label: "Address" },
                ]} />
              </Section>
              <Section title="Suspension history" icon="block">
                <DataTable caption="Suspension history" rows={s.suspensions} onRow={show} empty="No suspensions yet." columns={[
                  { key: "action", label: "What", render: (e) => e.action.replace(".", " ") },
                  { key: "resource", label: "Of", render: (e) => <Link to={`/system-admin/${e.resource_type === "family" ? "families" : "users"}/${e.resource_id}`}>{e.resource_type} {e.resource_id}</Link> },
                  { key: "actor_name", label: "By" }, { key: "at", label: "When", render: (e) => ago(e.at) },
                ]} />
              </Section>
            </div>
            <Section title="Administrator activity" icon="receipt_long" actions={<Link to="/system-admin/audit-logs?category=admin" className="text-small">Full audit log</Link>}>
              <EventTable short caption="Administrator activity" rows={s.admin_activity} empty="No administrative actions yet." />
            </Section>
          </>
        )}
      </Loaded>
      <Section title="Security events" icon="list">
        <FilterBar key={JSON.stringify(f)} onSubmit={(form) => setF(Object.fromEntries(["category", "result", "action", "date_from", "date_to"].map((k) => [k, form.get(k)])))}
          onReset={() => setF({ category: "", result: "", action: "", date_from: "", date_to: "" })}>
          <Field id="s-cat" label="Kind">
            <Select id="s-cat" name="category" defaultValue={f.category}>
              <option value="">All</option><option value="auth">Member sign-ins</option><option value="security">Administrator and access events</option>
            </Select>
          </Field>
          <Field id="s-result" label="Result">
            <Select id="s-result" name="result" defaultValue={f.result}>
              <option value="">Any</option><option value="success">Success</option><option value="failure">Failed</option><option value="denied">Denied</option>
            </Select>
          </Field>
          <Field id="s-action" label="Action">
            <Select id="s-action" name="action" defaultValue={f.action}>
              <option value="">Any</option><option value="auth.login">Sign-in</option><option value="auth.login_failed">Failed sign-in</option>
              <option value="sysadmin">Refused admin request</option><option value="admin.invite.accept">Invitation acceptance</option><option value="email">Email confirmation</option>
            </Select>
          </Field>
          <Field id="s-from" label="From"><Input id="s-from" name="date_from" type="date" defaultValue={f.date_from} /></Field>
          <Field id="s-to" label="To"><Input id="s-to" name="date_to" type="date" defaultValue={f.date_to} /></Field>
        </FilterBar>
        <Loaded result={events} label="Loading events…">
          {(page) => (
            <>
              <EventTable caption="Security events" rows={page.items} empty="No events match these filters." />
              <Pager page={page.page} size={page.size} total={page.total} onPage={(p) => setF({ page: String(p) })} />
            </>
          )}
        </Loaded>
      </Section>
    </div>
  );
}
