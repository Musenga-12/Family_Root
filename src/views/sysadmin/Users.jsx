/* User accounts across every family: search, filters, paging, and one account's details with the actions an
   administrator with users.manage may take. */
import { Link, useNavigate, useParams } from "react-router-dom";
import { useModal } from "../../components/modalContext";
import { useToast } from "../../components/toastContext";
import { Button, Field, Input, PageHeader, Select, Tag } from "../../components/ui";
import { can } from "../../lib/platform";
import { useSession } from "../../lib/session";
import { sysadminApi } from "../../lib/sysadminApi";
import { actionLabel, ago, fmtDateTime, useLoad, useQueryState } from "./lib";
import { ConfirmAction, DataTable, Facts, FilterBar, Loaded, Pager, ReasonDialog, Section, StatusTag } from "./parts";

const DEFAULTS = { q: "", status: "", joined_from: "", joined_to: "", sort: "newest", page: "1" };

export function Users() {
  const [f, setF] = useQueryState(DEFAULTS);
  const navigate = useNavigate();
  const result = useLoad(() => sysadminApi.users({ ...f, size: 25 }), [f.q, f.status, f.joined_from, f.joined_to, f.sort, f.page]);
  const apply = (form) => setF(Object.fromEntries(["q", "status", "joined_from", "joined_to", "sort"].map((k) => [k, form.get(k)])));
  return (
    <div className="grid gap-5">
      <PageHeader icon="group" eyebrow="System Administration" title="Users"
        description="Every account on the platform, with its family and role there. Search by name, email or account number." />
      {/* key: the form starts again from the address when it changes (e.g. the search box in the top bar). */}
      <FilterBar key={JSON.stringify(f)} onSubmit={apply} onReset={() => setF({ q: "", status: "", joined_from: "", joined_to: "", sort: "newest" })}>
        <Field id="u-q" label="Search" className="min-w-55 flex-1">
          <Input id="u-q" name="q" type="search" defaultValue={f.q} placeholder="Name, email or id" />
        </Field>
        <Field id="u-status" label="Status">
          <Select id="u-status" name="status" defaultValue={f.status}>
            <option value="">Any</option>
            <option value="active">Active</option>
            <option value="suspended">Suspended</option>
            <option value="deactivated">Deactivated</option>
            <option value="removed">Removed by family</option>
            <option value="closed">Closed</option>
          </Select>
        </Field>
        <Field id="u-from" label="Registered from"><Input id="u-from" name="joined_from" type="date" defaultValue={f.joined_from} /></Field>
        <Field id="u-to" label="to"><Input id="u-to" name="joined_to" type="date" defaultValue={f.joined_to} /></Field>
        <Field id="u-sort" label="Sort">
          <Select id="u-sort" name="sort" defaultValue={f.sort}>
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
            <option value="name">Name</option>
            <option value="last_login">Last sign-in</option>
          </Select>
        </Field>
      </FilterBar>
      <Section>
        <Loaded result={result} label="Loading accounts…">
          {(page) => (
            <>
              <DataTable caption="User accounts" rows={page.items} empty="No accounts match these filters." onRow={(u) => navigate(`/system-admin/users/${u.id}`)}
                columns={[
                  { key: "name", label: "Name" },
                  { key: "email", label: "Email", className: "break-all" },
                  { key: "family_name", label: "Family", render: (u) => <Link to={`/system-admin/families/${u.family_id}`}>{u.family_name}</Link> },
                  { key: "family_role", label: "Family role" },
                  { key: "status", label: "Status", render: (u) => <span className="flex flex-wrap gap-1"><StatusTag status={u.status} />{u.platform_role && <StatusTag status={u.platform_role} />}</span> },
                  { key: "created_at", label: "Registered", render: (u) => fmtDateTime(u.created_at) },
                  { key: "last_login", label: "Last sign-in", render: (u) => ago(u.last_login) },
                ]} />
              <Pager page={page.page} size={page.size} total={page.total} onPage={(p) => setF({ page: String(p) })} />
            </>
          )}
        </Loaded>
      </Section>
    </div>
  );
}

