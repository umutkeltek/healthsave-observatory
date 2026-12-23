"use client";

import { useEffect, useState, useTransition } from "react";

import type { AnalyticalTimeSettings } from "../lib/api";
import { updateAnalyticalTimeAction } from "../lib/actions";
import { dictionaries, fillTemplate, type Dictionary } from "../lib/i18n";
import { runAction } from "../lib/session";
import { browserTimeZone, browserTimeZones } from "../lib/zoneName";

const FALLBACK_ZONES = [
  "Europe/Istanbul",
  "Europe/London",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "Asia/Tokyo",
  "Asia/Singapore",
  "Australia/Sydney",
];

function timeZones(saved: string, browser: string, supported: string[]) {
  const zones = new Set([...supported, "America/Sao_Paulo", "Asia/Kolkata", saved]);
  if (browser) zones.add(browser);
  zones.delete("UTC");
  return ["UTC", ...Array.from(zones).sort()];
}

function boundaryLabel(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return `${String(hours).padStart(2, "0")}:${String(mins).padStart(2, "0")}`;
}

type Basis = Pick<AnalyticalTimeSettings, "time_zone" | "day_boundary_minutes">;

type TimeCopy = Dictionary["analyticalTime"];

function basisLabel(template: string, basis: Basis): string {
  return fillTemplate(template, { zone: basis.time_zone, time: boundaryLabel(basis.day_boundary_minutes) });
}

// The saved basis (from the server) is what analyses use; the form's draft is
// only that until it is saved.
export function TimeBasisSummary({ saved, draft, copy = dictionaries.en.analyticalTime }: { saved: Basis; draft: Basis; copy?: TimeCopy }) {
  const unsaved = draft.time_zone !== saved.time_zone || draft.day_boundary_minutes !== saved.day_boundary_minutes;
  return (
    <>
      <p className="meta">{basisLabel(copy.current, saved)}</p>
      {unsaved && <p className="meta">{basisLabel(copy.draft, draft)}</p>}
    </>
  );
}

export type TimeBasisSaveStatus = { kind: "saved" } | { kind: "error"; message: string };

export function TimeBasisStatus({ status, copy = dictionaries.en.analyticalTime }: { status: TimeBasisSaveStatus | null; copy?: TimeCopy }) {
  if (!status) return null;
  return status.kind === "saved" ? (
    <span className="meta" role="status">
      {copy.saved}
    </span>
  ) : (
    <span className="exp-error" role="status">
      {status.message}
    </span>
  );
}

export function AnalyticalTimeSettingsForm({ initial, copy = dictionaries.en.analyticalTime }: { initial: AnalyticalTimeSettings; copy?: TimeCopy }) {
  const [timeZone, setTimeZone] = useState(initial.time_zone);
  const [boundary, setBoundary] = useState(initial.day_boundary_minutes);
  const [pending, startTransition] = useTransition();
  const [status, setStatus] = useState<TimeBasisSaveStatus | null>(null);
  const [browserZone, setBrowserZone] = useState("");
  const [supported, setSupported] = useState(FALLBACK_ZONES);
  const [shown, setShown] = useState(initial);

  // The setting changed while the form was open (the first visit saves the
  // browser's zone). What the person has not touched follows it, so the next
  // save cannot put the old value back.
  if (shown.revision !== initial.revision) {
    setShown(initial);
    if (timeZone === shown.time_zone) setTimeZone(initial.time_zone);
    if (boundary === shown.day_boundary_minutes) setBoundary(initial.day_boundary_minutes);
  }

  useEffect(() => {
    setBrowserZone(browserTimeZone());
    setSupported(browserTimeZones() ?? FALLBACK_ZONES);
  }, []);

  const zones = timeZones(initial.time_zone, browserZone, supported);
  const suggestZone = initial.time_zone === "UTC" && browserZone && browserZone !== "UTC";

  function selectZone(zone: string) {
    setTimeZone(zone);
    setStatus(null);
  }

  return (
    <article className="card">
      <h2>{copy.title}</h2>
      <p className="set-hint">{copy.hint}</p>
      {suggestZone && (
        <p className="set-hint">
          {fillTemplate(copy.suggest, { zone: browserZone })}{" "}
          <button
            type="button"
            className="btn btn-ghost"
            disabled={pending || timeZone === browserZone}
            onClick={() => selectZone(browserZone)}
          >
            {copy.useZone}
          </button>
        </p>
      )}
      <div className="field-grid">
        <label className="field-label">
          {copy.zone}
          <select className="field-input" value={timeZone} disabled={pending} onChange={(event) => selectZone(event.target.value)}>
            {zones.map((zone) => (
              <option value={zone} key={zone}>{zone}</option>
            ))}
          </select>
        </label>
        <label className="field-label">
          {copy.start}
          <select
            className="field-input"
            value={boundary}
            disabled={pending}
            onChange={(event) => {
              setBoundary(Number(event.target.value));
              setStatus(null);
            }}
          >
            {[0, 120, 180, 240, 270, 300, 360, 480, 720].map((minutes) => (
              <option value={minutes} key={minutes}>{boundaryLabel(minutes)}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="exp-action">
        <button
          className="btn"
          type="button"
          disabled={pending}
          onClick={() => startTransition(async () => {
            const result = await runAction(() =>
              updateAnalyticalTimeAction({
                time_zone: timeZone,
                day_boundary_minutes: boundary,
              }),
            );
            setStatus(result.ok ? { kind: "saved" } : { kind: "error", message: result.error ?? copy.failed });
          })}
        >
          {pending ? copy.saving : copy.save}
        </button>
        <TimeBasisStatus copy={copy} status={status} />
      </div>
      <TimeBasisSummary copy={copy} saved={initial} draft={{ time_zone: timeZone, day_boundary_minutes: boundary }} />
    </article>
  );
}
