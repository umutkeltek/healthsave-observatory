import { getPageText } from "../lib/i18n.server";
import { english } from "../lib/pageText";
import type { Metadata } from "next";

import { FindingCardView } from "../components/FindingCard";
import { LabChart } from "../components/LabChart";
import type { AnalyticalTimeBasis } from "../lib/analyticalTime";
import type { LabMarker, LabMarkerDetail, LabSource } from "../lib/api";
import {
  BAND_LABEL,
  BAND_SHORT,
  bandTone,
  changeSentence,
  gapSentence,
  historySentence,
  labRange,
  labSeriesIndex,
  labValue,
  latestResult,
  specimenDate,
  streakSentence,
} from "../lib/labs";
import { safeLabMarker, safeLabs, safeTimeBasis, viewingParticipant } from "../lib/load";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Labs · HealthSave Observatory") };
}
export const revalidate = 30;

type SearchParams = { marker?: string | string[] };

function LabLegend({ tr = english, labs, streamOrder }: { labs: LabSource[]; streamOrder: string[] } & { tr?: typeof english }) {
  return (
    <ul className="labs-legend" aria-label={tr("Labs")}>
      {labs.map((lab) => (
        <li key={lab.stream_id} className="labs-legend-item">
          <span className={`labs-swatch labs-s${labSeriesIndex(streamOrder, lab.stream_id)}`} aria-hidden />
          <span>{lab.lab}</span>
          <span className="labs-legend-count mono">
            {lab.result_count} {tr("result")}{lab.result_count === 1 ? "" : "s"}
          </span>
        </li>
      ))}
    </ul>
  );
}

function MarkerRow({ tr = english,
  marker,
  selected,
  streamOrder,
  basis,
}: {
  marker: LabMarker;
  selected: boolean;
  streamOrder: string[];
  basis: AnalyticalTimeBasis;
} & { tr?: typeof english }) {
  const latest = latestResult(marker);
  if (!latest) return null;
  return (
    <li>
      <a
        className={`labs-row${selected ? " is-selected" : ""}`}
        href={`/labs?marker=${encodeURIComponent(marker.loinc)}`}
        aria-current={selected ? "true" : undefined}
      >
        <span className="labs-row-name">
          <span className="labs-row-title">{tr.label(marker.name)}</span>
          <span className="labs-row-sub">
            {latest.lab} · {specimenDate(latest, basis, tr)}
          </span>
        </span>
        <span className="labs-row-value mono">{labValue(latest, tr)}</span>
        <span className={`labs-verdict labs-verdict-${bandTone(latest.band)}`}>{tr.label(BAND_SHORT[latest.band])}</span>
        <span className="labs-row-spark">
          <LabChart tr={tr}
            results={marker.results}
            basis={basis}
            streamOrder={streamOrder}
            height={34}
            compact
            ariaLabel={tr("{0}: {1} result{2} against each lab's range", tr.label(marker.name), marker.result_count, marker.result_count === 1 ? "" : "s")}
          />
        </span>
      </a>
    </li>
  );
}