export function UserDetail() {
  const { userId } = useParams();
  const { me } = useSession();
  const { open } = useModal();
  const toast = useToast();
  const result = useLoad(() => sysadminApi.user(userId), [userId]);
  const manage = can(me, "users.manage");

  const act = (fn, done) => async (...args) => {
    const u = await fn(userId, ...args);
    result.setData(u);
    toast(done, { sub: u.name, icon: "check_circle" });
  };
  const suspend = (u) => open(<ReasonDialog title={`Suspend ${u.name}?`} confirmLabel="Suspend account"
    message="They are signed out everywhere at once and can't sign in until the account is reactivated. Nothing they hold is changed or deleted."
    onConfirm={act(sysadminApi.suspendUser, "Account suspended")} />);
  const deactivate = (u) => open(<ReasonDialog title={`Deactivate ${u.name}?`} confirmLabel="Deactivate account"
    message="The account is suspended now and closes in 30 days (profile, messages and settings are removed then; the family keeps its tree, memories and stories). Reactivating before then undoes it completely."
    onConfirm={act(sysadminApi.deactivateUser, "Account deactivated")} />);
  const reactivate = (u) => open(<ConfirmAction title={`Reactivate ${u.name}?`} confirmLabel="Reactivate"
    message={u.status === "deactivated" ? "They can sign in again, and the scheduled closure is cancelled." : "They can sign in again."}
    onConfirm={act(sysadminApi.reactivateUser, "Account reactivated")} />);

  return (
    <Loaded result={result} label="Loading the account…">
      {(u) => {
        const protectedAccount = u.platform_status && u.platform_status !== "revoked";
        const self = u.id === me.id;
        const canAct = manage && !protectedAccount && !self && u.status !== "closed";
        return (
          <div className="grid gap-5">
            <PageHeader icon="person" eyebrow={<Link to="/system-admin/users">Users</Link>} title={u.name} description={u.email}
              actions={canAct && (u.status === "suspended" || u.status === "deactivated" ? (
                <Button variant="primary" icon="lock_open" onClick={() => reactivate(u)}>Reactivate</Button>
              ) : (
                <>
                  <Button variant="danger" icon="block" onClick={() => suspend(u)}>Suspend</Button>
                  <Button icon="person_off" onClick={() => deactivate(u)}>Deactivate</Button>
                </>
              ))}>
              <div className="mt-3 flex flex-wrap gap-1.5">
                <StatusTag status={u.status} />
                {u.platform_role && <StatusTag status={u.platform_role} />}
                <Tag tone={u.email_verified ? "mint" : "outline"} icon={u.email_verified ? "verified" : "mail"}>{u.email_verified ? "Email confirmed" : "Email not confirmed"}</Tag>
              </div>
              {manage && protectedAccount && <p className="mt-2 text-small text-muted">This account is a System Administrator. Its administrator access is managed on the Administrators page.</p>}
            </PageHeader>
            <div className="grid gap-5 lg:grid-cols-2">
              <Section title="Account" icon="badge">
                <Facts items={[
                  ["Account number", u.id],
                  ["Registered", fmtDateTime(u.created_at)],
                  ["Last sign-in", u.last_login ? `${fmtDateTime(u.last_login)} (${ago(u.last_login)})` : "Never"],
                  ["Linked to a person in the tree", u.linked_to_tree ? "Yes" : "No"],
                  u.closure_due && ["Closes on", fmtDateTime(u.closure_due)],
                ]} />
              </Section>
              <Section title="Family membership" icon="family_restroom">
                {u.family ? (
                  <Facts items={[
                    ["Family", <Link key="f" to={`/system-admin/families/${u.family.id}`}>{u.family.name}</Link>],
                    ["Role in the family", u.family_role],
                    ["Family status", <StatusTag key="s" status={u.family.status} />],
                  ]} />
                ) : <p className="text-muted">No family.</p>}
              </Section>
              {u.suspension && (
                <Section title="Suspension" icon="block" className="lg:col-span-2">
                  <Facts items={[["Since", fmtDateTime(u.suspension.at)], ["By", u.suspension.by], ["Reason", u.suspension.reason]]} />
                </Section>
              )}
            </div>
            <Section title="Account history" icon="history">
              <DataTable caption="Account history" rows={u.activity} empty="Nothing recorded yet." columns={[
                { key: "at", label: "When", render: (e) => fmtDateTime(e.at) },
                { key: "action", label: "What", render: (e) => actionLabel(e.action) },
                { key: "result", label: "Result", render: (e) => <StatusTag status={e.result} /> },
                { key: "actor_name", label: "By", render: (e) => e.actor_name || "—" },
                { key: "ip", label: "Address" },
              ]} />
            </Section>
          </div>
        );
      }}
    </Loaded>
  );
}
