"use client";
import { usePageText } from "./I18nProvider";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useOptimistic, useTransition } from "react";

import type { MetricOption } from "./FilterBar";

// URL-state controls for /relationships: signal A, signal B, range. Holds no
// data - writes the query string and lets the server component re-fetch
// (the CompareControls idiom).
// `selected` is the page's own parse of the URL (app/relationships/page.tsx):
// a malformed signal id it dropped is not shown as chosen here.
export function RelateControls({
  metrics,
  ranges,
  selected,
}: {
  metrics: MetricOption[];
  ranges: string[];
  selected: { a: string; b: string; range: string };
}) {
  const tr = usePageText();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  // Show the pick at once and mark the bar busy while the page re-renders
  // (FilterBar idiom).
  const [pending, startTransition] = useTransition();
  const [shown, setShown] = useOptimistic(selected, (current, patch: Partial<typeof selected>) => ({
    ...current,
    ...patch,
  }));
  const { a, b, range } = shown;

  function set(key: keyof typeof selected, value: string) {
    const next = new URLSearchParams(params.toString());
    if (value) next.set(key, value);
    else next.delete(key);
    const qs = next.toString();
    startTransition(() => {
      setShown({ [key]: value });
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    });
  }

  const picker = (label: string, key: "a" | "b", value: string) => (
    <label className="filter-field">
      <span className="filter-label">{label}</span>
      <select className="filter-select" value={value} onChange={(e) => set(key, e.target.value)}>
        <option value="">{tr("Choose a signal")}</option>
        {metrics.map((m) => (
          <option key={m.id} value={m.id}>
            {tr.label(m.display_name)}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div
      className="filter-bar"
      role="search"
      aria-label={tr("Relationship controls")}
      aria-busy={pending}
      data-pending={pending || undefined}
    >
      {picker(tr("Signal A"), "a", a)}
      {picker(tr("Signal B"), "b", b)}
      <label className="filter-field">
        <span className="filter-label">{tr("Range")}</span>
        <select className="filter-select" value={range} onChange={(e) => set("range", e.target.value)}>
          {ranges.map((r) => (
            <option key={r} value={r}>
              {tr.label(r)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
