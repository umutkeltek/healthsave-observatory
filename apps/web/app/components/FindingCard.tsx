import { english } from "../lib/pageText";
import { isOldReading } from "../lib/dataAge";
// The FindingCard - the ONE card grammar the product speaks: a plain-language
// claim as the headline, PROOF IN PLACE (the finding's metric drawn against its
// own baseline via BaselineRibbon), the computed delta/effect/coverage/
// confidence chips and the limitations + confounders behind drilldowns, and the
// next-question CTA (promotable to an experiment when the card carries a
// candidate). Every value is Brain-1 computed content; nothing here is narrated.
//
// Split in two: the async `FindingCard` fetches the proof series server-side
// (safe* degradation - a missing series drops the figure, never the card); the
// pure `FindingCardView` renders from props so it unit-tests and renders
// standalone.

import type { ReactNode } from "react";

import { type AnalyticalTimeBasis, localDate, readingDateLabel, UTC_TIME_BASIS } from "../lib/analyticalTime";
import type { Finding, FindingCard as FindingCardModel, MetricSeries } from "../lib/api";
import type { FindingGroup } from "../lib/findingGroups";
import {
  cardMetricIsPlottable,
  currentCard,
  findingCardChips,
  userFindingTitle,
} from "../lib/findingPresentation";
import { experimentHref } from "../lib/experimentPrefill";
import { BaselineRibbon } from "./BaselineRibbon";
import { FindingRows } from "./FindingRows";

// The proof-figure window. Exported so FindingsSections can resolve the series
// for EVERY card in one batched /api/v2/series call (see the pure FindingCard
// below) instead of one uncached fetch per card.
export const PROOF_RANGE = "30d";

function fmtDate(iso: string | null, basis: AnalyticalTimeBasis, tr = english): string {
  if (!iso) return "";
  return localDate(iso, basis, tr, { month: "short", day: "numeric" });
}

// A per-card label so N proof ribbons are distinguishable to assistive tech
// (the ribbon's default label is identical for every figure on the page).
function proofAriaLabel(card: FindingCardModel, claim: string, tr = english): string {
  return tr("{0} — proof for: {1}", card.metric, claim);
}

type ViewProps = {
  card: FindingCardModel;
  // Proof series (resolved by the async wrapper; omit to render claim-only).
  values?: number[] | null;
  // The first and the last date the chart draws.
  axis?: [string, string];
  hoverLabels?: string[];
  unit?: string | null;
  live?: boolean;
  createdAt?: string | null;
  basis?: AnalyticalTimeBasis;
  // Optional overrides for surfaces whose metric is not an ontology series
  // (e.g. a LOINC lab marker): a caller-supplied title and proof figure.
  title?: string;
  figure?: ReactNode;
  // Replaces the stored claim when the card stands for several stored rows.
  claim?: string;
  rows?: ReactNode;
  // The page of one finding opens its numbers; a list keeps them folded.
  numbersOpen?: boolean;
};

