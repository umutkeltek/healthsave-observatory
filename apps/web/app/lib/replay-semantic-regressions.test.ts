// Synthetic fixtures for source comparisons, question verdicts and the Replay download.
import { describe, expect, test } from "bun:test";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { Window } from "happy-dom";
import { Replay } from "../components/Replay";
import { ReplayDemo } from "../demo/ReplayDemo";
import { english, pageText } from "./pageText";
import { pairValues, sourceLabel } from "./replayLabels";
import type { DailyBucket, MetricDaily, SeriesPoint } from "./api";
import { replayDates, replayFile, largestGap, type Track } from "./replay";
import { replayTracks, stageTracks } from "./replaySources";
import { daysFor, evaluate, target, evidence, type Question } from "./questions";

const day = "2026-11-01", today = "2026-11-09", dates = replayDates(day);
const basis = { time_zone: "UTC", day_boundary_minutes: 0 };
function daily(id: string, rows: Partial<DailyBucket>[], start = 0): MetricDaily {
  return {
    time_zone: "UTC", day_boundary_minutes: start, metric: { id, display_name: id },
    buckets: rows.map(row => ({
      source_id: "raw-vendor", stream_id: "raw-stream", aggregation_scope: "interval_component",
      day, unit: "min", value: 420, rollup: "sum", ...row,
    })),
  } as MetricDaily;
}
function stage(stream_id: string, from: string, to: string, scope = "interval_component"): SeriesPoint {
  return { t: day+"T"+from+":00Z", interval_end: day+"T"+to+":00Z", code: "core",
    source_id: "raw-stage", stream_id, unit: null, value: null, confidence: null, aggregation_scope: scope };
}
const [sum] = replayTracks([daily("sleep.duration", [{}])],
  [{ id: "raw-stream", device_label: "Watch A" }], basis, today, "private-person");
const [longest, second] = stageTracks([
  stage("s1","00","04"), stage("s1","09","12"), stage("s2","00","05"),
], [{ id:"s1", device_label:"Watch B" }, { id:"s2", device_label:"Watch C" }], basis, today, "private-person");
function steps(key: string, values: Track["values"], extra: Partial<Track> = {}): Track {
  return { id: "activity.steps", unit: "count", name: "Steps", key, source: "Device "+key,
    boundary: 0, scope: "device_day_total", rollup: "day_total", values, ...extra };
}
const a = steps("a", { [day]: 6100 });
const b = steps("b", { [day]: 8400 });
const all = { ...b, key: "all-only", scope: "owner_all_source_day_total", values: { [day]: 98765 } };
const display = (t: Track, alternatives: Track[], range = dates, cutoff = today) =>
  replayFile(range, [t], "observe", null, "UTC", cutoff, false, alternatives);
const weekly = { ...sum, values: Object.fromEntries(daysFor(day).map(d => [d, 420])) };
const q: Question = { title: "private-title", start: day, recorded: "2026-10-31", review: "2026-11-08",
  expected: 7, zone: "UTC", reference: null, rules: [target(weekly, 360, null)] };
function review(...alternatives: Track[]) {
  return evaluate(q, [weekly, ...alternatives], today, "UTC");
}
async function view(tracks: Track[], inspect: (root: HTMLElement) => void) {
  const w = new Window();
  try {
    const host = w.document.createElement("div");
    host.innerHTML = renderToStaticMarkup(createElement(Replay, {
      tracks, today, zone: "UTC", preferred: tracks[0].id, anchors: [{day, title:"private-event"}],
    }));
    inspect(host as unknown as HTMLElement);
  } finally { await w.happyDOM.close(); }
}

