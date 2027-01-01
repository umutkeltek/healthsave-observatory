import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { NextRequest } from "next/server";
import { renderToStaticMarkup } from "react-dom/server";

import { proxy } from "../../proxy";
import { POST } from "../auth/choose-password/route";
import { POST as signIn } from "../auth/login/route";
import { inRequest } from "../lib/testRequest";
import { BARE_LAYOUT_HEADER } from "../lib/webAuth";
import { resetWebAuthStoreForTests, resolveWebAuth, storeWebPassword, verifyWebPassword } from "../lib/webAuthStore.server";
import { hasWebSession } from "../lib/webSession.server";
import { GET as pairPage } from "../settings/pair/route";
import ChoosePasswordPage from "./page";

const NAMES = ["WEB_AUTH_FILE", "WEB_PASSWORD", "WEB_FIRST_VISIT_PASSWORD", "API_KEY", "API_BASE", "API_HOST_PORT"] as const;
const saved = Object.fromEntries(NAMES.map((name) => [name, process.env[name]]));
const KEY = "made-up-key-that-must-not-show";
let dir = "";

beforeEach(async () => {
  dir = mkdtempSync(join(tmpdir(), "hs-first-visit-"));
  process.env.WEB_AUTH_FILE = join(dir, "data", "web-auth.json");
  process.env.WEB_FIRST_VISIT_PASSWORD = "true";
  process.env.API_KEY = KEY;
  process.env.API_BASE = "http://api:8000";
  process.env.API_HOST_PORT = "8000";
  delete process.env.WEB_PASSWORD;
  await resetWebAuthStoreForTests();
});

afterEach(async () => {
  await resetWebAuthStoreForTests();
  rmSync(dir, { recursive: true, force: true });
  for (const name of NAMES) {
    if (saved[name] === undefined) delete process.env[name];
    else process.env[name] = saved[name];
  }
});

const visit = (path: string, init: { method?: string; headers?: Record<string, string> } = {}) =>
  proxy(new NextRequest(new URL(path, "http://box:4173"), init));

function choose(password: string, repeat = password, headers: Record<string, string> = { "sec-fetch-site": "same-origin" }) {
  const body = new FormData();
  body.set("password", password);
  body.set("confirm", repeat);
  return POST(new Request("http://box:4173/auth/choose-password", { method: "POST", body, headers }));
}

const cookieOf = (response: Response) => (response.headers.get("set-cookie") ?? "").split(";")[0];
const rendered = (error?: string) =>
  inRequest("", async () => renderToStaticMarkup(await ChoosePasswordPage({ searchParams: Promise.resolve({ error }) })));

describe("before a password is chosen", () => {
  test("every page leads to the first-visit page", async () => {
    for (const path of ["/", "/sleep?range=7d", "/settings", "/settings/pair", "/login", "/favicon.ico", "/no-such-page"]) {
      const response = await visit(path);
      expect(response.status).toBe(307);
      expect(response.headers.get("location")).toBe("http://box:4173/choose-password");
    }
  });

  test("data routes, actions and other form targets answer 401", async () => {
    for (const path of ["/api/export?metric=hr", "/api/v2/meta", "/api/genetics/report"]) {
      expect((await visit(path)).status).toBe(401);
    }
    for (const path of ["/auth/login", "/auth/logout", "/api/lab-imports", "/settings"]) {
      expect((await visit(path, { method: "POST" })).status).toBe(401);
    }
    const action = await visit("/choose-password", { method: "POST", headers: { "next-action": "abc" } });
    expect(action.status).toBe(401);
    expect(action.headers.get("content-type")).toContain("text/plain");
  });

  test("only the page itself, its form, the health check and the icon are open", async () => {
    const page = await visit("/choose-password");
    expect(page.headers.get("x-middleware-next")).toBe("1");
    expect(page.headers.get(`x-middleware-request-${BARE_LAYOUT_HEADER}`)).toBe("1");
    expect((await visit("/auth/choose-password", { method: "POST" })).headers.get("x-middleware-next")).toBe("1");
    expect((await visit("/api/health")).headers.get("x-middleware-next")).toBe("1");
    expect((await visit("/icon.svg")).headers.get("x-middleware-next")).toBe("1");
  });

  test("nobody counts as signed in, and the scan-code page keeps the key", async () => {
    expect(await inRequest("", hasWebSession)).toBe(false);
    const page = await pairPage(new NextRequest("http://box:4173/settings/pair", { headers: { host: "box:4173" } }));
    expect(page.status).toBe(403);
    expect(await page.text()).not.toContain(KEY);
  });

  test("the page asks twice and says what is wrong in words", async () => {
    const page = await rendered();
    expect(page).toContain("Choose a password for this server");
    expect(page.match(/type="password"/g)).toHaveLength(2);
    expect(page).toContain('action="/auth/choose-password"');
    expect(page).not.toContain(KEY);
    expect(page).not.toContain('role="alert"');
    expect(await rendered("short")).toContain("Use at least 10 characters.");
    expect(await rendered("spaces")).toContain("Remove the spaces at the start or end.");
    expect(await rendered("match")).toContain("The two passwords do not match.");
    expect(await rendered("save")).toContain("Could not save the password.");
    expect(await rendered("<script>")).not.toContain('role="alert"');
  });
});

