import { afterEach, describe, expect, test } from "bun:test";

import type { TriggerAnalysisResult } from "./actions";
import { postInsightsTrigger } from "./api";
import { type Checks, checksLine, outcomeOfError, refreshNote, whenItRuns } from "./checks";
import { pageText } from "./pageText";

const pt = pageText("pt-BR");

const done: TriggerAnalysisResult = { ok: true, status: "completed", outcome: "completed" };
const skipped: TriggerAnalysisResult = { ok: true, status: "skipped", outcome: "skipped" };
const disabled: TriggerAnalysisResult = { ok: false, error: "weekly_summary is disabled", outcome: "disabled" };
const running: TriggerAnalysisResult = { ok: false, error: "x -> TimeoutError", outcome: "running" };
const failed = (error?: string): TriggerAnalysisResult => ({ ok: false, error, outcome: "failed" });

describe("what a press on Refresh says", () => {
  // The bug: the brief was switched off, the two checks ran, and the page said nothing about them.
  test("which checks ran, which had nothing new and which are switched off", () => {
    expect(refreshNote({ recovery: done, relationships: skipped, brief: disabled })).toEqual({
      text: "Updated: recovery score. Nothing new: relationships. Switched off on this server: AI brief.",
      briefOff: true,
    });
    expect(refreshNote({ recovery: disabled, relationships: disabled })).toEqual({
      text: "Switched off on this server: recovery score and relationships.",
      briefOff: false,
    });
  });

  test("everything worked", () => {
    expect(refreshNote({ recovery: done, relationships: done, brief: done }).text).toBe(
      "Updated: recovery score, relationships, and AI brief.",
    );
  });

  test("a check that is still running is not called failed", () => {
    expect(refreshNote({ recovery: running, relationships: done }).text).toBe(
      "Updated: relationships. Still running: recovery score. Open this page again in a minute to see the result.",
    );
  });

  // The bug: any error whose text contained "disabled" read as "briefs are off".
  test("a failure whose text mentions 'disabled' is still a failure", () => {
    expect(refreshNote({ recovery: done, relationships: done, brief: failed("cloud provider disabled by consent") })).toEqual({
      text: "Updated: recovery score and relationships. Did not finish: AI brief (cloud provider disabled by consent). Try again in a minute.",
      briefOff: false,
    });
  });

  test("a check without an answer did not finish", () => {
    expect(refreshNote({ recovery: { ok: false }, relationships: done }).text).toBe(
      "Updated: relationships. Did not finish: recovery score. Try again in a minute.",
    );
  });

  test("the path of a request is not a reason a person can read", () => {
    expect(refreshNote({ recovery: failed("/api/v2/insights/trigger -> 500"), relationships: done }).text).toBe(
      "Updated: relationships. Did not finish: recovery score. Try again in a minute.",
    );
    expect(refreshNote({ recovery: failed("Não foi possível executar a análise."), relationships: done }, pt).text).toBe(
      "Atualizado: relações. Não terminou: pontuação de recuperação. Tente de novo em um minuto.",
    );
  });

  // Signed out: every request comes back with the same sentence; it is said once.
  test("one reason shared by every check stands alone", () => {
    const signedOut: TriggerAnalysisResult = { ok: false, error: "You are signed out. Sign in again." };
    expect(refreshNote({ recovery: signedOut, relationships: signedOut, brief: signedOut })).toEqual({
      text: "You are signed out. Sign in again.",
      briefOff: false,
    });
  });

  test("in Portuguese", () => {
    expect(refreshNote({ recovery: done, relationships: skipped, brief: disabled }, pt).text).toBe(
      "Atualizado: pontuação de recuperação. Sem novidades: relações. Desativado neste servidor: resumo com IA.",
    );
  });
});

