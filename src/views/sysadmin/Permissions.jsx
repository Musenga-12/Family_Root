/* What each permission allows, which ones the signed-in administrator holds and, for those who manage administrators,
   who holds what. Permissions are changed on the Administrators page. */
import { Link } from "react-router-dom";
import { Icon, PageHeader, Tag } from "../../components/ui";
import { can } from "../../lib/platform";
import { useSession } from "../../lib/session";
import { sysadminApi } from "../../lib/sysadminApi";
import { PERMISSION_LABELS, useLoad } from "./lib";
import { Loaded, Section } from "./parts";

function Matrix({ catalogue }) {
  const admins = useLoad(() => sysadminApi.admins(false), []);
  return (
    <Section title="Who holds what" icon="table_view" actions={<Link to="/system-admin/administrators" className="text-small">Change on Administrators</Link>}>
      <Loaded result={admins} label="Loading administrators…">
        {(rows) => (
          <div className="overflow-x-auto rounded-[14px] border border-line">
            <table className="w-full min-w-200 border-collapse text-small">
              <caption className="sr-only">Permissions held by each administrator</caption>
              <thead className="bg-surface-2">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left">Administrator</th>
                  {catalogue.map((p) => <th key={p.key} scope="col" className="px-2 py-2 text-center text-xsmall font-semibold">{PERMISSION_LABELS[p.key] || p.key}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((a) => (
                  <tr key={a.user_id} className="border-t border-line">
                    <th scope="row" className="px-3 py-2 text-left font-semibold">
                      {a.name}{a.is_owner && <Tag tone="dark" className="ml-1.5">Owner</Tag>}
                      {a.status !== "active" && <span className="ml-1.5 text-xsmall text-muted">({a.status})</span>}
                    </th>
                    {catalogue.map((p) => {
                      const has = a.is_owner || a.permissions.includes(p.key);
                      return (
                        <td key={p.key} className="px-2 py-2 text-center">
                          {has ? <Icon name="check" size="sm" className="text-success" /> : <span className="text-faint" aria-hidden="true">·</span>}
                          <span className="sr-only">{has ? "Yes" : "No"}</span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Loaded>
    </Section>
  );
}

export default function Permissions() {
  const { me } = useSession();
  const catalogue = useLoad(() => sysadminApi.permissions(), []);
  const owner = me.platform.role === "owner";
  return (
    <div className="grid gap-5">
      <PageHeader icon="key" eyebrow="System Administration" title="Roles and permissions"
        description="Platform permissions are separate from family roles: being a family's Admin gives none of these, and these give no say inside any family." />
      <Loaded result={catalogue} label="Loading permissions…">
        {(list) => (
          <>
            <Section title="Platform roles" icon="workspace_premium">
              <ul className="m-0 grid list-disc gap-1.5 pl-5 text-small">
                <li><strong>Owner</strong>: the person who established the platform. Holds every permission, always; set only by the server's provisioning script, never from this console.</li>
                <li><strong>Administrator</strong>: appointed by invitation, with only the permissions chosen for them. Can't change their own access or the owner's.</li>
                <li><strong>Family roles</strong> (Admin, Custodian, Contributor, Viewer) apply inside one family and are managed by that family.</li>
              </ul>
            </Section>
            <Section title={owner ? "Permissions (you hold all of them)" : "Permissions"} icon="key">
              <ul className="m-0 grid list-none gap-2 p-0">
                {list.map((p) => {
                  const mine = owner || me.platform.permissions.includes(p.key);
                  return (
                    <li key={p.key} className="flex flex-wrap items-start gap-3 rounded-xl bg-surface-2 p-3">
                      <Icon name={mine ? "check_circle" : "radio_button_unchecked"} className={mine ? "text-success" : "text-faint"} />
                      <div className="min-w-0 flex-1">
                        <strong>{PERMISSION_LABELS[p.key] || p.key}</strong> <code className="text-xsmall text-muted">{p.key}</code>
                        <p className="text-small text-muted">{p.description}</p>
                      </div>
                      <span className="flex gap-1.5">
                        {mine && <Tag tone="mint">You have this</Tag>}
                        {p.owner_only && <Tag tone="outline">Only the owner gives it</Tag>}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </Section>
            {can(me, "admins.manage") && <Matrix catalogue={list} />}
          </>
        )}
      </Loaded>
    </div>
  );
}
