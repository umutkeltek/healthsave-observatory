"use client";

import { flushSync } from "react-dom";
import { SIGNED_OUT_EVENT } from "../lib/session";
import { eventEnd } from "../lib/replay";
import { ReplayQuestions } from "./ReplayQuestions";
import { LabDays } from "./ReplayHistory";
import type { LabPoint } from "../lib/replaySources";
import { useEffect, useState, type CSSProperties } from "react";
import { buildScrubSeries } from "./chart/dayScrub";
import { DayRuler, DayScrub, ScrubCursor, useDayScrub } from "./chart/DayRuler";
import { extent, linearScale } from "./chart/scale";
import { usePageText } from "./I18nProvider";
import { localDate, UTC_TIME_BASIS } from "../lib/analyticalTime";
import { formatValue } from "../lib/format";
import {
  MIN_DAYS, WEEK, preferredTracks, replayDates, replayReport, shiftDay,
  type Aim, type Anchor, type Experience, type Track,
} from "../lib/replay";
import type { english } from "../lib/pageText";
import { measurement, pairValues, sourceLabel, sourceOption } from "../lib/replayLabels";

type Signal = ReturnType<typeof replayReport>["file"]["signals"][number];
const colors: Record<string, string> = {
  "vital.resting_heart_rate": "var(--series-5)",
  "sleep.duration": "var(--series-3)",
  "activity.steps": "var(--series-1)",
  "vital.hrv_sdnn": "var(--series-4)",
  "vital.hrv_rmssd": "var(--series-2)",
};

const signalNames: Record<string, string> = {
  "vital.resting_heart_rate": "Resting Heart Rate", "sleep.duration": "Sleep Duration", "sleep.stage": "Sleep stages",
  "activity.steps": "Steps", "vital.hrv_sdnn": "HRV · SDNN", "vital.hrv_rmssd": "HRV · RMSSD",
};

function dailyDateLabel(day: string, tr: typeof english) {
  return localDate(day + "T12:00:00Z", UTC_TIME_BASIS, tr, { month: "short", day: "numeric" });
}

function label(track: Track, tr: typeof english) {
  if (track.id === "vital.hrv_sdnn") return tr("HRV · SDNN");
  if (track.id === "vital.hrv_rmssd") return tr("HRV · RMSSD");
  return tr.label(track.name);
}

function unit(track: Track) {
  return track.id === "activity.steps" && track.unit === "count" ? "steps" : track.unit;
}

function valueText(n: number | null, tr: typeof english) {
  if (n === null || Number.isInteger(n)) return formatValue(n, null, {}, tr);
  return n.toLocaleString(tr.locale, { maximumFractionDigits: 2 });
}

function headline(track: Track, signal: Signal, tr: typeof english) {
  const name = label(track, tr);
  if (signal.status === "in_progress") return tr("The week after is still unfolding");
  if (signal.change === null) return tr("Too few days to compare {0}", name);
  const amount = valueText(Math.abs(signal.change), tr);
  if (signal.change === 0) return tr("{0} had the same median", name);
  if (track.id === "activity.steps" && track.unit === "count") {
    return signal.change > 0 ? tr("{0} more steps per day", amount) : tr("{0} fewer steps per day", amount);
  }
  if (amount === "0") return tr("{0} changed by less than 0.01 {1}", name, tr.label(unit(track)));
  return signal.change > 0
    ? tr("{0} rose by {1} {2}", name, amount, tr.label(unit(track)))
    : tr("{0} fell by {1} {2}", name, amount, tr.label(unit(track)));
}

function reflection(aim: Aim, signal: Signal, feeling: Experience, tr: typeof english) {
  const change = signal.change;
  if (change === null || aim === "observe" || !change) return null;
  const matches = (aim === "higher") === (change > 0);
  if (matches && feeling === "worse") return tr("The number moved your way. You felt worse. Both matter.");
  if (!matches && feeling === "better") return tr("The number moved away from your aim. You felt better. Both matter.");
  return matches ? tr("The median moved toward your aim.") : tr("The median moved away from your aim.");
}

