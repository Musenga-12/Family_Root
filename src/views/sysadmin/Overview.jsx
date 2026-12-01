/* The dashboard: platform statistics, health, trends and the latest activity, all from the server. Lists the
   administrator may not see are left out (the server sends none). */
import { useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader, Tabs } from "../../components/ui";
import { sysadminApi } from "../../lib/sysadminApi";
import { actionLabel, ago, fmtDateTime, useLoad } from "./lib";
import { BarChart, BarList, DataTable, Loaded, Section, StatTile, StatusTag } from "./parts";

const STATUS_LABEL = { active: "Active", suspended: "Suspended", deactivated: "Deactivated", removed: "Removed by family", closed: "Closed" };

function EventList({ events, empty }) {
  if (!events.length) return <p className="text-small text-muted">{empty}</p>;
  return (
    <ul className="m-0 grid list-none gap-1.5 p-0">
      {events.map((e) => (
        <li key={e.id} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 rounded-xl bg-surface-2 px-3 py-2 text-small">
          <strong>{actionLabel(e.action)}</strong>
          {e.result !== "success" && <StatusTag status={e.result} />}
          <span className="text-muted">{e.actor_name || "Someone without an account"}{e.ip ? ` · ${e.ip}` : ""}</span>
          <time dateTime={e.at} title={fmtDateTime(e.at)} className="ml-auto text-xsmall text-muted">{ago(e.at)}</time>
        </li>
      ))}
    </ul>
  );
}

function Trends() {
  const [days, setDays] = useState("30");
  const result = useLoad(() => sysadminApi.trends(Number(days)), [days]);
  return (
    <Section title="Trends" icon="monitoring" actions={<Tabs label="Period" role="group" value={days} onChange={setDays}
      items={[["7", "7 days"], ["30", "30 days"], ["90", "90 days"]]} />}>
      <Loaded result={result} label="Loading trends…">
        {(t) => {
          const series = (key) => t.series.map((p) => ({ date: p.date, value: p[key] }));
          return (
            <div className="grid gap-6 md:grid-cols-2">
              <BarChart title="New accounts per day" points={series("registrations")} />
              <BarChart title="New families per day" points={series("families")} />
              <BarChart title="Sign-ins per day" points={series("logins")} />
              <BarChart title="Failed sign-ins per day" points={series("failed_logins")} />
              <BarChart title="Administrative actions per day" points={series("admin_actions")} />
              <BarList title="Accounts by status (now)" items={Object.entries(t.user_status).map(([k, v]) => ({ label: STATUS_LABEL[k] || k, value: v }))} />
            </div>
          );
        }}
      </Loaded>
    </Section>
  );
}

export default function Overview() {
  const result = useLoad(() => sysadminApi.overview(), []);
  return (
    <div className="grid gap-5">
      <PageHeader icon="dashboard" eyebrow="System Administration" title="Overview"
        description="The whole platform at a glance: accounts, families and what has happened recently." />
      <Loaded result={result} label="Loading the platform's figures…">
        {(o) => {
          const s = o.stats;
          return (
            <>
              <Section title="Platform" icon="insights" actions={
                <span className="flex items-center gap-2 text-small" role="status">
                  <StatusTag status={o.health.status} />
                  Database {o.health.database_ms != null ? `answered in ${o.health.database_ms} ms` : "not answering"}
                  <span className="text-muted">· checked {ago(o.health.checked_at)}</span>
                </span>
              }>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  <StatTile icon="group" label="Registered users" value={s.users_total} hint={`${s.registrations_7d} new this week`} />
                  <StatTile icon="check_circle" label="Active accounts" value={s.users_active} hint={`${s.users_active_30d} signed in within 30 days`} />
                  <StatTile icon="block" label="Suspended" value={s.users_suspended + s.users_deactivated} hint={`${s.users_deactivated} deactivated`} />
                  <StatTile icon="family_restroom" label="Family groups" value={s.families_total} hint={`${s.families_30d} new in 30 days`} />
                  <StatTile icon="account_tree" label="Family members (in trees)" value={s.people} />
                  <StatTile icon="shield_person" label="System Administrators" value={s.platform_admins} hint={`${s.pending_admin_invitations} invitations open`} />
                  <StatTile icon="person_add" label="Registrations, 30 days" value={s.registrations_30d} />
                  <StatTile icon="gpp_maybe" label="Suspended families" value={s.families_suspended} />
                </div>
              </Section>
              <div className="grid gap-5 lg:grid-cols-2">
                {o.recent_users && (
                  <Section title="Recent registrations" icon="person_add" actions={<Link to="/system-admin/users" className="text-small">All users</Link>}>
                    <DataTable caption="Recent registrations" rows={o.recent_users} empty="No accounts yet." columns={[
                      { key: "name", label: "Name", render: (u) => <Link to={`/system-admin/users/${u.id}`}>{u.name}</Link> },
                      { key: "family_name", label: "Family" },
                      { key: "created_at", label: "Registered", render: (u) => ago(u.created_at) },
                    ]} />
                  </Section>
                )}
                {o.recent_families && (
                  <Section title="Recently created families" icon="family_restroom" actions={<Link to="/system-admin/families" className="text-small">All families</Link>}>
                    <DataTable caption="Recently created families" rows={o.recent_families} empty="No families yet." columns={[
                      { key: "name", label: "Family", render: (f) => <Link to={`/system-admin/families/${f.id}`}>{f.name}</Link> },
                      { key: "members", label: "Members" },
                      { key: "created_at", label: "Created", render: (f) => ago(f.created_at) },
                    ]} />
                  </Section>
                )}
                {o.recent_admin_activity && (
                  <Section title="Administrator activity" icon="receipt_long" actions={<Link to="/system-admin/audit-logs?category=admin" className="text-small">Audit log</Link>}>
                    <EventList events={o.recent_admin_activity} empty="No administrative actions yet." />
                  </Section>
                )}
                {o.recent_logins && (
                  <Section title="Recent sign-ins" icon="login">
                    <EventList events={o.recent_logins} empty="No sign-ins recorded yet." />
                  </Section>
                )}
                {o.security_events && (
                  <Section title="Security events" icon="security" actions={<Link to="/system-admin/security" className="text-small">Security</Link>}>
                    <EventList events={o.security_events} empty="No refused or failed security events." />
                  </Section>
                )}
              </div>
            </>
          );
        }}
      </Loaded>
      <Trends />
    </div>
  );
}
