import type { PageText } from "./pageText";
import { dayAssignment, type Track } from "./replay";

// A name is for local display only. Number duplicates in stable key order,
// even if a refresh changes which stream has the most readings.
export function sourceLabel(t: Track, tracks: Track[]) {
  const same = tracks.filter(peer => peer.id === t.id && peer.source === t.source);
  if (same.length < 2) return t.source;
  return t.source + " · " + (1 + same.filter(peer => peer.key < t.key).length);
}

function method(t: Track, tr: PageText) {
  switch (dayAssignment(t)) {
    case "wake_date": return tr("Longest session");
    case "phone_day": return tr("Settled phone total");
    case "reported_day":
      switch (t.scope) {
        case "device_day_total": return tr("Device total");
        case "provider_account_day_total": return tr("Provider account total");
        case "provider_reconciled_day_total": return tr("Reconciled provider total");
        case "owner_all_source_day_total": return tr("All sources");
      }
      break;
    case "reading_start":
      switch (t.rollup) {
        case "sum": return tr("Daily sum");
        case "mean": return tr("Daily average");
        case "latest": return tr("Latest reading");
        case "min": return tr("Daily minimum");
        case "max": return tr("Daily maximum");
        case "count": return tr("Reading count");
      }
  }
  return tr("Unknown definition");
}

export function measurement(t: Track, tr: PageText, short = false) {
  const assignment = dayAssignment(t);
  const name = method(t, tr);
  if (assignment === "unknown") return name;
  if (assignment === "wake_date") {
    return name + " · " + (short ? tr("Wake date") : tr("From sleep stages, by wake date"));
  }
  const time = new Date(t.boundary * 60000).toISOString().slice(11, 16);
  if (short) return name + " · " + time;
  const basis = assignment === "reading_start" ? tr("By reading start")
    : assignment === "phone_day" ? tr("Phone calendar day") : tr("Reported day");
  return [name, basis, tr("Day starts at {0}", time)].join(" · ");
}

export function sourceOption(t: Track, tracks: Track[], tr: PageText) {
  return sourceLabel(t, tracks) + " · " + measurement(t, tr, true);
}

// A rounded display can make two distinct readings look identical.
export function pairValues(left: number, right: number, tr: PageText) {
  const format = new Intl.NumberFormat(tr.locale, { maximumFractionDigits: 2 });
  const pair = [format.format(left), format.format(right)];
  if (left !== right && pair[0] === pair[1]) return [tr.decimal(String(left)), tr.decimal(String(right))];
  return pair;
}
