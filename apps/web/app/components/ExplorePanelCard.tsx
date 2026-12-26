import { getPageText } from "../lib/i18n.server";
// Renders a saved Explore panel as a compact card on the Today dashboard.
// Fetches the series data server-side and draws a mini sparkline for each
// metric. Used by Today's saved-panels section (app/page.tsx).

import { BaselineRibbon } from "./BaselineRibbon";
import { deserializeExploreState, fetchRange, filterWindow } from "../lib/explore";
import { exploreLineReadings } from "../lib/exploreReadings";
import { readingDateLabel } from "../lib/analyticalTime";
import { safeSeriesMany, safeTimeBasis } from "../lib/load";
import { removeSavedPanelAction } from "../lib/actions";
import { type Dictionary, fillTemplate } from "../lib/i18n";

type Props = {
  id: string;
  label: string;
  encodedState: string;
  // The interface language's catalog: the card's own words come from it.
  dict: Dictionary;
};

async function removePanel(id: string) {
  "use server";
  await removeSavedPanelAction(id);
}

export async function ExplorePanelCard({ id, label, encodedState, dict }: Props) {
  const tr = await getPageText();
  const state = deserializeExploreState(encodedState);
  // Collect all unique metrics across all panels
  const metricIds = state ? [...new Set(state.panels.flatMap((p) => p.metrics))] : [];
  // A view with nothing to draw still shows, so it can be removed: rendering
  // nothing left an invisible card holding one of Today's slots.
  if (!state || metricIds.length === 0) {
    return (
      <article className="card explore-panel-card">
        <div className="card-title">
          <span>{label}</span>
          <RemoveSavedPanel id={id} label={label} dict={dict} />
        </div>
        <p className="empty">{dict.prefs.emptySaved}</p>
      </article>
    );
  }

  const [seriesMap, basis] = await Promise.all([safeSeriesMany(metricIds, fetchRange(state)), safeTimeBasis()]);

  return (
    <article className="card explore-panel-card">
      <div className="card-title">
        <span>{label}</span>
        <RemoveSavedPanel id={id} label={label} dict={dict} />
      </div>

      <div className="explore-panel-metrics">
        {state.panels.map((panel, pi) =>
          panel.metrics.map((metricId) => {
            const series = seriesMap.get(metricId);
            const points = panel.chart === "line"
              ? exploreLineReadings(series, state, basis)
              : filterWindow(series?.points ?? [], state.from, state.to);
            const values = points.filter((p): p is typeof p & { value: number } => p.value !== null);
            const numeric = values.map((p) => p.value);
            const hoverLabels = values.map((p) => readingDateLabel(p, basis, tr));

            return (
              <div key={`${pi}-${metricId}`} className="explore-panel-metric">
                <span className="explore-panel-metric-name mono">
                  {series?.metric?.display_name ?? metricId}
                </span>
                {numeric.length >= 3 ? (
                  <BaselineRibbon tr={tr}
                    values={numeric}
                    height={64}
                    hoverLabels={hoverLabels}
                    ariaLabel={`${metricId} — ${label}`}
                  />
                ) : (
                  <p className="empty">{dict.explore.notEnoughData}</p>
                )}
              </div>
            );
          }),
        )}
      </div>
    </article>
  );
}

function RemoveSavedPanel({ id, label, dict }: { id: string; label: string; dict: Dictionary }) {
  return (
    <form action={removePanel.bind(null, id)}>
      <button
        type="submit"
        className="btn-ghost panel-remove-btn"
        aria-label={fillTemplate(dict.explore.removeFromToday, { label })}
        style={{ fontSize: "0.8rem" }}
      >
        {dict.explore.remove}
      </button>
    </form>
  );
}
