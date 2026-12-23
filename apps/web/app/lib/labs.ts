import { english } from "./pageText";
// Labs presentation - pure helpers for the Labs page. Every number here was
// computed by the server's statistical engine (band, change, gaps); this file
// only words and places it. Copy rule: "outside the lab's range", never a
// diagnosis, never a population "optimal" range.

import { type AnalyticalTimeBasis, localDate, UTC_TIME_BASIS } from "./analyticalTime";
import type { LabAssessment, LabBand, LabGap, LabMarker, LabResult } from "./api";

// A sample dated by day is stored at midnight UTC and keeps its printed date
// in every zone. One with a time is a moment, so it takes the date at home.
export function specimenDate(
  sample: Pick<LabResult, "specimen_at" | "date_only">,
  basis: AnalyticalTimeBasis,
  tr = english,
): string {
  return localDate(sample.specimen_at, sample.date_only ? UTC_TIME_BASIS : basis, tr);
}

export function labNumber(value: number, tr = english): string {
  const abs = Math.abs(value);
  if (abs >= 1e12 || (abs > 0 && abs < 0.001)) return tr.decimal(value.toExponential(3));
  if (abs >= 100) return tr.decimal(String(Math.round(value * 10) / 10));
  if (abs >= 10) return tr.decimal(String(Math.round(value * 100) / 100));
  return tr.decimal(String(Math.round(value * 1000) / 1000));
}

// A value or limit as printed: every digit but float noise. labNumber is for computed changes.
function printedNumber(value: number, tr = english): string {
  const abs = Math.abs(value);
  if (abs >= 1e12 || (abs > 0 && abs < 0.001)) return labNumber(value, tr);
  return tr.decimal(String(Number(value.toPrecision(12))));
}

export function labValue(result: Pick<LabResult, "value" | "comparator" | "display_unit">, tr = english): string {
  return `${result.comparator ?? ""}${printedNumber(result.value, tr)} ${result.display_unit}`.trim();
}

export function labRange(result: Pick<LabResult, "reference_low" | "reference_high" | "display_unit">, tr = english): string {
  const { reference_low: low, reference_high: high } = result;
  if (low != null && high != null) return `${printedNumber(low, tr)}–${printedNumber(high, tr)} ${result.display_unit}`;
  if (high != null) return tr("up to {0} {1}", printedNumber(high, tr), result.display_unit);
  if (low != null) return tr("from {0} {1}", printedNumber(low, tr), result.display_unit);
  return tr("no range printed");
}

// The saved report carries unit codes; these are the spellings a lab prints.
const PRINTED_UNIT: Record<string, string> = {
  "10*9/L": "×10⁹/L", "10*12/L": "×10¹²/L", "10*3/uL": "×10³/µL", "10*6/uL": "×10⁶/µL",
  "m[IU]/L": "mIU/L", "u[IU]/mL": "µIU/mL", "ug/dL": "µg/dL", "ug/L": "µg/L", "umol/L": "µmol/L", "/uL": "/µL",
};
type ReportNumbers = { value: number; comparator?: string | null; unit: string; reference_low?: number | null; reference_high?: number | null };

function reportNumber(value: number, tr = english): string {
  return tr.number(Number(value.toPrecision(12)));
}

function reportUnit(unit: string, tr = english): string {
  return PRINTED_UNIT[unit] ?? tr.label(unit);
}

export function reportValue(result: ReportNumbers, tr = english): string {
  return `${result.comparator ?? ""}${reportNumber(result.value, tr)} ${reportUnit(result.unit, tr)}`.trim();
}

export function reportRange({ reference_low: low, reference_high: high, unit }: ReportNumbers, tr = english): string {
  const printed = reportUnit(unit, tr);
  if (low != null && high != null) return `${reportNumber(low, tr)}–${reportNumber(high, tr)} ${printed}`;
  if (high != null) return tr("up to {0} {1}", reportNumber(high, tr), printed);
  if (low != null) return tr("from {0} {1}", reportNumber(low, tr), printed);
  return tr("no range printed");
}

