import { createHash } from "node:crypto";

import { calendarDayKey, metricBasis, type AnalyticalTimeBasis } from "./analyticalTime";
import type { MetricDaily, SeriesPoint, StreamView } from "./api";
import { deriveNight, groupSleepNights } from "./sleep";
import type { Track } from "./replay";

// Opaque, stable within the same participant and measurement stream. This
// allows matching files, so the export UI explicitly discloses linkability.
function sourceKey(owner: string | null, group: string) {
  return createHash("sha256").update(JSON.stringify(["replay.v1", owner, group])).digest("hex").slice(0, 32);
}

// The settings route answers for the primary person only. For a participant in the
// same zone, the daily answers say when that person's day starts. Steps always start
// at midnight, so they cannot say it. Without it there is no basis to compare on.
export function participantBasis(
  saved: AnalyticalTimeBasis | null, reads: (MetricDaily | null)[],
): AnalyticalTimeBasis | null {
  const start = reads.find(read => read && read.metric.id !== "activity.steps" &&
    read.time_zone === saved?.time_zone && typeof read.day_boundary_minutes === "number")?.day_boundary_minutes;
  return saved && typeof start === "number" ? { ...saved, day_boundary_minutes: start } : null;
}

// Before the boundary field was added, only the activity totals response
// grouped raw steps at midnight. Ordinary daily reads used the saved start.
function midnightSteps(read: MetricDaily) {
  return read.metric.id === "activity.steps" && (read.day_boundary_minutes === 0 ||
    (read.day_boundary_minutes === undefined && read.day_totals != null && !!read.phone_today));
}

export function matchesDailyBasis(read: MetricDaily, basis: AnalyticalTimeBasis) {
  if (read.time_zone !== basis.time_zone || !Array.isArray(read.buckets)) return false;
  const start = read.day_boundary_minutes;
  if (start == null || start === basis.day_boundary_minutes) return true;
  if (midnightSteps(read)) return true;
  // Calendar metrics and reported day totals ignore the configured start.
  return metricBasis(read.metric.id, { ...basis, day_boundary_minutes: start }).day_boundary_minutes ===
    metricBasis(read.metric.id, basis).day_boundary_minutes ||
    !read.buckets.some(b => b.aggregation_scope === "interval_component");
}

// The daily API owns bucketing. Keep the full identity until the split is
// complete. Only a display label and the daily values need to cross into React.
export function replayTracks(
  daily: MetricDaily[],
  streams: Pick<StreamView, "id" | "device_label">[],
  basis: AnalyticalTimeBasis,
  today: string,
  owner: string | null = null,
): Track[] {
  const labels = new Map(streams.map(s => [s.id, s.device_label]));
  const groups = new Map<string, Track>();
  const seen = new Set<string>();
  for (const read of daily) {
    if (!matchesDailyBasis(read, basis)) continue;
    const { metric, buckets } = read;
    const start = midnightSteps(read) ? 0 : metricBasis(metric.id, basis).day_boundary_minutes;
    for (const bucket of buckets) {
      const { source_id, stream_id, aggregation_scope, unit, day, value, rollup } = bucket;
      if (!unit || value === null || !Number.isFinite(value) || day >= today ||
          !/^\d{4}-\d{2}-\d{2}$/.test(day)) continue;
      const key = JSON.stringify([metric.id, source_id, stream_id, aggregation_scope, unit, rollup]);
      let track = groups.get(key);
      if (!track) {
        track = {
          key: sourceKey(owner, key), id: metric.id, name: metric.display_name, unit, scope: aggregation_scope, rollup,
          source: (stream_id && labels.get(stream_id)) || source_id,
          boundary: aggregation_scope === "interval_component" && rollup !== "phone_day_total" ? start : 0,
          values: {},
        };
        groups.set(key, track);
      }
      const slot = key + day;
      if (seen.has(slot)) delete track.values[day]; // Ambiguous even if a third copy arrives.
      else track.values[day] = value;
      seen.add(slot);
    }
  }
  return [...groups.values()].filter(track => Object.keys(track.values).length > 0);
}

// Reconcile overlapping stages separately for each device. Use the longest
// session ending on each local calendar date, independent of day start.
export function stageTracks(
  points: SeriesPoint[], streams: Pick<StreamView, "id" | "device_label">[],
  basis: AnalyticalTimeBasis, today: string, owner: string | null,
): Track[] {
  const groups = new Map<string, SeriesPoint[]>();
  for (const point of points) {
    const key = JSON.stringify(["sleep.stage", point.source_id, point.stream_id, point.aggregation_scope, point.unit]);
    const group = groups.get(key) ?? [];
    group.push(point);
    groups.set(key, group);
  }
  const result: Track[] = [];
  for (const [key, group] of groups) {
    const values: Track["values"] = {};
    for (const [evening, stages] of groupSleepNights(group, basis)) {
      const night = deriveNight(evening, stages);
      if (!night) continue;
      const day = calendarDayKey(night.wakeTime, basis);
      if (day && day < today) values[day] = Math.max(values[day] ?? 0, night.durationMin);
    }
    if (!Object.keys(values).length) continue;
    const point = group[0];
    result.push({
      id: "sleep.duration", name: "Sleep Duration", unit: "min", key: sourceKey(owner, key),
      source: streams.find(s => s.id === point.stream_id)?.device_label || point.source_id,
      boundary: 0, scope: "sleep.stage", rollup: "longest_session_by_wake_day", values,
      unknownStageScope: point.aggregation_scope !== "interval_component",
    });
  }
  return result;
}

export type LabPoint = {
  day: string; time: string | null; name: string; loinc: string; lab: string;
  value: number; comparator: string; unit: string; low: number | null; high: number | null; flags: string[];
};

export function labPoints(markers: import("./api").LabMarker[], basis: AnalyticalTimeBasis): LabPoint[] {
  return markers.flatMap(marker => marker.results.flatMap(r=>{
    const day=r.date_only?r.specimen_at.slice(0,10):calendarDayKey(r.specimen_at,basis);
    if (!day || !Number.isFinite(r.value)) return [];
    return [{day, time:r.date_only?null:r.specimen_at, name:marker.name, loinc:marker.loinc,
      lab:r.lab, value:r.value, comparator:r.comparator??"", unit:r.display_unit||r.unit,
      low:r.reference_low, high:r.reference_high, flags:r.quality_flags??[]}];
  })).sort((a,b)=>a.day.localeCompare(b.day));
}
