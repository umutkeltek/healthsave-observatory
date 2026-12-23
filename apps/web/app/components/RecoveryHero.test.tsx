import { describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { RecoveryHero } from "./RecoveryHero";

const ISTANBUL = { time_zone: "Europe/Istanbul", day_boundary_minutes: 0 };

describe("RecoveryHero", () => {
  test("an older estimate is dated, muted, and linked to its calculation instead of presented as current", () => {
    const html = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="just now"
        score={92}
        summary="Your last recovery estimate. This calculation is over 24 hours old."
        ribbon={null}
        recency="older"
        computedAt="2026-10-13T06:00:00Z"
        evidenceHref="/findings?finding=103#selected-finding"
        deltaPct={20}
      />,
    );
    expect(html).toContain("Older estimate");
    expect(html).toContain("Last estimate");
    expect(html).toContain("dial-tone-muted");
    // 06:00 UTC on the clock at home in Istanbul, without a zone name.
    expect(html).toContain('<time dateTime="2026-10-13T06:00:00Z">Computed Oct 13, 09:00</time>');
    expect(html).toContain('href="/findings?finding=103#selected-finding"');
    expect(html).not.toContain("Steady");
    expect(html).not.toContain("+20% vs baseline");
  });

  test("shows the headline and dek split from the summary", () => {
    const html = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={82}
        summary="You look steady. The findings below show what changed."
        ribbon={null}
      />,
    );
    expect(html).toContain("You look steady.");
    expect(html).toContain("The findings below show what changed.");
  });

  test("maps score 82 to the Steady state with the corresponding CSS hook", () => {
    const html = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={82}
        summary="You look steady. No major changes need attention."
        ribbon={null}
      />,
    );
    expect(html).toContain("state-steady");
    expect(html).toContain('<span class="hero-chip">Steady</span>');
  });

  test("says which signals the score uses, and that sleep is not one of them", () => {
    const withScore = renderToStaticMarkup(
      <RecoveryHero freshness="fresh" score={82} summary="You look steady." ribbon={null} />,
    );
    const withoutScore = renderToStaticMarkup(
      <RecoveryHero freshness="fresh" score={null} summary="Recovery is still building." ribbon={null} />,
    );
    expect(withScore).toContain(
      "The score uses heart rate variability, resting heart rate, respiratory rate and temperature. Sleep is not part of it.",
    );
    expect(withoutScore).not.toContain("Sleep is not part of it.");
  });

  test("maps score 65 to Steady and score 50 to Worth watching", () => {
    const html65 = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={65}
        summary="Steady day. Nothing dramatic."
        ribbon={null}
      />,
    );
    const html50 = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={50}
        summary="Some signals are worth watching today. Start below."
        ribbon={null}
      />,
    );
    expect(html65).toContain("Steady");
    expect(html50).toContain("Worth watching");
  });

  test("renders 'Building' chip and muted tone when score is null", () => {
    const html = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={null}
        summary="Building…"
        ribbon={null}
      />,
    );
    expect(html).toContain("Building");
    expect(html).toContain("dial-tone-muted");
  });

  test("shows evidence label only when provided", () => {
    const without = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={70}
        summary="Steady. Calm baseline."
        ribbon={null}
      />,
    );
    const withEvidence = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={70}
        summary="Steady. Calm baseline."
        ribbon={null}
        evidenceLabel="3 of 4 signals"
      />,
    );
    expect(without).not.toContain("hero-evidence");
    expect(withEvidence).toContain("hero-evidence");
    expect(withEvidence).toContain("3 of 4 signals");
  });

  test("formats a negative delta with the en-dash character and abs()", () => {
    const html = renderToStaticMarkup(
      <RecoveryHero
        basis={ISTANBUL}
        freshness="fresh"
        score={70}
        summary="Slightly down. Watch HRV."
        ribbon={null}
        deltaPct={-12.4}
      />,
    );
    expect(html).toContain("−12% vs baseline");
    expect(html).not.toContain("-12%");
  });
});
