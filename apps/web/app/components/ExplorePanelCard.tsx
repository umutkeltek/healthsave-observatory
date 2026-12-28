import { getPageText } from "../lib/i18n.server";
// Renders a saved Explore panel as a compact card on the Today dashboard.
// Fetches the series data server-side and draws a mini sparkline for each
// metric. Used by Today's saved-panels section (app/page.tsx).

import { BaselineRibbon } from "./BaselineRibbon";
import { deserializeExploreState } from "../lib/explore";
import { exploreLinePoints, exploreWeekdays } from "../lib/exploreReadings";
import { readingDate } from "../lib/todayPresentation";
import { metricBasis, readingDateLabel } from "../lib/analyticalTime";
import { loadExplore } from "../lib/loadExplore";
import { safeTimeBasis } from "../lib/load";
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
  // A view with nothing to draw still shows, so it can be removed: rendering
  // nothing left an invisible card holding one of Today's slots.
  if (!state?.panels.some((panel) => panel.metrics.length)) {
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

  const basis = await safeTimeBasis();
  const reads = await loadExplore(state, basis);

  return (
    <article className="card explore-panel-card">
      <div className="card-title">
        <span>{label}</span>
        <RemoveSavedPanel id={id} label={label} dict={dict} />
      </div>

      <div className="explore-panel-metrics">
        {state.panels.map((panel, pi) =>
          panel.metrics.map((metricId) => {
            const read = reads.get(metricId, panel.chart);
            const { name, points, error } = read;
            const clock = metricBasis(metricId, basis);
            const days = panel.chart === "line" && (state.grain === "day" || state.grain === "week");
            const weekday = panel.chart === "weekday";
            const values = weekday
              ? exploreWeekdays(read, state.stat, clock).filter((c) => c.n).map((c) => ({ t: c.label, value: c.value }))
              : days ? exploreLinePoints(read, state, clock) : points.filter(
                (p): p is typeof p & { value: number } => p.value !== null,
              );
            const numeric = values.map((p) => p.value);
            const hoverLabels = values.map((p) =>
              weekday ? tr.label(p.t) : days ? readingDate(p.t, tr) : readingDateLabel(p, clock, tr));

            return (
              <div key={`${pi}-${metricId}`} className="explore-panel-metric">
                <span className="explore-panel-metric-name mono">
                  {tr.label(name ?? metricId)}
                </span>
                {error ? <p className="empty">{tr.label(error)}</p> : numeric.length >= (days || weekday ? 2 : 3) ? (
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