function Trace({ signal }: { signal: Signal }) {
  const values = signal.values;
  const [low, high] = extent(values.filter((n): n is number => n !== null));
  const y = low === high ? () => 50 : linearScale([low, high], [84, 16]);
  const lastEvent = values.length - WEEK - 1;
  const points = values.map((v, i) => ({ x: i * 100 / (values.length - 1), y: v === null ? null : y(v) }));
  // A gap ends a stroke. Isolated readings still get their own dot.
  const stroke = points.map((p, i) => p.y === null ? "" :
    (points[i - 1]?.y == null ? "M" : "L") + p.x + " " + p.y).join(" ");
  return (
    <div className="replay-plot" aria-hidden>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none">
        {points.map((p, i) => (
          <line key={i} x1={p.x} x2={p.x} y1="0" y2="100" vectorEffect="non-scaling-stroke"
            stroke={i >= WEEK && i <= lastEvent ? "var(--ink)" : "var(--line-soft)"} strokeDasharray={i >= WEEK && i <= lastEvent ? "3 3" : undefined} />
        ))}
        {[signal.before, signal.after].map(({ median }, i) => median === null ? null : (
          <line key={i} x1={i ? points[lastEvent + 1].x - 25 / (values.length - 1) : 0} x2={i ? 100 : points[WEEK - 1].x + 25 / (values.length - 1)} y1={y(median)} y2={y(median)}
            stroke="currentColor" strokeWidth="9" opacity=".13" vectorEffect="non-scaling-stroke" />
        ))}
        <path d={stroke} vectorEffect="non-scaling-stroke" fill="none" stroke="currentColor"
          strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {points.map((p, i) => (
        <i key={i} className={p.y === null ? "replay-gap" : "replay-point"}
          style={{ left: p.x + "%", top: (p.y ?? 50) + "%" }} />
      ))}
      <ScrubCursor points={points} />
    </div>
  );
}

function DayValue({ signal, track }: { signal: Signal; track: Track }) {
  const tr = usePageText();
  const value = signal.values[useDayScrub().index];
  return <strong>{value === null ? tr("No reading") : valueText(value, tr) + " " + tr.label(unit(track))}</strong>;
}

function DateCaption() {
  const tr = usePageText();
  const {index,series} = useDayScrub();
  const end = series.days.length-WEEK-1;
  return <span>{index >= WEEK && index <= end ? tr("Event day") : index < WEEK
    ? tr("Day −{0}", WEEK - index) : tr("Day +{0}", index - end)}</span>;
}

function Playback() {
  const tr = usePageText();
  const { select, dragging, index, series } = useDayScrub();
  const [playing, setPlaying] = useState(false);
  const [started, setStarted] = useState(false);
  const last = series.days.length - 1;
  useEffect(() => {
    if (!playing) return;
    if (dragging || index === last) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => select(index + 1), 800);
    return () => window.clearTimeout(timer);
  }, [dragging, index, last, playing, select]);

  return (
    <button className="replay-play" type="button" onClick={() => {
      if (!playing && (index === last || (!started && index === WEEK))) select(0);
      setStarted(true);
      setPlaying(!playing);
    }}>
      <svg width="14" height="14" viewBox="0 0 14 14" fill="currentColor" aria-hidden>
        <path d={playing ? "M3 2h3v10H3zM8 2h3v10H8z" : "M3 1.5v11L12 7z"} />
      </svg>
      {playing ? tr("Pause") : tr("Play days")}
    </button>
  );
}

