import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import type { Finding } from "./api";
import { findingGroups } from "./findingGroups";

// The weekly message is written on the server, in Python, from the same rows.
// tests/test_finding_events.py runs this same file, so the two cannot drift apart.
type Case = {
  name: string;
  time_zone: string;
  findings: Finding[];
  events: { finding_id: number; claim: string; reading_ids: number[] }[];
};

const CASES: Case[] = JSON.parse(
  readFileSync(join(import.meta.dir, "../../../../tests/fixtures/finding_events.json"), "utf8"),
);

describe("the page and the weekly message tell the same events", () => {
  for (const item of CASES) {
    test(item.name, () => {
      const warnings = item.findings.map((row) => ({ ...row, finding_type: "anomaly" }));
      const groups = findingGroups(warnings, {
        time_zone: item.time_zone,
        day_boundary_minutes: 240,
      });
      const events = groups.map((group) => ({
        finding_id: group.finding.id,
        claim: group.claim,
        reading_ids: group.others.length ? group.others.map((row) => row.id) : [group.finding.id],
      }));
      expect(events).toEqual(item.events);
    });
  }
});
