"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";

import { saveFirstTimeZoneAction } from "../lib/actions";
import { isHomeZone } from "../lib/firstZone";
import { browserTimeZone } from "../lib/zoneName";

// Shows nothing. FirstTimeZone renders it only while no time zone is saved.
export function SaveBrowserZone() {
  const asked = useRef(false);
  const inDemo = usePathname()?.startsWith("/demo") ?? false;

  useEffect(() => {
    if (asked.current || inDemo) return;
    const timeZone = browserTimeZone();
    if (!isHomeZone(timeZone)) return;
    asked.current = true;
    void saveFirstTimeZoneAction(timeZone).catch(() => {});
  }, [inDemo]);

  return null;
}
