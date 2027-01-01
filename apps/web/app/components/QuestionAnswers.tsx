"use client";

import { useEffect, useState } from "react";
import { usePageText } from "./I18nProvider";
import { browserModel, cite, findTopic, topics, type Topic } from "../lib/readEvidence";
import type { Review } from "../lib/questions";
import type { Track } from "../lib/replay";
import { nameFor } from "./QuestionChart";

export function QuestionAnswers({ result, streams }: { result: Review; streams: Track[] }) {
  const tr = usePageText();
  const [topic, pick] = useState<Topic>("met");
  const [prompt, type] = useState("");
  const [state, update] = useState<"off" | "ready" | "busy" | "other">("off");
  useEffect(() => {
    const model = browserModel();
    if (model)
      model
        .availability()
        .then((v) => {
          if (v === "available") update("ready");
        })
        .catch(() => {});
  }, []);
  async function ask() {
    const model = browserModel();
    if (!model || !prompt.trim()) return;
    update("busy");
    try {
      const picked = await findTopic(model, prompt);
      if (picked) {
        pick(picked);
        update("ready");
      } else update("other");
    } catch {
      update("other");
    }
  }
  const labels = {
    met: tr("Days meeting all targets"),
    missed: tr("Days outside a target"),
    unknown: tr("Unknown days"),
  };
  const rows = cite(result, topic);
  return (
    <details className="question-answers">
      <summary>{tr("Ask about this week")}</summary>
      {state !== "off" && (
        <>
          <p>
            {tr(
              "The on-device model reads only your question. Observatory checks the dates against your readings.",
            )}
          </p>
          <div className="question-fields">
            <input
              autoComplete="off"
              value={prompt}
              maxLength={240}
              aria-label={tr("Ask about this week")}
              placeholder={tr("Which days did I miss?")}
              onChange={(e) => type(e.target.value)}
            />
            <button
              className="btn btn-ghost"
              type="button"
              disabled={state === "busy" || !prompt.trim()}
              onClick={ask}
            >
              {tr("Ask on device")}
            </button>
          </div>
          {state === "other" && (
            <p role="status">{tr("I could not match that to a calculation. Choose a question below.")}</p>
          )}
        </>
      )}
      <div className="question-fields">
        {topics.map((t) => (
          <button
            type="button"
            className={topic === t ? "btn" : "btn btn-ghost"}
            aria-pressed={topic === t}
            key={t}
            onClick={() => pick(t)}
          >
            {labels[t]}
          </button>
        ))}
      </div>
      <div aria-live="polite">
        <b>
          {labels[topic]} · {rows.length} / 7
        </b>
        {rows.map((row) => (
          <div key={row.day} className="question-citation">
            <time>{row.day}</time>
            {streams.map((stream, i) => (
              <span key={stream.key}>
                {tr.label(nameFor(stream))} ·{" "}
                {row.values[i] === null
                  ? tr("No reading")
                  : row.values[i]!.toLocaleString(tr.locale) + " " + stream.unit}{" "}
                · {stream.source}
              </span>
            ))}
          </div>
        ))}
        <p>
          {tr(
            "Partial days, travel and other changes could affect the result. A check-in describes one date. Timing alone cannot show cause.",
          )}
        </p>
      </div>
    </details>
  );
}
