import { getPageText } from "./lib/i18n.server";
import type { Metadata } from "next";
import { headers } from "next/headers";
import { type ReactNode, Suspense } from "react";

import { SessionEnded } from "./components/SessionEnded";
import { FirstTimeZone } from "./components/FirstTimeZone";
import { I18nProvider } from "./components/I18nProvider";
import { ShellPalette } from "./components/PaletteHost";
import { ParticipantSwitcher } from "./components/ParticipantSwitcher";
import { Shell } from "./components/Shell";
import {
  SidebarStatus,
  SidebarStatusFallback,
  TopbarStatus,
  TopbarStatusFallback,
} from "./components/ShellStatus";
import "./globals.css";
import { getAvailableLocales, getLocale } from "./lib/i18n.server";
import { getDensity } from "./lib/prefs";
import { renderedSettledMark } from "./lib/ttlCache";
import { BARE_LAYOUT_HEADER } from "./lib/webAuth";
import { hasWebSession } from "./lib/webSession.server";

export const metadata: Metadata = {
  title: "HealthSave Observatory",
  description: "Your health data, interpreted - a local-first personal health console.",
};

// The layout awaits no backend reads: the chrome flushes immediately and the
// posture/sync status streams in via Suspense (see ShellStatus). The density
// cookie read is local and instant - it decides Essentials vs Observatory nav.
export default async function RootLayout({ children }: { children: ReactNode }) {
  const tr = await getPageText();
  const [density, locale, requestHeaders, signedIn] = await Promise.all([
    getDensity(),
    getLocale(),
    headers(),
    hasWebSession(),
  ]);
  const availableLocales = getAvailableLocales();
  // /login renders without the shell: its status widgets read health data, and
  // the visitor is not signed in yet. Only the proxy sets the header; the session
  // check is the backstop, so a path the proxy never sees still gets no shell.
  const bare = requestHeaders.get(BARE_LAYOUT_HEADER) === "1" || !signedIn;
  return (
    <html lang={locale} suppressHydrationWarning>
      <head>
        {/* Apply the saved theme before paint so there's no light/dark flash. */}
        <script
          dangerouslySetInnerHTML={{
            __html:
 "(function(){try{var t=localStorage.getItem('theme');document.documentElement.dataset.theme=(t==='light'||t==='dark')?t:'light';}catch(e){document.documentElement.dataset.theme='light';}})();",
          }}
        />
      </head>
      <body>
        {!signedIn && <SessionEnded />}
        {bare ? (
          <I18nProvider locale={locale} availableLocales={availableLocales}>
            {children}
          </I18nProvider>
        ) : (
          <I18nProvider locale={locale} availableLocales={availableLocales}>
            <Shell
              density={density}
              renderedSettled={renderedSettledMark()}
              participantSwitcher={
                <Suspense fallback={null}>
                  <ParticipantSwitcher />
                </Suspense>
              }
              sidebarStatus={
                <Suspense fallback={<SidebarStatusFallback tr={tr} />}>
                  <SidebarStatus />
                </Suspense>
              }
              topbarStatus={
                <Suspense fallback={<TopbarStatusFallback tr={tr} />}>
                  <TopbarStatus />
                </Suspense>
              }
            >
              {children}
            </Shell>
            {/* Command palette: pages-only while the catalog streams in. */}
            <ShellPalette />
            <Suspense fallback={null}>
              <FirstTimeZone />
            </Suspense>
          </I18nProvider>
        )}
      </body>
    </html>
  );
}
