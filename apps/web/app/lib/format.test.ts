import { describe, expect, test } from "bun:test";

import { daysCovered, formatPValue, pValueLabel } from "./format";

test("one day is written as one day", () => {
  expect([0, 1, 2].map((days) => daysCovered(days))).toEqual(["0 days covered", "1 day covered", "2 days covered"]);
});

describe("p-values", () => {
  test("three decimals while they fit", () => {
    expect(formatPValue(0.0071)).toBe("0.007");
    expect(formatPValue(0.05)).toBe("0.05");
    expect(pValueLabel(0.0071)).toBe("p = 0.007");
  });

  test("a p-value that rounds to zero reads as below 0.001, never as 0", () => {
    expect(formatPValue(0)).toBe("< 0.001");
    expect(formatPValue(1.2e-9)).toBe("< 0.001");
    expect(pValueLabel(0)).toBe("p < 0.001");
  });
});
