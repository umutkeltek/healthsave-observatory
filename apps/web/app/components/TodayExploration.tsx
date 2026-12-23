"use client";
import { usePageText } from "./I18nProvider";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  DEFAULT_TODAY_METRICS,
  todaySelection,
  todaySelectionUrl,
  type TodayRange,
} from "../lib/todayPresentation";

const Exploration = createContext<{
  selectedId: string;
  picked: boolean;
  open: (id: string) => void;
  range: TodayRange;
  select: (id: string, focusDetail?: boolean) => void;
  setRange: (range: TodayRange) => void;
  registerDetail: (node: HTMLElement | null) => void;
} | null>(null);

export function TodayExploration({
  enabled,
  initialMetricId = "vital.hrv_sdnn",
  metricIds = DEFAULT_TODAY_METRICS.map((metric) => metric.id),
  children,
}: {
  enabled: boolean;
  initialMetricId?: string;
  metricIds?: string[];
  children: ReactNode;
}) {
  const params = useSearchParams();
  // Until the person picks a reading, the chart may open on another one than
  // the usual first: it alone knows which readings hold data.
  const [opened, open] = useState(initialMetricId);
  const { selectedId, range } = todaySelection(params, metricIds, opened);
  const picked = metricIds.includes(params?.get("metric") ?? "");
  const detail = useRef<HTMLElement | null>(null);
  const focusPending = useRef(false);
  const focusDetail = useCallback(() => {
    if (!focusPending.current || !detail.current) return;
    focusPending.current = false;
    detail.current.focus({ preventScroll: true });
    detail.current.scrollIntoView({
      block: "start",
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "instant"
        : "smooth",
    });
  }, []);
  const registerDetail = useCallback(
    (node: HTMLElement | null) => {
      detail.current = node;
      // A tile can be selected before the streamed chart has mounted.
      if (node) focusDetail();
    },
    [focusDetail],
  );
  useEffect(focusDetail, [selectedId, focusDetail]);

  function update(id: string, days: TodayRange) {
    const next = todaySelectionUrl(window.location.href, id, days);
    if (
      next !==
      `${window.location.pathname}${window.location.search}${window.location.hash}`
    ) {
      // Next integrates the native history API with useSearchParams. No refetch
      // is needed: the chart already has both windows. Back restores selection.
      window.history.pushState(null, "", next);
    }
  }
  function select(id: string, moveFocus = false) {
    if (!metricIds.includes(id)) return;
    focusPending.current = moveFocus;
    update(id, range);
    if (id === selectedId) focusDetail();
  }
  return (
    <Exploration.Provider
      value={
        enabled
          ? {
              selectedId,
              picked,
              open,
              range,
              select,
              setRange: (days) => update(selectedId, days),
              registerDetail,
            }
          : null
      }
    >
      {children}
    </Exploration.Provider>
  );
}

export function useTodayExploration() {
  return useContext(Exploration);
}

export function TodayReadingTile({
  id,
  title,
  className,
  children,
  readingLabel,
}: {
  id: string;
  title: string;
  className: string;
  children: ReactNode;
  readingLabel?: string;
}) {
  const tr = usePageText();
  const exploration = useTodayExploration();
  return exploration ? (
    <button
      type="button"
      className={className}
      aria-label={tr("Explore {0}{1}", title, readingLabel ? `: ${readingLabel}` : "")}
      aria-pressed={exploration.selectedId === id}
      aria-controls="today-reading-detail"
      title={tr("Show in the chart below")}
      onClick={() => exploration.select(id, true)}
    >
      {children}
    </button>
  ) : (
    <Link
      href={
        id === "sleep.duration"
          ? "/sleep"
          : `/library/${encodeURIComponent(id)}`
      }
      className={className}
    >
      {children}
    </Link>
  );
}

// Bars of uneven height for "show in the chart", a chevron for "open its page".
// An arrow up or down beside a reading would read as rising or falling.
export function TodayTileAffordance() {
  const exploration = useTodayExploration();
  return (
    <svg className="today-metric-affordance" viewBox="0 0 14 14" aria-hidden>
      <path d={exploration ? "M2.5 11.5v-4M7 11.5v-9M11.5 11.5v-6" : "M5 3l4 4-4 4"} />
    </svg>
  );
}
