"use server";
import { getPageText } from "./i18n.server";

// Server actions for the experiment write surface. These run on the Next server
// (never the browser), so the X-API-Key injected by lib/api.ts stays private.
// Each revalidates "/" so the dashboard re-renders with the new state.

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";

import {
  abandonExperiment,
  analyzeExperiment,
  ApiError,
  applyIntelligence,
  type ApplyIntelligencePayload,
  type ConsentPayload,
  type CreateMomentPayload,
  createMoment,
  type DetectCandidate,
  fetchDetectLocal,
  fetchOwners,
  markHabitDay,
  forgetMessageDestination,
  type MessageTestAnswer,
  postConsent,
  postInsightsTrigger,
  postTestConnection,
  saveFirstTimeZone,
  startHabitTest,
  type StartHabitTestPayload,
  stopHabitTest,
  saveMessages,
  type SaveMessagesPayload,
  sendTestMessage,
  type TestConnectionPayload,
  type TestConnectionResult,
  type UpdateAnalyticalTimePayload,
  updateAnalyticalTime,
} from "./api";
import {
  type Dictionary,
  fillTemplate,
  getDictionary,
  LOCALE_COOKIE,
  resolveAvailableLocale,
  type Locale,
} from "./i18n";
import {
  type Density,
  DENSITY_COOKIE,
  DASHBOARD_COOKIE,
  appendSavedPanel,
  evictedPanels,
  type FocusGoal,
  FOCUS_GOAL_COOKIE,
  MAX_PINS,
  MAX_SAVED_PANEL_LABEL,
  MAX_SAVED_PANEL_STATE,
  parseFocusGoal,
  parsePinned,
  parseSections,
  parseSavedPanels,
  PINNED_COOKIE,
  SAVED_PANELS_COOKIE,
  type TemplateId,
  TEMPLATES,
} from "./prefs";
import { outcomeOfError } from "./checks";
import { deserializeExploreState } from "./explore";
import { FIRST_ZONE_COOKIE } from "./firstZone";
import type { Message, PageText } from "./pageText";
import { PARTICIPANT_COOKIE, parseOwnerCookie } from "./participants";
import { assertWebSession } from "./webSession.server";

export type ActionResult = { ok: boolean; error?: string };

// The catalog in the interface language, for messages an action returns.
async function interfaceDictionary(): Promise<Dictionary> {
  const jar = await cookies();
  return getDictionary(
    resolveAvailableLocale(jar.get(LOCALE_COOKIE)?.value, process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES === "1"),
  );
}

// Why an action failed, in words: the sentence the server or this file wrote,
// else the fallback. A path, an error name or a list of refused fields is for programs.
function failure(error: unknown, fallback: string, tr: PageText): ActionResult {
  if (error instanceof ApiError && error.status === null) {
    return { ok: false, error: `${fallback} ${tr("The server did not answer. Try again in a minute.")}` };
  }
  const said = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : null;
  return { ok: false, error: !tr.pt && said && !/^(\/api\/|[[{])/.test(said) ? said : fallback };
}

export async function analyzeExperimentAction(id: string): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await analyzeExperiment(id);
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not analyze the experiment."), tr);
  }
}

export async function abandonExperimentAction(id: string): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await abandonExperiment(id);
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not stop the experiment."), tr);
  }
}

// Intelligence (LLM narrator) settings. Apply + consent revalidate both the
// settings page and the shell (the egress chip reads the same posture);
// test-connection performs no write, so it only returns the probe result.

export async function applyIntelligenceAction(
  payload: ApplyIntelligencePayload,
): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await applyIntelligence(payload);
    revalidatePath("/intelligence");
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not save Intelligence settings."), tr);
  }
}

export async function consentAction(payload: ConsentPayload): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await postConsent(payload);
    revalidatePath("/intelligence");
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not update consent."), tr);
  }
}

export type TestActionResult = ActionResult & { result?: TestConnectionResult };

export async function testConnectionAction(
  payload: TestConnectionPayload,
): Promise<TestActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const result = await postTestConnection(payload);
    return { ok: true, result };
  } catch (error) {
    return failure(error, tr("Could not reach the provider."), tr);
  }
}

export type DetectActionResult = ActionResult & { candidates?: DetectCandidate[] };