export const BAND_LABEL: Record<LabBand, string> = {
  below: "Below the lab's range",
  within: "Within the lab's range",
  above: "Above the lab's range",
  no_range: "No range printed",
  censored: "Reported as a limit",
  unverified: "Interpretation withheld",
};

// Short form for chips and gap lines.
export const BAND_SHORT: Record<LabBand, string> = {
  below: "below its range",
  within: "within its range",
  above: "above its range",
  no_range: "no range",
  censored: "a limit",
  unverified: "unverified unit or value",
};

export type BandTone = "ok" | "out" | "none";

export function bandTone(band: LabBand): BandTone {
  if (band === "below" || band === "above") return "out";
  if (band === "within") return "ok";
  return "none";
}

function signed(value: number, tr = english): string {
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${labNumber(Math.abs(value), tr)}`;
}

// "Down 5 ng/mL (−20.8%) since Sep 8, 2026" plus the cross-lab caveat.
export function changeSentence(
  assessment: LabAssessment,
  marker: Pick<LabMarker, "display_unit" | "results">,
  basis: AnalyticalTimeBasis,
  tr = english,
): string {
  if (assessment.change == null || assessment.direction == null) {
    if (assessment.change_withheld === "first result") return tr("First result for this marker.");
    return tr("No change shown: {0}.", tr.label(assessment.change_withheld ?? tr("not comparable")));
  }
  const verb = assessment.direction === "up" ? tr("Up") : assessment.direction === "down" ? tr("Down") : tr("No change");
  const previous = marker.results.find((result) => result.specimen_at === assessment.previous_specimen_at);
  const since = previous ? tr(" since {0}", specimenDate(previous, basis, tr)) : "";
  const pct = assessment.change_pct != null ? ` (${signed(assessment.change_pct, tr)}%)` : "";
  const amount = assessment.direction === "flat" ? "" : ` ${labNumber(Math.abs(assessment.change), tr)} ${marker.display_unit}${pct}`;
  const otherLab = assessment.previous_from_other_lab ? tr("; the earlier result is from another lab") : "";
  return `${verb}${amount}${since}${otherLab}.`;
}

export function historySentence(assessment: LabAssessment, unit: string, tr = english): string | null {
  const { versus_history: position, prior_min: lo, prior_max: hi } = assessment;
  if (position == null || lo == null || hi == null) return null;
  const range = `${printedNumber(lo, tr)}–${printedNumber(hi, tr)} ${unit}`;
  if (position === "below_prior_range") return tr("Lower than every earlier result ({0}).", range);
  if (position === "above_prior_range") return tr("Higher than every earlier result ({0}).", range);
  return tr("Within your earlier results ({0}).", range);
}

export function streakSentence(assessment: LabAssessment, tr = english): string | null {
  if (assessment.outside_streak < 2) return null;
  return tr("Outside the lab's range on the last {0} results.", assessment.outside_streak);
}

export function gapSentence(gap: LabGap, unit: string, tr = english): string {
  const days = Math.round(gap.days_apart);
  const apart = tr("{0} day{1} apart", days, days === 1 ? "" : "s");
  const diff =
    gap.difference == null
      ? tr("not compared (a limit or a different unit)")
      : tr("{0} {1} apart{2}", labNumber(Math.abs(gap.difference), tr), unit, gap.difference_pct != null ? ` (${signed(gap.difference_pct, tr)}%)` : "");
  return `${apart}, ${diff}.`;
}

export function latestResult(marker: Pick<LabMarker, "results">): LabResult | null {
  return marker.results.at(-1) ?? null;
}

// ── Chart geometry ────────────────────────────────────────────────
// x by time, y by value. Each result draws ITS OWN lab's band, spanning from
// the midpoint with its neighbours, so a change of lab (or of a lab's range)
// shows as a step, never as one blended band. Lines join results of the same
// lab only.

export type ChartPoint = { x: number; y: number; result: LabResult; series: number };
// A band edge is drawn only where the lab's bound is inside the plotted domain;
// a far bound is clipped at the chart edge (the band "continues beyond").
export type ChartBand = {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
  series: number;
  topEdge: boolean;
  bottomEdge: boolean;
};
export type ChartLine = { d: string; series: number };
export type LabChartGeometry = {
  points: ChartPoint[];
  bands: ChartBand[];
  lines: ChartLine[];
  min: number;
  max: number;
  omitted: number;
};

export const CHART_W = 1000;
export const CHART_H = 100;
const PAD_X = 40;
const PAD_Y = 10;

export function labSeriesIndex(streamIds: string[], streamId: string): number {
  const at = streamIds.indexOf(streamId);
  return (at < 0 ? 0 : at) % 6;
}

export function labChartGeometry(results: LabResult[], streamOrder: string[]): LabChartGeometry | null {
  if (results.length === 0) return null;
  const all = [...results].sort((a, b) => Date.parse(a.specimen_at) - Date.parse(b.specimen_at));
  const exact = (r: LabResult) => !r.comparator && !r.quality_flags.includes("unit_unreconciled") && Number.isFinite(r.value);
  const unit = [...all].reverse().find(exact)?.unit;
  const sorted = all.filter(r => exact(r) && r.unit === unit);
  if (!sorted.length) return null;
  // Domain follows the values; a printed bound joins it only when it is near
  // them (within 1.5x the values' spread), so one wide range (ferritin 30-400)
  // cannot flatten the trace into the floor.
  const values = sorted.map((r) => r.value);
  const vMin = Math.min(...values);
  const vMax = Math.max(...values);
  const spread = Math.max(vMax - vMin, Math.abs(vMax) * 0.1, 1e-9);
  const near = (b: number | null): b is number =>
    b != null && Number.isFinite(b) && b >= vMin - 1.5 * spread && b <= vMax + 1.5 * spread;
  const bounds = sorted.flatMap((r) => [r.reference_low, r.reference_high]).filter(near);
  let min = Math.min(vMin, ...bounds);
  let max = Math.max(vMax, ...bounds);
  const pad = (max - min || Math.abs(max) || 1) * 0.12;
  min -= pad;
  max += pad;
  if (![min, max, max - min].every(Number.isFinite)) return null;
  const clamp = (v: number) => Math.min(max, Math.max(min, v));
  const t0 = Date.parse(sorted[0].specimen_at);
  const t1 = Date.parse(sorted.at(-1)!.specimen_at);
  const span = t1 - t0;
  const x = (iso: string) =>
    span > 0 ? PAD_X + ((Date.parse(iso) - t0) / span) * (CHART_W - 2 * PAD_X) : CHART_W / 2;
  const y = (v: number) => PAD_Y + (CHART_H - 2 * PAD_Y) * (1 - (v - min) / (max - min));

  const points = sorted.map((result) => ({
    x: x(result.specimen_at),
    y: y(result.value),
    result,
    series: labSeriesIndex(streamOrder, result.stream_id),
  }));

  const bands: ChartBand[] = [];
  points.forEach((point, i) => {
    const { reference_low: low, reference_high: high } = point.result;
    if (low == null && high == null) return;
    const left = i === 0 ? 0 : (points[i - 1].x + point.x) / 2;
    const right = i === points.length - 1 ? CHART_W : (point.x + points[i + 1].x) / 2;
    bands.push({
      x0: left,
      x1: right,
      y0: y(clamp(high ?? max)),
      y1: y(clamp(low ?? min)),
      series: point.series,
      topEdge: high != null && high <= max,
      bottomEdge: low != null && low >= min,
    });
  });

  const lines: ChartLine[] = [];
  const byStream = new Map<string, (ChartPoint | null)[]>();
  const plotted = new Map(points.map(p => [p.result.id, p]));
  for (const result of all) {
    const list = byStream.get(result.stream_id) ?? [];
    list.push(plotted.get(result.id) ?? null);
    byStream.set(result.stream_id, list);
  }
  function addSegment(list: ChartPoint[]) {
    if (list.length < 2) return;
    lines.push({
      d: list.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" "),
      series: list[0].series,
    });
  }
  for (const list of byStream.values()) {
    let segment: ChartPoint[] = [];
    for (const point of list) {
      if (point) segment.push(point);
      else { addSegment(segment); segment = []; }
    }
    addSegment(segment);
  }
  return { points, bands, lines, min, max, omitted: all.length - sorted.length };
}
