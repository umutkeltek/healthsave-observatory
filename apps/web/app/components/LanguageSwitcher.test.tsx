import { expect, spyOn, test } from "bun:test";
import { Window } from "happy-dom";
import { AppRouterContext, type AppRouterInstance } from "next/dist/shared/lib/app-router-context.shared-runtime";
import { act } from "react";
import { createRoot } from "react-dom/client";

import * as actions from "../lib/actions";
import { availableLocales } from "../lib/i18n";
import { I18nProvider } from "./I18nProvider";
import { LanguageSwitcher } from "./LanguageSwitcher";

test("both pickers follow a saved Brazilian Portuguese selection", async () => {
  const window = new Window();
  const container = window.document.createElement("div");
  Object.assign(globalThis, { window, document: window.document, IS_REACT_ACT_ENVIRONMENT: true });
  const root = createRoot(container);
  const save = spyOn(actions, "setLocaleAction").mockResolvedValue({ ok: true });
  const router = { refresh() {} } as AppRouterInstance;
  try {
    await act(async () => root.render(
      <AppRouterContext.Provider value={router}>
        <I18nProvider locale="en" availableLocales={availableLocales(true)}>
          <LanguageSwitcher compact />
          <LanguageSwitcher />
        </I18nProvider>
      </AppRouterContext.Provider>,
    ));
    const selects = container.querySelectorAll("select");
    expect(selects).toHaveLength(2);
    await act(async () => {
      selects[1].value = "pt-BR";
      selects[1].dispatchEvent(new window.Event("change", { bubbles: true }));
    });
    expect(save).toHaveBeenCalledWith("pt-BR");
    expect(window.document.documentElement.lang).toBe("pt-BR");
    for (const select of selects) {
      expect(select.value).toBe("pt-BR");
      expect(select.getAttribute("aria-label")).toBe("Idioma");
    }
  } finally {
    await act(async () => root.unmount());
    save.mockRestore();
    for (const key of ["window", "document", "IS_REACT_ACT_ENVIRONMENT"]) Reflect.deleteProperty(globalThis, key);
    await window.happyDOM.close();
  }
});