describe("preserve", () => {
  test("split sleep uses two sessions with one wake date; only like methods compare", () => {
    expect([sum.values[day], longest.values[day], second.values[day]]).toEqual([420, 240, 300]);
    expect(largestGap(sum, longest, dates)).toBeNull();
    expect(largestGap(longest, second, dates)?.difference).toBe(60);
    expect(display(sum, [longest]).signals[0].disagreements).toEqual([]);
    expect(sum.key).not.toBe(longest.key);
  });
  test("same device-total definition compares; all-source and settled vs raw do not", () => {
    expect(largestGap(a,b,dates)).toEqual({ day, left:6100, right:8400, difference:2300 });
    expect(largestGap(a,all,dates)).toBeNull();
    const raw = { ...a, scope: "interval_component", rollup: "sum" };
    expect(largestGap(raw,{ ...b, scope:raw.scope, rollup:"phone_day_total" },dates)).toBeNull();
  });
  test("metric, units, boundary, scope and statistic each matter", () => {
    const r = { ...a, id:"vital.resting_heart_rate", unit:"bpm", scope:"interval_component",
      rollup:"latest", values:{ [day]:60 } };
    const t = { ...r, key:"rest2", values:{ [day]:63 } };
    expect(largestGap(r,t,dates)?.difference).toBe(3);
    for (const patch of [{unit:"count/min"},{rollup:"mean"},{boundary:240},{scope:"device_day_total"}])
      expect(largestGap(r, { ...t,...patch },dates)).toBeNull();
    expect(largestGap({ ...r,id:"vital.hrv_sdnn",unit:"ms",rollup:"mean" },
      { ...t,id:"vital.hrv_rmssd",unit:"ms",rollup:"mean" },dates)).toBeNull();
    expect(largestGap(sum,{...sum, key:"later", boundary:240,values:{[day]:1}},dates)).toBeNull();
  });
  test("zero is observed, equal and absent days yield no nonzero gap, first tie wins", () => {
    expect(largestGap(a,steps("b",{[dates[0]]:42}),dates)).toBeNull();
    expect(largestGap(a,steps("b",{[day]:6100}),dates)).toBeNull();
    const l = steps("l",{[dates[0]]:0,[day]:22});
    const r = steps("r",{[dates[0]]:4,[day]:18});
    expect(largestGap(l,r,dates)).toEqual({day:dates[0],left:0,right:4,difference:4});
  });
  test("daily loader drops invalid numbers, today, ambiguous duplicates and a different zone", () => {
    const read=daily("sleep.duration", [{value:0},{day:today},{day:dates[1],value:Infinity},
      {day:dates[2],value:NaN},{day:dates[3]},{day:dates[3]}]);
    const tracks = replayTracks([read,{...read,time_zone:"Europe/Paris"}],[],basis,today);
    expect(tracks.map(t=>t.values)).toEqual([{[day]:0}]);
  });
  test("resting HR, steps, day totals and stage wake dates keep midnight while ordinary daily sleep follows settings", () => {
    const later = { ...basis,day_boundary_minutes:240 };
    const inputs = [
      daily("vital.resting_heart_rate",[{value:60,unit:"bpm",rollup:"latest"}],240),
      daily("activity.steps",[{value:10,unit:"count"}],0),
      daily("sleep.duration",[{aggregation_scope:"device_day_total",rollup:"day_total"},{}],240),
    ];
    const tracks = replayTracks(inputs,[],later,today);
    expect(tracks.map(t=>t.boundary)).toEqual([0,0,0,240]);
    const [early]=stageTracks([stage("s3","00","03")],[],later,today,null);
    expect(early.boundary).toBe(0);
    expect(early.values).toEqual({[day]:180});
  });
  test("multi-day event is eligible for gaps, excluded from both medians", () => {
    const range = replayDates(day,"2026-11-03");
    const left = steps("l",Object.fromEntries(range.map((d,i)=>[d,i<7?10:i<10?900:15])));
    const right = steps("r",{ "2026-11-02":1200 });
    const f = display(left,[right],range,"2026-11-11");
    expect(f.schema).toBe("healthsave.replay.v2");
    expect(f.signals[0].disagreements[0].day).toBe("2026-11-02");
    expect(f.signals[0].change).toBe(5);
    expect(f.method).toMatchObject({complete_days_verified:false,causal_inference:false});
    expect(display(left,[right],range,"2026-11-10").signals[0].change).toBeNull();
  });
  test("incompatible methods cannot flip a prediction, even when they cross the target", () => {
    expect(review(longest)).toMatchObject({verdict:"matched",gaps:[]});
    const peer = { ...weekly,key:"peer",values:{[day]:400} };
    expect(review(peer).verdict).toBe("matched");
    // The largest difference stays above 360. A smaller one crosses it on a different day.
    const both = { ...peer,values:{[day]:550,[dates[8]]:359} };
    expect(largestGap(weekly,both,dates)?.day).toBe(day);
    const result = review(both,longest);
    expect(result.verdict).toBe("inconclusive");
    expect(result.gaps.map(g=>g.changes_target)).toEqual([false,true]);
    const payload = JSON.stringify(evidence(q,result,{day,note:"private-note",feeling:"better"},false));
    for(const token of ["private-title","private-note","Watch A",longest.key,"better"]) expect(payload).not.toContain(token);
  });
  test("selecting another sleep definition switches the focus track, opt-in adds just the selected rows", async () => {
    const w = new Window();
    const globals = {window:w,document:w.document,ResizeObserver:w.ResizeObserver,IS_REACT_ACT_ENVIRONMENT:true};
    const old = Object.keys(globals).map(k=>[k,Object.getOwnPropertyDescriptor(globalThis,k)] as const);
    Object.assign(globalThis,globals);
    const host=w.document.createElement("div");
    const root=createRoot(host as unknown as HTMLElement);
    const preview=()=>JSON.parse(host.querySelector(".replay-bottom pre")!.textContent!);
    try {
      await act(async()=>root.render(createElement(Replay,{
        tracks:[sum,longest,a,b], preferred:sum.id, zone:"UTC", today, anchors:[],
      })));
      const select=host.querySelector(".replay-name select")!;
      const next=preview().signals[0].source_key===sum.key?longest:sum;
      await act(async()=>{
        Reflect.set(select,"value",next.key);
        select.dispatchEvent(new w.Event("change",{bubbles:true}));
      });
      expect(preview().signals).toHaveLength(1);
      expect(preview().signals[0]).toMatchObject({source_key:next.key,rollup:next.rollup,disagreements:[]});
      expect(preview().signals[0].values[7]).toBe(next.values[day]);
      const check=host.querySelector(".replay-export input")!;
      await act(async()=>{check.click()});
      expect(preview().signals.map((s:{source_key:string})=>s.source_key)).toEqual([next.key,a.key]);
      expect(preview().signals[1].disagreements[0].other_source_key).toBe(b.key);
      expect(JSON.stringify(preview())).not.toContain(next===sum?longest.key:sum.key);
      await act(async()=>{check.click()});
      expect(preview().signals).toHaveLength(1);
    } finally {
      await act(async()=>root.unmount());
      for(const [k,d] of old) d ? Object.defineProperty(globalThis,k,d) : Reflect.deleteProperty(globalThis,k);
      await w.happyDOM.close();
    }
  });
  test("default UI preview limits rows to focus and never adds incompatible labels, keys or values", async () => {
    await view([sum, longest, a, b], host => {
      const text=host.querySelector(".replay-bottom pre")!.textContent!;
      const f=JSON.parse(text);
      expect(f.signals.map((s: {source_key:string})=>s.source_key)).toEqual([sum.key]);
      expect(host.querySelector<HTMLInputElement>(".replay-export input")!.checked).toBe(false);
      expect(f.signals[0].values.filter((n:unknown)=>n!==null)).toEqual([420]);
      expect(f.signals[0].disagreements).toEqual([]);
      for (const v of ["private-person","private-event","Watch A","Watch B","raw-stream","raw-vendor",longest.key])
        expect(text).not.toContain(v);
    });
    const text=JSON.stringify(display(a,[a,b,all]));
    expect(JSON.parse(text).signals[0].disagreements).toHaveLength(1);
    for(const token of ["98765","all-only","Device "]) expect(text).not.toContain(token);
  });
});

