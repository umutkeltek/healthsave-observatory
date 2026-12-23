import { english } from "./pageText";
import type { CardEffectSize, Finding, FindingCard } from "./api";
import { pValueLabel } from "./format";
import { RECOVERY_SIGNALS, RECOVERY_SIGNALS_NOTE } from "./recoveryState";

export type FindingGroupId = "needs-attention" | "improving" | "watching" | "background";

export type FindingDisplayGroup = {
  id: FindingGroupId;
  title: string;
  description: string;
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
  "sleep.duration": "Sleep duration",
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

export function metricTitle(id: string): string {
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

// "Heart rate variability (SDNN)" inside a sentence; a short name such as "VO2" stays.
export function lowerFirst(text: string): string {
  return /^\S+[A-Z0-9]/.test(text) ? text : text.charAt(0).toLowerCase() + text.slice(1);
}

export function userFindingTitle(finding: Finding, tr = english): string {
  if (finding.finding_type === "recovery_score") return tr("Recovery score");
  const metric = finding.metric;
  if (!metric) return tr("Health signal");
  // A relationship is stored as "a~b": name both sides.
  if (metric.includes("~")) {
    const [a, b] = metric.split("~");
    return tr("{0} and {1}", tr.label(metricTitle(a)), lowerFirst(tr.label(metricTitle(b))));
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
  // Stored totals count sleep as a fifth input, which this formula never reads.
  return { score: Math.round(score), inputCount, inputTotal: RECOVERY_SIGNALS, evidenceLevel };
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

// The days that hold data, not only the length of the period. Rows stored by
// an older version do not say how many there were.
function periodPhrase(data: Record<string, unknown>, tr = english): string {
  const period = numberValue(data.period_days);
  const days = numberValue(data.days_with_data);
  if (period === null) return "";
  return days === null
    ? tr(" over the last {0} days", period)
    : tr(", on {0} days with data in the last {1}", days, period);
}

export function userFindingSummary(finding: Finding, tr = english): string {
  const data = finding.structured_data ?? {};
  const type = finding.finding_type ?? "";

  const direction = textValue(data.direction);
  const coefficient = numberValue(data.coefficient);
  if (type === "trend" && direction) {
    return tr("{0}{1}.", direction === "down" ? tr("Went down") : tr("Went up"), periodPhrase(data, tr));
  }
  if (type === "correlation" && coefficient !== null) {
    return tr(
      "{0}{1}.",
      coefficient < 0 ? tr("They moved in opposite directions") : tr("They moved together"),
      periodPhrase(data, tr),
    );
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

export function groupFindingsForDisplay(findings: Finding[]): FindingDisplayGroup[] {
  const map = new Map<FindingGroupId, Finding[]>();
  for (const group of GROUPS) map.set(group.id, []);
  for (const finding of findings) map.get(findingGroupId(finding))?.push(finding);
  return GROUPS.map((group) => ({ ...group, findings: map.get(group.id) ?? [] }));
}

const OLD_WARNING_QUESTION =
  /^Does (.+) return toward baseline over the next few days, or is this the start of a new regime\?$/;

const OLD_RECOVERY_LIMITATIONS: Record<string, string[]> = {
  "sleep_efficiency unavailable": [],
  "hrv unavailable": ["Heart rate variability was not available for this score."],
  "resting_heart_rate unavailable": ["Resting heart rate was not available for this score."],
  "respiratory_rate unavailable": ["Respiratory rate was not available for this score."],
  "temperature unavailable": ["Temperature was not available for this score."],
  "Input completeness does not establish clinical validity or calibrated confidence.": [
    "The score compares you with your own earlier readings. It is not a medical measurement.",
  ],
};

// Cards keep the words of the version that stored them. This gives a stored
// card the words the server writes today; its numbers stay as they are.
export function currentCard(card: FindingCard): FindingCard {
  let { current_window: window, coverage, limitations, next_question: question } = card;
  if (card.finding_type === "recovery_score") {
    const note = coverage?.note?.replace(/^(\d+) of 5 recovery inputs available$/, `$1 of ${RECOVERY_SIGNALS} signals available`);
    if (coverage && note) coverage = { ...coverage, note };
    if (limitations.includes("sleep_efficiency unavailable")) {
      limitations = [RECOVERY_SIGNALS_NOTE, ...limitations.flatMap((line) => OLD_RECOVERY_LIMITATIONS[line] ?? [line])];
    }
    if (question?.prose === "Which input is moving recovery most — sleep, HRV, or resting heart rate?") {
      question = {
        ...question,
        prose:
          "Which signal moved the score most: heart rate variability, resting heart rate, respiratory rate or temperature?",
      };
    }
  }
  if (card.finding_type === "correlation") {
    // An older version gave the length of the period as the number of days.
    if (window && card.coverage?.days_with_data == null) window = { ...window, n: null };
    // It also asked "next question" with the reason why there is no test to run.
    if (question && !question.experiment_candidate) {
      limitations = [...limitations, question.prose];
      question = null;
    }
    // And it proposed 28 days of ABAB, which the test of a habit replaced.
    const pair = question?.experiment_candidate;
    if (question?.prose.startsWith("Worth an experiment — ") && pair?.lever && pair.outcome) {
      const name = (id: string) => lowerFirst(metricTitle(id));
      question = { ...question, prose: `Does your ${name(pair.outcome)} change when you change your ${name(pair.lever)}?` };
    }
  }
  if (question) {
    const prose = question.prose.replace(
      OLD_WARNING_QUESTION,
      "Does $1 return to your usual range over the next few days?",
    );
    question = { ...question, prose };
  }
  return { ...card, current_window: window, coverage, limitations, next_question: question };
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

  const days = card.coverage?.days_with_data;
  if (days != null) {
    chips.push({ key: "days", label: "days with data", value: String(days), tone: "neutral" });
  } else if (card.current_window?.n != null) {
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
