/* Opened from a "confirm your email" link (#/verify-email?token=…). Holding the link is the proof, so it works
   signed in or not. */
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import PublicLayout from "../components/PublicLayout";
import { Button, Card, Icon } from "../components/ui";
import { useT } from "../lib/i18n";
import { useSession } from "../lib/session";
import { platformApi } from "../lib/sysadminApi";

export default function VerifyEmail() {
  const t = useT();
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const { status, retry } = useSession();
  const [state, setState] = useState(token ? "checking" : "missing");
  const [error, setError] = useState("");
  const sent = useRef(false);  // once, even when React runs effects twice in development

  useEffect(() => {
    if (!token || sent.current) return;
    sent.current = true;
    platformApi.verifyEmail(token).then(
      () => { setState("done"); if (status === "signedIn") retry(); },
      (e) => { setError(e.message); setState("failed"); },
    );
  }, [token, status, retry]);

  return (
    <PublicLayout title={t("verify.title")}>
      <div className="mx-auto grid w-full max-w-140 px-4 py-12 sm:px-7">
        <Card className="grid justify-items-center gap-3 text-center">
          <Icon name={state === "done" ? "mark_email_read" : state === "checking" ? "hourglass_top" : "error"} className="text-[44px]! text-sec-ink" />
          <h1 className="text-[1.6rem]!">{state === "done" ? t("verify.done") : state === "checking" ? t("verify.title") : t("verify.failed")}</h1>
          <p role={state === "checking" ? "status" : "alert"} className="text-muted">
            {state === "checking" ? t("verify.checking") : state === "done" ? t("verify.doneSub") : state === "missing" ? t("verify.missing") : error}
          </p>
          {state === "done" && <Button variant="primary" to={status === "signedIn" ? "/overview" : "/login"}>{t("verify.continue")}</Button>}
        </Card>
      </div>
    </PublicLayout>
  );
}
