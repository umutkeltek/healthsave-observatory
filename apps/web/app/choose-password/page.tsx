import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { SignInSubmit } from "../components/SignInSubmit";
import { getPageText } from "../lib/i18n.server";
import {
  firstVisitChoosesPassword,
  MIN_WEB_PASSWORD_LENGTH,
  resolveWebAuth,
  WEB_PASSWORD_PROBLEMS,
  type WebPasswordProblem,
} from "../lib/webAuthStore.server";

export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: `${tr("Choose a password")} · HealthSave Observatory` };
}

// The first page of a new server, before anybody can sign in. Like /login it is
// drawn without the shell and reads nothing from the server behind it.
export default async function ChoosePasswordPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  if (!firstVisitChoosesPassword()) notFound();
  if ((await resolveWebAuth()).mode !== "choose") redirect("/");
  const [{ error }, tr] = await Promise.all([searchParams, getPageText()]);
  const problem =
    error === "save"
      ? tr("Could not save the password. Check that the web container's data volume is writable.")
      : error && Object.hasOwn(WEB_PASSWORD_PROBLEMS, error)
        ? tr.report(WEB_PASSWORD_PROBLEMS[error as WebPasswordProblem])
        : null;
  return (
    <main className="signin">
      <form className="card" method="post" action="/auth/choose-password">
        <h2>{tr("Choose a password for this server")}</h2>
        <p className="empty">
          {tr("Use a new password just for this dashboard. Sign in only on a home network you trust.")}
        </p>
        {problem ? (
          <p className="signin-error" role="alert">
            {problem}
          </p>
        ) : null}
        <label className="field">
          <span className="field-label">{tr("Password")}</span>
          <input
            className="field-input"
            type="password"
            name="password"
            autoComplete="new-password"
            minLength={MIN_WEB_PASSWORD_LENGTH}
            aria-describedby="password-rule"
            required
            autoFocus
          />
          <span className="field-hint" id="password-rule">
            {tr("At least")} {MIN_WEB_PASSWORD_LENGTH} {tr("characters.")}
          </span>
        </label>
        <label className="field">
          <span className="field-label">{tr("Repeat password")}</span>
          <input className="field-input" type="password" name="confirm" autoComplete="new-password" required />
        </label>
        <p className="signin-help">
          {tr("Next, scan a code with your iPhone. In HealthSave you choose what to send.")}
        </p>
        <SignInSubmit>{tr("Save password")}</SignInSubmit>
      </form>
    </main>
  );
}
