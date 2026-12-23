import { english } from "./pageText";
// One source of truth for rendering observation values, units, axis ticks,
// and relative time. Every card / table / chart routes through here so the
// same reading prints the same way everywhere.
//
// Two value formatters, by intent:
//   - formatValue: a reading shown to a human (cards, tables, hero numbers).
//                  Rounds large values, preserves one decimal for fractional
//                  readings, normalizes the unit and its spacing.
//   - formatTick:  a chart axis tick. Keeps two decimals for small fractional
//                  values so a 0.25 gridline doesn't collapse to "0".

export type FormatValueOptions = {
  // String used when the value is null/NaN. Defaults to an em dash.
  nullLabel?: string;
  // Force a specific number of decimals instead of the magnitude heuristic.
  decimals?: number;
};

export function normalizeUnit(unit: string | null | undefined, tr = english): string | null {
  if (!unit) return null;
  if (unit === "degC") return "°C";
  return tr.label(unit);
}

export function daysCovered(days: number, tr = english): string {
  return days === 1 ? tr("1 day covered") : tr("{0} days covered", days);
}

// Join a formatted number to its unit with the conventional spacing: no space
// before "%" or a degree sign ("5%", "0.3°C"), one space otherwise ("60 bpm").
export function joinUnit(body: string, unit: string | null | undefined, tr = english): string {
  const u = normalizeUnit(unit, tr);
  if (!u) return body;
  const space = u === "%" || u.startsWith("°") ? "" : " ";
  return `${body}${space}${u}`;
}

// Display formatter for a single reading.
export function formatValue(
  value: number | null | undefined,
  unit?: string | null,
  opts: FormatValueOptions = {}, tr = english,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return opts.nullLabel ?? "—";
  const abs = Math.abs(value);
  let body: string;
  if (typeof opts.decimals === "number") {
    body = value.toFixed(opts.decimals);
  } else if (abs >= 1000) {
    body = Math.round(value).toLocaleString(tr.locale);
  } else if (Number.isInteger(value)) {
    body = String(value);
  } else {
    // Small fractional readings (HRV 45.3, SpO₂ 97.5, temp 0.3) keep one
    // decimal; larger ones round so the number stays scannable.
    body = (abs < 100 ? value.toFixed(1) : String(Math.round(value)));
  }
  return joinUnit(abs < 1000 || typeof opts.decimals === "number" ? tr.decimal(body) : body, unit, tr);
}

// A p-value as people read it in a paper: three decimals, and "< 0.001" once
// it rounds to zero. Printing "0" would claim the chance is exactly nothing.
export function formatPValue(p: number, tr = english): string {
  if (!Number.isFinite(p)) return "-";
  if (p < 0.001) return tr.decimal("< 0.001");
  return tr.decimal(Number(p.toFixed(3)).toString());
}

// "p = 0.007", or "p < 0.001" when it rounds to zero.
export function pValueLabel(p: number, tr = english): string {
  const text = formatPValue(p, tr);
  return text.startsWith("<") ? `p ${text}` : `p = ${text}`;
}

// Axis-tick formatter.
export function formatTick(value: number, tr = english): string {
  const a = Math.abs(value);
  if (a >= 1000) return Math.round(value).toLocaleString(tr.locale);
  if (Number.isInteger(value)) return String(value);
  return tr.decimal(value.toFixed(a < 1 ? 2 : 1));
}

// Relative time ("just now", "12m ago", "3h ago", "2d ago"). Relative to the
// current clock, so it is timezone-agnostic and safe in SSR.
export function formatAgo(iso: string | null | undefined, tr = english): string {
  if (!iso) return tr("never");
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return tr("just now");
  if (mins < 60) return tr("{0}m ago", mins);
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return tr("{0}h ago", hrs);
  return tr.pt && hrs < 48 ? tr("a day ago") : tr("{0}d ago", Math.floor(hrs / 24));
}
