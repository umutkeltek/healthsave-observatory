import { Replay } from "../components/Replay";
import type { english } from "../lib/pageText";
import { replayDates, type Track } from "../lib/replay";

// HRV (ms) over 30 days - steady, then a clear multi-day decline at the end.
// The Today chart draws all of it; Replay shows the last 15 days.
export const HRV_30D = [
  64, 61, 66, 63, 68, 62, 65, 67, 60, 63, 66, 64, 69, 62, 65, 63, 67, 61, 64, 66, 62, 60, 58, 55,
  52, 49, 47, 45, 44, 46,
];

export function ReplayDemo({ tr }: { tr: typeof english }) {
  const day = "2026-07-19";
  const dates = replayDates(day);
  function trace(id: string, name: string, unit: string, rollup: string, readings: (number | null)[]): Track {
    return {
      id, name, unit, rollup, key: "sample-" + id, source: tr("Sample watch"), boundary: 0,
      scope: rollup === "day_total" ? "owner_all_source_day_total" : "interval_component",
      values: Object.fromEntries(readings.flatMap((v, i) => v === null ? [] : [[dates[i], v]])),
    };
  }
  const tracks = [
    trace("activity.steps", "Steps", "count", "day_total",
      [6830, 7150, 5600, 7420, 5800, 8300, 7120, 4280, 9130, 10120, 7760, 4930, 11550, 9700, 8450]),
    trace("sleep.duration", "Sleep Duration", "min", "sum",
      [488, 520, 492, null, 506, 512, 495, 294, 492, 474, 486, 210, 510, 468, 498]),
    // A different sleep definition on the same dates, including a split night.
    // The daily series keeps the most coverage and remains the initial choice.
    {
      ...trace("sleep.duration", "Sleep Duration", "min", "longest_session_by_wake_day",
        [488, 460, 492, null, 506, 512, 495, 210, 360, 474, 486, 210, 450, null, 498]),
      key: "sample-sleep-stages", scope: "sleep.stage", source: tr("Sample band"),
    },
    trace("vital.resting_heart_rate", "Resting Heart Rate", "bpm", "latest",
      [58, 55, 57, 58, 55, 54, 56, 61, 64, 62, 57, 65, 61, 59, 58]),
    trace("vital.hrv_sdnn", "Heart Rate Variability (SDNN)", "ms", "latest", HRV_30D.slice(-15)),
  ];
  return <Replay sample tracks={tracks} anchors={[{ day, title: tr("Flight home") }]} zone="UTC" today="2026-07-27" />;
}
