"use client";
import { usePageText } from "./I18nProvider";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useOptimistic, useState, useTransition } from "react";
import {
  CHART_KINDS,
  EXPLORE_GRAINS,
  EXPLORE_RANGE_LABELS,
  EXPLORE_RANGES,
  EXPLORE_STATS,
  MAX_EXPLORE_METRICS_PER_PANEL,
  MAX_EXPLORE_PANELS,
  MAX_SAVED_VIEW_NAME,
  encodeExploreState,
  parseSavedViews,
  shortViewName,
  type ChartKind,
  type ExplorePanel,
  type ExploreState,
  type SavedView,
} from "../lib/explore";
import { saveExplorePanelAction } from "../lib/actions";
import { fillTemplate } from "../lib/i18n";
import { runAction } from "../lib/session";
import { useI18n } from "./I18nProvider";

// Client islands for the Explore dashboard. They hold no data — they read the
// current dashboard from the URL (via the `state` prop the server parsed) and
// write the next dashboard back to the URL. The server component re-fetches and
// re-renders the charts. Same URL-as-state pattern as FilterBar.

export type MetricOpt = { id: string; display_name: string; category: string };

// `shown` is the dashboard as just picked; `pending` holds until the server
// re-render behind router.replace lands (seconds on a slow link).
function useExploreNav(state: ExploreState) {
  const router = useRouter();
  const pathname = usePathname();
  const [pending, startTransition] = useTransition();
  const [shown, setShown] = useOptimistic(state);
  const nav = (next: ExploreState) =>
    startTransition(() => {
      setShown(next);
      router.replace(`${pathname}?${encodeExploreState(next)}`, { scroll: false });
    });
  return { shown, pending, nav };
}

function MetricSelect({
  metrics,
  exclude,
  placeholder,
  onPick,
}: {
  metrics: MetricOpt[];
  exclude?: string[];
  placeholder: string;
  onPick: (id: string) => void;
}) {
  const tr = usePageText();
  const options = metrics.filter((m) => !exclude?.includes(m.id));
  return (
    <select
      className="filter-select"
      value=""
      onChange={(e) => {
        if (e.target.value) onPick(e.target.value);
      }}
      aria-label={placeholder}
    >
      <option value="">{placeholder}</option>
      {options.map((m) => (
        <option key={m.id} value={m.id}>
          {tr.label(m.display_name)}
        </option>
      ))}
    </select>
  );
}

const VIEWS_KEY = "explore_views";

// Saved views persist in localStorage (per-browser; fine for a single-user
// self-hosted product). Each stores the current URL query, so opening one just
// navigates there — the whole dashboard is already URL-encoded.
export function SavedViews({ current }: { current: string }) {
  const router = useRouter();
  const { dict } = useI18n();
  const [views, setViews] = useState<SavedView[]>([]);
  const [name, setName] = useState("");
  const limitNote = fillTemplate(dict.prefs.viewNameLimit, { max: MAX_SAVED_VIEW_NAME });

  useEffect(() => {
    try {
      setViews(parseSavedViews(localStorage.getItem(VIEWS_KEY)));
    } catch {
      // ignore malformed storage
    }
  }, []);

  const persist = (next: SavedView[]) => {
    setViews(next);
    try {
      localStorage.setItem(VIEWS_KEY, JSON.stringify(next));
    } catch {
      // storage may be unavailable (private mode) — the in-memory list still works
    }
  };
  const save = () => {
    const n = name.trim();
    if (!n) return;
    persist(parseSavedViews(JSON.stringify([...views, { name: n, qs: current }])));
    setName("");
  };
  const remove = (n: string) => persist(views.filter((v) => v.name !== n));

  return (
    <div className="saved-views">
      <span className="saved-views-label">{dict.explore.views}</span>
      {views.map((v) => (
        <span key={v.name} className="panel-chip saved-view-chip">
          <button
            type="button"
            className="saved-view-open"
            title={v.name}
            onClick={() => router.push(`/explore?${v.qs}`)}
          >
            {shortViewName(v.name)}
          </button>
          <button
            type="button"
            className="panel-chip-x"
            aria-label={fillTemplate(dict.explore.deleteView, { name: v.name })}
            onClick={() => remove(v.name)}
          >
            ×
          </button>
        </span>
      ))}
      <input
        className="filter-select saved-view-input"
        placeholder={dict.explore.saveAsPlaceholder}
        maxLength={MAX_SAVED_VIEW_NAME}
        title={limitNote}
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") save();
        }}
      />
      <button type="button" className="btn-ghost panel-remove-btn" onClick={save} disabled={!name.trim()}>
        {dict.explore.save}
      </button>
      {name.length >= MAX_SAVED_VIEW_NAME ? <span className="meta">{limitNote}</span> : null}
    </div>
  );
}

