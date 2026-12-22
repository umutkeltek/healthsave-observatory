import { english } from "./pageText";
import type { CardEffectSize, Finding, FindingCard } from "./api";
import { pValueLabel } from "./format";

export type FindingGroupId = "needs-attention" | "improving" | "watching" | "background";

export type FindingDisplayGroup = {
  id: FindingGroupId;
  title: string;
  description: string;
  findings: Finding[];
};

export type FindingDisplayItem =
  | { kind: "finding"; key: string; finding: Finding; count: 1 }
  | {
      kind: "cluster";
      key: string;
      title: string;
      summary: string;
      proof: string;
      count: number;
      findings: Finding[];
    };

const GROUPS: Omit<FindingDisplayGroup, "findings">[] = [
  {
    id: "needs-attention",
    title: "Needs attention",
    description: "Signals outside usual range or marked high severity.",
  },
  {
    id: "improving",
    title: "Improving",
    description: "Positive movement or recovery context worth noticing.",
  },
  {
    id: "watching",
    title: "Watching",
    description: "Changes real enough to track, but not urgent.",
  },
  {
    id: "background",
    title: "Background evidence",
    description: "Supporting summaries and lower-priority proof.",
  },
];

const METRIC_TITLES: Record<string, string> = {
  "activity.active_energy": "Active energy",
  "activity.exercise_minutes": "Exercise minutes",
  "activity.steps": "Steps",
  "body.weight": "Body weight",
  recovery: "Recovery score",
  "sleep.stage": "Sleep stages",
  "vital.blood_oxygen": "Blood oxygen",
  "vital.heart_rate": "Heart rate",
  "vital.hrv_sdnn": "Heart rate variability (SDNN)",
  "vital.hrv_rmssd": "Heart rate variability (RMSSD)",
  "vital.respiratory_rate": "Respiratory rate",
  "vital.resting_heart_rate": "Resting heart rate",
  "vital.spo2": "Blood oxygen",
  "vital.walking_heart_rate_average": "Walking heart rate",
  // Short names the trend and anomaly checks still store.
  heart_rate: "Heart rate",
  hrv: "Heart rate variability (SDNN)",
  resting_heart_rate: "Resting heart rate",
  respiratory_rate: "Respiratory rate",
};

