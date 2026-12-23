import { describe, expect, test } from "bun:test";

import type { Finding, FindingCard } from "./api";
import {
  cardMetricIsPlottable,
  confidenceTone,
  currentCard,
  effectSizeText,
  findingCardChips,
  groupFindingsForDisplay,
  percentChangePhrase,
  recoveryEvidence,
  userFindingSummary,
  userFindingTitle,
} from "./findingPresentation";

const card = (overrides: Partial<FindingCard> = {}): FindingCard => ({
  schema_version: 1,
  claim: overrides.claim ?? "resting heart rate ran +5.8% vs your 30-day baseline",
  metric: overrides.metric ?? "vital.resting_heart_rate",
  finding_type: overrides.finding_type ?? "summary",
  current_window: overrides.current_window ?? null,
  baseline_window: overrides.baseline_window ?? null,
  delta: overrides.delta ?? null,
  effect_size: overrides.effect_size ?? null,
  coverage: overrides.coverage ?? null,
  sources: overrides.sources ?? [],
  confidence: overrides.confidence ?? null,
  limitations: overrides.limitations ?? [],
  confounders: overrides.confounders ?? [],
  next_question: overrides.next_question ?? null,
});

const finding = (overrides: Partial<Finding>): Finding => ({
  id: overrides.id ?? 1,
  finding_type: overrides.finding_type ?? "summary",
  metric: overrides.metric ?? "vital.hrv_sdnn",
  severity: overrides.severity ?? null,
  structured_data: overrides.structured_data ?? {},
  created_at: overrides.created_at ?? "2026-07-03T10:00:00Z",
  card: overrides.card ?? null,
  schema_version: overrides.schema_version ?? 0,
});

describe("finding presentation", () => {
  test("groups actionable items ahead of background evidence", () => {
    const grouped = groupFindingsForDisplay([
      finding({ id: 1, finding_type: "summary", metric: "vital.resting_heart_rate" }),
      finding({ id: 2, finding_type: "anomaly", metric: "vital.hrv_sdnn", severity: "warning" }),
      finding({ id: 3, finding_type: "trend", metric: "activity.steps", structured_data: { direction: "up" } }),
      finding({ id: 4, finding_type: "recovery_score", metric: "recovery" }),
    ]);

    expect(grouped.map((group) => group.id)).toEqual([
      "needs-attention",
      "improving",
      "watching",
      "background",
    ]);
    expect(grouped[0].findings.map((item) => item.id)).toEqual([2]);
    expect(grouped[1].findings.map((item) => item.id)).toEqual([3, 4]);
    expect(grouped[3].findings.map((item) => item.id)).toEqual([1]);
  });

  test("turns engine metric ids into readable titles", () => {
    expect(userFindingTitle(finding({ metric: "vital.hrv_sdnn" }))).toBe("Heart rate variability (SDNN)");
    expect(userFindingTitle(finding({ metric: "vital.hrv_rmssd" }))).toBe("Heart rate variability (RMSSD)");
    expect(userFindingTitle(finding({ metric: "activity.steps" }))).toBe("Steps");
    expect(userFindingTitle(finding({ metric: "custom.metric_name" }))).toBe("Metric name");
    // Short names the trend and anomaly checks store, and "a~b" relationships.
    expect(userFindingTitle(finding({ metric: "hrv" }))).toBe("Heart rate variability (SDNN)");
    expect(userFindingTitle(finding({ metric: "heart_rate" }))).toBe("Heart rate");
    expect(userFindingTitle(finding({ metric: "activity.steps~activity.active_energy" }))).toBe(
      "Steps and active energy",
    );
    expect(userFindingTitle(finding({ metric: "vital.heart_rate~vital.hrv_sdnn" }))).toBe(
      "Heart rate and heart rate variability (SDNN)",
    );
  });

  test("accepts only evidence-qualified recovery findings for the hero", () => {
    expect(
      recoveryEvidence(
        finding({
          finding_type: "recovery_score",
          structured_data: {
            score: 68,
            formula_version: 2,
            input_count: 3,
            input_total: 5,
            evidence_level: "partial",
          },
        }),
      ),
    ).toEqual({ score: 68, inputCount: 3, inputTotal: 4, evidenceLevel: "partial" });

    expect(
      recoveryEvidence(
        finding({
          finding_type: "recovery_score",
          structured_data: { score: 91, signals_available: ["hrv"] },
        }),
      ),
    ).toBeNull();

    expect(
      recoveryEvidence(
        finding({
          finding_type: "recovery_score",
          structured_data: {
            score: 140,
            formula_version: 2,
            input_count: 3,
            input_total: 5,
            evidence_level: "partial",
          },
        }),
      ),
    ).toBeNull();
  });
});

