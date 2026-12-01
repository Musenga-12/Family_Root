/* Gates in front of the System Administration console. Kept apart from its layout so the console's code only
   downloads for System Administrators. They hide screens; the server refuses every request on its own anyway. */
import { Suspense, lazy } from "react";
import { Navigate } from "react-router-dom";
import { Loading } from "../../components/RequireSession";
import { Icon } from "../../components/ui";
import { connected } from "../../lib/api";
import { can } from "../../lib/platform";
import { useSession } from "../../lib/session";
import { SA_NAV } from "./lib";

const PublicNotFound = lazy(() => import("../NotFound").then((m) => ({ default: m.PublicNotFound })));

const allowed = (me) => SA_NAV.filter(([, , , perm]) => !perm || can(me, perm));

/** Anyone who isn't a System Administrator gets the ordinary "not found" page: the console isn't advertised. The
 *  server refuses them anyway; this only keeps the screens out of sight. */
export function RequirePlatformAdmin({ children }) {
  const { status, me } = useSession();
  if (!connected || status !== "signedIn" || !me?.platform) return <Suspense fallback={<Loading />}><PublicNotFound /></Suspense>;
  return children;
}

/** One page of the console: shown only with its permission, else a plain explanation. */
export function RequirePermission({ perm, children }) {
  const { me } = useSession();
  if (perm && !can(me, perm)) {
    const first = allowed(me)[0];
    // The Overview is the default page; send someone without it to the first page they can open.
    if (perm === "dashboard.view" && first) return <Navigate to={`/system-admin/${first[0]}`} replace />;
    return (
      <div className="grid justify-items-center gap-2 py-16 text-center">
        <Icon name="lock" className="text-[40px]! text-sec-ink" />
        <h1 className="text-[1.4rem]!">You don't have access to this page</h1>
        <p className="text-muted">It needs the <code>{perm}</code> permission. The platform owner can give it to you.</p>
      </div>
    );
  }
  return children;
}

