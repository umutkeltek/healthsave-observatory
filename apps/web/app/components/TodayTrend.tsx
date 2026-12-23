"use client";
import { usePageText } from "./I18nProvider";

import Link from "next/link";
import { useEffect, useState } from "react";
import { formatValue } from "../lib/format";
import {
  openingTrend,
  readingDate,
  trendWindow,
  type TodayTrendOption,
} from "../lib/todayPresentation";
import { BaselineRibbon } from "./BaselineRibbon";
import { DayRuler, DayScrub, ScrubAnswer } from "./chart/DayRuler";
import { buildScrubSeries, calendarDays, usualBand } from "./chart/dayScrub";
import { useTodayExploration } from "./TodayExploration";

export function TodayTrend({
  options,
}: {
  options: TodayTrendOption[];
}) {
  const tr = usePageText();
  const exploration = useTodayExploration();
  const [tableOpen, setTableOpen] = useState(false);
  const range = exploration?.range ?? 30;
  const selected =
    options.find((item) => item.id === exploration?.selectedId) ?? options[0];
  const option =
    selected && exploration && !exploration.picked
      ? openingTrend(options, selected, range)
      : selected;
  const shownId = option?.id;
  const open = exploration?.picked ? undefined : exploration?.open;
  // The tiles above mark the reading the chart opened on. A picked one is in the
  // address, so Back returns to the opening one.
  useEffect(() => {
    if (shownId) open?.(shownId);
  }, [shownId, open]);
  if (!option) return null;
  const days = trendWindow(option.days, range, option.today);
  const dailyTotal = option.kind === "daily-total";
  const sleepMinutes = option.id === "sleep.duration" && option.unit === "min";
  const displayValue = (value: number) =>
    sleepMinutes
      ? tr("{0}h {1}m", Math.floor(Math.round(value) / 60), Math.round(value) % 60)
      : formatValue(value, option.unit, undefined, tr);
  // The same number without its unit, for the handle and the lens.
  const bareValue = (value: number) =>
    sleepMinutes ? displayValue(value) : formatValue(value, undefined, undefined, tr);
  const description = dailyTotal
    ? tr("Daily totals")
    : option.kind === "nightly"
      ? tr("Time asleep per night")
      : tr("Daily medians");
  const href =
    option.id === "sleep.duration"
      ? "/sleep"
      : `/library/${encodeURIComponent(option.id)}?range=${range}d`;
  const series =
    days.length >= 2
      ? buildScrubSeries({
          dates: calendarDays(option.today, range),
          readings: days,
          band: usualBand(trendWindow(option.days, 30, option.today).map((day) => day.value)),
          unit: sleepMinutes ? "" : tr.label(option.unit ?? ""),
          format: bareValue,
          incompleteLatest: dailyTotal,
        }, tr)
      : null;
  const lastDay = option.days.at(-1)?.date;
  const lastReading = lastDay ? readingDate(lastDay, tr) : null;
  const tableId = "today-trend-values";

  const card = (
    <>
      <div className="today-trend-field">
        <header className="today-trend-head scrub-soft">
          <div className="today-trend-top">
            <span className="today-eyebrow">{tr("Explore a reading")}</span>
            <div className="today-range" role="group" aria-label={tr("Chart time range")}>
              {([7, 30] as const).map((count) => (
                <button
                  key={count}
                  type="button"
                  aria-pressed={range === count}
                  onClick={() => exploration?.setRange(count)}
                >
                  {count} {tr("days")}
                </button>
              ))}
            </div>
          </div>
          <h2>
            <label className="today-trend-pick">
              <span id="today-trend-title">{tr.label(option.title)}</span>
              <svg viewBox="0 0 12 12" aria-hidden>
                <path d="M2.5 4.5 6 8l3.5-3.5" />
              </svg>
              <select
                aria-label={tr("Reading")}
                value={option.id}
                onChange={(event) => exploration?.select(event.target.value)}
              >
                {options.map((item) => (
                  <option key={item.id} value={item.id}>
                    {tr.label(item.title)}
                  </option>
                ))}
              </select>
            </label>
          </h2>
          <p className="today-trend-help" aria-live="polite" aria-atomic="true">
            {description} · {days.length} {tr("of")} {range} {tr("days recorded")}
          </p>
        </header>
        {series ? (
          <div className="today-trend-chart">
            <BaselineRibbon tr={tr}
              values={[]}
              scrub={series}
              height={150}
              ariaLabel={
                series.usual
                  ? tr("{0}: {1} over {2} days, with your usual range as a band", tr.label(option.title), description.toLowerCase(), range)
                  : tr("{0}: {1} over {2} days", tr.label(option.title), description.toLowerCase(), range)
              }
            />
          </div>
        ) : (
          <div className="today-trend-empty">
            <strong>
              {days.length === 1
                ? tr("One day recorded in this window")
                : tr("No readings in this window")}
            </strong>
            <p>
              {range === 7 && option.days.length > days.length
                ? tr("Choose 30 days to see earlier readings.")
                : tr("A trend will appear after at least two recorded days.")}
              {lastReading ? tr(" Last reading {0}.", lastReading) : ""}
            </p>
            <Link href="/sources">
              {tr("Check your sources")} <span aria-hidden>→</span>
            </Link>
          </div>
        )}
      </div>
      <div className="today-trend-body">
        {series && (
          <>
            <DayRuler label={tr("{0}, day", tr.label(option.title))} />
            <ScrubAnswer />
          </>
        )}
        <div className="today-trend-meta scrub-soft">
          <span>{tr.label(option.source)} · {option.dayLabel}</span>
          <span className="today-trend-links">
            <Link href={href}>
              {tr("Full history")} <span aria-hidden>↗</span>
            </Link>
            <Link href="/compare">
              {tr("Compare")} <span aria-hidden>↗</span>
            </Link>
            {days.length > 0 && (
              <button
                type="button"
                aria-expanded={tableOpen}
                aria-controls={tableId}
                onClick={() => setTableOpen((open) => !open)}
              >
                {tr("Daily values")} <span aria-hidden>{tableOpen ? "▴" : "▾"}</span>
              </button>
            )}
          </span>
        </div>
        {days.length > 0 && (
          <div
            className="today-trend-table-wrap scrub-soft"
            id={tableId}
            hidden={!tableOpen}
            tabIndex={0}
            role="region"
            aria-label={tr("{0} daily values", tr.label(option.title))}
          >
            <table>
              <caption>
                {tr.label(option.title)} · {description.toLowerCase()} · {option.dayLabel}.
                {series?.usual
                  ? tr(" Your usual range, {0} to {1}{2}, is the middle half of your last 30 days.", series.usual[0], series.usual[1], series.unit ? ` ${series.unit}` : "")
                  : ""}
                {dailyTotal ? tr(" The latest day may be incomplete.") : ""}
              </caption>
              <thead>
                <tr>
                  <th scope="col">{tr("Date")}</th>
                  <th scope="col">
                    {dailyTotal
                      ? tr("Total")
                      : option.kind === "nightly"
                        ? tr("Time asleep")
                        : tr("Median")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {[...days].reverse().map((day) => (
                  <tr key={day.date}>
                    <th scope="row">
                      <time dateTime={day.date}>{readingDate(day.date, tr)}</time>
                    </th>
                    <td>{displayValue(day.value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );

  return (
    <article
      className="card today-trend"
      id="today-reading-detail"
      aria-labelledby="today-trend-title"
      tabIndex={-1}
      ref={exploration?.registerDetail}
    >
      {series ? (
        <DayScrub key={`${option.id}-${range}`} series={series}>
          {card}
        </DayScrub>
      ) : (
        card
      )}
    </article>
  );
}