function metricTitle(id: string): string {
  return METRIC_TITLES[id] ?? titleFromId(id);
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function textValue(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

// Sentence case, like the names above: "custom.metric_name" -> "Metric name".
function titleFromId(id: string): string {
  const words = (id.includes(".") ? (id.split(".").at(-1) ?? id) : id).split("_").filter(Boolean);
  const text = words.join(" ");
  return (text[0]?.toUpperCase() ?? "") + text.slice(1);
}

export function userFindingTitle(finding: Finding, tr = english): string {
  if (finding.finding_type === "recovery_score") return tr("Recovery score");
  const metric = finding.metric;
  if (!metric) return tr("Health signal");
  // A relationship is stored as "a~b": name both sides.
  if (metric.includes("~")) {
    const [a, b] = metric.split("~");
    return tr("{0} and {1}", tr.label(metricTitle(a)), tr.label(metricTitle(b)).toLowerCase());
  }
  return tr.label(metricTitle(metric));
}

export type RecoveryEvidence = {
  score: number;
  inputCount: number;
  inputTotal: number;
  evidenceLevel: "partial" | "complete";
};

// Recovery formula v2 is the first version with an explicit minimum-evidence
// contract. Persisted v1/thin findings may still exist after an upgrade; never
// let them drive the authoritative Today instrument.
export function recoveryEvidence(finding: Finding | undefined): RecoveryEvidence | null {
  if (!finding || finding.finding_type !== "recovery_score") return null;
  const data = finding.structured_data ?? {};
  const score = numberValue(data.score);
  const inputCount = numberValue(data.input_count);
  const inputTotal = numberValue(data.input_total);
  const formulaVersion = numberValue(data.formula_version);
  const evidenceLevel = textValue(data.evidence_level);
  if (
    score === null ||
    score < 0 ||
    score > 100 ||
    inputCount === null ||
    inputTotal === null ||
    formulaVersion !== 2 ||
    inputCount < 3 ||
    inputTotal < inputCount ||
    (evidenceLevel !== "partial" && evidenceLevel !== "complete")
  ) {
    return null;
  }
  return { score: Math.round(score), inputCount, inputTotal, evidenceLevel };
}

export function findingGroupId(finding: Finding): FindingGroupId {
  const type = finding.finding_type ?? "";
  const severity = (finding.severity ?? "").toLowerCase();
  const direction = textValue(finding.structured_data?.direction)?.toLowerCase();
  const delta = numberValue(finding.structured_data?.delta_pct_vs_baseline);
  const score = numberValue(finding.structured_data?.score);

  if (type === "anomaly" || severity === "warning" || severity === "critical" || severity === "high") {
    return "needs-attention";
  }

  if (type === "recovery_score") return score !== null && score < 55 ? "watching" : "improving";

  if (type === "trend") {
    if (direction === "up" || (delta !== null && delta > 0)) return "improving";
    return "watching";
  }

  if (type === "correlation") return "watching";
  return "background";
}

export function userFindingSummary(finding: Finding, tr = english): string {
  const data = finding.structured_data ?? {};
  const type = finding.finding_type ?? "";

  if (type === "anomaly") {
    const direction = textValue(data.direction) === "down" ? "below" : "above";
    const magnitude = numberValue(data.magnitude);
    return tr("Outside your usual range{0}, {1} baseline.", magnitude !== null ? tr(" by {0} z", tr.decimal(Math.abs(magnitude).toFixed(1))) : "", tr.label(direction));
  }

  if (type === "trend") {
    const direction = textValue(data.direction);
    const days = numberValue(data.period_days);
    return tr("{0} movement{1}.", direction === "down" ? tr("Downward") : tr("Upward"), days ? tr(" over {0} days", Math.round(days)) : "");
  }

  if (type === "correlation") {
    const coefficient = numberValue(data.coefficient);
    return tr("Moves with another signal{0}.", coefficient !== null ? `, r=${tr.decimal(coefficient.toFixed(2))}` : "");
  }

  if (type === "recovery_score") {
    const score = numberValue(data.score);
    return score !== null ? tr("Current recovery score {0}.", Math.round(score)) : tr("Recovery context from recent signals.");
  }

  const avg = numberValue(data.avg);
  const delta = numberValue(data.delta_pct_vs_baseline);
  if (avg !== null || delta !== null) {
    return [
      avg !== null ? tr("Average {0}", tr.decimal(avg.toFixed(1))) : null,
      delta !== null ? tr("{0} vs baseline", percentChangePhrase(delta, undefined, tr)) : null,
    ]
      .filter(Boolean)
      .join(", ");
  }

  return tr("Computed from local observations.");
}

export function findingProofLine(finding: Finding, tr = english): string {
  const type = finding.finding_type ?? "";
  const data = finding.structured_data ?? {};

  if (type === "anomaly") return tr("{0} severity, deviated from baseline.", tr.label(finding.severity ?? tr("Flagged")));

  if (type === "trend") {
    const p = numberValue(data.p_value);
    return p !== null ? tr("Statistically meaningful trend, {0}.", pValueLabel(p, tr)) : tr("Sustained multi-day direction.");
  }

  if (type === "correlation") {
    const p = numberValue(data.p_value);
    return p !== null ? tr("Cross-signal relationship, {0}.", pValueLabel(p, tr)) : tr("Cross-signal relationship.");
  }

  if (type === "recovery_score") return tr("Derived from the recovery scoring engine.");
  return tr("Period rollup against baseline.");
}

function dateValue(finding: Finding): number {
  const value = finding.created_at ? new Date(finding.created_at).getTime() : NaN;
  return Number.isFinite(value) ? value : 0;
}

function scoreRange(findings: Finding[]): { latest: number | null; min: number | null; max: number | null } {
  const ordered = [...findings].sort((a, b) => dateValue(b) - dateValue(a));
  const scores = findings
    .map((finding) => numberValue(finding.structured_data?.score))
    .filter((score): score is number => score !== null);

  return {
    latest: numberValue(ordered[0]?.structured_data?.score),
    min: scores.length ? Math.min(...scores) : null,
    max: scores.length ? Math.max(...scores) : null,
  };
}

export function displayItemsForFindings(findings: Finding[], tr = english): FindingDisplayItem[] {
  const recovery = findings.filter((finding) => finding.finding_type === "recovery_score");

  if (recovery.length < 5) {
    return findings.map((finding) => ({
      kind: "finding",
      key: `finding-${finding.id}`,
      finding,
      count: 1,
    }));
  }

  const recoveryIds = new Set(recovery.map((finding) => finding.id));
  const { latest, min, max } = scoreRange(recovery);
  const range =
    min !== null && max !== null
      ? tr("Range {0}-{1}.", Math.round(min), Math.round(max))
      : tr("Individual snapshots retained.");
  const summary =
    latest !== null
      ? tr("{0} recovery checks. Latest score {1}. {2}", recovery.length, Math.round(latest), range)
      : tr("{0} recovery checks. {1}", recovery.length, range);
  const cluster: FindingDisplayItem = {
    kind: "cluster",
    key: "cluster-recovery-score",
    title: tr("Recovery score history"),
    summary,
    proof: tr("Derived from the recovery scoring engine. Open details to inspect each snapshot."),
    count: recovery.length,
    findings: recovery,
  };

  const items: FindingDisplayItem[] = [];
  let inserted = false;

  for (const finding of findings) {
    if (!recoveryIds.has(finding.id)) {
      items.push({ kind: "finding", key: `finding-${finding.id}`, finding, count: 1 });
      continue;
    }

    if (!inserted) {
      items.push(cluster);
      inserted = true;
    }
  }

  return items;
}

export function groupFindingsForDisplay(findings: Finding[]): FindingDisplayGroup[] {
  const map = new Map<FindingGroupId, Finding[]>();
  for (const group of GROUPS) map.set(group.id, []);
  for (const finding of findings) map.get(findingGroupId(finding))?.push(finding);
  return GROUPS.map((group) => ({ ...group, findings: map.get(group.id) ?? [] }));
}

// ── FindingCard presentation (the ONE card grammar) ───────────────────
// Pure mapping from a computed FindingCard to its rendered chips + labels. The
// component is a thin shell over these; tests pin the honest formatting here.

// Tone maps onto the semantic token classes (fc-chip-*). Direction is NOT toned
// good/bad - up HRV is good, up resting-HR is not; the card never colors a
// change as a verdict. Only confidence + coverage carry a quality tone.
export type CardChipTone = "good" | "warn" | "neutral" | "muted";

export type CardChip = {
  key: string;
  label: string;
  value: string;
  tone: CardChipTone;
};

const DIRECTION_ARROW: Record<string, string> = { up: "↑", down: "↓", flat: "→" };

const EFFECT_SYMBOL: Record<string, string> = {
  z_score: "z",
  spearman_rho: "ρ",
  pearson_r: "r",
  slope_per_day: "slope",
  cohens_d: "d",
};

function fmtNum(value: number, digits = 1): string {
  return Number(value.toFixed(digits)).toString();
}

// Direction word (or arrow) plus an absolute magnitude. A signed percent is
// only used when no direction is shown ("changed by -1.7%", not "↓ -1.7%").
export function percentChangePhrase(delta: number, digits = 1, tr = english): string {
  const rendered = Math.abs(delta).toFixed(digits);
  if (Number(rendered) === 0) return tr("unchanged ({0}%)", tr.decimal(rendered));
  if (delta > 0) return tr("increased by {0}%", tr.decimal(rendered));
  return tr("decreased by {0}%", tr.decimal(rendered));
}

function formatDeltaNumber(value: number, digits: number, direction: string | null): string {
  const magnitude = fmtNum(Math.abs(value), digits);
  if (magnitude === "0") return direction ? "→ 0" : "0";
  if (direction === (value > 0 ? "up" : "down")) return `${DIRECTION_ARROW[direction]} ${magnitude}`;
  return `${value > 0 ? "+" : "-"}${magnitude}`;
}

// "z = 2.1", "ρ = 0.62", "slope 0.34/day" - method-tagged so a coefficient is
// never mistaken for a standardized difference.
export function effectSizeText(effect: CardEffectSize, tr = english): string | null {
  if (effect.value == null) return null;
  const kind = effect.kind ?? "";
  const symbol = EFFECT_SYMBOL[kind];
  if (kind === "slope_per_day") return tr("slope {0}/day", tr.decimal(fmtNum(effect.value, 2)));
  if (symbol) return `${symbol} = ${tr.decimal(fmtNum(effect.value, 2))}`;
  return tr.decimal(fmtNum(effect.value, 2));
}

export function confidenceTone(confidence: FindingCard["confidence"]): CardChipTone {
  if (confidence === "high") return "good";
  if (confidence === "medium") return "neutral";
  return "muted";
}

// The chip row: delta, effect size, coverage, confidence, window-n - each only
// when the computed card carries it (a thin card renders fewer chips honestly).
export function findingCardChips(card: FindingCard, tr = english): CardChip[] {
  const chips: CardChip[] = [];

  const delta = card.delta;
  if (delta) {
    // Explicit narrowing (not `delta.absolute!`): a percentage delta wins, an
    // absolute-only delta carries its unit, and a delta with neither adds no chip.
    // A direction arrow takes the absolute magnitude so the chip never reads "↓ -1.7%".
    let value: string | null = null;
    if (delta.pct != null) {
      value = `${formatDeltaNumber(delta.pct, 1, delta.direction)}%`;
    } else if (delta.absolute != null) {
      const number = formatDeltaNumber(delta.absolute, 2, delta.direction);
      value = `${number}${delta.unit ? ` ${tr.label(delta.unit)}` : ""}`;
    }
    if (value != null) chips.push({ key: "delta", label: tr("vs baseline"), value: tr.decimal(value), tone: "neutral" });
  }

  if (card.effect_size) {
    const text = effectSizeText(card.effect_size, tr);
    if (text) {
      const label = card.effect_size.label ? tr("{0} effect", tr.label(card.effect_size.label)) : tr("effect size");
      chips.push({ key: "effect", label, value: text, tone: "neutral" });
    }
    if (card.effect_size.p_value != null) {
      chips.push({
        key: "p",
        label: "significance",
        value: pValueLabel(card.effect_size.p_value, tr),
        tone: "neutral",
      });
    }
  }

  if (card.current_window?.n != null) {
    chips.push({
      key: "n",
      label: "window",
      value: `n = ${card.current_window.n}`,
      tone: "neutral",
    });
  }

  const coverage = card.coverage;
  if (coverage && (coverage.is_sufficient != null || coverage.observation_count != null)) {
    const value =
      coverage.observation_count != null
        ? tr("{0} obs", coverage.observation_count)
        : coverage.is_sufficient
          ? tr("sufficient")
          : tr("thin");
    chips.push({
      key: "coverage",
      label: "coverage",
      value,
      tone: coverage.is_sufficient === false ? "warn" : "good",
    });
  }

  if (card.confidence) {
    chips.push({
      key: "confidence",
      label: "confidence",
      value: tr.label(card.confidence),
      tone: confidenceTone(card.confidence),
    });
  }

  return chips;
}

// A card whose metric is a correlation pair ("a~b") has no single series to
// plot; the component skips the proof figure instead of drawing a wrong one.
export function cardMetricIsPlottable(metric: string): boolean {
  return Boolean(metric) && !metric.includes("~");
}