export async function detectLocalAction(): Promise<DetectActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const { candidates } = await fetchDetectLocal();
    return { ok: true, candidates };
  } catch (error) {
    return failure(error, tr("Could not probe for a local model."), tr);
  }
}

export async function updateAnalyticalTimeAction(
  payload: UpdateAnalyticalTimePayload,
): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await updateAnalyticalTime(payload);
    // Every page counts days with it.
    revalidatePath("/", "layout");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not save analytical time settings."), tr);
  }
}

// The browser's time zone, on the first visit to a server where none was saved.
// Quiet when it fails: the days stay UTC days and Settings still offers the zone.
export async function saveFirstTimeZoneAction(timeZone: string): Promise<void> {
  await assertWebSession();
  try {
    if (await saveFirstTimeZone(timeZone)) {
      (await cookies()).set(FIRST_ZONE_COOKIE, timeZone, {
        path: "/",
        maxAge: 60 * 60 * 24 * 3,
        sameSite: "lax",
        httpOnly: true,
      });
    }
  } catch {
    return;
  }
  revalidatePath("/", "layout");
}

// ── Habit test actions ──────────────────────────────────────────────

async function changeHabitTest(change: () => Promise<unknown>, fallback: string, tr: PageText): Promise<ActionResult> {
  await assertWebSession();
  try {
    await change();
  } catch (error) {
    return failure(error, fallback, tr);
  }
  revalidatePath("/");
  revalidatePath("/experiments");
  return { ok: true };
}

export async function startHabitTestAction(payload: StartHabitTestPayload): Promise<ActionResult> {
  const tr = await getPageText();
  return changeHabitTest(() => startHabitTest(payload), tr("Could not start the test."), tr);
}

export async function stopHabitTestAction(id: string): Promise<ActionResult> {
  const tr = await getPageText();
  return changeHabitTest(() => stopHabitTest(id), tr("Could not stop the test."), tr);
}

export async function markHabitDayAction(id: string, day: string, missed: boolean): Promise<ActionResult> {
  const tr = await getPageText();
  return changeHabitTest(() => markHabitDay(id, day, missed), tr("Could not save this."), tr);
}

// ── Moment actions ──────────────────────────────────────────────────

export async function createMomentAction(
  payload: CreateMomentPayload,
): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await createMoment(payload);
    revalidatePath("/timeline");
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not add this moment."), tr);
  }
}

// ── Preference actions (cookie-backed; see lib/prefs.ts) ──────────────

export async function togglePinAction(metricId: string): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const jar = await cookies();
    const pinned = parsePinned(jar.get(PINNED_COOKIE)?.value);
    if (!pinned.includes(metricId) && pinned.length >= MAX_PINS) {
      // Refused out loud: the pin would otherwise not be kept.
      return { ok: false, error: fillTemplate((await interfaceDictionary()).prefs.pinLimit, { max: MAX_PINS }) };
    }
    const next = pinned.includes(metricId) ? pinned.filter((id) => id !== metricId) : [...pinned, metricId];
    jar.set(PINNED_COOKIE, JSON.stringify(next), {
      path: "/",
      maxAge: 60 * 60 * 24 * 365,
      sameSite: "lax",
      httpOnly: true,
    });
    revalidatePath("/");
    revalidatePath("/library");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not update pinned signals."), tr);
  }
}

export async function setDensityAction(mode: Density): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const jar = await cookies();
    jar.set(DENSITY_COOKIE, mode === "observatory" ? "observatory" : "essentials", {
      path: "/",
      maxAge: 60 * 60 * 24 * 365,
      sameSite: "lax",
      httpOnly: true,
    });
    // No explicit revalidate: cookie writes in a server action already
    // invalidate the router cache, and every page is dynamic - the old
    // revalidatePath("/", "layout") forced a full re-render storm that made
    // the toggle feel sluggish. The nav itself is optimistic client state.
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not switch the view mode."), tr);
  }
}

