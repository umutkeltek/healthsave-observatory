import { describe, expect, test } from "bun:test";
import { recoveryState } from "./recoveryState";
import { pageText } from "./pageText";
import { todaySummary } from "../components/sections/TodaySections";

describe("one score, one set of words", () => {
  test("the chip and the headline say the same thing at every score", () => {
    for (let score = 0; score <= 100; score++) {
      const word = recoveryState(score).label.toLowerCase();
      const headline = todaySummary(score, [], null).split(". ")[0].toLowerCase();
      expect(headline).toContain(word);
    }
  });

  test("three words, clear without a legend", () => {
    expect([80, 60, 59, 45, 44, 0].map((score) => recoveryState(score).label)).toEqual([
      "Steady",
      "Steady",
      "Worth watching",
      "Worth watching",
      "Low",
      "Low",
    ]);
  });

  test("a low score does not send the person to a sleep signal it never used", () => {
    expect(todaySummary(20, [], null)).toStartWith("Recovery is low today.");
    expect(todaySummary(20, [], null)).not.toMatch(/sleep/i);
  });

  test("Portuguese uses one word for the chip and the headline too", () => {
    const tr = pageText("pt-BR");
    expect(tr.label(recoveryState(80).label)).toBe("Estável");
    expect(todaySummary(80, [], null, tr)).toContain("estável");
    expect(tr.label(recoveryState(20).label)).toBe("Baixa");
    expect(todaySummary(20, [], null, tr)).toContain("baixa");
  });
});
