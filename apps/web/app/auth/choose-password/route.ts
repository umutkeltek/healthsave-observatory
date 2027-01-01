import { NextResponse } from "next/server";

import {
  createSessionToken,
  isSameOriginPost,
  relativeRedirect,
  requestIsHttps,
  SESSION_COOKIE,
  sessionCookieOptions,
} from "../../lib/webAuth";
import {
  firstVisitChoosesPassword,
  newWebPasswordProblem,
  resolveWebAuth,
  storeFirstWebPassword,
} from "../../lib/webAuthStore.server";

export const dynamic = "force-dynamic";

// The form on /choose-password posts here, once in the life of a server. The
// winner is signed in and sees the scan code for the phone next; everybody after
// that is sent to sign in.
export async function POST(request: Request) {
  if (!firstVisitChoosesPassword()) return NextResponse.json({ detail: "not_found" }, { status: 404 });
  if (!isSameOriginPost(request.headers)) {
    return NextResponse.json({ detail: "cross_site_request" }, { status: 403 });
  }
  const form = await request.formData().catch(() => null);
  const password = String(form?.get("password") ?? "");
  const problem = newWebPasswordProblem(password, String(form?.get("confirm") ?? ""));
  if ((await resolveWebAuth()).mode === "choose" && problem) {
    return new NextResponse(null, relativeRedirect(`/choose-password?error=${problem}`));
  }

  let chosen: boolean;
  try {
    chosen = await storeFirstWebPassword(password);
  } catch (error) {
    console.error("first password not saved:", (error as NodeJS.ErrnoException).code ?? "unknown reason");
    return new NextResponse(null, relativeRedirect("/choose-password?error=save"));
  }
  if (!chosen) return new NextResponse(null, relativeRedirect("/login"));

  const response = new NextResponse(null, relativeRedirect("/settings/pair?first=1"));
  response.cookies.set(
    SESSION_COOKIE,
    await createSessionToken((await resolveWebAuth()).credential),
    sessionCookieOptions(requestIsHttps(new URL(request.url), request.headers.get("x-forwarded-proto"))),
  );
  return response;
}