// Participant view (migration 029). The choice is a session cookie, so a closed
// browser comes back to the primary person. Only an owner the server actually
// lists can be chosen; anything else (or the primary person) clears it.
export async function setParticipantAction(ownerId: string): Promise<ActionResult> {
  await assertWebSession();
  // The switcher is translated: answer in the interface language.
  const jar = await cookies();
  const { participants } = getDictionary(
    resolveAvailableLocale(jar.get(LOCALE_COOKIE)?.value, process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES === "1"),
  );
  try {
    const owner = parseOwnerCookie(ownerId);
    if (owner === null) {
      jar.delete(PARTICIPANT_COOKIE);
      return { ok: true };
    }
    const { owners } = await fetchOwners();
    if (!owners.some((entry) => entry.id.toLowerCase() === owner && !entry.is_default)) {
      return { ok: false, error: participants.notListed };
    }
    jar.set(PARTICIPANT_COOKIE, owner, { path: "/", sameSite: "lax", httpOnly: true });
    return { ok: true };
  } catch {
    // Not the raw API error: the switcher shows this in its own language.
    return { ok: false, error: participants.switchFailed };
  }
}

export async function setLocaleAction(locale: Locale): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const selected = resolveAvailableLocale(
      locale,
      process.env.HEALTHSAVE_EXPERIMENTAL_LOCALES === "1",
    );
    if (selected !== locale) {
      return { ok: false, error: tr("That language is not available in this build.") };
    }
    const jar = await cookies();
    jar.set(LOCALE_COOKIE, selected, {
      path: "/",
      maxAge: 60 * 60 * 24 * 365,
      sameSite: "lax",
      httpOnly: true,
    });
    return { ok: true };
  } catch {
    return { ok: false, error: tr("Could not switch the language.") };
  }
}

export async function setFocusGoalAction(goal: FocusGoal): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    // Round-trip through the parser so only a well-formed goal is ever stored.
    const clean = parseFocusGoal(JSON.stringify(goal));
    if (!clean) return { ok: false, error: tr("That goal is missing a title or metrics.") };
    const jar = await cookies();
    jar.set(FOCUS_GOAL_COOKIE, JSON.stringify(clean), {
      path: "/",
      maxAge: 60 * 60 * 24 * 365,
      sameSite: "lax",
      httpOnly: true,
    });
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not set the focus goal."), tr);
  }
}

export async function clearFocusGoalAction(): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const jar = await cookies();
    jar.delete(FOCUS_GOAL_COOKIE);
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not clear the focus goal."), tr);
  }
}

// ── Dashboard template / section toggle actions ──────────────────────────

export async function applyTemplateAction(templateId: TemplateId): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const template = TEMPLATES.find((t) => t.id === templateId);
    if (!template) return { ok: false, error: tr("Unknown template.") };
    const jar = await cookies();
    jar.set(DASHBOARD_COOKIE, JSON.stringify(template.sections), {
      path: "/",
      maxAge: 60 * 60 * 24 * 365,
      sameSite: "lax",
      httpOnly: true,
    });
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not apply the dashboard template."), tr);
  }
}

export async function toggleSectionAction(section: string): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const jar = await cookies();
    const current = parseSections(jar.get(DASHBOARD_COOKIE)?.value);
    if (!(section in current)) return { ok: false, error: tr("Unknown section: {0}", section) };
    (current as Record<string, boolean>)[section] = !(current as Record<string, boolean>)[section];
    jar.set(DASHBOARD_COOKIE, JSON.stringify(current), {
      path: "/",
      maxAge: 60 * 60 * 24 * 365,
      sameSite: "lax",
      httpOnly: true,
    });
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not toggle the dashboard section."), tr);
  }
}

export async function resetSectionsAction(): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const jar = await cookies();
    jar.delete(DASHBOARD_COOKIE);
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not reset dashboard sections."), tr);
  }
}

// ── Saved Explore panels → Today bridge ─────────────────────────────────

