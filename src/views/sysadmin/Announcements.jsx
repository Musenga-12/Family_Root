/* Platform announcements: written as drafts, published (now or from a start time), archived when no longer needed.
   Members see live ones as a banner above every screen, marked as coming from FamilyRoots. */
import { useId, useState } from "react";
import { CancelButton, Dialog } from "../../components/Modal";
import { useCloseModal, useModal } from "../../components/modalContext";
import { useToast } from "../../components/toastContext";
import { Button, Chip, Chips, Field, Input, PageHeader, Select, Textarea } from "../../components/ui";
import { usePlatform } from "../../lib/platform";
import { sysadminApi } from "../../lib/sysadminApi";
import { fmtDateTime, useLoad } from "./lib";
import { ConfirmAction, DataTable, Loaded, Section, StatusTag } from "./parts";

const KINDS = [["general", "General update"], ["maintenance", "Maintenance notice"], ["feature", "New feature"], ["security", "Security notice"]];

/** "2026-12-01T09:30:00Z" -> the value a datetime-local box shows (local time), and back. */
const toLocal = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const fromLocal = (v) => (v ? new Date(v).toISOString() : null);

function Editor({ item, onSaved }) {
  const close = useCloseModal();
  const id = useId();
  const [f, setF] = useState({ title: item?.title || "", body: item?.body || "", kind: item?.kind || "general",
    starts_at: toLocal(item?.starts_at), ends_at: toLocal(item?.ends_at) });
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    const e = { title: f.title.trim() ? "" : "Give it a title.", body: f.body.trim() ? "" : "Write the announcement.",
      ends_at: f.starts_at && f.ends_at && f.ends_at <= f.starts_at ? "The end has to be after the start." : "" };
    setErrors(e);
    if (Object.values(e).some(Boolean)) return;
    const body = { title: f.title.trim(), body: f.body.trim(), kind: f.kind, starts_at: fromLocal(f.starts_at), ends_at: fromLocal(f.ends_at) };
    setBusy(true);
    try {
      const saved = item
        ? await sysadminApi.updateAnnouncement(item.id, { ...body, clear_schedule: !f.starts_at && !f.ends_at })
        : await sysadminApi.createAnnouncement(body);
      onSaved(saved, !item);
      close();
    } catch (err) { setErrors({ form: err.message }); setBusy(false); }
  };
  return (
    <Dialog wide title={item ? "Edit announcement" : "New announcement"} sub="Saved as a draft until you publish it."
      footer={<><CancelButton /><Button variant="primary" busy={busy} onClick={save}>Save draft</Button></>}>
      {errors.form && <p role="alert" className="text-small text-rose">{errors.form}</p>}
      <Field id={`${id}-t`} label="Title" error={errors.title}><Input id={`${id}-t`} maxLength={120} value={f.title} invalid={!!errors.title} onChange={set("title")} /></Field>
      <Field id={`${id}-b`} label="Message" error={errors.body}><Textarea id={`${id}-b`} rows={5} maxLength={2000} value={f.body} invalid={!!errors.body} onChange={set("body")} /></Field>
      <Field id={`${id}-k`} label="Kind"><Select id={`${id}-k`} value={f.kind} onChange={set("kind")}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field id={`${id}-s`} label="Show from (optional)" help="Empty: as soon as it is published."><Input id={`${id}-s`} type="datetime-local" value={f.starts_at} onChange={set("starts_at")} /></Field>
        <Field id={`${id}-e`} label="Hide after (optional)" error={errors.ends_at}><Input id={`${id}-e`} type="datetime-local" value={f.ends_at} invalid={!!errors.ends_at} onChange={set("ends_at")} /></Field>
      </div>
    </Dialog>
  );
}

export default function Announcements() {
  const { open } = useModal();
  const toast = useToast();
  const { refresh } = usePlatform();
  const [filter, setFilter] = useState("");
  const result = useLoad(() => sysadminApi.announcements(), []);
  const upsert = (a, isNew) => {
    result.setData((rows) => (isNew ? [a, ...(rows || [])] : (rows || []).map((x) => (x.id === a.id ? a : x))));
    refresh();  // this administrator's own banner follows at once
  };
  const act = (fn, done) => async () => { const a = await fn(); upsert(a); toast(done, { sub: a.title, icon: "campaign" }); };
  return (
    <div className="grid gap-5">
      <PageHeader icon="campaign" eyebrow="System Administration" title="Announcements"
        description="Notices to everyone on FamilyRoots: updates, maintenance, new features and security notices. Separate from each family's own notifications."
        actions={<Button variant="primary" icon="add" onClick={() => open(<Editor onSaved={(a) => { upsert(a, true); toast("Draft saved", { sub: a.title, icon: "edit_note" }); }} />)}>New announcement</Button>} />
      <Section>
        <Chips aria-label="Filter by status">
          {[["", "All"], ["draft", "Drafts"], ["scheduled", "Scheduled"], ["live", "Live"], ["ended", "Ended"], ["archived", "Archived"]].map(([k, l]) => (
            <Chip key={k} pressed={filter === k} onClick={() => setFilter(k)}>{l}</Chip>
          ))}
        </Chips>
        <Loaded result={result} label="Loading announcements…">
          {(rows) => (
            <DataTable caption="Announcements" rows={rows.filter((a) => !filter || a.status === filter)} empty="No announcements here." columns={[
              { key: "title", label: "Announcement", render: (a) => <span><strong>{a.title}</strong><span className="block max-w-110 truncate text-xsmall text-muted">{a.body}</span></span> },
              { key: "kind", label: "Kind", render: (a) => KINDS.find(([k]) => k === a.kind)?.[1] },
              { key: "status", label: "Status", render: (a) => <StatusTag status={a.status} /> },
              { key: "window", label: "Shown", render: (a) => (a.starts_at || a.ends_at ? `${a.starts_at ? fmtDateTime(a.starts_at) : "on publishing"} → ${a.ends_at ? fmtDateTime(a.ends_at) : "until archived"}` : "From publishing until archived") },
              { key: "updated_at", label: "Updated", render: (a) => fmtDateTime(a.updated_at) },
              { key: "actions", label: "Actions", render: (a) => (
                <span className="flex flex-wrap gap-1.5">
                  {a.status === "draft" && <Button size="sm" variant="primary" icon="publish" onClick={() => open(<ConfirmAction title={`Publish "${a.title}"?`} confirmLabel="Publish"
                    message={a.starts_at ? `Everyone will see it from ${fmtDateTime(a.starts_at)}.` : "Everyone signed in will see it now."}
                    onConfirm={act(() => sysadminApi.publishAnnouncement(a.id), "Announcement published")} />)}>Publish</Button>}
                  {a.status !== "archived" && <Button size="sm" icon="edit" onClick={() => open(<Editor item={a} onSaved={(x) => { upsert(x); toast("Announcement saved", { sub: x.title, icon: "edit" }); }} />)}>Edit</Button>}
                  {a.status !== "archived" && <Button size="sm" icon="inventory_2" onClick={() => open(<ConfirmAction title={`Archive "${a.title}"?`} confirmLabel="Archive"
                    message="It stops showing and can't be edited any more. It stays here for the record." onConfirm={act(() => sysadminApi.archiveAnnouncement(a.id), "Announcement archived")} />)}>Archive</Button>}
                </span>
              ) },
            ]} />
          )}
        </Loaded>
      </Section>
    </div>
  );
}
