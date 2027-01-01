import { parseEntry, type Entry, type FirstReview } from "./questions";

// One item per revision. Saving in another tab cannot replace a prior answer.
// The demo never opens the real journal.
const prefix = "healthsave.replay.question.v1.";
export function readBook(store: Storage) {
  const items: Entry[] = [];
  let skipped = 0;
  for (let i = 0; i < store.length; i++) {
    const key = store.key(i);
    if (!key?.startsWith(prefix)) continue;
    try {
      const item = parseEntry(store.getItem(key)!);
      if (key !== prefix + item.id) throw new Error();
      items.push(item);
    } catch {
      skipped++;
    }
  }
  return { items: items.sort((a, b) => b.id.localeCompare(a.id)), skipped };
}
export function saveEntry(store: Storage, item: Entry) {
  const text = JSON.stringify(item);
  parseEntry(text);
  if (store.getItem(prefix + item.id) !== null) throw new Error("Already saved");
  store.setItem(prefix + item.id, text);
}
export function removeEntry(store: Storage, item: Entry) {
  store.removeItem(prefix + item.id);
}

// Only after the owner chooses to keep the result. Never resurrect an entry
// removed in another tab, or replace the first result with a later one.
export function keepReview(store: Storage, item: Entry, firstReview: FirstReview) {
  const key = prefix + item.id;
  const previous = parseEntry(store.getItem(key)!);
  if (previous.id !== item.id || previous.firstReview) throw new Error("Question changed");
  const text = JSON.stringify({ ...previous, firstReview });
  const next = parseEntry(text);
  store.setItem(key, text);
  return next;
}
