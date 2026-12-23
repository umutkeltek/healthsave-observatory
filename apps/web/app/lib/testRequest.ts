// Test helper: run code the way Next runs a request, so cookies() and
// headers() return the given cookie and headers. Needs the preload in
// bunfig.toml. Imported by tests only.
import { workAsyncStorage } from "next/dist/server/app-render/work-async-storage.external";
import { workUnitAsyncStorage } from "next/dist/server/app-render/work-unit-async-storage.external";
import { RequestCookies, ResponseCookies } from "next/dist/server/web/spec-extension/cookies";

export function inRequest<T>(cookie: string, fn: () => Promise<T>, headers: Record<string, string> = {}): Promise<T> {
  const requestHeaders = new Headers({ ...headers, cookie });
  const unit = { type: "request", phase: "render", cookies: new RequestCookies(requestHeaders), headers: requestHeaders };
  return workAsyncStorage.run({ route: "/test" } as never, () => workUnitAsyncStorage.run(unit as never, fn));
}

// The same for a server action, which may set cookies and refresh pages.
// Returns the cookies it set and the paths it refreshed.
export async function inAction(
  cookie: string,
  fn: () => Promise<unknown>,
): Promise<{ set: Record<string, string>; refreshed: string[] }> {
  const headers = new Headers({ cookie });
  const work = { route: "/test", incrementalCache: {}, pendingRevalidatedTags: [] as { tag: string }[] };
  const sent = new RequestCookies(headers);
  const jar = new ResponseCookies(new Headers());
  for (const { name, value } of sent.getAll()) jar.set(name, value);
  const unit = { type: "request", phase: "action", cookies: sent, userspaceMutableCookies: jar, headers };
  await workAsyncStorage.run(work as never, () => workUnitAsyncStorage.run(unit as never, fn));
  return {
    set: Object.fromEntries(
      jar.getAll().filter(({ name, value }) => sent.get(name)?.value !== value).map(({ name, value }) => [name, value]),
    ),
    refreshed: work.pendingRevalidatedTags.map(({ tag }) => tag.replace("_N_T_", "")),
  };
}
