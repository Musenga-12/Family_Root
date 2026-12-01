/* Opened from an administrator invitation (#/system-admin/accept?token=…). Signed out: log in, or create an ordinary
   account, with the invited address. Signed in with it: confirm the address if needed, then accept. Every check is
   the server's; this page only explains each step. */
import { useCallback, useEffect, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import PublicLayout from "../../components/PublicLayout";
import { Button, Card, Icon, IconBox, Tag } from "../../components/ui";
import { useT } from "../../lib/i18n";
import { useSession } from "../../lib/session";
import { platformApi } from "../../lib/sysadminApi";
import { PERMISSION_LABELS, fmtDateTime } from "./lib";

export default function AcceptInvitation() {
  const t = useT();
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const navigate = useNavigate();
  const location = useLocation();
  const { status, me, signOut, retry } = useSession();
  const [info, setInfo] = useState(null);
  const [error, setError] = useState(token ? "" : t("verify.missing"));
  const [state, setState] = useState({ busy: false, sent: false, done: false, error: "" });

  useEffect(() => {
    if (!token) return;
    platformApi.invitation(token).then(setInfo, (e) => setError(e.message));
  }, [token]);

  const here = location.pathname + location.search;
  const run = useCallback(async (fn, after) => {
    setState((s) => ({ ...s, busy: true, error: "" }));
    try { await fn(); setState((s) => ({ ...s, busy: false, ...after })); } catch (e) { setState((s) => ({ ...s, busy: false, error: e.message })); }
  }, []);

  let body;
  if (error) body = <p role="alert" className="text-rose">{error}</p>;
  else if (!info || status === "loading") body = <p role="status" className="text-muted">{t("accept.loading")}</p>;
  else if (info.status !== "pending" && !state.done) body = <p role="alert">{t(`accept.status.${info.status}`)}</p>;
  else {
    const perms = (
      <div>
        <p className="font-semibold">{t("accept.perms")}</p>
        <ul className="mt-1.5 flex list-none flex-wrap gap-1.5 p-0">{info.permissions.map((p) => <li key={p}><Tag tone="sec">{PERMISSION_LABELS[p] || p}</Tag></li>)}</ul>
        <p className="mt-2 text-small text-muted">{t("accept.expires", { date: fmtDateTime(info.expires_at) })}</p>
      </div>
    );
    let step;
    if (state.done) {
      step = (
        <div className="grid gap-3" role="status">
          <p className="flex items-center gap-2 font-semibold"><Icon name="verified" className="text-success" /> {t("accept.done")}</p>
          <Button variant="primary" icon="shield_person" onClick={() => navigate("/system-admin")}>{t("accept.open")}</Button>
        </div>
      );
    } else if (status !== "signedIn") {
      step = (
        <div className="grid gap-3">
          <p className="text-small text-muted">{t("accept.signedOut")}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" icon="login" onClick={() => navigate("/login", { state: { from: here } })}>{t("accept.signin", { email: info.email })}</Button>
            <Button icon="person_add" onClick={() => navigate(`/register?admin_invite=${encodeURIComponent(token)}&email=${encodeURIComponent(info.email)}`, { state: { from: here } })}>
              {t("accept.create", { email: info.email })}
            </Button>
          </div>
        </div>
      );
    } else if (me.email !== info.email) {
      step = (
        <div className="grid gap-3">
          <p role="alert">{t("accept.wrongAccount", { email: me.email, invited: info.email })}</p>
          <Button icon="logout" onClick={() => { signOut(); navigate("/login", { state: { from: here } }); }}>{t("maint.signout")}</Button>
        </div>
      );
    } else if (!me.email_verified) {
      step = (
        <div className="grid gap-3">
          <p>{t("accept.verifyFirst", { email: me.email })}</p>
          {state.sent && <p role="status" className="text-small text-muted">{t("accept.linkSent")}</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" icon="mail" busy={state.busy} onClick={() => run(platformApi.sendVerification, { sent: true })}>{t("accept.sendLink")}</Button>
            {state.sent && <Button icon="refresh" onClick={retry}>{t("accept.recheck")}</Button>}
          </div>
        </div>
      );
    } else {
      step = (
        <Button variant="primary" icon="how_to_reg" busy={state.busy}
          onClick={() => run(async () => { await platformApi.acceptInvitation(token); retry(); }, { done: true })}>{t("accept.accept")}</Button>
      );
    }
    body = (
      <div className="grid gap-4">
        <p>{t("accept.from", { name: info.invited_by || "FamilyRoots", email: info.email })}</p>
        {perms}
        {state.error && <p role="alert" className="text-small text-rose">{state.error}</p>}
        {step}
      </div>
    );
  }

  return (
    <PublicLayout title={t("accept.title")}>
      <div className="mx-auto grid w-full max-w-160 gap-4 px-4 py-10 sm:px-7">
        <Card className="grid gap-4">
          <div className="flex items-center gap-3"><IconBox icon="shield_person" /><h1 className="text-[1.6rem]!">{t("accept.title")}</h1></div>
          {body}
        </Card>
      </div>
    </PublicLayout>
  );
}
