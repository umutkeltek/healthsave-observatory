import { expect, test } from "bun:test";
import { execFileSync } from "node:child_process";
import { NextRequest } from "next/server";

import { createSessionToken, sessionCredential } from "../../lib/webAuth";
import { GET } from "./route";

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
