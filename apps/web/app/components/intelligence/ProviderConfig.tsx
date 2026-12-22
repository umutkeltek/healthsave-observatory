"use client";
import { usePageText } from "../I18nProvider";

import type { IntelligenceView } from "../../lib/api";
import { CLOUD_PROVIDERS, OLLAMA_DEFAULT_BASE } from "./constants";
import { ConnectionTestPanel } from "./ConnectionTestPanel";
import type { ConnectionTest } from "./useConnectionTest";
import type { IntelligenceForm } from "./useIntelligenceForm";

// The local-model / cloud-provider card: provider + model + endpoint + key +
// advanced knobs, closed by the test/save action row (ConnectionTestPanel).
export function ProviderConfig({
  form,
  test,
  view,
}: {
  form: IntelligenceForm;
  test: ConnectionTest;
  view: IntelligenceView;
}) {
  const tr = usePageText();
  const { mode } = form;
  return (
    <section className="intel-card">
      <h3 className="intel-h">{mode === "local" ? tr("Local model") : tr("Cloud provider")}</h3>

      {mode === "cloud" && (
        <label className="field">
          <span className="field-label">{tr("Provider")}</span>
          <select
            className="field-input"
            value={form.provider}
            onChange={(e) => form.pickProvider(e.target.value)}
          >
            {CLOUD_PROVIDERS.map((p) => (
              <option key={p.id} value={p.id}>
                {tr.label(p.label)}
              </option>
            ))}
          </select>
        </label>
      )}

      <label className="field">
        <span className="field-label">{tr("Model")}</span>
        <input
          className="field-input"
          value={form.model}
          onChange={(e) => form.setModel(e.target.value)}
          placeholder={mode === "local" ? "llama3.1:8b" : "provider/model"}
          spellCheck={false}
        />
      </label>

      {mode === "local" && (
        <>
          <label className="field">
            <span className="field-label">{tr("Base URL")}</span>
            <input
              className="field-input"
              value={form.baseUrl}
              onChange={(e) => form.setBaseUrl(e.target.value)}
              placeholder={OLLAMA_DEFAULT_BASE}
              spellCheck={false}
            />
            <span className="field-hint">
              {tr("Point at a model on your own machine. New here?")}{" "}
              <button
                type="button"
                className="intel-link"
                disabled={form.pending}
                onClick={form.detect}
              >
                {tr("Detect a local model")}
              </button>{" "}
              {tr("or run")} <code>deploy/local-ai/setup-local-ai.sh</code> {tr("to install one.")}
            </span>
          </label>
          {form.detectMsg && (
            <div className={`test-result ${form.detectMsg.ok ? "ok" : "bad"}`}>
              {form.detectMsg.ok ? "✓ " : "✗ "}
              {form.detectMsg.text}
            </div>
          )}
        </>
      )}

      {mode === "cloud" && (
        <label className="field">
          <span className="field-label">{tr("API key")}</span>
          <input
            className="field-input"
            type="password"
            value={form.apiKey}
            onChange={(e) => form.setApiKey(e.target.value)}
            placeholder={
              view.primary?.key_last4
                ? tr("saved {0} - leave blank to keep", view.primary.key_last4)
                : "sk-…"
            }
            autoComplete="off"
            spellCheck={false}
          />
          <span className="field-hint">
            {tr("Stored encrypted on your host. It is never shown again and never returned by the API.")}
          </span>
        </label>
      )}

      {mode === "cloud" && (
        <>
          <button
            type="button"
            className="intel-link"
            onClick={() => form.setAdvanced((v) => !v)}
          >
            {form.advanced ? tr("Hide") : tr("Show")} {tr("advanced (temperature, max tokens, redaction)")}
          </button>
          {form.advanced && (
            <div className="adv-grid">
              <label className="field">
                <span className="field-label">{tr("Temperature")}</span>
                <input
                  className="field-input"
                  value={form.temperature}
                  onChange={(e) => form.setTemperature(e.target.value)}
                  placeholder="0.3"
                  inputMode="decimal"
                />
              </label>
              <label className="field">
                <span className="field-label">{tr("Max tokens")}</span>
                <input
                  className="field-input"
                  value={form.maxTokens}
                  onChange={(e) => form.setMaxTokens(e.target.value)}
                  placeholder="1000"
                  inputMode="numeric"
                />
              </label>
              <label className="field field-check">
                <input
                  type="checkbox"
                  checked={form.redact}
                  onChange={(e) => form.setRedact(e.target.checked)}
                />
                <span>{tr("Redact identifiers from prompts before they leave (recommended)")}</span>
              </label>
            </div>
          )}
        </>
      )}

      <ConnectionTestPanel form={form} test={test} />
    </section>
  );
}