function download(text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "healthsave-replay.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

type Props = {
  tracks: Track[];
  anchors: Anchor[];
  labs?: LabPoint[];
  today: string;
  zone: string;
  preferred?: string;
  range?: "90d" | "1y" | "all";
  participant?: boolean;
  sample?: boolean;
  unavailable?: string[];
};

export function Replay(props: Props) {
  const tr = usePageText();
  const [closed, setClosed] = useState(false);
  useEffect(() => {
    if (closed) return;
    // Drop all of Replay, including drafts, prompts and interval feelings,
    // before a browser can freeze this document for Back navigation.
    const close = () => flushSync(() => setClosed(true));
    const channel = window.BroadcastChannel && new window.BroadcastChannel(SIGNED_OUT_EVENT);
    channel?.addEventListener("message", close);
    window.addEventListener("pagehide", close);
    window.addEventListener(SIGNED_OUT_EVENT, close);
    return () => {
      channel?.close();
      window.removeEventListener("pagehide", close);
      window.removeEventListener(SIGNED_OUT_EVENT, close);
    };
  }, [closed]);
  if (closed) return <button type="button" className="btn" onClick={() => window.location.reload()}>{tr("Reload Replay")}</button>;
  return <ReplayView key={props.sample ? "demo" : props.participant ? "participant" : "primary"} {...props} />;
}

function ReplayView({ tracks, anchors, labs = [], today, zone, preferred, range = "90d", sample = false, participant = false, unavailable = [] }: Props) {
  const tr = usePageText();
  const earliest = tracks.map(t=>Object.keys(t.values).sort()[0]).filter(Boolean).sort()[0];
  const first = sample ? shiftDay(today,-WEEK-1) : range==="all" && earliest ? earliest
    : shiftDay(today,(range==="1y"?-365:-90)+WEEK);
  const latest = shiftDay(today, -WEEK - 1);
  const recent = anchors.filter(a => a.day >= first && a.day <= today);
  const [day, setDay] = useState(() => recent.find(a => (a.end??a.day) <= latest)?.day ?? recent[0]?.day ?? (latest<first?first:latest));
  const [picked, setFocus] = useState(() => tracks.find(t => t.id === preferred)?.id ?? tracks[0].id);
  const focus = tracks.find(t => t.id === picked)?.id ?? tracks[0].id;
  const [goal, setGoal] = useState<{ id: string; aim: Aim }>({ id: focus, aim: "observe" });
  const aim = goal.id === focus ? goal.aim : "observe";
  const [feelings, setFeelings] = useState<Record<string, Experience>>({});
  const [allSignals, setAllSignals] = useState(false);
  const [span,setSpan]=useState<string|null>(null);
  const savedEnd=eventEnd(recent,day);
  const lastDay=span ?? (savedEnd ? (savedEnd>today?today:savedEnd) : day);
  const period = day + "/" + shiftDay(lastDay, 1);
  const feeling = feelings[period] ?? null;
  const dates = replayDates(day,lastDay);
  const groups = preferredTracks(tracks).sort((a, b) => Number(b[0].id === focus) - Number(a[0].id === focus));
  const [sources, setSources] = useState<Record<string, string>>(() =>
    Object.fromEntries(groups.map(group => [group[0].id, group[0].key])));
  // Pin a newly arriving signal's first source as well. Existing choices stay
  // attached to the stream even when new days change the coverage ranking.
  if (groups.some(group => !sources[group[0].id])) {
    setSources({ ...Object.fromEntries(groups.map(group => [group[0].id, group[0].key])), ...sources });
  }
  const selected = groups.map(group => group.find(t => t.key === sources[t.id]) ?? group[0]);
  const changed = selected.filter(t => sources[t.id] && sources[t.id] !== t.key);
  const primary = selected[0];
  const { file, pairs } = replayReport(dates, selected, participant ? null : aim, participant ? null : feeling, zone, today, sample, tracks);
  const summary = file.signals[0];
  const ruler = buildScrubSeries({
    dates, readings: summary.values.flatMap((value, i) => value === null ? [] : [{ date: dates[i], value }]),
    band: null, unit: unit(primary), format: v => valueText(v, tr),
  }, tr);
  ruler.initial = WEEK;
  ruler.days.forEach((d, i) => { d.tick = i===0 || i===dates.length-1 || i===Math.floor(dates.length/2) ? dailyDateLabel(d.date, tr) : null; });
  const note = participant ? null : reflection(aim, summary, feeling, tr);
  const changeDay = (next: string) => {
    if (next && next !== day && next >= first && next <= today) {
      setDay(next);
      setSpan(null);
    }
  };
  const titles = new Map<string, string[]>();
  for (const a of recent) titles.set(a.day, [...(titles.get(a.day) ?? []), a.title ?? tr("Blood draw")]);
  const gaps = pairs.flatMap((peers, i) => peers.flatMap(({ other, gap, shared }) => {
    if (!gap) return [];
    const track = selected[i];
    const [left, right] = pairValues(gap.left, gap.right, tr);
    const text = tr("{0} on {1} · {2} recorded {3}, {4} recorded {5}.",
      label(track, tr), dailyDateLabel(gap.day, tr),
      sourceLabel(track, tracks), left + " " + tr.label(unit(track)),
      sourceLabel(other, tracks), right + " " + tr.label(unit(other)));
    return [text + " " + (shared === 1 ? tr("1 shared date.") : tr("{0} shared dates.", shared))];
  }));
  const json = JSON.stringify(allSignals ? file : { ...file, signals: [summary] }, null, 2);

  return (
    <article className="card replay" id="replay" aria-label={tr("Replay")}>
      <header className="replay-top">
        <h2>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
            <path d="M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4" />
          </svg>
          {sample ? tr("Replay · Sample data") : tr("Replay")}
        </h2>
        <div className="replay-pick">
          {recent.length > 0 && (
            <select aria-label={tr("Saved moment or blood draw")} value={titles.has(day) ? day : ""}
              onChange={e => changeDay(e.target.value)}>
              <option value="" disabled>{tr("Saved moment or blood draw")}</option>
              {[...titles].map(([date, names]) => (
                <option key={date} value={date}>{names.join(" · ")} · {dailyDateLabel(date, tr)}</option>
              ))}
            </select>
          )}
          <input type="date" aria-label={tr("Event day")} min={first} max={today} value={day}
            onChange={e => changeDay(e.target.value)} />
        </div>
      </header>
      {!sample && <nav className="question-range" aria-label={tr("Reading history")}>
        {(["90d","1y","all"] as const).map(period=><a key={period} aria-current={period===range?"page":undefined}
          href={"/timeline?range="+period+"#replay"}>{period==="all"?tr("All history"):period==="1y"?tr("One year"):tr("90 days")}</a>)}
      </nav>}
      {!participant && !sample && <details className="question-span" open={lastDay!==day || undefined}>
        <summary>{tr("Event length")} · {dates.length-WEEK*2} {tr("days")}</summary>
        <label>{tr("Last event day")}<input type="date" value={lastDay} min={day} max={today}
          onChange={e=>{ if (e.target.value>=day && e.target.value<=today) {setSpan(e.target.value);} }}/>
        </label>
      </details>}
      <div className="replay-answer" aria-live="polite">
        <h3>{headline(primary, summary, tr)}</h3>
        <p>{summary.change === null
          ? summary.status === "in_progress"
            ? tr("The week ends on {0}. Today is excluded.", dailyDateLabel(dates.at(-1)!, tr))
            : tr("At least {0} days with readings are needed in each week.", MIN_DAYS)
          : tr("Weekly medians before and after {0}. Days can be partial. Timing alone cannot show cause.", dailyDateLabel(day, tr)+(lastDay===day?"":" – "+dailyDateLabel(lastDay,tr)))}</p>
      </div>
      <div className="replay-choices">
        <label>{tr("Focus")}
          <select value={focus} onChange={e => { setFocus(e.target.value); setGoal({ id: e.target.value, aim: "observe" }); }}>
            {tracks.filter((t, i) => tracks.findIndex(s => s.id === t.id) === i).map(t =>
              <option key={t.id} value={t.id}>{label(t, tr)}</option>)}
          </select>
        </label>
        {!participant && <>
        <label>{tr("My aim")}
          <select value={aim} onChange={e => setGoal({ id: focus, aim: e.target.value as Aim })}>
            <option value="observe">{tr("Just observe")}</option>
            <option value="higher">{tr("Higher")}</option>
            <option value="lower">{tr("Lower")}</option>
          </select>
        </label>
        <label>{tr("I felt")}
          <select value={feeling ?? ""} onChange={e => setFeelings({ ...feelings, [period]: (e.target.value || null) as Experience })}>
            <option value="">{tr("Unspecified")}</option>
            <option value="better">{tr("Better")}</option>
            <option value="same">{tr("The same")}</option>
            <option value="worse">{tr("Worse")}</option>
          </select>
        </label>
        </>}
      </div>
      {picked !== focus && <p role="status">{tr("Your focus is unavailable. Showing {0}.", label(primary, tr))}</p>}
      {changed.length > 0 && <p role="status">{tr("A previous source is unavailable. Now showing {0}.", changed.map(t => t.source).join(", "))}</p>}
      {gaps.length > 0 && <div className="replay-disagreement" role="status">
        <strong>{tr("Differences between comparable readings")}</strong>
        <div>{tr("Largest difference per source across the dates shown, including event dates. Days can be partial.")}</div>
        {gaps.map((gap, i) => <div key={i}>{gap}</div>)}
      </div>}
      {note && <p className="replay-note" role="status">{note}</p>}
      <DayScrub key={day+lastDay} series={ruler} className="replay-board">
        <div className="replay-grid replay-key">
          <DateCaption />
          <div><span>{tr("Week before")}</span><b>{dailyDateLabel(day, tr)}</b><span>{tr("Week after")}</span></div>
          <span>{tr("Median")}</span>
        </div>
        {selected.map((track, i) => {
          const signal = file.signals[i];
          const choices = groups[i];
          return (
            <div className="replay-grid replay-line" key={track.id}
              style={{ "--trace": colors[track.id] } as CSSProperties}>
              <div className="replay-name">
                <span>{label(track, tr)}</span>
                <DayValue signal={signal} track={track} />
                {choices.length > 1 ? (
                  <select aria-label={tr("Source for {0}", label(track, tr))} value={track.key}
                    onChange={e => setSources({ ...sources, [track.id]: e.target.value })}>
                    {choices.map(t => <option value={t.key} key={t.key}>
                      {sourceOption(t, choices, tr)}
                    </option>)}
                  </select>
                ) : <small>{track.source}</small>}
                <small className="replay-definition">{measurement(track, tr)}</small>
              </div>
              <Trace signal={signal} />
              <div className="replay-stats">
                <strong>{valueText(signal.before.median, tr)} → {valueText(signal.after.median, tr)}</strong>
                <small>{tr("{0}/7 → {1}/7 days", signal.before.days, signal.after.days)}</small>
              </div>
              {pairs[i].some(p => !p.gap) && (
                <div className="replay-coverage" role="status">
                  {pairs[i].map(({ other, compatible, shared, gap }) => gap ? null : (
                    <div key={other.key}>
                      <b>{compatible ? sourceLabel(other, choices) : sourceOption(other, choices, tr)}</b> · {!compatible
                        ? tr("Different measurement definitions. Explore these readings separately.")
                        : !shared ? tr("No shared past dates with readings.")
                        : shared === 1 ? tr("Same reported value on 1 shared date.")
                        : tr("Same reported values on {0} shared dates.", shared)}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
        <div className="replay-grid replay-ruler">
          <Playback />
          <DayRuler label={tr("Explore all signals by day")} />
        </div>
      </DayScrub>
      {!participant && <LabDays points={labs.filter(l=>dates.includes(l.day) && l.day>=first && l.day<=today)} onPick={changeDay}/>}
      <div className="replay-bottom">
        <span>{tr("Drag a trace to read a day. Gaps stay empty.")} · {zone}</span>
        <details>
          <summary>{tr("Check the data & export")}</summary>
          <p>{tr("Each row has its own scale. The bands show weekly medians. The event day is excluded. A dash means fewer than {0} days with readings.", MIN_DAYS)}</p>
          <p>{tr("Counts show days with readings. A sync may cover only part of a day. Event dates stay out of both weeks.")}</p>
          <ul>{selected.map(track => (
            <li key={track.id}>{label(track, tr)} · {sourceLabel(track, tracks)} · {track.unit} · {measurement(track, tr)}</li>
          ))}</ul>
          <p>{tr("The file includes daily values, dates, gaps, time zone and a source code that links replays.")}
            {" "}{tr("For each included signal, it counts other sources and includes both values and codes for the largest difference with each comparable source.")}
            {!participant && <> {tr("It includes your aim and how you felt if you chose them.")}</>}{" "}
            {tr("Names, notes and device IDs stay out. Nothing is sent to an AI.")}</p>
          {selected.length > 1 && <label className="replay-export">
            <input type="checkbox" checked={allSignals} onChange={e => setAllSignals(e.target.checked)} />
            {tr("Include all visible signals")}
          </label>}
          <details><summary>{tr("Preview JSON")}</summary><pre>{json}</pre></details>
          <p>{tr("Your browser saves the file. Downloading does not send it to anyone.")}</p>
          <button type="button" className="btn btn-ghost" onClick={() => download(json)}>{tr("Download replay JSON")}</button>
        </details>
      </div>
      {!participant && <ReplayQuestions tracks={tracks} selected={selected} lastDay={lastDay}
        earliest={range==="all" ? undefined : shiftDay(first,-WEEK+1)} aim={aim} first={first} zone={zone} today={today} sample={sample} eventDay={day} feelings={feelings} anchors={recent} onPick={changeDay}/>}
      {unavailable.length > 0 && <p className="meta">{tr("Could not load matching daily data for {0}.",
        unavailable.map(id => tr.label(signalNames[id])).join(", "))}</p>}
    </article>
  );
}
