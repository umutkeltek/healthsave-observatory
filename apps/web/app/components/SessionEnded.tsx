"use client";

import { useEffect } from "react";
import { announceSignedOut } from "../lib/session";

// The logout POST redirects to the bare login page. Hidden tabs do not
// poll and could otherwise miss a sign-out followed by an immediate sign-in.
export function SessionEnded() {
  useEffect(announceSignedOut, []);
  return null;
}
