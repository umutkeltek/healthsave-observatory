"use client";

import { useActionState, useState } from "react";

import { usePageText } from "../components/I18nProvider";
import { browserTimeZones } from "../lib/zoneName";
import type { HealthAgeFormState } from "./actions";
import styles from "./health-age.module.css";

const habits = [
  ["resting_heart_rate", "Resting heart rate", "bpm"],
  ["steps", "Daily steps", "steps"],
  ["sleep_hours", "Sleep per night", "hours"],
  ["cardio_minutes", "Weekly cardio", "minutes"],
] as const;

const projections = [
  ["steps", "Daily steps", 100_000, 1],
  ["sleep_hours", "Sleep per night in hours", 24, 0.05],
  ["cardio_minutes", "Weekly cardio in minutes", 10_080, 1],
] as const;

const paperTitle = "Personalized coaching via coachable health age and counterfactual wearable trajectories";

function Method() {
  const tr = usePageText();
  return (
    <div className={styles.method}>
      <p>{tr("Health Age is a summary of four habits on an age scale, from published studies.")}{" "}<strong>{tr("This is not a medical test.")}</strong></p>
      <p>{tr("The study does not say how far off the estimate can be for one person.")}</p>
      <p>{tr("Formula adapted from")}{" "}
        <a href="https://arxiv.org/abs/2611.08568" target="_blank" rel="noreferrer">{paperTitle}</a>{" "}{tr("(2026 preprint).")}
      </p>
    </div>
  );
}

export type HealthAgeAction = (previous: HealthAgeFormState, form: FormData) => Promise<HealthAgeFormState>;

// `action` arrives already bound to the person. Binding it here would make a new
// one on every render, and the answer to a form sent before the scripts have
// loaded would then never finish rendering on the server.
export function HealthAgeForm({ action, savedZone }: { action: HealthAgeAction; savedZone?: string }) {
  const [zone, setZone] = useState(savedZone ?? "");
  const [zones, setZones] = useState<string[] | null>(null);
  const tr = usePageText();
  const [{ inputs, summary, error }, calculate, pending] = useActionState(action, {});
  const missing = habits.filter(([key]) => summary?.missing.includes(key)).map(([, label]) => tr.label(label).toLocaleLowerCase(tr.locale));
  return (
    <div className={styles.page}>
      <form className="card" action={calculate}>
        <div className={styles.intro}>{tr("Health Age needs Apple Health readings from an iPhone. Android data alone can’t be used.")}</div>
        <div className={styles.fields}>
          <label>{tr("Your age")}
            <input name="age" type="number" min={18} max={110} defaultValue={inputs?.age} required />
          </label>
          <button className="btn" type="submit" disabled={pending}>{tr("Calculate")}</button>
        </div>
        <div className={styles.zone}>
          {tr("Time zone")}
          {zones ? (
            <select autoFocus aria-label={tr("iPhone time zone")} name="time_zone" value={zone}
              onChange={event => setZone(event.target.value)} onBlur={() => setZones(null)}>
              {!zone && <option value="">{tr("Use server setting")}</option>}
              {zones.map(name => <option key={name}>{name}</option>)}
            </select>
          ) : (
            <>
              <strong>{zone || summary?.time_zone || tr("Use server setting")}</strong>
              <input type="hidden" name="time_zone" value={zone} />
              <button type="button" onClick={() => setZones([...new Set(["UTC", zone, savedZone, ...(browserTimeZones() ?? [])].filter((name): name is string => !!name))])}>{tr("Change")}</button>
            </>
          )}
        </div>
      </form>
      {error && <p role="alert">{tr.error(error)}</p>}
      {!summary && <section className="card"><h2>{tr("How it works")}</h2>
        <p>{tr("You need at least 14 days of resting heart rate, steps, sleep and activity in the last 90 complete days.")}</p>
        <Method />
      </section>}
      {summary && (
        <>
          <section className="card" aria-labelledby="health-age-current" aria-live="polite">
            <h2 id="health-age-current">{tr("Current Health Age")}</h2>
            {summary.health_age === null ? (
              <p><strong>{tr("No estimate yet.")}</strong> {tr("We need more information about {0}.", new Intl.ListFormat(tr.locale).format(missing))}</p>
            ) : (
              <>
                <p className={styles.score}>{tr("{0} years", tr.decimal(summary.health_age.toFixed(1)))}</p>
                <p>{summary.used_source_names
                  ? tr("Your sync identifies some watches and apps by name only. Shared names or missing readings can make this estimate differ from your iPhone’s.")
                  : tr("If some readings haven’t synced, this estimate can differ from the one on your iPhone.")}</p>
                <Method />
              </>
            )}
            {summary.writer_match_ambiguous ? (
              <p>{tr("Two sources can share a name. Which readings we count changes the estimate too much or leaves too few days. Check Health Age on your iPhone.")}</p>
            ) : summary.writer_backfill_needed && (
              <p>{tr("Some readings have no source name. Check Health Age on your iPhone.")}</p>
            )}
            {summary.daily_totals_need_backfill.length > 0 && (
              <p>{tr("Some daily totals were synced in a different time zone. Backfill them in the selected iPhone time zone to compare.")}</p>
            )}
            {summary.cardio_sync_coverage === "omitted" && (
              <p>{tr("The latest sync plan left out Activity, workouts or heart rate. Include all three in your chosen sync to compare.")}</p>
            )}
            {summary.cardio_sync_coverage === "unverified" && summary.health_age !== null && (
              <p>{tr("This estimate uses synced readings. Activity, workout and heart-rate coverage is unverified.")}</p>
            )}
            <dl className={styles.habits}>
              {habits.map(([key, label, unit]) => (
                <div key={key}>
                  <dt>{tr.label(label)}</dt>
                  <dd>
                    {summary.habits[key] === null ? tr("Unavailable") : `${summary.habits[key].toLocaleString(tr.locale, { maximumFractionDigits: 2 })} ${tr.label(unit)}`}
                    {summary.habits[key] !== null && <small>{tr("{0} days", summary.days[key])}</small>}
                  </dd>
                </div>
              ))}
            </dl>
            <p>{tr("Each average needs at least 14 days in the last 90 complete days ({0}).", summary.time_zone)}</p>
          </section>
          {summary.health_age !== null && inputs && (
            <form className="card" action={calculate} aria-labelledby="health-age-future">
              <h2 id="health-age-future">{tr("Try your own")}</h2>
              <p>{tr("Try different averages with the same formula. This comparison is not a prediction.")}</p>
              <input type="hidden" name="age" value={inputs.age} />
              <input type="hidden" name="time_zone" value={summary.time_zone} />
              <div className={styles.fields}>
                {projections.map(([key, label, maximum, step]) => (
                  <label key={key}>
                    {tr.label(label)}
                    <input
                      name={key}
                      type="number"
                      min={0}
                      max={maximum}
                      step={step}
                      defaultValue={inputs[key]}
                      placeholder={summary.habits[key] === null ? "" : String(Number(summary.habits[key].toFixed(2)))}
                    />
                  </label>
                ))}
              </div>
              <button className="btn" type="submit" disabled={pending}>{tr("Compare")}</button>
              {summary.future_age !== null && <p role="status">{tr("With these averages, {0} years.", tr.decimal(summary.future_age.toFixed(1)))}</p>}
            </form>
          )}
        </>
      )}
    </div>
  );
}
