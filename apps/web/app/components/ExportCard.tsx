"use client";
import { usePageText } from "./I18nProvider";

import { useState } from "react";

import { type AnalyticalTimeBasis, calendarDayKey } from "../lib/analyticalTime";
import type { ExportMetricInfo } from "../lib/api";

// Take-your-data-out card for /data: pick a metric, format, and window, then
// download through the server-side /api/export proxy (the key never reaches
// the browser). Driven by the backend's own exportable-metric list - names
// here are the legacy export names, not ontology ids.

const WINDOWS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
  { value: "365", label: "Last year" },
  { value: "all", label: "Everything" },
];

// Server-enforced per-request ceiling (SECURITY-004, ORDER BY time DESC) -
// disclose it whenever a metric holds more, or "rows on host" overpromises
// what one download actually contains.
const ROW_CAP = 100_000;

export function ExportCard({ metrics, basis }: { metrics: ExportMetricInfo[] | null; basis: AnalyticalTimeBasis }) {
  const tr = usePageText();
  const dayLabel = (iso: string | null) => (iso && calendarDayKey(iso, basis)) || "-";
  const available = (metrics ?? []).filter((m) => m.count > 0);
  const [metric, setMetric] = useState<string>(available[0]?.metric ?? "all");
  const [format, setFormat] = useState<"csv" | "json">("csv");
  const [window, setWindow] = useState("90");

  if (metrics === null) {
    return (
      <article className="card">
        <h2>{tr("Export")}</h2>
        <p className="empty">{tr("Backend unreachable. Exports read straight from the canonical store.")}</p>
      </article>
    );
  }

  const all = metric === "all";
  const effectiveFormat = all ? "json" : format;
  const params = new URLSearchParams({ metric, format: effectiveFormat });
  if (window !== "all") params.set("days", window);
  const href = `/api/export?${params.toString()}`;
  const selected = available.find((m) => m.metric === metric);

  return (
    <article className="card">
      <h2>{tr("Export")}</h2>
      <p className="rel-sub">
        {tr("Your data, out: CSV or JSON, straight from the canonical store on this host.")}
      </p>
      <div className="filter-bar" role="group" aria-label={tr("Export controls")}>
        <label className="filter-field">
          <span className="filter-label">{tr("Metric")}</span>
          <select className="filter-select" value={metric} onChange={(e) => setMetric(e.target.value)}>
            {available.map((m) => (
              <option key={m.metric} value={m.metric}>
                {tr.label(m.display_name)}
              </option>
            ))}
            <option value="all">{tr("Everything (JSON)")}</option>
          </select>
        </label>
        <label className="filter-field">
          <span className="filter-label">{tr("Format")}</span>
          <select
            className="filter-select"
            value={effectiveFormat}
            disabled={all}
            onChange={(e) => setFormat(e.target.value === "json" ? "json" : "csv")}
          >
            <option value="csv">CSV</option>
            <option value="json">JSON</option>
          </select>
        </label>
        <label className="filter-field">
          <span className="filter-label">{tr("Window")}</span>
          <select className="filter-select" value={window} onChange={(e) => setWindow(e.target.value)}>
            {WINDOWS.map((w) => (
              <option key={w.value} value={w.value}>
                {tr.label(w.label)}
              </option>
            ))}
          </select>
        </label>
        <a className="btn export-btn" href={href} download>
          {tr("Download")}
        </a>
      </div>
      <div className="export-meta mono">
        {available.length === 0
          ? tr("nothing exportable yet. Sync some data first")
          : selected
            ? tr("{0} rows on host · {1} → {2}{3}", selected.count.toLocaleString(tr.locale), tr.date(dayLabel(selected.oldest)), tr.date(dayLabel(selected.newest)), selected.count > ROW_CAP ? tr(" · each download keeps the newest 100,000 rows") : "")
            : tr("{0} metrics · one JSON object · newest 100,000 rows per metric", available.length)}
      </div>
    </article>
  );
}