describe("correction", () => {
  test("mixed alternatives counted per included signal without counting self, duplicate keys or other metrics", () => {
    const copy = steps("equal",{[day]:6100}), separate = steps("away",{[dates[1]]:9200});
    const f = display(a,[a,b,copy,separate,all,sum,b]);
    expect(f.signals[0]).toMatchObject({ source_comparison: {
      compatible_alternatives:3, overlapping_alternatives:2, incompatible_alternatives:1,
    } });
    expect(f.signals[0].disagreements).toHaveLength(1);
  });
  test("method and both day assignments are explicit in the Replay file", () => {
    const f = display(longest,[sum,second]);
    expect(f.method).toMatchObject({gap_policy:"exact_metric_unit_scope_rollup_day_basis",
      gap_date_window:"displayed_dates_before_today_including_event_span",
      complete_days_verified:false, causal_inference:false});
    expect(f.signals[0]).toMatchObject({day_assignment:"wake_date"});
    expect(f.signals[0].disagreements[0]).toMatchObject({
      other_day_start_minutes:0, other_day_assignment:"wake_date", shared_dates:1 });
    expect(JSON.stringify(f)).not.toContain(sum.key);
  });
  test("public export builder enforces cutoff even when supplied unfiltered tracks", () => {
    const cutoff=dates[8];
    const f=display(steps("a",{[day]:0,[cutoff]:666}),[steps("b",{[day]:1,[cutoff]:999})],dates,cutoff);
    expect(f.signals[0].disagreements.map(g=>g.day)).toEqual([day]);
    expect(f.signals[0].values[8]).toBeNull();
    expect(f.signals[0].last_reading_day).toBe(day);
  });
  test("unique option labels tell daily sum apart from longest sleep on wake date", async () => {
    await view([sum,longest],host=>{
      const labels=[...host.querySelectorAll(".replay-name option")].map(o=>o.textContent!);
      expect(labels.some(s=>s.includes("Watch A") && /daily sum/i.test(s) && /00:00|midnight/i.test(s))).toBe(true);
      expect(labels.some(s=>s.includes("Watch B") && /longest/i.test(s) && /wake/i.test(s))).toBe(true);
      expect(host.textContent).toMatch(/different (measurement )?definitions/i);
    });
  });
  test("no overlap is explicit", async () => {
    await view([a,steps("b",{[dates[0]]:1})],h=>expect(h.textContent).toMatch(/no shared (past )?dates/i));
  });
  test("equality is limited to shared dates", async () => {
    await view([a,steps("b",{[day]:6100})],h=>expect(h.textContent).toMatch(/same (reported )?values? on 1 shared date/i));
  });
  test("a single track has no alternative, with no claim that the sources agree", () => {
    expect(display(a,[a]).signals[0]).toMatchObject({ source_comparison: {
      compatible_alternatives:0, overlapping_alternatives:0, incompatible_alternatives:0,
    } });
  });
  test("differences are attributed without treating a device as wrong", async () => {
    await view([a,b],host=>{
      expect(host.textContent).toContain("Differences between comparable readings");
      expect(host.textContent).not.toContain("Sources disagree");
    });
  });
});

