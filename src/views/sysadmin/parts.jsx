/* Building blocks shared by the System Administration screens: loading real data with loading / error / retry states,
   tables, paging, filters kept in the address, status labels, a confirmation that needs a reason, and small charts.
   The console is a staff tool and is written in English. */
import { useId, useState } from "react";
import { CancelButton, Dialog } from "../../components/Modal";
import { useCloseModal, useModal } from "../../components/modalContext";
import { Button, Card, Empty, Field, Icon, Spinner, Tag, Textarea } from "../../components/ui";
import { cx } from "../../lib/format";
import { actionLabel, fmtDateTime, fmtDay, num } from "./lib";

/** Wraps a section that depends on a `useLoad` result: a spinner first, the error with Retry, then the content. */
export function Loaded({ result, label = "Loading…", children }) {
  const { data, error, loading, reload } = result;
  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (data === null) return <LoadingState label={loading ? label : "Nothing to show."} />;
  return (
    <>
      {error && <ErrorState error={error} onRetry={reload} compact />}
      {children(data)}
    </>
  );
}

export function LoadingState({ label = "Loading…" }) {
  return <div role="status" className="flex items-center justify-center gap-2 py-10 text-muted"><Spinner /> {label}</div>;
}

export function ErrorState({ error, onRetry, compact }) {
  const denied = error?.status === 403;
  return (
    <div role="alert" className={cx("flex flex-wrap items-center gap-3 rounded-[14px] border border-rose/40 bg-rose-100/60 text-ink", compact ? "mb-3 p-3" : "p-5")}>
      <Icon name={denied ? "lock" : "error"} className="text-rose" />
      <p className="min-w-0 flex-1 text-small">{error?.message || "Something went wrong."}</p>
      {onRetry && !denied && <Button size="sm" icon="restart_alt" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

/* ---------- status ---------- */

const STATUS = {
  active: ["mint", "check_circle", "Active"], live: ["mint", "campaign", "Live"], ok: ["mint", "check_circle", "OK"],
  accepted: ["mint", "how_to_reg", "Accepted"], success: ["mint", "check", "Success"],
  pending: ["gold", "schedule", "Pending"], scheduled: ["gold", "schedule", "Scheduled"], draft: ["outline", "edit_note", "Draft"],
  warning: ["gold", "warning", "Warning"], degraded: ["gold", "warning", "Degraded"], not_checked: ["outline", "help", "Not checked"],
  suspended: ["rose", "block", "Suspended"], deactivated: ["rose", "person_off", "Deactivated"], revoked: ["rose", "remove_moderator", "Revoked"],
  failure: ["rose", "close", "Failed"], denied: ["rose", "lock", "Denied"], error: ["rose", "error", "Error"],
  removed: ["outline", "person_remove", "Removed by family"], closed: ["outline", "do_not_disturb_on", "Closed"],
  expired: ["outline", "timer_off", "Expired"], ended: ["outline", "event_busy", "Ended"], archived: ["outline", "inventory_2", "Archived"],
  owner: ["dark", "workspace_premium", "Owner"], administrator: ["sec", "shield_person", "Administrator"],
};

/** A state shown with an icon and a word, never colour alone. */
export function StatusTag({ status }) {
  const [tone, icon, label] = STATUS[status] || ["default", "label", status];
  return <Tag tone={tone} icon={icon}>{label}</Tag>;
}

/* ---------- filters and paging ---------- */

export function FilterBar({ onSubmit, onReset, children }) {
  return (
    <form role="search" onSubmit={(e) => { e.preventDefault(); onSubmit?.(new FormData(e.currentTarget)); }}
      className="mb-4 flex flex-wrap items-end gap-3 rounded-[14px] border border-line bg-surface p-3.5">
      {children}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" icon="search">Apply</Button>
        {onReset && <Button variant="ghost" icon="filter_alt_off" onClick={onReset}>Reset</Button>}
      </div>
    </form>
  );
}

export function Pager({ page, size, total, onPage }) {
  const pages = Math.max(1, Math.ceil(total / size));
  const from = total ? (page - 1) * size + 1 : 0;
  return (
    <nav aria-label="Pages" className="mt-3 flex flex-wrap items-center justify-between gap-3 text-small text-muted">
      <span>{total ? `${num(from)}–${num(Math.min(total, page * size))} of ${num(total)}` : "No results"}</span>
      <div className="flex items-center gap-2">
        <Button size="sm" icon="chevron_left" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
        <span aria-current="page">Page {page} of {pages}</span>
        <Button size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next <Icon name="chevron_right" size="sm" /></Button>
      </div>
    </nav>
  );
}

/* ---------- tables ---------- */

/** columns: [{ key, label, render?(row), className? }]. Scrolls sideways inside its card on narrow screens. */
export function DataTable({ caption, columns, rows, rowKey = "id", empty = "Nothing to show.", onRow }) {
  if (!rows.length) return <Empty icon="inbox" title={empty} className="py-8" />;
  return (
    <div className="overflow-x-auto rounded-[14px] border border-line">
      <table className="w-full min-w-160 border-collapse text-left text-small">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-surface-2 text-tag tracking-[.06em] text-muted uppercase">
          <tr>{columns.map((c) => <th key={c.key} scope="col" className={cx("px-3.5 py-2.5 font-semibold", c.className)}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r[rowKey]} className={cx("border-t border-line", onRow && "hover-tint")}>
              {columns.map((c, i) => (
                <td key={c.key} className={cx("px-3.5 py-2.5 align-top", c.className)}>
                  {i === 0 && onRow ? <button type="button" onClick={() => onRow(r)} className="cursor-pointer border-0 bg-transparent p-0 text-left font-semibold text-sec-ink underline-offset-2 hover:underline">
                    {c.render ? c.render(r) : r[c.key]}
                  </button> : c.render ? c.render(r) : r[c.key] ?? "—"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Section({ title, icon, actions, children, className }) {
  return (
    <Card className={cx("grid gap-3", className)}>
      {(title || actions) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="flex items-center gap-2 text-[1.15rem]!">{icon && <Icon name={icon} className="text-sec-ink" />}{title}</h2>}
          {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </Card>
  );
}

/** A label/value list for detail pages. */
export function Facts({ items }) {
  return (
    <dl className="grid gap-x-6 gap-y-2.5 sm:grid-cols-2">
      {items.filter(Boolean).map(([k, v]) => (
        <div key={k} className="min-w-0">
          <dt className="text-tag font-semibold tracking-[.06em] text-muted uppercase">{k}</dt>
          <dd className="m-0 break-words">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function StatTile({ label, value, icon, hint }) {
  return (
    <div className="rounded-[14px] border border-line border-l-4 border-l-sec bg-surface px-4 py-3">
      <span className="flex items-center gap-1.5 text-tag font-semibold tracking-[.06em] text-muted uppercase">{icon && <Icon name={icon} size="xs" />}{label}</span>
      <strong className="block font-serif text-[1.7rem] leading-tight">{num(value)}</strong>
      {hint && <span className="text-xsmall text-muted">{hint}</span>}
    </div>
  );
}

/* ---------- audit entries ---------- */

export function EventDetail({ event: e }) {
  return (
    <Dialog wide title={actionLabel(e.action)} sub={fmtDateTime(e.at)}>
      <Facts items={[
        ["Entry", <code key="id">{e.id}</code>], ["Category", e.category], ["Result", <StatusTag key="r" status={e.result} />],
        ["Actor", e.actor_name ? `${e.actor_name} (account ${e.actor_user_id})` : "No account"], ["Actor's role", e.actor_role],
        ["Resource", e.resource_type ? `${e.resource_type} ${e.resource_id ?? ""}` : "—"], ["Address", e.ip],
      ]} />
      <div>
        <h3 className="mb-1.5 text-small font-semibold">Details</h3>
        <pre className="max-h-70 overflow-auto rounded-xl bg-surface-2 p-3 text-xsmall whitespace-pre-wrap">{JSON.stringify(e.details, null, 2)}</pre>
      </div>
    </Dialog>
  );
}

const EVENT_COLUMNS = [
  { key: "at", label: "When", render: (e) => fmtDateTime(e.at) },
  { key: "action", label: "Action", render: (e) => actionLabel(e.action) },
  { key: "result", label: "Result", render: (e) => <StatusTag status={e.result} /> },
  { key: "actor_name", label: "Actor", render: (e) => e.actor_name || <span className="text-muted">No account</span> },
  { key: "actor_role", label: "Role" },
  { key: "resource", label: "Resource", render: (e) => (e.resource_type ? `${e.resource_type} ${e.resource_id ?? ""}` : "—") },
  { key: "ip", label: "Address" },
];

/** Audit entries as a table; choosing one opens its details. `short` leaves out role, resource and address. */
export function EventTable({ rows, caption, empty, short }) {
  const { open } = useModal();
  return <DataTable caption={caption} rows={rows} empty={empty} onRow={(e) => open(<EventDetail event={e} />)} columns={short ? EVENT_COLUMNS.slice(0, 4) : EVENT_COLUMNS} />;
}

/* ---------- confirming a sensitive action ---------- */

/** A confirmation that needs a written reason (recorded in the audit log). `onConfirm(reason)` returns a promise;
 *  its error is shown in the dialog, and the dialog closes only when it succeeds. */
export function ReasonDialog({ title, message, confirmLabel, onConfirm, danger = true }) {
  const close = useCloseModal();
  const id = useId();
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (reason.trim().length < 3) { setError("Write a short reason (at least 3 characters). It is kept in the audit log."); return; }
    setBusy(true);
    setError("");
    try { await onConfirm(reason.trim()); close(); } catch (e) { setError(e.message); setBusy(false); }
  };
  return (
    <Dialog title={title} footer={<><CancelButton /><Button variant={danger ? "danger" : "primary"} busy={busy} onClick={submit}>{confirmLabel}</Button></>}>
      <p>{message}</p>
      <Field id={id} label="Reason" help="Recorded in the audit log with your name and the time." error={error}>
        <Textarea id={id} rows={3} maxLength={500} value={reason} invalid={!!error} onChange={(e) => setReason(e.target.value)} />
      </Field>
    </Dialog>
  );
}

/** A confirmation without a reason; like ReasonDialog it waits for the server and shows its answer. */
export function ConfirmAction({ title, message, confirmLabel, onConfirm, danger }) {
  const close = useCloseModal();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try { await onConfirm(); close(); } catch (e) { setError(e.message); setBusy(false); }
  };
  return (
    <Dialog title={title} footer={<><CancelButton /><Button variant={danger ? "danger" : "primary"} busy={busy} onClick={submit}>{confirmLabel}</Button></>}>
      <p>{message}</p>
      {error && <p role="alert" className="text-small text-rose">{error}</p>}
    </Dialog>
  );
}

/* ---------- charts (one series each; one hue: pine in the light theme, mint in the dark) ---------- */

/** Daily values as bars. Hover or focus a bar for its exact value; "Show table" gives the same numbers as text. */
export function BarChart({ title, points, unit = "", height = 140 }) {
  const [hover, setHover] = useState(null);
  const [table, setTable] = useState(false);
  const max = Math.max(1, ...points.map((p) => p.value));
  const total = points.reduce((n, p) => n + p.value, 0);
  const w = 100 / points.length;
  const summary = `${title}: ${num(total)} in ${points.length} days, at most ${num(max)} in one day.`;
  const tick = (i) => i === 0 || i === points.length - 1 || i === Math.floor(points.length / 2);
  return (
    <figure className="m-0 grid gap-2">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-semibold">{title}</span>
        <span className="text-xsmall text-muted">{num(total)} total</span>
      </figcaption>
      {table ? (
        <div className="max-h-60 overflow-auto rounded-xl border border-line">
          <table className="w-full text-small">
            <caption className="sr-only">{title}</caption>
            <thead className="bg-surface-2"><tr><th scope="col" className="px-3 py-1.5 text-left">Day</th><th scope="col" className="px-3 py-1.5 text-right">{title}</th></tr></thead>
            <tbody>{points.map((p) => <tr key={p.date} className="border-t border-line"><td className="px-3 py-1">{fmtDay(p.date)}</td><td className="px-3 py-1 text-right tabular-nums">{num(p.value)}</td></tr>)}</tbody>
          </table>
        </div>
      ) : (
        <div className="relative">
          <svg role="img" aria-label={summary} viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" className="block h-35 w-full overflow-visible">
            <line x1="0" x2="100" y1={height} y2={height} className="stroke-line" strokeWidth="1" vectorEffect="non-scaling-stroke" />
            {points.map((p, i) => {
              const h = p.value ? Math.max(2, (p.value / max) * (height - 6)) : 0;
              return (
                <g key={p.date}>
                  {/* The hit area is the whole column, wider and taller than the bar. */}
                  <rect x={i * w} y="0" width={w} height={height} fill="transparent" tabIndex={0} aria-label={`${fmtDay(p.date)}: ${num(p.value)}${unit}`}
                    onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
                  {h > 0 && <rect x={i * w + w * 0.15} y={height - h} width={w * 0.7} height={h} rx="0.6"
                    className={cx("pointer-events-none fill-pine-700 dark:fill-mint", hover !== null && hover !== i && "opacity-55")} />}
                </g>
              );
            })}
          </svg>
          {hover !== null && (
            <div role="status" className="pointer-events-none absolute -top-2 z-10 -translate-x-1/2 -translate-y-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xsmall whitespace-nowrap shadow-pop"
              style={{ left: `${Math.min(90, Math.max(10, (hover + 0.5) * w))}%` }}>
              <strong>{num(points[hover].value)}</strong>{unit} · {fmtDay(points[hover].date)}
            </div>
          )}
          <div className="mt-1 flex justify-between text-xsmall text-muted" aria-hidden="true">
            {points.map((p, i) => (tick(i) ? <span key={p.date}>{fmtDay(p.date)}</span> : null))}
          </div>
        </div>
      )}
      <button type="button" onClick={() => setTable(!table)} className="justify-self-start cursor-pointer rounded border-0 bg-transparent px-1 text-xsmall font-semibold text-sec-ink hover-fill">
        {table ? "Show chart" : "Show table"}
      </button>
    </figure>
  );
}

/** How a total splits across a few named groups: one bar per group, labelled with its name and number. */
export function BarList({ title, items }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <figure className="m-0 grid gap-2">
      <figcaption className="font-semibold">{title}</figcaption>
      <ul className="m-0 grid list-none gap-2 p-0">
        {items.map((i) => (
          <li key={i.label} className="grid grid-cols-[minmax(7rem,auto)_1fr_auto] items-center gap-3 text-small" title={`${i.label}: ${num(i.value)}`}>
            <span>{i.label}</span>
            <span className="h-2.5 rounded-full bg-surface-3" aria-hidden="true">
              <span className="block h-full rounded-full bg-pine-700 dark:bg-mint" style={{ width: `${(i.value / max) * 100}%` }} />
            </span>
            <span className="tabular-nums">{num(i.value)}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}