function MarkerDetail({ tr = english,
  detail,
  labs,
  streamOrder,
  basis,
}: {
  detail: LabMarkerDetail;
  labs: LabSource[];
  streamOrder: string[];
  basis: AnalyticalTimeBasis;
} & { tr?: typeof english }) {
  const latest = latestResult(detail);
  if (!latest) return null;
  const assessment = detail.assessment;
  const notes = assessment
    ? [
        changeSentence(assessment, detail, basis, tr),
        historySentence(assessment, detail.display_unit, tr),
        streakSentence(assessment, tr),
      ].filter((line): line is string => Boolean(line))
    : [];
  const markerLabs = labs.filter((lab) => detail.results.some((r) => r.stream_id === lab.stream_id));
  const match = detail.cross_match;

  return (
    <section className="labs-detail" aria-labelledby="labs-detail-title">
      <article className="card labs-detail-card">
        <header className="labs-detail-head">
          <div>
            <h3 id="labs-detail-title" className="labs-detail-title">
              {tr.label(detail.name)}
            </h3>
            <p className="labs-detail-latest">
              <span className="labs-detail-value mono">{labValue(latest, tr)}</span>
              <span className={`labs-verdict labs-verdict-${bandTone(latest.band)}`}>{tr.label(BAND_LABEL[latest.band])}</span>
            </p>
            <p className="labs-detail-meta">
              {latest.lab} · {specimenDate(latest, basis, tr)} {tr("· lab range")} {labRange(latest, tr)}
            </p>
          </div>
        </header>

        {notes.length > 0 && (
          <ul className="labs-notes">
            {notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        )}

        <LabChart tr={tr}
          results={detail.results}
          basis={basis}
          streamOrder={streamOrder}
          ariaLabel={tr("{0} over time, each result against its own lab's range", tr.label(detail.name))}
        />
        <LabLegend tr={tr} labs={markerLabs} streamOrder={streamOrder} />

        {detail.gaps.length > 0 && (
          <div className="labs-gaps">
            <h4 className="labs-subhead">{tr("Two labs, close together")}</h4>
            <p className="labs-gaps-intro">
              {tr("Each value is read against its own lab's range. They are shown side by side, not averaged.")}
            </p>
            <ul className="labs-gap-list">
              {detail.gaps.map((gap) => (
                <li key={`${gap.earlier_id}-${gap.later_id}`} className="labs-gap">
                  <div className="labs-gap-pair">
                    <span>
                      <span className="labs-gap-lab">{gap.earlier_lab}</span>{" "}
                      <span className="mono">
                        {labValue({ value: gap.earlier_value, comparator: null, display_unit: detail.display_unit }, tr)}
                      </span>{" "}
                      <span className={`labs-verdict labs-verdict-${bandTone(gap.earlier_band)}`}>
                        {tr.label(BAND_SHORT[gap.earlier_band])}
                      </span>
                    </span>
                    <span>
                      <span className="labs-gap-lab">{gap.later_lab}</span>{" "}
                      <span className="mono">
                        {labValue({ value: gap.later_value, comparator: null, display_unit: detail.display_unit }, tr)}
                      </span>{" "}
                      <span className={`labs-verdict labs-verdict-${bandTone(gap.later_band)}`}>
                        {tr.label(BAND_SHORT[gap.later_band])}
                      </span>
                    </span>
                  </div>
                  <p className="labs-gap-note">{gapSentence(gap, detail.display_unit, tr)}</p>
                </li>
              ))}
            </ul>
          </div>
        )}

        <details className="labs-table-drill">
          <summary>{tr("All")} {detail.result_count} {tr("results")}</summary>
          <div className="labs-table-scroll">
            <table className="labs-table">
              <thead>
                <tr>
                  <th scope="col">{tr("Sample taken")}</th>
                  <th scope="col">{tr("Value")}</th>
                  <th scope="col">{tr("Lab range")}</th>
                  <th scope="col">{tr("Lab")}</th>
                  <th scope="col">{tr("Against its range")}</th>
                </tr>
              </thead>
              <tbody>
                {[...detail.results].reverse().map((result) => (
                  <tr key={result.id}>
                    <td className="mono">{specimenDate(result, basis, tr)}</td>
                    <td className="mono">{labValue(result, tr)}</td>
                    <td className="mono">{labRange(result, tr)}</td>
                    <td>{result.lab}</td>
                    <td>{tr.label(BAND_SHORT[result.band])}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="labs-code mono">
            LOINC {detail.loinc} {tr("· stored as")} {detail.metric_id}
          </p>
        </details>
      </article>

      {match && (
        <div className="labs-cross">
          <h4 className="labs-subhead">
            {tr.label(detail.name)} {tr("and your")} {tr.label(match.related_label)}
          </h4>
          {match.card ? (
            <FindingCardView tr={tr}
              card={match.card}
              basis={basis}
              title={tr("Read together, {0}", match.stream_label ?? tr("one wearable source"))}
              figure={
                <LabChart tr={tr}
                  results={detail.results}
                  basis={basis}
                  streamOrder={streamOrder}
                  height={64}
                  compact
                  ariaLabel={tr("{0} draws compared with your {1}", tr.label(detail.name), tr.label(match.related_label))}
                />
              }
            />
          ) : (
            <p className="card labs-cross-empty">{match.reason}</p>
          )}
        </div>
      )}
    </section>
  );
}

export default async function LabsPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const tr = await getPageText();
  const sp = await searchParams;
  const requested = Array.isArray(sp.marker) ? sp.marker[0] : sp.marker;
  const [overview, basis] = await Promise.all([safeLabs(), safeTimeBasis()]);

  const intro = (
    <div className="prov-intro labs-intro">
      <h2>{tr("Blood tests")}</h2>
      <p>
        {tr("Each marker against the range your lab printed and against your own earlier results. Results from different labs stay separate and are never averaged. This is a record, not a diagnosis.")}
      </p>
      <a className="btn" href="/labs/import">{tr("Import a lab report")}</a>
    </div>
  );

  if (!overview) {
    return (
      <>
        {intro}
        <p className="card labs-empty">{await viewingParticipant()
          ? tr("Switch to the primary person to view lab results.")
          : tr("The Observatory API did not answer, so lab results cannot be shown right now.")}</p>
      </>
    );
  }

  if (overview.markers.length === 0) {
    return (
      <>
        {intro}
        <div className="card labs-empty">
          <h3>{tr("No lab results yet")}</h3>
          <p>
            {tr("Bring a CSV or PDF from your lab. Review the values before saving them to your private record.")}
          </p>
        </div>
      </>
    );
  }

  const streamOrder = overview.labs.map((lab) => lab.stream_id);
  const selected =
    overview.markers.find((marker) => marker.loinc === requested) ?? overview.markers[0];
  const detail = await safeLabMarker(selected.loinc);

  return (
    <>
      {intro}
      <div className="labs-layout">
        <section className="labs-index" aria-label={tr("Markers")}>
          <div className="labs-index-head">
            <span>
              {overview.count} {overview.count === 1 ? tr("marker") : tr("markers")} · {overview.result_count} {tr("results")}
            </span>
            <LabLegend tr={tr} labs={overview.labs} streamOrder={streamOrder} />
          </div>
          <ul className="labs-list">
            {overview.markers.map((marker) => (
              <MarkerRow tr={tr}
                key={marker.loinc}
                marker={marker}
                selected={marker.loinc === selected.loinc}
                streamOrder={streamOrder}
                basis={basis}
              />
            ))}
          </ul>
        </section>
        {detail ? (
          <MarkerDetail tr={tr} detail={detail} labs={overview.labs} streamOrder={streamOrder} basis={basis} />
        ) : (
          <p className="card labs-empty">{tr("This marker could not be loaded right now.")}</p>
        )}
      </div>
    </>
  );
}
