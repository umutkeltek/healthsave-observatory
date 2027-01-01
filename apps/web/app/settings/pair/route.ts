import { getPageText } from "../../lib/i18n.server";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { resolve } from "node:path";
import { NextRequest } from "next/server";
import QRCode from "qrcode";

import { ANDROID_GUIDE_URL } from "../../components/PhoneWays";
import { isValidSessionToken, SESSION_COOKIE } from "../../lib/webAuth";
import { firstVisitChoosesPassword, resolveWebAuth } from "../../lib/webAuthStore.server";

export const dynamic = "force-dynamic";

// The look of the sign-in page. This page holds the server's key, so it loads
// nothing; its headers allow this one style by its hash.
const style = `
*{box-sizing:border-box}
body{margin:0;background:#f2f2f7;color:#1d1d1f;font:15px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",sans-serif;-webkit-text-size-adjust:100%}
main{display:grid;place-items:center;min-height:100vh;padding:24px 16px}
.card{width:100%;max-width:360px;padding:24px;background:#fff;border:1px solid rgba(60,60,67,.18);border-radius:20px;box-shadow:0 1px 1px rgba(0,0,0,.04),0 12px 28px rgba(60,60,67,.08)}
h1{margin:0 0 12px;font-size:20px;line-height:1.25;letter-spacing:-.01em}
p{margin:0 0 12px;overflow-wrap:anywhere}
.quiet{color:#6e6e73;font-size:13px}
img{display:block;width:100%;height:auto;margin:0 0 12px}
.ways{margin-top:16px}
a{color:#0066cc}
.back,.open,.onward{display:flex;align-items:center;min-height:44px;font-size:14px}
.back{margin:-12px 0 0;width:max-content;text-decoration:none}
.open{justify-content:center;margin:0;padding:10px 16px;border-radius:12px;background:#0066cc;color:#fff;font-weight:600;text-align:center;text-decoration:none}
.onward{justify-content:center;margin:8px 0 -12px;text-decoration:none}
a:focus-visible{outline:2px solid #0066cc;outline-offset:2px}
`;
const styleHash = createHash("sha256").update(style).digest("base64");

const headers = {
  "Cache-Control": "private, no-store",
  "Content-Security-Policy": `default-src 'none'; img-src data:; style-src 'sha256-${styleHash}'; frame-ancestors 'none'; base-uri 'none'`,
  "Referrer-Policy": "no-referrer",
  "Content-Type": "text/html; charset=utf-8",
};

// Loads nothing: the link only opens on a tap.
const APP_STORE_URL = "https://apps.apple.com/app/id6759843047";

const isLoopback = (hostname: string) => /^(?:localhost|.+\.localhost|127\.[\d.]+|0\.0\.0\.0|\[::1?\])$/.test(hostname);

// Our Tailscale container serves the web app on 443 and the API on 8443 of one name.
// Tailscale adds "-1" to the name when another device has it already.
function onOurTailscale(host: string): boolean {
  const [device, ...tailnet] = host.toLowerCase().split(".");
  const name = (process.env.TAILSCALE_HOSTNAME || "healthsave-observatory").toLowerCase();
  return tailnet.length === 3 && host.toLowerCase().endsWith(".ts.net") && device.replace(/-\d+$/, "") === name.replace(/-\d+$/, "");
}

export async function GET(request: NextRequest) {
  const tr = await getPageText();
  function page(body: string, status = 200) {
    const title = tr("Pair a phone");
    return new Response(`<!doctype html><html lang="${tr.locale}"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title} · HealthSave Observatory</title><style>${style}</style><main><div class="card"><a class="back" href="/settings">← ${tr("Settings")}</a><h1>${title}</h1>${body}</div></main></html>`, { status, headers });
  }
  const auth = await resolveWebAuth();
  if (auth.mode !== "password" || !await isValidSessionToken(request.cookies.get(SESSION_COOKIE)?.value, auth.credential)) {
    return page(`<p>${tr("Enable web sign-in in Settings and sign in to pair a phone.")}</p><p class="quiet">${tr("Or run healthsave pair on the server. The TrueNAS app does not include that command.")}</p>`, 403);
  }
  const host = request.headers.get("host") ?? "";
  if (!/^(?:[a-z0-9.-]+|\[[a-f0-9:]+\])(?::\d+)?$/i.test(host)) return page(`<p>${tr("Invalid server address.")}</p>`, 400);
  try {
    const api = new URL(process.env.API_BASE || "http://localhost:8000");
    const server = new URL(api.protocol + "//" + host);
    if (isLoopback(server.hostname)) {
      if (firstVisitChoosesPassword()) {
        return page(`<p>${tr("Open the dashboard at your server’s home network address on port 4173, then open Settings and pair your phone.")}</p>`);
      }
      return page(`<p>${tr("You opened the dashboard at an address that works only on this computer, so a phone cannot send there.")}</p><p>${tr("Open the dashboard at the server's address in your home network, then come back to this page. If it does not answer there, open it with this command on the server: healthsave lan on")}</p><p class="quiet">${tr("Or run healthsave pair on the server. The TrueNAS app does not include that command.")}</p>`);
    }
    if (onOurTailscale(host)) {
      server.protocol = "https:";
      server.port = "8443";
    } else {
      server.port = process.env.API_HOST_PORT || api.port;
    }
    const result = spawnSync("bash", [resolve("pairing.sh")], {
      env: { NODE_ENV: process.env.NODE_ENV, PATH: process.env.PATH, PAIR_SERVER_URL: server.origin, API_KEY: process.env.API_KEY ?? "" },
      encoding: "utf8",
    });
    if (result.status !== 0) throw new Error();
    const qr = await QRCode.toDataURL(result.stdout, { width: 640, margin: 2 });
    const first = firstVisitChoosesPassword() && request.nextUrl.searchParams.has("first");
    const saved = first ? `<p>${tr("Your password is saved.")} ${tr("Now connect your iPhone. It needs the free HealthSave app.")} <a href="${APP_STORE_URL}" rel="noreferrer">${tr("Get the app ↗")}</a></p>` : "";
    const onward = first ? `<a class="onward" href="/">${tr("Go to your dashboard")}</a>` : "";
    // The Android app refuses an http:// address, so its owner reads that before the code.
    const http = server.protocol === "http:";
    const scan = http ? tr("Scan with the camera of an iPhone, then confirm this server in HealthSave.") : tr("Scan with the camera of an iPhone or an Android phone, then confirm this server in HealthSave.");
    const android = http ? `<p><a href="${ANDROID_GUIDE_URL}">${tr("Android phone? HealthSave for Android needs an https:// address.")}</a></p>` : "";
    return page(`${saved}<p>${scan}</p>${android}<img width="640" height="640" alt="${tr("Pairing QR code")}" src="${qr}"><p class="quiet">${server.origin}</p><a class="open" href="${result.stdout.replaceAll("&", "&amp;")}">${tr("Open HealthSave on this phone")}</a>
<p class="quiet ways"><b>${tr("iPhone")}</b> ${tr("Without Pro, you can send the last 7 days for free. Your whole history and automatic sync need Pro.")}</p>
<p class="quiet"><b>${tr("Android")}</b> ${tr("Setup and the connection test are free. Sending to a server needs Pro and an https:// address.")} <a href="${ANDROID_GUIDE_URL}">${tr("Android guide ↗")}</a></p>${onward}`);
  } catch {
    return page(`<p>${tr("Could not create the pairing code. Check the server address in your installation settings.")}</p>`, 503);
  }
}