// Save-to-Today: persists the current explore dashboard as a compact card on
// the Today page. Uses a server action (cookie-backed, revalidates /).
export function SaveToToday({ current, empty }: { current: string; empty: boolean }) {
  const [pending, startTransition] = useTransition();
  const [label, setLabel] = useState("");
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Older views this save pushed off Today, named until the next save.
  const [removed, setRemoved] = useState<string[]>([]);
  const { dict } = useI18n();

  const save = () => {
    const name = label.trim();
    if (!name) return;
    setError(null);
    setRemoved([]);
    startTransition(async () => {
      const result = await runAction(() => saveExplorePanelAction(current, name));
      if (result.ok) {
        setSaved(true);
        setRemoved(result.removed ?? []);
        setLabel("");
        setTimeout(() => setSaved(false), 2000);
      } else {
        setError(result.error ?? dict.explore.saveFailed);
      }
    });
  };

  return (
    <div className="saved-views" style={{ marginTop: 8 }} data-pending={pending || undefined} aria-busy={pending}>
      <span className="saved-views-label">{dict.explore.pinToToday}</span>
      {saved ? (
        <span className="panel-chip" style={{ color: "var(--up)", borderColor: "var(--up)" }}>
          ✓ {dict.explore.saved}
        </span>
      ) : (
        <>
          <input
            className="filter-select saved-view-input"
            placeholder={dict.explore.labelPlaceholder}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") save();
            }}
          />
          <button
            type="button"
            className="btn-ghost panel-remove-btn"
            onClick={save}
            disabled={pending || !label.trim() || empty}
            title={empty ? dict.prefs.emptyView : undefined}
          >
            {dict.explore.pin}
          </button>
        </>
      )}
      {error && (
        <span className="exp-error" role="status">
          {error}
        </span>
      )}
      {removed.length > 0 && (
        <span className="meta" role="status">
          {fillTemplate(dict.prefs.todayRemoved, { labels: removed.join(", ") })}
        </span>
      )}
    </div>
  );
}

// Global dashboard controls + add-panel.
export function ExploreControls({ state: serverState, metrics }: { state: ExploreState; metrics: MetricOpt[] }) {
  const tr = usePageText();
  const { shown: state, pending, nav } = useExploreNav(serverState);
  const set = (patch: Partial<ExploreState>) => nav({ ...state, ...patch });
  const addPanel = (metricId: string) => {
    if (state.panels.length >= MAX_EXPLORE_PANELS) return;
    nav({ ...state, panels: [...state.panels, { chart: "line", metrics: [metricId] }] });
  };

  return (
    <div className="explore-controls card" aria-busy={pending} data-pending={pending || undefined}>
      <div className="explore-control">
        <label>{tr("Range")}</label>
        <select
          className="filter-select"
          value={state.range}
          disabled={Boolean(state.from || state.to)}
          title={state.from || state.to ? tr("Clear the custom dates to use a preset") : undefined}
          onChange={(e) => set({ range: e.target.value })}
        >
          {EXPLORE_RANGES.map((r) => (
            <option key={r} value={r}>
              {tr.label(EXPLORE_RANGE_LABELS[r])}
            </option>
          ))}
        </select>
      </div>
      <div className="explore-control">
        <label>{tr("From")}</label>
        <input
          type="date"
          className="filter-select"
          value={state.from ?? ""}
          max={state.to || undefined}
          onChange={(e) => set({ from: e.target.value || undefined })}
        />
      </div>
      <div className="explore-control">
        <label>{tr("To")}</label>
        <input
          type="date"
          className="filter-select"
          value={state.to ?? ""}
          min={state.from || undefined}
          onChange={(e) => set({ to: e.target.value || undefined })}
        />
      </div>
      <div className="explore-control">
        <label>{tr("Bucket")}</label>
        <select
          className="filter-select"
          value={state.grain}
          onChange={(e) => set({ grain: e.target.value as ExploreState["grain"] })}
        >
          {EXPLORE_GRAINS.map((g) => (
            <option key={g.id} value={g.id}>
              {tr.label(g.label)}
            </option>
          ))}
        </select>
      </div>
      <div className="explore-control">
        <label>{tr("Aggregate")}</label>
        <select
          className="filter-select"
          value={state.stat}
          disabled={state.grain === "raw"}
          onChange={(e) => set({ stat: e.target.value as ExploreState["stat"] })}
        >
          {EXPLORE_STATS.map((s) => (
            <option key={s.id} value={s.id}>
              {tr.label(s.label)}
            </option>
          ))}
        </select>
      </div>
      <div className="explore-control explore-control-grow">
        <label>{tr("Add panel")}</label>
        {state.panels.length < MAX_EXPLORE_PANELS ? (
          <MetricSelect metrics={metrics} placeholder={tr("Pick a signal…")} onPick={addPanel} />
        ) : (
          <span className="meta">{tr("Maximum")} {MAX_EXPLORE_PANELS} {tr("panels")}</span>
        )}
      </div>
      <SavedViews current={encodeExploreState(state)} />

      {/* Save-to-Today: persists this dashboard as a compact card on / */}
      <SaveToToday current={encodeExploreState(state)} empty={state.panels.length === 0} />
    </div>
  );
}

