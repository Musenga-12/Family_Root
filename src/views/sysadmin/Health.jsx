/* System health: each part checked by the server when this page asks, never assumed. Checked again every 30 seconds
   while the page is open. No addresses, keys or passwords are shown. */
import { useEffect } from "react";
import { Button, Icon, PageHeader } from "../../components/ui";
import { sysadminApi } from "../../lib/sysadminApi";
import { ago, fmtDateTime, useLoad } from "./lib";
import { Facts, Loaded, Section, StatusTag } from "./parts";

const NAMES = { database: ["Database", "storage"], migrations: ["Database schema", "schema"], email: ["Email delivery", "mail"], storage: ["File storage", "folder"] };

const uptime = (s) => {
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return [d && `${d} d`, h && `${h} h`, `${m} min`].filter(Boolean).join(" ");
};

export default function Health() {
  const result = useLoad(() => sysadminApi.health(), []);
  const { reload } = result;
  useEffect(() => { const id = setInterval(reload, 30_000); return () => clearInterval(id); }, [reload]);
  return (
    <div className="grid gap-5">
      <PageHeader icon="monitor_heart" eyebrow="System Administration" title="System health"
        description="Each part is checked when this page asks, and again every 30 seconds while it is open."
        actions={<Button icon="refresh" busy={result.loading} onClick={reload}>Check now</Button>} />
      <Loaded result={result} label="Checking the system…">
        {(h) => (
          <>
            <Section title="Overall" icon="health_and_safety" actions={<StatusTag status={h.status} />}>
              <Facts items={[
                ["API", "Answering (this page came from it)"], ["Application version", h.version], ["Environment", h.environment],
                ["Checked", fmtDateTime(h.checked_at)], ["Running since", `${fmtDateTime(h.started_at)} (${uptime(h.uptime_seconds)})`],
                ["Last successful database check", h.last_successful_check ? `${fmtDateTime(h.last_successful_check)} (${ago(h.last_successful_check)})` : "None yet"],
              ]} />
            </Section>
            <Section title="Checks" icon="checklist">
              <ul className="m-0 grid list-none gap-2 p-0">
                {h.checks.map((c) => (
                  <li key={c.name} className="flex flex-wrap items-center gap-3 rounded-xl bg-surface-2 p-3">
                    <Icon name={NAMES[c.name]?.[1] || "check"} className="text-sec-ink" />
                    <strong className="min-w-40">{NAMES[c.name]?.[0] || c.name}</strong>
                    <span className="min-w-0 flex-1 text-small text-muted">{c.detail}{c.latency_ms != null && ` · ${c.latency_ms} ms`}</span>
                    <StatusTag status={c.status} />
                  </li>
                ))}
              </ul>
            </Section>
            <Section title="Service errors" icon="bug_report">
              <Facts items={[
                ["Server errors since start", h.errors_since_start],
                ["Latest", h.last_error_at ? `${fmtDateTime(h.last_error_at)} on ${h.last_error_path}` : "None"],
              ]} />
              <p className="text-xsmall text-muted">Counted by this server process since it started; details are in the server log.</p>
            </Section>
          </>
        )}
      </Loaded>
    </div>
  );
}
