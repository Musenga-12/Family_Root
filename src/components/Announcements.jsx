/* Platform-wide notices from the FamilyRoots administrators, shown above every archive screen. They are not the
   family's own notifications (the bell): different place, different look, and labelled as coming from FamilyRoots. */
import { useState } from "react";
import { useT } from "../lib/i18n";
import { usePlatform } from "../lib/platform";
import { useSession } from "../lib/session";
import { Button, Icon } from "./ui";

const HIDDEN = "fr-hidden-announcements";
const readHidden = () => { try { return JSON.parse(localStorage.getItem(HIDDEN) || "[]"); } catch { return []; } };
const saveHidden = (ids) => { try { localStorage.setItem(HIDDEN, JSON.stringify(ids.slice(-50))); } catch { /* storage blocked */ } };

const KIND_ICON = { general: "campaign", maintenance: "construction", feature: "auto_awesome", security: "shield" };

export function AnnouncementBanner() {
  const { announcements } = usePlatform();
  const t = useT();
  const [hidden, setHidden] = useState(readHidden);
  const shown = announcements.filter((a) => !hidden.includes(a.id));
  if (!shown.length) return null;
  const hide = (id) => { const next = [...hidden, id]; setHidden(next); saveHidden(next); };
  return (
    <section aria-label={t("ann.label")} className="grid gap-2 px-4 pt-3 sm:px-7">
      {shown.map((a) => (
        <div key={a.id} role={a.kind === "security" || a.kind === "maintenance" ? "alert" : "status"}
          className="flex items-start gap-3 rounded-[14px] border border-gold/50 bg-gold-100 p-3.5 text-gold-ink">
          <Icon name={KIND_ICON[a.kind] || "campaign"} className="mt-0.5" />
          <div className="min-w-0 flex-1">
            <p className="text-tag font-semibold tracking-[.08em] uppercase">FamilyRoots · {t(`ann.kind.${a.kind}`)}</p>
            <strong className="block">{a.title}</strong>
            <p className="text-small whitespace-pre-line">{a.body}</p>
          </div>
          <button type="button" aria-label={t("ann.dismiss")} onClick={() => hide(a.id)}
            className="grid size-9 shrink-0 cursor-pointer place-items-center rounded-lg border-0 bg-transparent text-gold-ink hover-fill">
            <Icon name="close" size="sm" />
          </button>
        </div>
      ))}
    </section>
  );
}

/** Shown instead of the archive while maintenance mode is on (System Administrators carry on as usual). */
export function MaintenanceScreen() {
  const { status, refresh } = usePlatform();
  const { signOut } = useSession();
  const t = useT();
  return (
    <main id="main" className="grid min-h-screen place-items-center p-6">
      <div role="alert" className="grid max-w-120 justify-items-center gap-3 text-center">
        <Icon name="construction" className="text-[44px]! text-sec-ink" />
        <h1 className="text-[1.6rem]!">{t("maint.title")}</h1>
        <p className="text-muted">{status?.maintenance?.message}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <Button variant="primary" icon="restart_alt" onClick={refresh}>{t("maint.retry")}</Button>
          <Button variant="soft" icon="logout" onClick={signOut}>{t("maint.signout")}</Button>
        </div>
      </div>
    </main>
  );
}
