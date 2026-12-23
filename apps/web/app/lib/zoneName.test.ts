import { expect, test } from "bun:test";

import { FORMER_NAMES, presentZoneName } from "./zoneName";

const clock = (timeZone: string, at: string) =>
  new Intl.DateTimeFormat("en-GB", { timeZone, dateStyle: "short", timeStyle: "short" }).format(new Date(at));

test("a former name and its present name are the same clock, summer and winter", () => {
  for (const [former, present] of Object.entries(FORMER_NAMES)) {
    for (const at of ["2026-01-15T12:00:00Z", "2026-07-15T12:00:00Z"]) expect(clock(present, at)).toBe(clock(former, at));
    expect(presentZoneName(former)).toBe(present);
    expect(presentZoneName(present)).toBe(present);
  }
});

test("every other name stays as it is", () => {
  for (const zone of ["Europe/Istanbul", "America/Los_Angeles", "UTC", "US/Pacific"]) expect(presentZoneName(zone)).toBe(zone);
});