describe("choosing the password", () => {
  test("signs the browser in and leads to the scan code, which holds the address the browser used", async () => {
    const response = await choose("a long password");
    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe("/settings/pair?first=1");
    const cookie = cookieOf(response);
    expect(await inRequest(cookie, hasWebSession)).toBe(true);
    expect((await visit("/sleep", { headers: { cookie } })).headers.get("x-middleware-next")).toBe("1");

    const page = await pairPage(
      new NextRequest("http://web:4173/settings/pair?first=1", { headers: { host: "192.0.2.10:4173", cookie } }),
    );
    const body = await page.text();
    expect(page.status).toBe(200);
    expect(body).toContain("http%3A%2F%2F192.0.2.10%3A8000");
    expect(body).toContain('<p class="quiet">http://192.0.2.10:8000</p>');
    expect(body).not.toMatch(/(?:api|web)(?:%3A|:)\d{4}/);
    expect(body).toContain("Your password is saved.");
    expect(body).toContain('href="/"');
  });

  test("a password that breaks a rule goes back to the page and saves nothing", async () => {
    for (const [password, repeat, error] of [
      ["short", "short", "short"],
      [" starts with a space", " starts with a space", "spaces"],
      ["a long password", "another password", "match"],
      ["", "", "short"],
    ]) {
      const response = await choose(password, repeat);
      expect(response.status).toBe(303);
      expect(response.headers.get("location")).toBe(`/choose-password?error=${error}`);
      expect(response.headers.get("set-cookie")).toBeNull();
    }
    expect((await resolveWebAuth()).mode).toBe("choose");
  });

  test("a page on another site cannot choose it", async () => {
    expect((await choose("a long password", undefined, { "sec-fetch-site": "cross-site" })).status).toBe(403);
    expect((await choose("a long password", undefined, { origin: "http://evil.example", host: "box:4173" })).status).toBe(403);
    expect((await resolveWebAuth()).mode).toBe("choose");
  });

  test("of many browsers at once exactly one wins, and only its password works", async () => {
    const passwords = Array.from({ length: 8 }, (_, n) => `password number ${n}`);
    const answers = await Promise.all(passwords.map((password) => choose(password)));
    const winners = passwords.filter((_, n) => answers[n].headers.get("location") === "/settings/pair?first=1");
    expect(winners).toHaveLength(1);
    for (const [n, password] of passwords.entries()) {
      const won = password === winners[0];
      expect(await verifyWebPassword(password)).toBe(won);
      expect(Boolean(answers[n].headers.get("set-cookie"))).toBe(won);
      if (!won) expect(answers[n].headers.get("location")).toBe("/login");
    }
    expect(readdirSync(join(dir, "data"))).toEqual(["web-auth.json"]);
  });

  test("a second visitor cannot choose again", async () => {
    await choose("the owner's password");
    const file = readFileSync(process.env.WEB_AUTH_FILE!, "utf8");
    const again = await choose("somebody else's password");
    expect(again.headers.get("location")).toBe("/login");
    expect(again.headers.get("set-cookie")).toBeNull();
    expect(readFileSync(process.env.WEB_AUTH_FILE!, "utf8")).toBe(file);
    expect((await visit("/choose-password")).headers.get("location")).toBe("http://box:4173/login?next=%2Fchoose-password");
    expect((await visit("/auth/choose-password", { method: "POST" })).status).toBe(401);
  });

  test("a data folder that cannot be written says so on the page", async () => {
    process.env.WEB_AUTH_FILE = "/proc/no-such-folder/web-auth.json";
    expect((await choose("a long password")).headers.get("location")).toBe("/choose-password?error=save");
  });

  test("deleting the file is the way back in", async () => {
    await choose("a forgotten password");
    rmSync(process.env.WEB_AUTH_FILE!);
    expect((await resolveWebAuth()).mode).toBe("choose");
    expect((await choose("a remembered password")).headers.get("location")).toBe("/settings/pair?first=1");
    expect(await verifyWebPassword("a remembered password")).toBe(true);
  });
});

describe("servers that are not asked to do this keep what they had", () => {
  test("an older server without a password stays open, exactly as before", async () => {
    for (const value of [undefined, "", "false", "0"]) {
      if (value === undefined) delete process.env.WEB_FIRST_VISIT_PASSWORD;
      else process.env.WEB_FIRST_VISIT_PASSWORD = value;
      expect(await resolveWebAuth()).toEqual({ source: "none", mode: "off", credential: "" });
      expect((await visit("/sleep")).headers.get("x-middleware-next")).toBe("1");
      expect((await visit("/api/v2/meta")).headers.get("x-middleware-next")).toBe("1");
      expect(await inRequest("", hasWebSession)).toBe(true);
      const refused = await choose("a long password");
      expect(refused.status).toBe(404);
      expect(existsSync(process.env.WEB_AUTH_FILE!)).toBe(false);
      expect(rendered()).rejects.toThrow("NEXT_HTTP_ERROR_FALLBACK;404");
    }
  });

  test("a password from the installation is used; the first visit asks for it", async () => {
    process.env.WEB_PASSWORD = "from-the-installation";
    expect((await resolveWebAuth()).source).toBe("env");
    expect((await visit("/")).headers.get("location")).toBe("http://box:4173/login");
    expect((await choose("a long password")).headers.get("location")).toBe("/login");
    expect(existsSync(process.env.WEB_AUTH_FILE!)).toBe(false);
  });

  test("a sign-in without a chosen password never works", async () => {
    const body = new FormData();
    body.set("password", "");
    const response = await signIn(
      new Request("http://box:4173/auth/login", { method: "POST", body, headers: { "sec-fetch-site": "same-origin" } }),
    );
    expect(response.headers.get("set-cookie")).toBeNull();
  });

  test("a password saved in Settings earlier is not asked for again", async () => {
    await storeWebPassword("chosen in settings");
    expect((await resolveWebAuth()).mode).toBe("password");
    expect((await visit("/")).headers.get("location")).toBe("http://box:4173/login");
  });
});
