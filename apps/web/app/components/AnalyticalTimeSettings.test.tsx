import { describe, expect, spyOn, test } from "bun:test";
import { Window } from "happy-dom";
import { act } from "react";
import { createRoot } from "react-dom/client";
import * as actions from "../lib/actions";
import { renderToStaticMarkup } from "react-dom/server";
import { AnalyticalTimeSettingsForm, TimeBasisStatus, TimeBasisSummary } from "./AnalyticalTimeSettings";
import { dictionaries } from "../lib/i18n";
import type { AnalyticalTimeSettings } from "../lib/api";

const BASE_SETTINGS: AnalyticalTimeSettings = {
  time_zone: "Europe/Istanbul",
  day_boundary_minutes: 240,
  day_boundary: "04:00",
  revision: 1,
  sleep_day_assignment: "wake_time",
};

describe("AnalyticalTimeSettingsForm", () => {
  test("renders the common IANA time zones in the dropdown", () => {
    const html = renderToStaticMarkup(<AnalyticalTimeSettingsForm initial={BASE_SETTINGS} />);
    for (const zone of [
      "UTC",
      "Europe/Istanbul",
      "Europe/London",
      "America/New_York",
      "Asia/Tokyo",
    ]) {
      expect(html).toContain(zone);
    }
  });

  test("Brazilian Portuguese keeps São Paulo and the saved boundary distinct from a draft", () => {
    const copy = dictionaries["pt-BR"].analyticalTime;
    const saved = { ...BASE_SETTINGS, time_zone: "America/Sao_Paulo" };
    const html = renderToStaticMarkup(<AnalyticalTimeSettingsForm initial={saved} copy={copy} />);
    expect(html).toContain("Fuso horário");
    expect(html).toContain("Salvar ajustes de horário");
    expect(html).toContain("Configuração atual: America/Sao_Paulo · início do dia às 04:00");
    const draft = renderToStaticMarkup(<TimeBasisSummary saved={saved} draft={BASE_SETTINGS} copy={copy} />);
    expect(draft).toContain("Ainda não salvo: Europe/Istanbul · início do dia às 04:00");
  });

  test("preserves a saved alias outside the browser list", () => {
    const custom = { ...BASE_SETTINGS, time_zone: "US/Pacific" };
    const html = renderToStaticMarkup(<AnalyticalTimeSettingsForm initial={custom} />);
    const match = html.match(/<option[^>]*value="US\/Pacific"[^>]*selected[^>]*>US\/Pacific<\/option>/);
    expect(match).not.toBeNull();
  });

  test("chooses and saves São Paulo and Kolkata without changing the day boundary", async () => {
    const window = new Window();
    const rootElement = window.document.createElement("div");
    Object.assign(globalThis, { window, document: window.document, IS_REACT_ACT_ENVIRONMENT: true });
    const root = createRoot(rootElement);
    const save = spyOn(actions, "updateAnalyticalTimeAction").mockResolvedValue({ ok: true });
    const options = Intl.DateTimeFormat().resolvedOptions();
    const browser = spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions")
      .mockReturnValue({ ...options, timeZone: "America/Sao_Paulo" });
    const zones = spyOn(Intl, "supportedValuesOf")
      .mockReturnValue(["America/Sao_Paulo", "Asia/Calcutta", "Africa/Nairobi"]);
    try {
      const initial = { ...BASE_SETTINGS, time_zone: "UTC", revision: 0 };
      await act(async () => root.render(<AnalyticalTimeSettingsForm initial={initial} />));
      const select = rootElement.querySelector("select")!;
      const button = (label: string) => Array.from(rootElement.querySelectorAll("button"))
        .find((item) => item.textContent === label);
      expect(select.value).toBe("UTC");
      expect(rootElement.textContent).toContain("Days are counted in UTC. Your browser is in America/Sao_Paulo.");
      expect(select.querySelectorAll('option[value="Africa/Nairobi"]').length).toBe(1);
      expect(select.querySelectorAll('option[value="Asia/Calcutta"]').length).toBe(0);
      await act(async () => button("Use it")!.click());
      expect(select.value).toBe("America/Sao_Paulo");
      expect(save).not.toHaveBeenCalled();

      for (const zone of ["Asia/Kolkata", "America/Sao_Paulo"]) {
        expect(select.querySelectorAll('option[value="' + zone + '"]').length).toBe(1);
        await act(async () => {
          select.value = zone;
          select.dispatchEvent(new window.Event("change", { bubbles: true }));
        });
        expect(select.value).toBe(zone);
        await act(async () => button("Save time basis")!.click());
        expect(save).toHaveBeenLastCalledWith({ time_zone: zone, day_boundary_minutes: 240 });
      }
      expect(save).toHaveBeenCalledTimes(2);
      await act(async () => root.render(<AnalyticalTimeSettingsForm initial={{ ...initial, time_zone: "US/Pacific" }} />));
      expect(button("Use it")).toBeUndefined();
      expect(select.querySelector('option[value="US/Pacific"]')).not.toBeNull();
    } finally {
      await act(async () => root.unmount());
      save.mockRestore();
      browser.mockRestore();
      zones.mockRestore();
      for (const key of ["window", "document", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
      await window.happyDOM.close();
    }
  });

  test("a zone saved while the form is open replaces what was not edited", async () => {
    const window = new Window();
    const rootElement = window.document.createElement("div");
    Object.assign(globalThis, { window, document: window.document, IS_REACT_ACT_ENVIRONMENT: true });
    const root = createRoot(rootElement as never);
    const values = () => Array.from(rootElement.querySelectorAll("select")).map((select) => select.value);
    try {
      const never = { ...BASE_SETTINGS, time_zone: "UTC", revision: 0 };
      await act(async () => root.render(<AnalyticalTimeSettingsForm initial={never} />));
      const boundary = rootElement.querySelectorAll("select")[1]!;
      await act(async () => {
        boundary.value = "360";
        boundary.dispatchEvent(new window.Event("change", { bubbles: true }));
      });
      await act(async () => root.render(
        <AnalyticalTimeSettingsForm initial={{ ...BASE_SETTINGS, day_boundary_minutes: 0, revision: 1 }} />,
      ));
      expect(values()).toEqual(["Europe/Istanbul", "360"]);
    } finally {
      await act(async () => root.unmount());
      for (const key of ["window", "document", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
      await window.happyDOM.close();
    }
  });

  test("offers the canonical day-boundary presets (00:00 → 12:00)", () => {
    const html = renderToStaticMarkup(<AnalyticalTimeSettingsForm initial={BASE_SETTINGS} />);
    for (const label of ["00:00", "02:00", "04:00", "06:00", "12:00"]) {
      expect(html).toContain(label);
    }
  });

  test("current basis line shows the saved time zone and boundary", () => {
    const html = renderToStaticMarkup(<AnalyticalTimeSettingsForm initial={BASE_SETTINGS} />);
    expect(html).toContain("Current basis:");
    expect(html).toContain("Europe/Istanbul");
    expect(html).toContain("04:00");
  });

  test("save button reads 'Save time basis' when idle", () => {
    const html = renderToStaticMarkup(<AnalyticalTimeSettingsForm initial={BASE_SETTINGS} />);
    expect(html).toContain("Save time basis");
  });
});

describe("TimeBasisSummary", () => {
  // The bug: "Current basis" printed the form's draft, so an unsaved (or
  // failed) change read as the basis the analyses use.
  test("the current basis is the saved one; a different draft is marked unsaved", () => {
    const html = renderToStaticMarkup(
      <TimeBasisSummary saved={BASE_SETTINGS} draft={{ time_zone: "UTC", day_boundary_minutes: 0 }} />,
    );
    expect(html).toContain("Current basis: Europe/Istanbul · day boundary 04:00");
    expect(html).toContain("Not saved yet: UTC · day boundary 00:00");
  });

  test("a draft equal to the saved basis shows no unsaved line", () => {
    const html = renderToStaticMarkup(
      <TimeBasisSummary saved={BASE_SETTINGS} draft={{ time_zone: "Europe/Istanbul", day_boundary_minutes: 240 }} />,
    );
    expect(html).toContain("Current basis: Europe/Istanbul · day boundary 04:00");
    expect(html).not.toContain("Not saved yet");
  });
});

describe("TimeBasisStatus", () => {
  test("a failed save renders as an error whatever its wording", () => {
    const html = renderToStaticMarkup(<TimeBasisStatus status={{ kind: "error", message: "Saved state unknown" }} />);
    expect(html).toContain("exp-error");
  });
});