// Per-panel toolbar: chart kind, the metrics on this panel, and remove.
export function PanelToolbar({
  state,
  index,
  metrics,
}: {
  state: ExploreState;
  index: number;
  metrics: MetricOpt[];
}) {
  const tr = usePageText();
  // Only the busy state is used here: an optimistic move or removal would
  // redraw this toolbar for a different panel than the chart under it.
  const { pending, nav } = useExploreNav(state);
  const panel = state.panels[index];
  const nameById = new Map(metrics.map((m) => [m.id, tr.label(m.display_name)] as const));

  const update = (p: ExplorePanel) => {
    const panels = [...state.panels];
    panels[index] = p;
    nav({ ...state, panels });
  };
  const removePanel = () => nav({ ...state, panels: state.panels.filter((_, i) => i !== index) });
  const move = (dir: -1 | 1) => {
    const j = index + dir;
    if (j < 0 || j >= state.panels.length) return;
    const panels = [...state.panels];
    [panels[index], panels[j]] = [panels[j], panels[index]];
    nav({ ...state, panels });
  };
  const setChart = (chart: ChartKind) => update({ ...panel, chart });
  const addMetric = (id: string) =>
    panel.metrics.length < MAX_EXPLORE_METRICS_PER_PANEL &&
    !panel.metrics.includes(id) &&
    update({ ...panel, metrics: [...panel.metrics, id] });
  const removeMetric = (id: string) =>
    panel.metrics.length > 1 && update({ ...panel, metrics: panel.metrics.filter((m) => m !== id) });

  // Overlay only makes sense for the line chart; the pivot charts read one metric.
  const canOverlay = panel.chart === "line";

  return (
    <div className="panel-toolbar" aria-busy={pending} data-pending={pending || undefined}>
      <div className="panel-metrics">
        {panel.metrics.map((id) => (
          <span key={id} className="panel-chip">
            {nameById.get(id) ?? id}
            {panel.metrics.length > 1 && (
              <button
                type="button"
                className="panel-chip-x"
                aria-label={tr("Remove {0}", nameById.get(id) ?? id)}
                onClick={() => removeMetric(id)}
              >
                ×
              </button>
            )}
          </span>
        ))}
        {canOverlay && panel.metrics.length < MAX_EXPLORE_METRICS_PER_PANEL && (
          <MetricSelect
            metrics={metrics}
            exclude={panel.metrics}
            placeholder={tr("+ overlay")}
            onPick={addMetric}
          />
        )}
      </div>
      <div className="panel-tools">
        <button
          type="button"
          className="btn-ghost panel-move"
          onClick={() => move(-1)}
          disabled={index === 0}
          aria-label={tr("Move panel earlier")}
        >
          ←
        </button>
        <button
          type="button"
          className="btn-ghost panel-move"
          onClick={() => move(1)}
          disabled={index === state.panels.length - 1}
          aria-label={tr("Move panel later")}
        >
          →
        </button>
        <select
          className="filter-select"
          value={panel.chart}
          onChange={(e) => setChart(e.target.value as ChartKind)}
          aria-label={tr("Chart type")}
        >
          {CHART_KINDS.map((c) => (
            <option key={c.id} value={c.id}>
              {tr.label(c.label)}
            </option>
          ))}
        </select>
        <button type="button" className="btn-ghost panel-remove-btn" onClick={removePanel} aria-label={tr("Remove panel")}>
          {tr("Remove")}
        </button>
      </div>
    </div>
  );
}
