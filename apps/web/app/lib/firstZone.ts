// The first visit: a server without a saved time zone takes the browser's.

// The zone this browser saved, for the line on Today.
export const FIRST_ZONE_COOKIE = "first_zone";

// "UTC" is what the server uses already, and what a browser reports when it
// hides its real zone: neither is a choice worth saving.
export function isHomeZone(timeZone: string | undefined): timeZone is string {
  return Boolean(timeZone) && !/^(Etc\/.*|UTC|UCT|GMT|Zulu|Universal)$/.test(timeZone ?? "");
}
