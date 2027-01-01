import { Replay } from "../components/Replay";
import { analyticalDayKey, isReadableZone } from "../lib/analyticalTime";
import { currentOwner, SERIES_ROW_LIMIT, type MetricDaily, type Moment } from "../lib/api";
import { getPageText } from "../lib/i18n.server";
import { safeAnalyticalTime, safeDaily, safeLabs, safeSeries, safeStreams } from "../lib/load";
import { getFocusGoal } from "../lib/prefs";
import { replayAnchors } from "../lib/replay";
import { labPoints, participantBasis, replayTracks, stageTracks } from "../lib/replaySources";

const signals = [
  "vital.resting_heart_rate", "sleep.duration", "activity.steps", "vital.hrv_sdnn", "vital.hrv_rmssd",
];

export async function ReplaySection({ moments, range }: { range: "90d" | "1y" | "all"; moments: Promise<Moment[] | null> }) {
  const tr = await getPageText();
  const [saved, owner, goal, events, labs, streams, reads] = await Promise.all([
    safeAnalyticalTime(), currentOwner(), getFocusGoal(), moments, safeLabs(), safeStreams(),
    Promise.all(signals.map(id => safeDaily(id, range, id === "activity.steps"))),
  ]);
  const basis = owner === null ? saved : participantBasis(saved, reads);
  const usable = reads.filter((read): read is MetricDaily =>
    !!read && !!basis && read.time_zone === basis.time_zone && Array.isArray(read.buckets) &&
    (owner === null || read.metric.id === "activity.steps" || read.day_boundary_minutes === basis.day_boundary_minutes));
  // The earliest running day is the conservative cutoff when some metrics
  // start at midnight and others follow the person's later day boundary.
  const today = basis && isReadableZone(basis.time_zone)
    ? analyticalDayKey(new Date().toISOString(), basis) : null;
  if (!today || !basis || !usable.length) {
    return <p className="card">{tr("Replay needs daily readings and a matching time zone. Check Sources and Settings.")}</p>;
  }
  const tracks = replayTracks(usable, streams ?? [], basis, today, owner);
  const unavailable = signals.filter((_, i) => !reads[i] || !usable.includes(reads[i]!));
  {
    const stages = await safeSeries("sleep.stage", range);
    if (stages && stages.points.length < SERIES_ROW_LIMIT) {
      tracks.push(...stageTracks(stages.points, streams ?? [], basis, today, owner));
    } else {
      unavailable.push("sleep.stage");
    }
  }
  if (!tracks.length) {
    return (
      <article className="card">
        <h2>{tr("Replay")}</h2>
        <p>{tr("No earlier daily readings available for Replay. Check Sources for sleep, steps, resting heart rate or HRV.")}</p>
        <a href="/demo#replay">{tr("Try Replay with sample data")}</a>
      </article>
    );
  }
  const anchors = owner === null
    ? replayAnchors(events ?? [], labs?.markers.flatMap(m => m.results) ?? [], basis)
    : [];
  return (
    <Replay
      key={JSON.stringify([owner, range, basis.time_zone, basis.day_boundary_minutes])}
      range={range}
      tracks={tracks}
      labs={owner === null ? labPoints(labs?.markers ?? [],basis) : []}
      anchors={anchors}
      zone={basis.time_zone}
      today={today}
      preferred={owner === null ? goal?.metricIds[0] : undefined}
      participant={owner !== null}
      unavailable={unavailable}
    />
  );
}
