import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import type { InsightsLatest, Narrative } from "../lib/api";
import { pageText } from "../lib/pageText";
import { briefParagraphs, briefRead } from "../lib/textPresentation";
import { GoalRibbon } from "./GoalRibbon";
import { GOAL_PRESETS } from "./FocusGoalPicker";
import { WeeklyBriefCard } from "./WeeklyBriefCard";

const pt = pageText("pt-BR");

// Synthetic briefs, as the server stores them: text, then its note.
const ENGLISH =
  "Steps averaged 8,357, down 9.4% this week. Resting heart rate held at 56.0 bpm. Try a short walk after lunch.\n\n" +
  "General wellness information, not medical advice. If something worries you, talk to a doctor.";
const PORTUGUESE =
  "**Resumo semanal**\nA média foi de 8.357 passos, uma queda de 9,4%. A frequência em repouso manteve-se em 56,0 bpm, o que combina com o bem-estar geral. Além disso, tente uma caminhada curta depois do almoço.\n\n" +
  "Informações gerais sobre bem-estar. Não substituem orientação médica. Se algo preocupar você, fale com um médico.";

function card(narrative: string, tr?: typeof pt) {
  const weekly = { insight_type: "weekly_summary", narrative, created_at: null } as Narrative;
  const latest: InsightsLatest = {
    weekly_summary: weekly,
    daily_briefing: null,
    runs: { weekly_summary: null, daily_briefing: null },
  };
  // The refresh button needs a mounted app router; the brief itself does not.
  return renderToStaticMarkup(<WeeklyBriefCard latest={latest} tr={tr} />);
}

describe("brief language", () => {
  test("a stored English brief keeps its words and figures on a Portuguese page", () => {
    const html = card(ENGLISH, pt);
    expect(html).toContain("Steps averaged 8,357, down 9.4% this week.");
    expect(html).toContain("Try a short walk after lunch.");
    expect(html).toContain("Informações gerais sobre bem-estar. Não substituem orientação médica.");
    expect(html).not.toContain("not medical advice");
  });

  test("the English page is unchanged", () => {
    const html = card(ENGLISH);
    expect(html).toContain("General wellness information, not medical advice.");
    expect(html).not.toContain("bem-estar");
  });

  test("a Portuguese brief splits like an English one and keeps its hyphens", () => {
    expect(briefRead(PORTUGUESE)).toEqual({
      lead: "A média foi de 8.357 passos, uma queda de 9,4%.",
      takeaways: ["A frequência em repouso manteve-se em 56,0 bpm, o que combina com o bem-estar geral."],
      suggestion: "Tente uma caminhada curta depois do almoço.",
    });
    expect(briefParagraphs(PORTUGUESE)).toHaveLength(1);
  });
});

test("the focus goal is shown in the page language", () => {
  for (const goal of GOAL_PRESETS) {
    const html = renderToStaticMarkup(<GoalRibbon goal={goal} seriesById={new Map()} tr={pt} />);
    expect(html).not.toContain(goal.title);
    expect(html).not.toMatch(/raising|lowering|holding/);
    expect(renderToStaticMarkup(<GoalRibbon goal={goal} seriesById={new Map()} />)).toContain(goal.title);
  }
});
