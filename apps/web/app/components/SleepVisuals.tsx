import { english } from "../lib/pageText";
import type { AnalyticalTimeBasis } from "../lib/analyticalTime";
// Shared sleep visualization components used by /sleep and /demo.
// Extracted to avoid duplicating the hypnogram, stage breakdown, and consistency gauge.

import {
  bedtimeLabel,
  durationLabel,
  STAGE_COLOR,
  STAGE_LABEL,
  type SleepNight,
  type SleepSegment,
} from "../lib/sleep";

export function Hypnogram({ tr = english, segments, basis }: { segments: SleepSegment[]; basis: AnalyticalTimeBasis } & { tr?: typeof english }) {
  if (segments.length === 0) return <p className="empty">{tr("No stage data for this night.")}</p>;
  const segmentLabels = segments.map(
    (segment) =>
      `${tr.label(STAGE_LABEL[segment.stage] ?? segment.stage)} · ${bedtimeLabel(segment.t, basis, tr)}${
        segment.end ? ` → ${bedtimeLabel(segment.end, basis, tr)}` : ""
      }`,
  );
  return (
    <div
      className="sleep-hypno"
      role="img"
      aria-label={tr("Sleep stage sequence: {0}", segmentLabels.join("; "))}
    >
      {segments.map((seg, i) => (
        <span
          key={i}
          className="sleep-seg"
          aria-hidden="true"
          style={{
            background: STAGE_COLOR[seg.stage] ?? "var(--neutral)",
            flexGrow: seg.durationMin ?? 1,
          }}
          title={segmentLabels[i]}
        />
      ))}
    </div>
  );
}

export function StageBreakdown({ tr = english, night }: { night: SleepNight } & { tr?: typeof english }) {
  const stages = ["deep", "core", "light", "rem", "asleep", "awake", "conflict"].filter(
    (stage) => (night.stageMinutes[stage] || 0) > 0,
  );
  // API-derived nights carry the atomic tracked-time union. Static demo data
  // predates that field and its duration is already the full session span.
  const total = night.trackedMin ?? night.durationMin;
  const context = ["in_bed", "unknown"].filter(
    (stage) => (night.stageMinutes[stage] || 0) > 0,
  );
  return (
    <div className="sleep-breakdown">
      {stages.map((stage) => {
        const mins = night.stageMinutes[stage] || 0;
        const pct = total > 0 ? Math.round((mins / total) * 100) : 0;
        return (
          <div key={stage} className="sleep-breakdown-row">
            <span className="sleep-breakdown-dot" style={{ background: STAGE_COLOR[stage] }} />
            <span className="sleep-breakdown-label">{tr.label(STAGE_LABEL[stage])}</span>
            <span className="sleep-breakdown-bar-wrap">
              <span
                className="sleep-breakdown-bar"
                style={{ width: `${pct}%`, background: STAGE_COLOR[stage] }}
              />
            </span>
            <span className="sleep-breakdown-val mono">
              {Math.round(mins)}{tr("m")} <span className="sleep-breakdown-pct">{pct}%</span>
            </span>
          </div>
        );
      })}
      {context.length > 0 && (
        <p className="meta">
          {context
            .map((stage) => `${tr.label(STAGE_LABEL[stage])} ${Math.round(night.stageMinutes[stage])}m`)
            .join(" · ")} {tr("— contextual states excluded from sleep duration.")}
        </p>
      )}
      {(night.streamCount ?? 1) > 1 && (
        <p className="meta">
          {night.streamCount} {tr("source streams contributed; overlapping clock time is counted once.")}
        </p>
      )}
      {(night.stageMinutes.conflict || 0) > 0 && (
        <p className="meta">
          {Math.round(night.stageMinutes.conflict)}{tr("m had conflicting stage labels and is shown separately.")}
        </p>
      )}
    </div>
  );
}

export function ConsistencyGauge({ tr = english, score }: { score: number | null } & { tr?: typeof english }) {
  if (score === null) return <p className="empty">{tr("Need at least 3 nights to measure consistency.")}</p>;
  const tone = score >= 80 ? "good" : score >= 50 ? "warn" : "down";
  return (
    <div className={`sleep-gauge sleep-gauge-${tone}`}>
      <svg viewBox="0 0 120 120" className="sleep-gauge-ring" role="img" aria-label={tr("Sleep consistency {0} of 100", score)}>
        <circle cx="60" cy="60" r="52" className="sleep-gauge-track" />
        <circle
          cx="60"
          cy="60"
          r="52"
          className="sleep-gauge-fill"
          pathLength={100}
          strokeDasharray={100}
          strokeDashoffset={100 - score}
        />
      </svg>
      <div className="sleep-gauge-readout">
        <span className="sleep-gauge-num">{score}</span>
        <span className="sleep-gauge-cap">{tr("consistency")}</span>
      </div>
    </div>
  );
}

// Compact sleep stat box reused by demo page — renders bedtime/wake times,
// duration label, and an optional delta vs baseline.
export function SleepStatBox({ tr = english,
  bedtime,
  wakeTime,
  durationMin,
  bedDelta,
  wakeDelta,
  basis,
}: {
  bedtime: string;
  wakeTime: string;
  durationMin: number;
  bedDelta?: number | null;
  wakeDelta?: number | null;
  basis: AnalyticalTimeBasis;
} & { tr?: typeof english }) {
  return (
    <div className="sleep-hero-lede">
      <h1>{durationLabel(durationMin, tr)}</h1>
      <p className="sleep-hero-meta">
        {bedtimeLabel(bedtime, basis, tr)} → {bedtimeLabel(wakeTime, basis, tr)}
        {(bedDelta != null || wakeDelta != null) && (
          <span className="sleep-delta">
            {" · "}
            {bedDelta != null && tr("{0}{1} min bed", bedDelta > 0 ? "+" : "", bedDelta)}
            {bedDelta != null && wakeDelta != null && ", "}
            {wakeDelta != null && tr("{0}{1} min wake", wakeDelta > 0 ? "+" : "", wakeDelta)}
            {tr(" vs usual")}
          </span>
        )}
      </p>
    </div>
  );
}