describe("defensive", () => {
  test("two unspecified or unknown definitions never count as a comparable pair", () => {
    for (const scope of ["", "unknown", "future_scope"])
      expect(largestGap({...a,scope},{...b,scope},dates)).toBeNull();
  });
  test("a nonfinite first pair cannot hide a later valid maximum", () => {
    const x = steps("a",{[dates[0]]:0,[day]:2}), y = steps("b",{[dates[0]]:NaN,[day]:5});
    expect(largestGap(x,y,dates)?.day).toBe(day);
  });
  test("an infinite value is not a gap", () => {
    expect(largestGap(a,steps("b",{[day]:Infinity}),dates)).toBeNull();
  });
  test("a nonfinite peer cannot overturn a valid verdict", () => {
    expect(review({...weekly,key:"invalid",values:{[day]:NaN}}).verdict).toBe("matched");
  });
});

describe("source definitions", () => {
  test("contradictory declared starts cannot be relabelled as identical", () => {
    const reads = [
      daily("sleep.duration", [{}]),
      daily("sleep.duration", [{stream_id:"other",value:240}],240),
    ];
    const tracks = replayTracks(reads,[],basis,today);
    expect(tracks).toHaveLength(1);
    expect(tracks[0].values[day]).toBe(420);
  });

  test("legacy raw step days use settings, explicit midnight and phone totals stay at midnight", () => {
    const read = daily("activity.steps", [
      {unit:"count",rollup:"sum"}, {unit:"count",rollup:"phone_day_total"},
      {unit:"count",rollup:"day_total",aggregation_scope:"owner_all_source_day_total"},
    ]);
    const later = {...basis,day_boundary_minutes:240};
    expect(replayTracks([read],[],later,today).map(t=>t.boundary)).toEqual([0,0,0]);
    const old = {...read,day_boundary_minutes:undefined};
    const legacy = replayTracks([old],[],later,today);
    expect(legacy.map(t=>t.boundary)).toEqual([240,0,0]);
    expect(display(legacy[0],legacy).signals[0].disagreements).toEqual([]);
  });

  test("older activity totals put raw steps at midnight even without an explicit boundary", () => {
    const read = daily("activity.steps", [{unit:"count",rollup:"sum"}]);
    const activity = {...read,day_boundary_minutes:undefined,phone_today:today,day_totals:{}};
    const [track] = replayTracks([activity],[],{...basis,day_boundary_minutes:240},today);
    expect(track.boundary).toBe(0);
    expect(display(track,[]).signals[0].day_start_minutes).toBe(0);
  });

  test("an unsupported stage scope remains inspectable without creating false gaps", () => {
    const [other] = stageTracks([stage("unusual","00","06","device_day_total")],[],basis,today,null);
    expect(other.values[day]).toBe(360);
    expect(largestGap(longest,other,dates)).toBeNull();
  });

  test("overlap counts include equality and exclude outside-only, today and other metrics", () => {
    const l = steps("l",{[dates[0]]:0,[day]:5});
    const r = steps("r",{[dates[0]]:0,[day]:6});
    const f = display(l,[r,sum,steps("outside",{"2025-01-01":2}),steps("future",{[today]:9})]);
    expect(f.signals[0].source_comparison).toEqual({
      compatible_alternatives:1, overlapping_alternatives:1, incompatible_alternatives:0
    });
    expect(f.signals[0].disagreements[0].shared_dates).toBe(2);
  });

  test("a nonfinite selected value is missing for both the question and export", () => {
    const invalid = {...weekly,values:{...weekly.values,[day]:NaN}};
    expect(evaluate(q,[invalid],today,"UTC").unknown).toEqual([day]);
    expect(display(invalid,[]).signals[0].values[7]).toBeNull();
  });
});

test("the sample distinguishes both sleep definitions without changing the default comparison", () => {
  const html = renderToStaticMarkup(createElement(ReplayDemo, {tr:english}));
  expect(html).toContain("Sample band · Longest session · Wake date");
  expect(html).toContain("Sample watch · Daily sum · 00:00");
  expect(html).toContain("2,010 more steps per day");
  expect(html).toContain("Different measurement definitions.");
  expect(html).not.toContain("Differences between comparable readings");
});

test("equal display names keep stable numbers and tiny differences remain visible", () => {
  const peer = {...b,source:a.source};
  expect(sourceLabel(a,[peer,a])).toBe(sourceLabel(a,[a,peer]));
  expect(sourceLabel(a,[peer,a])).not.toBe(sourceLabel(peer,[peer,a]));
  expect(pairValues(1.001,1.002,pageText("pt-BR"))).toEqual(["1,001","1,002"]);
});
