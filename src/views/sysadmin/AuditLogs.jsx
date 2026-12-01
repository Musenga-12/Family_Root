/* The audit log: every administrative action, sign-in and security event, newest first. Read-only: the server has no
   way to change or delete an entry. */
import { Field, Input, PageHeader, Select } from "../../components/ui";
import { sysadminApi } from "../../lib/sysadminApi";
import { actionLabel, useLoad, useQueryState } from "./lib";
import { EventTable, FilterBar, Loaded, Pager, Section } from "./parts";

const DEFAULTS = { q: "", category: "", action: "", actor: "", resource_type: "", resource_id: "", result: "", date_from: "", date_to: "", page: "1" };
const FIELDS = Object.keys(DEFAULTS).filter((k) => k !== "page");

const RESOURCES = ["user", "family", "administrator", "invitation", "setting", "announcement"];

export default function AuditLogs() {
  const [f, setF] = useQueryState(DEFAULTS);
  const result = useLoad(() => sysadminApi.audit({ ...f, size: 50 }), [...FIELDS.map((k) => f[k]), f.page]);
  const actions = useLoad(() => sysadminApi.auditActions(), []);
  return (
    <div className="grid gap-5">
      <PageHeader icon="receipt_long" eyebrow="System Administration" title="Audit log"
        description="Every administrative action, sign-in and security event, with who did it and when. Entries can't be changed or deleted." />
      <FilterBar key={JSON.stringify(f)} onSubmit={(form) => setF(Object.fromEntries(FIELDS.map((k) => [k, form.get(k)])))}
        onReset={() => setF(Object.fromEntries(FIELDS.map((k) => [k, ""])))}>
        <Field id="a-q" label="Search" className="min-w-50 flex-1">
          <Input id="a-q" name="q" type="search" defaultValue={f.q} placeholder="Action, person, resource or address" />
        </Field>
        <Field id="a-cat" label="Category">
          <Select id="a-cat" name="category" defaultValue={f.category}>
            <option value="">Any</option><option value="admin">Administration</option><option value="security">Security</option><option value="auth">Sign-in</option>
          </Select>
        </Field>
        <Field id="a-action" label="Action">
          <Select id="a-action" name="action" defaultValue={f.action}>
            <option value="">Any</option>
            {(actions.data || []).map((a) => <option key={a} value={a}>{actionLabel(a)}</option>)}
          </Select>
        </Field>
        <Field id="a-result" label="Result">
          <Select id="a-result" name="result" defaultValue={f.result}>
            <option value="">Any</option><option value="success">Success</option><option value="failure">Failed</option><option value="denied">Denied</option>
          </Select>
        </Field>
        <Field id="a-actor" label="Administrator (account id)">
          <Input id="a-actor" name="actor" inputMode="numeric" pattern="[0-9]*" defaultValue={f.actor} className="w-32" />
        </Field>
        <Field id="a-rtype" label="Resource">
          <Select id="a-rtype" name="resource_type" defaultValue={f.resource_type}>
            <option value="">Any</option>
            {RESOURCES.map((r) => <option key={r} value={r}>{r}</option>)}
          </Select>
        </Field>
        <Field id="a-rid" label="Resource id"><Input id="a-rid" name="resource_id" defaultValue={f.resource_id} className="w-32" /></Field>
        <Field id="a-from" label="From"><Input id="a-from" name="date_from" type="date" defaultValue={f.date_from} /></Field>
        <Field id="a-to" label="To"><Input id="a-to" name="date_to" type="date" defaultValue={f.date_to} /></Field>
      </FilterBar>
      <Section>
        <Loaded result={result} label="Loading the audit log…">
          {(page) => (
            <>
              <EventTable caption="Audit log" rows={page.items} empty="No entries match these filters." />
              <Pager page={page.page} size={page.size} total={page.total} onPage={(p) => setF({ page: String(p) })} />
            </>
          )}
        </Loaded>
      </Section>
    </div>
  );
}