// `removed`: labels of older views this save pushed off Today to make room.
export async function saveExplorePanelAction(
  state: string,
  label: string,
): Promise<ActionResult & { removed?: string[] }> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const cleanLabel = label.trim().slice(0, MAX_SAVED_PANEL_LABEL);
    if (!cleanLabel) return { ok: false, error: tr("A label is required.") };
    if (!state || state.length > MAX_SAVED_PANEL_STATE) {
      return { ok: false, error: tr("This Explore view is too large to save to Today.") };
    }
    // An emptied dashboard would draw nothing on Today, with no way to remove it.
    if (!deserializeExploreState(state)?.panels.length) {
      return { ok: false, error: (await interfaceDictionary()).prefs.emptyView };
    }
    const jar = await cookies();
    const panels = parseSavedPanels(jar.get(SAVED_PANELS_COOKIE)?.value);
    const id = `panel_${Date.now()}`;
    const added = { id, label: cleanLabel, state };
    const next = appendSavedPanel(panels, added);
    const removed = evictedPanels(panels, next, added).map((panel) => panel.label);
    jar.set(SAVED_PANELS_COOKIE, JSON.stringify(next), {
      path: "/",
      maxAge: 60 * 60 * 24 * 365,
      sameSite: "lax",
      httpOnly: true,
    });
    revalidatePath("/");
    return { ok: true, removed };
  } catch (error) {
    return failure(error, tr("Could not save this panel to Today."), tr);
  }
}

export async function removeSavedPanelAction(id: string): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const jar = await cookies();
    const panels = parseSavedPanels(jar.get(SAVED_PANELS_COOKIE)?.value);
    const next = panels.filter((p) => p.id !== id);
    if (next.length === 0) jar.delete(SAVED_PANELS_COOKIE);
    else {
      jar.set(SAVED_PANELS_COOKIE, JSON.stringify(next), {
        path: "/",
        maxAge: 60 * 60 * 24 * 365,
        sameSite: "lax",
        httpOnly: true,
      });
    }
    revalidatePath("/");
    return { ok: true };
  } catch (error) {
    return failure(error, tr("Could not remove the saved panel."), tr);
  }
}

// What a trigger did, from the server's own answer (v2_insights.py):
// completed / skipped (200, nothing new produced) / disabled (409) / failed;
// running when it was still at work after the time the page waits, which is also
// what happens while the same check is already running for somebody else.
// Callers decide on this, never on the wording of an error.
export type TriggerOutcome = "completed" | "skipped" | "disabled" | "running" | "failed";
export type TriggerAnalysisResult = ActionResult & { status?: string; outcome?: TriggerOutcome };

// On-demand narration/analysis refresh (the Weekly Brief card's button). A
// 409 means the analysis block is disabled - said calmly, not as an error.
export async function triggerAnalysisAction(
  type: "correlation_analysis" | "recovery_check" | "daily_briefing" | "weekly_summary",
): Promise<TriggerAnalysisResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    const result = await postInsightsTrigger(type);
    revalidatePath("/");
    revalidatePath("/findings");
    revalidatePath("/relationships");
    return { ok: true, status: result.status, outcome: result.status === "completed" ? "completed" : "skipped" };
  } catch (error) {
    return { ...failure(error, tr("Could not run the analysis."), tr), outcome: outcomeOfError(error) };
  }
}

// saved: what was typed is stored, even if the test after it did not go out.
export type MessageActionResult = ActionResult & { saved?: boolean; test?: MessageTestAnswer };

// A sentence the server wrote for the person, in their language when the page
// has it. A list of refused fields (FastAPI's 422) is for programs.
function messageFailure(error: unknown, fallback: Message, tr: PageText): ActionResult {
  const said = error instanceof ApiError ? error.detail : null;
  const plain = said && !said.startsWith("[") && !said.startsWith("/api/");
  return { ok: false, error: tr.error(plain ? said : fallback, fallback) };
}

export async function sendTestMessageAction(): Promise<MessageActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    return { ok: true, test: await sendTestMessage() };
  } catch (error) {
    return messageFailure(error, "The server did not finish the test.", tr);
  }
}

// A new destination is tested at once: a wrong password shows now, not on Sunday.
export async function saveMessagesAction(payload: SaveMessagesPayload): Promise<MessageActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await saveMessages(payload);
  } catch (error) {
    return messageFailure(error, "Could not save.", tr);
  }
  return payload.destination ? { ...(await sendTestMessageAction()), saved: true } : { ok: true, saved: true };
}

export async function forgetMessageDestinationAction(): Promise<ActionResult> {
  const tr = await getPageText();
  await assertWebSession();
  try {
    await forgetMessageDestination();
    return { ok: true };
  } catch (error) {
    return messageFailure(error, "Could not remove it.", tr);
  }
}