describe("when a check runs by itself", () => {
  test("the times in the settings file, in words", () => {
    expect(whenItRuns("*/30 * * * *")).toBe("every 30 minutes");
    expect(whenItRuns("0 6 * * *")).toBe("every day at 06:00");
    expect(whenItRuns("5 14 * * *")).toBe("every day at 14:05");
    expect(whenItRuns("0 9 * * 1")).toBe("every week, Monday at 09:00");
    expect(whenItRuns("0 9 * * mon")).toBe("every week, Monday at 09:00");
    expect(whenItRuns("0 9 * * 0")).toBe("every week, Sunday at 09:00");
    expect(whenItRuns("0 9 * * 7")).toBe("every week, Sunday at 09:00");
    expect(whenItRuns("0 10 1 * *")).toBe("every month, day 1 at 10:00");
    expect(whenItRuns("0 9 * * 1", pt)).toBe("toda semana, segunda-feira às 09:00");
  });

  test("a time it cannot put into words is not guessed", () => {
    for (const cron of ["0 6,18 * * *", "0 9 * * 1-5", "0 9 1 6 *", "0 9 1 * 1", "61 6 * * *", "0 24 * * *", "0 9 * * 8", "", "x"]) {
      expect(whenItRuns(cron)).toBe("at the times set on the server");
    }
  });
});

const DEFAULT: Checks = {
  anomaly_check: { enabled: true, cron: "*/30 * * * *", after_sync: true },
  recovery_check: { enabled: true, cron: "0 6 * * *", after_sync: false },
  trend_analysis: { enabled: true, cron: "0 9 * * 1", after_sync: false },
  correlation_analysis: { enabled: true, cron: "0 10 1 * *", after_sync: false },
  daily_briefing: { enabled: false, cron: "0 7 * * *", after_sync: false },
  weekly_summary: { enabled: false, cron: "0 8 * * 1", after_sync: false },
};

describe("the line that says when checks run", () => {
  test("reads this server's own settings", () => {
    expect(checksLine(DEFAULT)).toBe(
      "These checks run by themselves: unusual readings every 30 minutes and after a sync; recovery score every day at 06:00; " +
        "trends every week, Monday at 09:00; relationships every month, day 1 at 10:00. Switched off on this server: AI brief.",
    );
    expect(checksLine({ ...DEFAULT, daily_briefing: { enabled: true, cron: "30 7 * * *", after_sync: false } })).toEndWith(
      "relationships every month, day 1 at 10:00; AI brief every day at 07:30.",
    );
  });

  test("says so when nothing runs by itself", () => {
    const off = Object.fromEntries(Object.entries(DEFAULT).map(([name, check]) => [name, { ...check, enabled: false }])) as Checks;
    expect(checksLine(off)).toBe(
      "No check runs by itself: all of them are switched off in this server's settings (config.yaml or .env).",
    );
  });

  test("an older server that does not say gets the sentence for a standard setup", () => {
    expect(checksLine(undefined)).toBe(
      "In the standard setup these checks run by themselves: unusual readings every 30 minutes and after a sync; " +
        "recovery score every day at 06:00; trends every week, Monday at 09:00; relationships every month, day 1 at 10:00.",
    );
  });

  test("in Portuguese", () => {
    expect(checksLine(DEFAULT, pt)).toBe(
      "Estas verificações são feitas automaticamente: medições fora do comum a cada 30 minutos e após uma sincronização; " +
        "pontuação de recuperação todos os dias às 06:00; tendências toda semana, segunda-feira às 09:00; " +
        "relações todo mês, dia 1 às 10:00. Desativado neste servidor: resumo com IA.",
    );
  });
});

describe("what the server's answer to a refresh means", () => {
  const realFetch = globalThis.fetch;
  afterEach(() => {
    globalThis.fetch = realFetch;
  });
  const outcomeWith = async (answer: () => Promise<Response>) => {
    globalThis.fetch = answer as unknown as typeof fetch;
    return outcomeOfError(await postInsightsTrigger("recovery_check").catch((error: unknown) => error));
  };

  test("409 is switched off, no answer in time is still running, the rest failed", async () => {
    expect(await outcomeWith(async () => Response.json({ detail: "recovery is disabled" }, { status: 409 }))).toBe("disabled");
    expect(await outcomeWith(async () => { throw new DOMException("late", "TimeoutError"); })).toBe("running");
    expect(await outcomeWith(async () => { throw new TypeError("fetch failed"); })).toBe("failed");
    expect(await outcomeWith(async () => Response.json({ detail: "boom" }, { status: 500 }))).toBe("failed");
  });
});
