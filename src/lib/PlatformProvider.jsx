/* Loads the platform's public status once (and again every few minutes and when the tab comes back), and the live
   announcements for whoever is signed in. Nothing is stored on the device. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { connected } from "./api";
import { PlatformContext } from "./platform";
import { useSession } from "./session";
import { platformApi } from "./sysadminApi";

const EVERY = 5 * 60 * 1000;
const NONE = [];

export function PlatformProvider({ children }) {
  const { status: session } = useSession();
  const [status, setStatus] = useState(null);
  const [announcements, setAnnouncements] = useState([]);
  const signedIn = session === "signedIn";

  const refresh = useCallback(() => {
    if (!connected) return;
    // Either answer failing just leaves what was shown before: these are extras, never in the way of the archive.
    platformApi.status().then(setStatus, () => {});
    if (signedIn) platformApi.announcements().then(setAnnouncements, () => {});
  }, [signedIn]);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, EVERY);
    const onVisible = () => { if (document.visibilityState === "visible") refresh(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { clearInterval(id); document.removeEventListener("visibilitychange", onVisible); };
  }, [refresh]);

  // Signed out, nothing is shown, whatever was loaded for the previous account.
  const shown = signedIn ? announcements : NONE;
  const value = useMemo(() => ({ status, announcements: shown, refresh }), [status, shown, refresh]);
  return <PlatformContext.Provider value={value}>{children}</PlatformContext.Provider>;
}
