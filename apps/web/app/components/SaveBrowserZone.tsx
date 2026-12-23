"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";

import { saveFirstTimeZoneAction } from "../lib/actions";
import { isHomeZone } from "../lib/firstZone";

// Shows nothing. FirstTimeZone renders it only while no time zone is saved.
export function SaveBrowserZone() {
  const asked = useRef(false);
  const inDemo = usePathname()?.startsWith("/demo") ?? false;

  useEffect(() => {
    if (asked.current || inDemo) return;
    const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (!isHomeZone(timeZone)) return;
    asked.current = true;
    void saveFirstTimeZoneAction(timeZone).catch(() => {});
  }, [inDemo]);

  return null;
}
