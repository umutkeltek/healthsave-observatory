import { expect, test } from "bun:test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { NextRequest } from "next/server";

import { createSessionToken, sessionCredential } from "../../lib/webAuth";
import { GET } from "./route";

async function pairPage(host: string, signedIn = true) {
  const original = { ...process.env };
  try {
    Object.assign(process.env, {
      WEB_AUTH_FILE: "/nonexistent/pair-route-test.json", WEB_PASSWORD: "local-test-password",
      API_KEY: "test-key", API_HOST_PORT: "8000", API_BASE: "http://api:8000",
    });
    const cookie = signedIn ? "hs_session=" + (await createSessionToken(sessionCredential())) : "";
    const response = await GET(new NextRequest("http://server.example/settings/pair", { headers: { host, cookie } }));
    return { response, body: await response.text() };
  } finally {
    for (const key of ["WEB_AUTH_FILE", "WEB_PASSWORD", "API_KEY", "API_HOST_PORT", "API_BASE"]) {
      if (original[key] === undefined) delete process.env[key];
      else process.env[key] = original[key];
    }
  }
}

test("the pair page's own style is the only one its headers allow", async () => {
  for (const signedIn of [true, false]) {
    const { response, body } = await pairPage("nas.example.com:4173", signedIn);
    const style = body.match(/<style>([^]*?)<\/style>/)?.[1] ?? "";
    const policy = response.headers.get("content-security-policy") ?? "";
    expect(style).toContain("max-width");
    expect(policy).toContain(`style-src 'sha256-${createHash("sha256").update(style).digest("base64")}'`);
    expect(policy).toContain("default-src 'none'");
    expect(policy).not.toContain("unsafe-inline");
    expect(body).not.toContain("style=");
  }
});

test("an address only the server itself can reach gives the way out, not a dead code", async () => {
  for (const host of ["localhost:4173", "127.0.0.1:4173", "[::1]:4173", "LOCALHOST"]) {
    const { body } = await pairPage(host);
    expect(body).not.toContain("healthsave://");
    expect(body).not.toContain("data:image/png");
    expect(body).toContain("healthsave lan on");
    expect(body).toContain("healthsave pair");
  }
  expect((await pairPage("192.0.2.10:4173")).body).toContain("data:image/png;base64,");
});

test("only a password session gets the CLI pairing payload", async () => {
  const original = { ...process.env };
  try {
    Object.assign(process.env, {
      WEB_AUTH_FILE: "/nonexistent/pair-route-test.json", WEB_PASSWORD: "", API_KEY: "test&pair=example",
      API_HOST_PORT: "30660", API_BASE: "http://api:8000",
    });
    const request = (cookie = "") => new NextRequest("http://nas.example.com/settings/pair", {
      headers: { host: "nas.example.com:30659", cookie },
    });
    for (const password of ["", "local-test-password"]) {
      process.env.WEB_PASSWORD = password;
      const response = await GET(request());
      expect(response.status).toBe(403);
      const refused = await response.text();
      expect(refused).not.toContain("healthsave://");
      expect(refused).toContain('href="/settings"');
      expect(refused).toContain("healthsave pair");
    }
    const token = await createSessionToken(sessionCredential());
    const response = await GET(request("hs_session=" + token));
    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toContain("no-store");
    const body = await response.text();
    const cli = execFileSync("bash", ["-c", 'source ../../setup.sh; build_pairing_url "http://nas.example.com:30660" "$API_KEY"'], {
      env: { ...process.env, HEALTHSAVE_SETUP_TEST: "1" }, encoding: "utf8",
    });
    expect(body.replaceAll("&amp;", "&")).toContain(cli);
    expect(body).toContain("data:image/png;base64,");
  } finally {
    for (const key of ["WEB_AUTH_FILE", "WEB_PASSWORD", "API_KEY", "API_HOST_PORT", "API_BASE"]) {
      if (original[key] === undefined) delete process.env[key];
      else process.env[key] = original[key];
    }
  }
});

test("opened over our Tailscale container, the code holds the API's https address", async () => {
  const code = async (host: string) => (await pairPage(host)).body.match(/healthsave:\/\/pair\?url=([^&"]*)/)?.[1] ?? "";
  for (const host of ["healthsave-observatory.tail1234.ts.net", "healthsave-observatory-1.tail1234.ts.net"]) {
    expect(decodeURIComponent(await code(host))).toBe(`https://${host}:8443`);
    const { body } = await pairPage(host);
    expect(body).not.toContain("Android phone?");
    expect(body).toContain("Scan with the camera of an iPhone or an Android phone");
  }
  for (const host of ["nas.tail1234.ts.net:4173", "healthsave-observatory.example.com"]) {
    expect(decodeURIComponent(await code(host))).toBe(`http://${host.split(":")[0]}:8000`);
    const { body } = await pairPage(host);
    expect(body.indexOf("Android phone?")).toBeGreaterThan(-1);
    expect(body.indexOf("Android phone?")).toBeLessThan(body.indexOf("<img"));
    expect(body).not.toContain("camera of an iPhone or an Android phone");
  }
});

test("the pair page speaks to both phones and gives each app's own free offer", async () => {
  for (const host of ["healthsave-observatory.tail1234.ts.net", "nas.example.com:4173"]) {
    const { body } = await pairPage(host);
    expect(body).toContain("<h1>Pair a phone</h1>");
    expect(body).toContain("Open HealthSave on this phone");
    expect(body).toMatch(/<b>iPhone<\/b> Without Pro, you can send the last 7 days for free\./);
    expect(body).toMatch(/<b>Android<\/b> Setup and the connection test are free\. Sending to a server needs Pro/);
  }
  expect((await pairPage("nas.example.com:4173", false)).body).toContain("sign in to pair a phone");
});
