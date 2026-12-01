/* Family groups across the platform. Administrators see what a family is (name, dates, who holds which role, how much
   it keeps), never its memories, stories, records, messages or join code: the server doesn't send them. */
import { Link, useNavigate, useParams } from "react-router-dom";
import { useModal } from "../../components/modalContext";
import { useToast } from "../../components/toastContext";
import { Button, Field, Input, PageHeader, Select } from "../../components/ui";
import { can } from "../../lib/platform";
import { useSession } from "../../lib/session";
import { sysadminApi } from "../../lib/sysadminApi";
import { actionLabel, ago, fmtDateTime, useLoad, useQueryState } from "./lib";
import { ConfirmAction, DataTable, Facts, FilterBar, Loaded, Pager, ReasonDialog, Section, StatTile, StatusTag } from "./parts";

const DEFAULTS = { q: "", status: "", created_from: "", created_to: "", sort: "newest", page: "1" };
const COUNT_LABELS = {
  members: "Members who can sign in", people: "People in the tree", memories: "Memories", stories: "Stories", records: "Records",
  albums: "Albums", events: "Gatherings", conversations: "Conversations", join_requests: "Join requests waiting", open_invitations: "Open invitations",
};

export function Families() {
  const [f, setF] = useQueryState(DEFAULTS);
  const navigate = useNavigate();
  const result = useLoad(() => sysadminApi.families({ ...f, size: 25 }), [f.q, f.status, f.created_from, f.created_to, f.sort, f.page]);
  const apply = (form) => setF(Object.fromEntries(["q", "status", "created_from", "created_to", "sort"].map((k) => [k, form.get(k)])));
  return (
    <div className="grid gap-5">
      <PageHeader icon="family_restroom" eyebrow="System Administration" title="Families"
        description="Every family group on the platform. Private content stays with the family: only its shape and size are shown here." />
      <FilterBar key={JSON.stringify(f)} onSubmit={apply} onReset={() => setF({ q: "", status: "", created_from: "", created_to: "", sort: "newest" })}>
        <Field id="f-q" label="Search" className="min-w-55 flex-1"><Input id="f-q" name="q" type="search" defaultValue={f.q} placeholder="Family name or id" /></Field>
        <Field id="f-status" label="Status">
          <Select id="f-status" name="status" defaultValue={f.status}>
            <option value="">Any</option><option value="active">Active</option><option value="suspended">Suspended</option>
          </Select>
        </Field>
        <Field id="f-from" label="Created from"><Input id="f-from" name="created_from" type="date" defaultValue={f.created_from} /></Field>
        <Field id="f-to" label="to"><Input id="f-to" name="created_to" type="date" defaultValue={f.created_to} /></Field>
        <Field id="f-sort" label="Sort">
          <Select id="f-sort" name="sort" defaultValue={f.sort}>
            <option value="newest">Newest first</option><option value="oldest">Oldest first</option>
            <option value="name">Name</option><option value="members">Most members</option>
          </Select>
        </Field>
      </FilterBar>
      <Section>
        <Loaded result={result} label="Loading families…">
          {(page) => (
            <>
              <DataTable caption="Families" rows={page.items} empty="No families match these filters." onRow={(x) => navigate(`/system-admin/families/${x.id}`)}
                columns={[
                  { key: "name", label: "Family" },
                  { key: "id", label: "Id" },
                  { key: "status", label: "Status", render: (x) => <StatusTag status={x.status} /> },
                  { key: "members", label: "Members" },
                  { key: "admins", label: "Admins" },
                  { key: "people", label: "People in tree" },
                  { key: "created_at", label: "Created", render: (x) => fmtDateTime(x.created_at) },
                ]} />
              <Pager page={page.page} size={page.size} total={page.total} onPage={(p) => setF({ page: String(p) })} />
            </>
          )}
        </Loaded>
      </Section>
    </div>
  );
}

const memberColumns = [
  { key: "name", label: "Name", render: (m) => <Link to={`/system-admin/users/${m.user_id}`}>{m.name}</Link> },
  { key: "email", label: "Email", className: "break-all", render: (m) => m.email ?? <span className="text-muted">Needs users.view</span> },
  { key: "role", label: "Family role" },
  { key: "status", label: "Status", render: (m) => <StatusTag status={m.status} /> },
  { key: "joined", label: "Joined", render: (m) => fmtDateTime(m.joined) },
  { key: "last_login", label: "Last sign-in", render: (m) => ago(m.last_login) },
];

export function FamilyDetail() {
  const { familyId } = useParams();
  const { me } = useSession();
  const { open } = useModal();
  const toast = useToast();
  const result = useLoad(() => sysadminApi.family(familyId), [familyId]);
  const manage = can(me, "families.manage");
  const act = (fn, done) => async (...args) => {
    const f = await fn(familyId, ...args);
    result.setData(f);
    toast(done, { sub: f.name, icon: "check_circle" });
  };
  return (
    <Loaded result={result} label="Loading the family…">
      {(f) => (
        <div className="grid gap-5">
          <PageHeader icon="family_restroom" eyebrow={<Link to="/system-admin/families">Families</Link>} title={f.name}
            description={`Family ${f.id} · created ${fmtDateTime(f.created_at)}`}
            actions={manage && (f.status === "suspended" ? (
              <Button variant="primary" icon="lock_open" onClick={() => open(<ConfirmAction title={`Reactivate ${f.name}?`} confirmLabel="Reactivate"
                message="Everyone in the family can sign in again." onConfirm={act(sysadminApi.reactivateFamily, "Family reactivated")} />)}>Reactivate</Button>
            ) : (
              <Button variant="danger" icon="block" onClick={() => open(<ReasonDialog title={`Suspend ${f.name}?`} confirmLabel="Suspend family"
                message="Nobody in this family can sign in until it is reactivated, and everyone is signed out now. Members, roles and content stay exactly as they are."
                onConfirm={act(sysadminApi.suspendFamily, "Family suspended")} />)}>Suspend family</Button>
            ))}>
            <div className="mt-3"><StatusTag status={f.status} /></div>
          </PageHeader>
          {f.suspension && (
            <Section title="Suspension" icon="block">
              <Facts items={[["Since", fmtDateTime(f.suspension.at)], ["By", f.suspension.by], ["Reason", f.suspension.reason]]} />
            </Section>
          )}
          <Section title="Size" icon="inventory_2">
            <p className="text-small text-muted">How much the family keeps. What it is stays private to the family.</p>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
              {Object.entries(f.counts).map(([k, v]) => <StatTile key={k} label={COUNT_LABELS[k] || k} value={v} />)}
            </div>
          </Section>
          <Section title="Family administrators" icon="admin_panel_settings">
            <DataTable caption="Family administrators" rows={f.admins} rowKey="user_id" empty="This family has no Admin." columns={memberColumns} />
          </Section>
          <Section title="Members" icon="group">
            <DataTable caption="Members" rows={f.members} rowKey="user_id" empty="No accounts." columns={memberColumns} />
          </Section>
          <Section title="Administrative history" icon="history">
            <DataTable caption="Administrative history" rows={f.activity} empty="No administrative actions on this family yet." columns={[
              { key: "at", label: "When", render: (e) => fmtDateTime(e.at) },
              { key: "action", label: "What", render: (e) => actionLabel(e.action) },
              { key: "actor_name", label: "By" },
              { key: "details", label: "Reason", render: (e) => e.details?.reason || "—" },
            ]} />
          </Section>
        </div>
      )}
    </Loaded>
  );
}
