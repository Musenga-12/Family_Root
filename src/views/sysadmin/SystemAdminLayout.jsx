/* The System Administration console's shell: sidebar (only the pages this administrator may open), top bar with
   search, security alerts and the account menu, and a drawer on narrow screens. Separate from the family archive's
   shell: it manages the platform, not one family. */
import { Suspense, useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Menu, MenuDivider, MenuItem, MenuLabel } from "../../components/Menu";
import { Loading } from "../../components/RequireSession";
import { useToast } from "../../components/toastContext";
import { Icon, IconButton, Input, Tag } from "../../components/ui";
import { cx } from "../../lib/format";
import { can, usePlatform } from "../../lib/platform";
import { useSession } from "../../lib/session";
import { sysadminApi } from "../../lib/sysadminApi";
import { SA_NAV, ago } from "./lib";

const allowed = (me) => SA_NAV.filter(([, , , perm]) => !perm || can(me, perm));

function Sidebar({ open, onClose }) {
  const { me } = useSession();
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return;
    ref.current?.querySelector("a")?.focus();
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  return (
    <>
      {open && <div className="fixed inset-0 z-40 bg-scrim/45 md:hidden" onClick={onClose} aria-hidden="true" />}
      <aside ref={ref} id="sa-sidebar" aria-label="System Administration"
        className={cx("fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r border-line bg-surface transition-transform md:sticky md:top-0 md:h-screen md:translate-x-0",
          open ? "translate-x-0 shadow-pop" : "-translate-x-full")}>
        <div className="flex items-center gap-2.5 border-b border-line px-4 py-4">
          <span className="grid size-9 place-items-center rounded-[10px] bg-pine-900 text-mint"><Icon name="shield_person" /></span>
          <span className="min-w-0">
            <strong className="block font-serif">FamilyRoots</strong>
            <span className="text-xsmall text-muted">System Administration</span>
          </span>
          <IconButton icon="close" label="Close navigation" onClick={onClose} className="ml-auto md:hidden" />
        </div>
        <nav className="grid gap-0.5 overflow-y-auto p-2.5">
          {allowed(me).map(([path, label, icon]) => (
            <NavLink key={path} to={`/system-admin${path ? `/${path}` : ""}`} end={!path} onClick={onClose}
              className={({ isActive }) => cx("flex min-h-10 items-center gap-2.5 rounded-[10px] px-3 py-2 text-[.9rem] no-underline",
                isActive ? "bg-sec font-semibold text-sec-on" : "text-ink hover-fill")}>
              <Icon name={icon} size="sm" />{label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto border-t border-line p-2.5">
          <NavLink to="/overview" className="flex min-h-10 items-center gap-2.5 rounded-[10px] px-3 py-2 text-[.9rem] text-ink no-underline hover-fill">
            <Icon name="arrow_back" size="sm" />Back to my family archive
          </NavLink>
        </div>
      </aside>
    </>
  );
}

/** Failed sign-ins and refused requests from the last day, for administrators who may see security. */
function Alerts() {
  const { me } = useSession();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const allowedToSee = can(me, "security.view");
  useEffect(() => {
    if (!allowedToSee) return;
    let live = true;
    const load = () => sysadminApi.security(24).then((d) => live && setData(d), () => {});
    load();
    const id = setInterval(load, 60_000);
    return () => { live = false; clearInterval(id); };
  }, [allowedToSee]);
  if (!allowedToSee) return null;
  const count = data ? data.suspicious.length + data.admin_failed_logins + data.access_denied : 0;
  return (
    <Menu label="Security alerts" trigger={(p) => (
      <IconButton {...p} icon="notifications" label={`Security alerts${count ? `, ${count}` : ""}`}>
        {count > 0 && <span className="absolute -top-0.5 -right-0.5 grid h-5 min-w-5 place-items-center rounded-full bg-rec px-1 text-tag font-bold text-white">{count}</span>}
      </IconButton>
    )}>
      <MenuLabel>Last 24 hours</MenuLabel>
      {!data ? <p className="px-2.5 py-2 text-small text-muted">Loading…</p> : count === 0 ? (
        <p className="px-2.5 py-2 text-small text-muted">Nothing that needs attention.</p>
      ) : (
        <>
          {data.suspicious.slice(0, 5).map((s) => (
            <MenuItem key={`${s.kind}-${s.key}`} icon="warning" onClick={() => navigate("/system-admin/security")}>
              {s.failures} failed sign-ins: {s.label}<span className="block text-xsmall text-muted">last {ago(s.last_at)}</span>
            </MenuItem>
          ))}
          {data.admin_failed_logins > 0 && <MenuItem icon="shield" onClick={() => navigate("/system-admin/security")}>{data.admin_failed_logins} failed administrator sign-ins</MenuItem>}
          {data.access_denied > 0 && <MenuItem icon="lock" onClick={() => navigate("/system-admin/security")}>{data.access_denied} refused requests to System Administration</MenuItem>}
        </>
      )}
      <MenuDivider />
      <MenuItem icon="security" onClick={() => navigate("/system-admin/security")}>Open Security</MenuItem>
    </Menu>
  );
}

function Search() {
  const { me } = useSession();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const target = can(me, "users.view") ? "users" : can(me, "families.view") ? "families" : null;
  if (!target) return null;
  return (
    <form role="search" className="max-w-90 min-w-0 flex-1 max-sm:hidden"
      onSubmit={(e) => { e.preventDefault(); navigate(`/system-admin/${target}?q=${encodeURIComponent(q.trim())}`); }}>
      <label htmlFor="sa-search" className="sr-only">{target === "users" ? "Search users by name, email or id" : "Search families"}</label>
      <div className="relative [&_input]:pl-9">
        <Icon name="search" className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-[18px]! text-muted" />
        <Input id="sa-search" type="search" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder={target === "users" ? "Search users by name, email or id" : "Search families"} />
      </div>
    </form>
  );
}

export default function SystemAdminLayout() {
  const { me, signOut } = useSession();
  const { status: platform } = usePlatform();
  const toast = useToast();
  const navigate = useNavigate();
  const location = useLocation();
  const [menu, setMenu] = useState(false);
  const mainRef = useRef(null);
  // The drawer closes itself when a page is chosen (Sidebar's links); here focus moves to the new page.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true });
    const page = SA_NAV.find(([p]) => location.pathname === `/system-admin${p ? `/${p}` : ""}`);
    document.title = `${page ? page[1] : "System Administration"} – ${platform?.platform_name || "FamilyRoots"} administration`;
  }, [location.pathname, platform?.platform_name]);
  const owner = me.platform.role === "owner";
  return (
    <div data-sec="admin" className="flex min-h-screen bg-bg">
      <a href="#sa-main" onClick={(e) => { e.preventDefault(); mainRef.current?.focus(); }}
        className="absolute top-2 -left-249.75 z-100 rounded-lg bg-pine-900 px-3.5 py-2 text-white focus:left-2">Skip to main content</a>
      <Sidebar open={menu} onClose={() => setMenu(false)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-surface/95 px-4 py-2.5 backdrop-blur sm:px-6">
          <IconButton icon="menu" label="Open navigation" aria-expanded={menu} aria-controls="sa-sidebar" onClick={() => setMenu(true)} className="md:hidden" />
          <Search />
          {platform?.maintenance?.enabled && <Tag tone="gold" icon="construction" className="max-sm:hidden">Maintenance mode on</Tag>}
          <div className="ml-auto flex items-center gap-2">
            <Alerts />
            <Menu label="Your account" trigger={(p) => (
              <button type="button" {...p} aria-label="Your account"
                className="flex cursor-pointer items-center gap-2 rounded-xl border-0 bg-transparent p-1 pr-1.5 text-left text-ink hover-fill">
                <span className="grid size-9 place-items-center rounded-xl bg-pine-900 text-[.8rem] font-bold text-mint" aria-hidden="true">
                  {me.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase()}
                </span>
                <span className="hidden sm:block">
                  <strong className="block text-[.88rem]">{me.name}</strong>
                  <small className="text-xsmall text-sec-ink">{owner ? "Platform owner" : "System Administrator"}</small>
                </span>
                <Icon name="expand_more" size="sm" className="hidden text-muted sm:inline-block" />
              </button>
            )}>
              <MenuLabel>{me.email}</MenuLabel>
              <MenuItem icon="key" onClick={() => navigate("/system-admin/permissions")}>My permissions</MenuItem>
              <MenuItem icon="family_restroom" onClick={() => navigate("/overview")}>My family archive</MenuItem>
              <MenuItem icon="tune" onClick={() => navigate("/settings")}>Account settings</MenuItem>
              <MenuDivider />
              <MenuItem icon="logout" onClick={() => { signOut(); toast("Signed out", { icon: "logout" }); navigate("/"); }}>Sign out</MenuItem>
            </Menu>
          </div>
        </header>
        <main id="sa-main" ref={mainRef} tabIndex={-1} className="w-full max-w-350 min-w-0 flex-1 p-4 pb-16 outline-none sm:px-7 sm:pt-6">
          <Suspense fallback={<Loading />}><Outlet /></Suspense>
        </main>
      </div>
    </div>
  );
}
