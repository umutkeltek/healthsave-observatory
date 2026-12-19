import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { CountUp } from "./CountUp";

// L-233 (2026-12-19): the Activity Steps card printed "6137" while the
// "7d avg 6,480" line under it grouped its digits. The card's number must
// group the same way, on the server and in every animation frame.
describe("CountUp", () => {
  test("groups thousands like the 7d avg line under it", () => {
    expect(renderToStaticMarkup(<CountUp value={6137} />)).toBe("6,137");
    expect(renderToStaticMarkup(<CountUp value={1234567} />)).toBe("1,234,567");
  });

  test("leaves small and negative numbers readable", () => {
    expect(renderToStaticMarkup(<CountUp value={0} />)).toBe("0");
    expect(renderToStaticMarkup(<CountUp value={72} />)).toBe("72");
    expect(renderToStaticMarkup(<CountUp value={-1500} />)).toBe("-1,500");
  });
});