describe("finding card presentation", () => {
  test("labels effect size by its statistical method", () => {
    expect(effectSizeText({ value: 2.14, kind: "z_score", label: "small", p_value: null })).toBe(
      "z = 2.14",
    );
    expect(
      effectSizeText({ value: 0.618, kind: "spearman_rho", label: "moderate", p_value: 0.02 }),
    ).toBe("ρ = 0.62");
    expect(
      effectSizeText({ value: 0.34, kind: "slope_per_day", label: null, p_value: null }),
    ).toBe("slope 0.34/day");
    expect(effectSizeText({ value: null, kind: "z_score", label: null, p_value: null })).toBeNull();
  });

  test("maps confidence onto a calm quality tone (never a verdict color)", () => {
    expect(confidenceTone("high")).toBe("good");
    expect(confidenceTone("medium")).toBe("neutral");
    expect(confidenceTone("low")).toBe("muted");
    expect(confidenceTone(null)).toBe("muted");
  });

  test("builds chips only from the fields a card actually carries", () => {
    const chips = findingCardChips(
      card({
        delta: { absolute: null, pct: 5.8, unit: null, direction: "up" },
        effect_size: { value: 2.1, kind: "z_score", label: "small", p_value: 0.008 },
        current_window: { label: "last 14 days", start: null, end: null, n: 14 },
        coverage: {
          is_sufficient: true,
          observation_count: 42,
          days_with_data: null,
          days_until_sufficient: null,
          note: null,
        },
        confidence: "high",
      }),
    );
    const byKey = Object.fromEntries(chips.map((c) => [c.key, c]));
    expect(byKey.delta.value).toBe("↑ 5.8%");
    expect(byKey.effect.value).toBe("z = 2.1");
    expect(byKey.effect.label).toBe("small effect");
    expect(byKey.p.value).toBe("p = 0.008");
    expect(byKey.n.value).toBe("n = 14");
    expect(byKey.coverage.value).toBe("42 obs");
    expect(byKey.coverage.tone).toBe("good");
    expect(byKey.confidence.tone).toBe("good");
  });

  test("a thin card renders no chips rather than fabricating them", () => {
    expect(findingCardChips(card())).toEqual([]);
  });

  test("renders an absolute-only delta (no pct) with its unit and sign", () => {
    const down = Object.fromEntries(
      findingCardChips(
        card({ delta: { absolute: -0.42, pct: null, unit: "kg", direction: "down" } }),
      ).map((c) => [c.key, c]),
    );
    expect(down.delta.value).toBe("↓ 0.42 kg");

    const up = Object.fromEntries(
      findingCardChips(
        card({ delta: { absolute: 1.5, pct: null, unit: null, direction: null } }),
      ).map((c) => [c.key, c]),
    );
    expect(up.delta.value).toBe("+1.5");
  });

  test("flags an insufficient-coverage card with a caution tone", () => {
    const chips = findingCardChips(
      card({
        coverage: {
          is_sufficient: false,
          observation_count: null,
          days_with_data: null,
          days_until_sufficient: 3,
          note: null,
        },
      }),
    );
    expect(chips[0]).toMatchObject({ key: "coverage", value: "thin", tone: "warn" });
  });

  test("summary text uses a direction word with an absolute percent", () => {
    const summary = (delta: number) =>
      userFindingSummary(
        finding({
          finding_type: "summary",
          structured_data: { avg: 58, delta_pct_vs_baseline: delta },
        }),
      );
    expect(summary(-1.7)).toBe("Average 58.0, decreased by 1.7% vs baseline");
    expect(summary(4.2)).toBe("Average 58.0, increased by 4.2% vs baseline");
    expect(summary(0)).toBe("Average 58.0, unchanged (0.0%) vs baseline");
  });

  test("percent phrases and chips agree for negative, positive, and zero deltas", () => {
    expect(percentChangePhrase(-1.7)).toBe("decreased by 1.7%");
    expect(percentChangePhrase(1.7)).toBe("increased by 1.7%");
    expect(percentChangePhrase(0)).toBe("unchanged (0.0%)");
    expect(percentChangePhrase(-0.04)).toBe("unchanged (0.0%)");

    const chip = (pct: number, direction: "up" | "down" | "flat" | null) =>
      findingCardChips(
        card({ delta: { absolute: null, pct, unit: null, direction } }),
      ).find((item) => item.key === "delta")?.value;

    expect(chip(-1.7, "down")).toBe("↓ 1.7%");
    expect(chip(4.2, "up")).toBe("↑ 4.2%");
    expect(chip(0, "flat")).toBe("→ 0%");
    expect(chip(-0.04, "down")).toBe("→ 0%");
    expect(chip(-1.7, "up")).toBe("-1.7%");
    // No direction word: a signed number is the whole statement.
    expect(chip(-1.7, null)).toBe("-1.7%");
    expect(chip(4.2, null)).toBe("+4.2%");
    expect(chip(0, null)).toBe("0%");
  });

  test("an old relationship card loses its false day count and its non-question", () => {
    const rationale = "Both metrics are behaviors you control directly, so there's no independent outcome to measure the change against.";
    const old = card({
      metric: "activity.steps~activity.active_energy",
      finding_type: "correlation",
      current_window: { label: "last 90 days", start: null, end: null, n: 90 },
      limitations: ["correlation is not causation"],
      next_question: { prose: rationale, experiment_candidate: null },
    });
    const shown = currentCard(old);
    expect(findingCardChips(shown)).toEqual([]);
    expect(shown.next_question).toBeNull();
    expect(shown.limitations).toEqual(["correlation is not causation", rationale]);
  });

  test("the days with data are a number of their own", () => {
    const shown = currentCard(
      card({
        metric: "activity.steps~activity.active_energy",
        finding_type: "correlation",
        current_window: { label: "last 90 days", start: null, end: null, n: 61 },
        coverage: { is_sufficient: null, observation_count: null, days_with_data: 61, days_until_sufficient: null, note: null },
      }),
    );
    expect(findingCardChips(shown).map(({ label, value }) => [label, value])).toEqual([["days with data", "61"]]);
  });

  test("a recovery card stored by an older version says in words what it used", () => {
    const shown = currentCard(
      card({
        claim: "Recovery score 80",
        metric: "recovery",
        finding_type: "recovery_score",
        coverage: { is_sufficient: true, observation_count: 3, days_with_data: null, days_until_sufficient: null, note: "3 of 5 recovery inputs available" },
        limitations: [
          "temperature unavailable",
          "sleep_efficiency unavailable",
          "Input completeness does not establish clinical validity or calibrated confidence.",
        ],
        next_question: { prose: "Which input is moving recovery most — sleep, HRV, or resting heart rate?", experiment_candidate: null },
      }),
    );
    expect(shown.coverage?.note).toBe("3 of 4 signals available");
    expect(shown.limitations).toEqual([
      "The score uses heart rate variability, resting heart rate, respiratory rate and temperature. Sleep is not part of it.",
      "Temperature was not available for this score.",
      "The score compares you with your own earlier readings. It is not a medical measurement.",
    ]);
    expect(shown.next_question?.prose).toBe(
      "Which signal moved the score most: heart rate variability, resting heart rate, respiratory rate or temperature?",
    );
    expect(currentCard(shown)).toEqual(shown);
  });

  test("a correlation-pair metric is not plottable as one series", () => {
    expect(cardMetricIsPlottable("vital.hrv_sdnn")).toBe(true);
    expect(cardMetricIsPlottable("vital.hrv_sdnn~vital.resting_heart_rate")).toBe(false);
    expect(cardMetricIsPlottable("")).toBe(false);
  });
});
