import { getPageText } from "../../lib/i18n.server";
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import { NextRequest } from "next/server";
import QRCode from "qrcode";

import { isValidSessionToken, SESSION_COOKIE } from "../../lib/webAuth";
import { resolveWebAuth } from "../../lib/webAuthStore.server";

export const dynamic = "force-dynamic";

const headers = {
  "Cache-Control": "private, no-store",
  "Content-Security-Policy": "default-src 'none'; img-src data:; frame-ancestors 'none'; base-uri 'none'",
  "Referrer-Policy": "no-referrer",
  "Content-Type": "text/html; charset=utf-8",
};

export async function GET(request: NextRequest) {
  const tr = await getPageText();
  function page(body: string, status = 200) {
    const title = tr("Pair an iPhone");
    return new Response(`<!doctype html><html lang="${tr.locale}"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title}</title><main><a href="/settings">${tr("Settings")}</a><h1>${title}</h1>${body}</main></html>`, { status, headers });
  }
  const auth = await resolveWebAuth();
  if (auth.mode !== "password" || !await isValidSessionToken(request.cookies.get(SESSION_COOKIE)?.value, auth.credential)) {
    return page(`<p>${tr("Enable web sign-in in Settings and sign in to pair an iPhone.")}</p><p>${tr("Or run healthsave pair on the server. The TrueNAS app does not include that command.")}</p>`, 403);
  }
  const host = request.headers.get("host") ?? "";
  if (!/^(?:[a-z0-9.-]+|\[[a-f0-9:]+\])(?::\d+)?$/i.test(host)) return page(`<p>${tr("Invalid server address.")}</p>`, 400);
  try {
    const api = new URL(process.env.API_BASE || "http://localhost:8000");
    const server = new URL(api.protocol + "//" + host);
    server.port = process.env.API_HOST_PORT || api.port;
    const result = spawnSync("bash", [resolve("pairing.sh")], {
      env: { NODE_ENV: process.env.NODE_ENV, PATH: process.env.PATH, PAIR_SERVER_URL: server.origin, API_KEY: process.env.API_KEY ?? "" },
      encoding: "utf8",
    });
    if (result.status !== 0) throw new Error();
    const qr = await QRCode.toDataURL(result.stdout, { width: 320 });
    return page(`<p>${tr("Scan with your iPhone Camera, then confirm this server in HealthSave.")}</p><p>${server.origin}</p><img width="320" height="320" alt="${tr("iPhone pairing QR code")}" src="${qr}"><p><a href="${result.stdout.replaceAll("&", "&amp;")}">${tr("Open HealthSave on this iPhone")}</a></p>`);
  } catch {
    return page(`<p>${tr("Could not create the pairing code. Check the server address in your installation settings.")}</p>`, 503);
  }
}