export function FindingCardView({ tr = english,
  card,
  values,
  axis,
  hoverLabels,
  unit,
  live,
  createdAt,
  basis = UTC_TIME_BASIS,
  title,
  figure,
  claim = tr.report(card.claim),
  rows,
  numbersOpen = false,
}: ViewProps & { tr?: typeof english }) {
  const chips = findingCardChips(card, tr);
  const plottable = values && values.length >= 2 && cardMetricIsPlottable(card.metric);
  const nq = card.next_question;
  const href = experimentHref(nq?.experiment_candidate ?? null);
  const drilldown = card.limitations.length > 0 || card.confounders.length > 0;

  return (
    <article className="card fc">
      <header className="fc-head">
        <span className="fc-metric">
          {title ?? userFindingTitle({ ...FALLBACK_FINDING, metric: card.metric, finding_type: card.finding_type }, tr)}
        </span>
        {createdAt && <span className="fc-when mono">{fmtDate(createdAt, basis, tr)}</span>}
      </header>

      <h3 className="fc-claim">{claim}</h3>

      {figure ? (
        <div className="fc-fig">{figure}</div>
      ) : plottable ? (
        <div className="fc-fig">
          <BaselineRibbon tr={tr}
            values={values as number[]}
            anomalies={[]}
            axis={axis}
            hoverLabels={hoverLabels}
            unit={unit}
            live={live}
            ariaLabel={proofAriaLabel(card, claim, tr)}
          />
        </div>
      ) : card.finding_type === "recovery_score" ? null : (
        <p className="fc-nofig">
          {cardMetricIsPlottable(card.metric)
            ? tr("The chart for these days could not be drawn.")
            : tr("A relationship between two signals — see the pair on Relationships.")}
        </p>
      )}

      {rows}

      {chips.length > 0 && (
        <details className="fc-drill" open={numbersOpen}>
          <summary>{tr("The numbers behind this")}</summary>
          <ul className="fc-chips">
            {chips.map((chip) => (
              <li key={chip.key} className={`fc-chip fc-chip-${chip.tone}`}>
                <span className="fc-chip-k">{tr.label(chip.label)}</span>
                <span className="fc-chip-v mono">{chip.value}</span>
              </li>
            ))}
          </ul>
          {card.effect_size?.kind === "z_score" && (
            <p className="fc-note">
              {tr("Your usual range is the average of the days before, give or take one standard deviation (z = 1). The reading is this many standard deviations away from that average.")}
            </p>
          )}
        </details>
      )}

      {drilldown && (
        <details className="fc-drill">
          <summary>{tr("Limitations & confounders")}</summary>
          {card.confounders.length > 0 && (
            <ul className="fc-confounders">
              {card.confounders.map((c) => (
                <li key={`${c.kind}-${c.description}`}>
                  <span className="fc-confounder-kind">{tr.label(c.kind.replace(/_/g, " "))}</span>
                  <span>{tr.report(c.description)}</span>
                </li>
              ))}
            </ul>
          )}
          {card.limitations.length > 0 && (
            <ul className="fc-limitations">
              {card.limitations.map((l) => (
                <li key={l}>{tr.report(l)}</li>
              ))}
            </ul>
          )}
        </details>
      )}

      {nq && (
        <div className="fc-next">
          <span className="fc-next-label">{tr("Next question")}</span>
          <p className="fc-next-prose">{tr.report(nq.prose)}</p>
          {href && (
            <a className="btn fc-next-cta" href={href}>
              {tr("Propose an experiment →")}
            </a>
          )}
        </div>
      )}
    </article>
  );
}

// userFindingTitle only reads metric + finding_type; the rest is filler so the
// FindingCardView can reuse the existing title mapping without a Finding row.
const FALLBACK_FINDING = {
  id: 0,
  metric: null,
  finding_type: null,
  severity: null,
  structured_data: {},
  created_at: null,
  card: null,
  schema_version: 0,
} satisfies Finding;

// Derive the proof-figure props from an ALREADY-resolved series (or null). The
// series is fetched once, in a batch, by the caller (FindingsSections) — this
// component no longer does its own fetch, so a page of cards costs one series
// request, not N. A missing series (unreachable backend, correlation-pair
// metric, or thin window) drops the figure only; the card still renders.
function proofFigureProps(card: FindingCardModel, series: MetricSeries | null, basis: AnalyticalTimeBasis, tr = english) {
  if (!series || !cardMetricIsPlottable(card.metric)) {
    return { values: null as number[] | null, axis: undefined as [string, string] | undefined, hoverLabels: undefined as string[] | undefined, unit: null as string | null, live: false };
  }
  const points = series.points.filter((p) => p.value !== null);
  const last = points.at(-1);
  return {
    values: points.map((p) => p.value as number),
    axis: last && ([readingDateLabel(points[0], basis, tr), readingDateLabel(last, basis, tr)] as [string, string]),
    hoverLabels: points.map((p) => readingDateLabel(p, basis, tr, {})),
    unit: series.metric.canonical_unit ?? points.find((p) => p.unit)?.unit ?? null,
    live: !isOldReading(last?.t),
  };
}

// Pure card: the caller resolves the proof series (batched) and passes it in.
export function FindingCard({ tr = english, group, basis, series, numbersOpen }: {
  group: FindingGroup;
  basis: AnalyticalTimeBasis;
  series: MetricSeries | null;
  numbersOpen?: boolean;
} & { tr?: typeof english }) {
  const { finding } = group;
  if (!finding.card) return null; // legacy findings render via EvidenceCard
  const card = currentCard(finding.card);

  const { values, axis, hoverLabels, unit, live } = proofFigureProps(card, series, basis, tr);

  return (
    <FindingCardView tr={tr}
      card={card}
      values={values}
      axis={axis}
      hoverLabels={hoverLabels}
      unit={unit}
      live={live}
      createdAt={group.kind === "event" ? null : finding.created_at}
      claim={group.claim}
      rows={<FindingRows tr={tr} group={group} basis={basis} />}
      numbersOpen={numbersOpen}
      basis={basis}
    />
  );
}
