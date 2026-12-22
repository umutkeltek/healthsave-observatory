import { english } from "../lib/pageText";
import type {
  Candidate,
  Candidates,
  Experiment,
  ExperimentList,
  ExperimentResult,
} from "../lib/api";
import type { ExperimentPrefill } from "../lib/experimentPrefill";
import { pValueLabel } from "../lib/format";
import { experimentStatus, pairKey, runningPairKeys } from "../lib/experimentStatus";
import { ExperimentActions } from "./ExperimentActions";
import { StartExperimentButton } from "./StartExperimentButton";

function short(metricId: string | null): string {
  if (!metricId) return "-";
  return (metricId.split(".").pop() ?? metricId).replace(/_/g, " ");
}

function coeffLabel(candidate: Candidate): string | null {
  return typeof candidate.coefficient === "number" ? candidate.coefficient.toFixed(2) : null;
}

function num(value: number | null, digits = 2): string {
  return typeof value === "number" ? value.toFixed(digits) : "-";
}

// How much weight the inference carries - kept honest (descriptive vs tested).
function inferenceLabel(inference: string | null, tr = english): string {
  switch (inference) {
    case "randomization_test":
      return tr("randomization test");
    case "descriptive_only":
      return tr("descriptive only - too few blocks to test");
    case "observational":
      return tr("observational - association, not cause");
    case "insufficient":
      return tr("not enough data yet");
    default:
      return inference ?? "-";
  }
}

function adherenceStatus(result: ExperimentResult): string | null {
  const adherence = result.adherence;
  if (!adherence || typeof adherence !== "object") return null;
  const status = (adherence as { status?: unknown }).status;
  return typeof status === "string" ? status : null;
}

function adherenceNote(result: ExperimentResult): string | null {
  const adherence = result.adherence;
  if (!adherence || typeof adherence !== "object") return null;
  const note = (adherence as { note?: unknown }).note;
  return typeof note === "string" ? note : null;
}

function ResultBlock({ tr = english, result }: { result: ExperimentResult } & { tr?: typeof english }) {
  const observational = result.inference === "observational";
  const insufficient = result.inference === "insufficient";
  const adherence = adherenceStatus(result);
  return (
    <div className="exp-result">
      <div className="exp-result-head">
        <span className="type-badge">{observational ? tr("early read") : tr("result")}</span>
        {result.summary && <span className="evidence-sum">{tr.report(result.summary)}</span>}
      </div>
      {!insufficient && (
        <div className="exp-stats">
          {result.p_value != null ? (
            <span>{pValueLabel(result.p_value, tr)}</span>
          ) : (
            <span>{inferenceLabel(result.inference, tr)}</span>
          )}
          {result.effect_size != null && <span>d={tr.decimal(num(result.effect_size))}</span>}
          {result.n_a != null && result.n_b != null && (
            <span>
              {result.n_a} {tr("vs")} {result.n_b} {tr("days")}
            </span>
          )}
          {adherence && <span className={`adherence ${adherence}`}>{tr("adherence:")} {tr.label(adherence)}</span>}
        </div>
      )}
      {(result.caveat || adherenceNote(result)) && (
        <details className="calc">
          <summary>{tr("caveat & calculation")}</summary>
          <div className="exp-caveat">
            {adherenceNote(result) && <p>{tr.report(adherenceNote(result)!)}</p>}
            {result.caveat && <p>{tr.report(result.caveat)}</p>}
            <dl className="calc-grid">
              <div className="calc-row">
                <dt>{tr("baseline mean")}</dt>
                <dd>{tr.decimal(num(result.mean_a))}</dd>
              </div>
              <div className="calc-row">
                <dt>{tr("intervention mean")}</dt>
                <dd>{tr.decimal(num(result.mean_b))}</dd>
              </div>
              <div className="calc-row">
                <dt>{tr("difference")}</dt>
                <dd>{tr.decimal(num(result.diff))}</dd>
              </div>
              <div className="calc-row">
                <dt>{tr("inference")}</dt>
                <dd>{inferenceLabel(result.inference, tr)}</dd>
              </div>
            </dl>
          </div>
        </details>
      )}
    </div>
  );
}

function ExperimentRow({ tr = english, experiment }: { experiment: Experiment } & { tr?: typeof english }) {
  const prog = experiment.progress;
  const retro = experiment.results.retrospective;
  const controlled = experiment.results.controlled;
  const status = experimentStatus(experiment.status);
  const collecting = status === "collecting";
  return (
    <li className={`exp-item ${status === "abandoned" ? "muted-item" : ""}`}>
      <div className="cand-head">
        <span className="cand-hyp">
          {tr.pt ? tr.label(short(experiment.lever)) : experiment.lever} → {tr.pt ? tr.label(short(experiment.outcome)) : experiment.outcome}
        </span>
        <span className={`badge ${status === "completed" ? "ready" : "waiting"}`}>
          {tr.label(experiment.status)}
        </span>
      </div>
      {experiment.hypothesis && <p className="cand-rationale">&ldquo;{experiment.hypothesis}&rdquo;</p>}

      {collecting && (
        <div className="exp-progress">
          <div className="exp-bar">
            <div className="exp-bar-fill" style={{ width: `${Math.round(prog.pct * 100)}%` }} />
          </div>
          <div className="meta">
            {prog.is_complete
              ? tr("window complete - analyze now")
              : tr("day {0}/{1}{2} · {3} days left", prog.day_index, prog.total_days, prog.current_phase ? tr(" · phase {0}", prog.current_phase) : "", prog.days_remaining)}
          </div>
        </div>
      )}

      {retro && <ResultBlock tr={tr} result={retro} />}
      {controlled && <ResultBlock tr={tr} result={controlled} />}

      <ExperimentActions id={experiment.id} status={experiment.status} />
    </li>
  );
}

function TestableRow({ tr = english, candidate }: { candidate: Candidate } & { tr?: typeof english }) {
  const r = coeffLabel(candidate);
  const lever = candidate.readiness.lever;
  const outcome = candidate.readiness.outcome;
  return (
    <li className="cand-item">
      <div className="cand-head">
        <span className="cand-hyp">
          {tr.label(short(lever))} → {tr.label(short(outcome))}
        </span>
        <span className="badge ready">{tr("testable")}</span>
        {r && <span className="cand-strength">r={tr.decimal(r)}</span>}
      </div>
      {candidate.readiness.suggested_protocol && (
        <p className="cand-protocol">{tr.report(candidate.readiness.suggested_protocol)}</p>
      )}
      {lever && outcome && <StartExperimentButton lever={lever} outcome={outcome} />}
    </li>
  );
}

function NotTestableRow({ tr = english, candidate }: { candidate: Candidate } & { tr?: typeof english }) {
  const r = coeffLabel(candidate);
  return (
    <li className="cand-item muted-item">
      <div className="cand-head">
        <span className="cand-hyp">
          {tr.label(short(candidate.metric_a))} ~ {tr.label(short(candidate.metric_b))}
        </span>
        <span className="badge waiting">{tr("not testable")}</span>
        {r && <span className="cand-strength">r={tr.decimal(r)}</span>}
      </div>
      <p className="cand-rationale">{tr.report(candidate.readiness.rationale)}</p>
    </li>
  );
}

// A finding card proposed this exact lever->outcome. Show it pre-aimed at the
// top, unless it's already running. Reuses StartExperimentButton (no new write
// path); the prefill is purely read from the URL.
function ProposedExperiment({ tr = english,
  prefill,
  running,
}: {
  prefill: ExperimentPrefill;
  running: boolean;
} & { tr?: typeof english }) {
  return (
    <div className="exp-prefill">
      <div className="cand-head">
        <span className="cand-hyp">
          {tr.label(short(prefill.lever))} → {tr.label(short(prefill.outcome))}
        </span>
        <span className="badge ready">{tr("proposed from a finding")}</span>
      </div>
      {prefill.protocol && <p className="cand-protocol">{tr.report(prefill.protocol)}</p>}
      {prefill.requiredDays != null && (
        <p className="cand-rationale">{tr("Needs about")} {prefill.requiredDays} {tr("days of data to read.")}</p>
      )}
      {running ? (
        <p className="cand-rationale">{tr("You're already running this pair — see it below.")}</p>
      ) : (
        <StartExperimentButton lever={prefill.lever} outcome={prefill.outcome} />
      )}
    </div>
  );
}

export function ExperimentsCard({ tr = english,
  experiments,
  candidates,
  prefill = null,
}: {
  experiments: ExperimentList | null;
  candidates: Candidates | null;
  prefill?: ExperimentPrefill | null;
} & { tr?: typeof english }) {
  if (experiments === null && candidates === null) {
    return (
      <article className="card experiments">
        <h2>{tr("What to Try Next")}</h2>
        <p className="empty">{tr("Backend unreachable - start HealthSave Observatory and sync from the app.")}</p>
      </article>
    );
  }

  const exps = experiments?.experiments ?? [];
  const allCandidates = candidates?.candidates ?? [];
  const testable = allCandidates.filter((c) => c.readiness.verdict === "testable");
  const notTestable = allCandidates.filter((c) => c.readiness.verdict !== "testable");

  // Don't offer to start a pair that's still collecting. A completed (or
  // abandoned) experiment does not block testing the same pair again.
  const runningPairs = runningPairKeys(exps);
  const startable = testable.filter(
    (c) => !runningPairs.has(pairKey(c.readiness.lever, c.readiness.outcome)),
  );

  const prefillRunning = prefill
    ? runningPairs.has(pairKey(prefill.lever, prefill.outcome))
    : false;

  return (
    <article className="card experiments">
      <h2>{tr("What to Try Next")}</h2>

      {prefill && <ProposedExperiment tr={tr} prefill={prefill} running={prefillRunning} />}

      {exps.length > 0 && (
        <>
          <div className="brief-meta">{tr("Your experiments")}</div>
          <ul className="cand-list">
            {exps.map((experiment) => (
              <ExperimentRow tr={tr} key={experiment.id} experiment={experiment} />
            ))}
          </ul>
        </>
      )}

      <div className="brief-meta">
        {startable.length > 0
          ? tr("{0} {1} to start", startable.length, startable.length === 1 ? tr("idea") : tr("ideas"))
          : tr("No easy test yet")}
      </div>
      {startable.length > 0 ? (
        <ul className="cand-list">
          {startable.map((candidate) => (
            <TestableRow tr={tr} key={pairKey(candidate.metric_a, candidate.metric_b)} candidate={candidate} />
          ))}
        </ul>
      ) : (
        <p className="empty">
          {exps.length > 0
            ? tr("No new idea to start right now. The strongest patterns are not actions you can choose.")
            : tr("No simple experiment is ready yet. When a pattern is strong enough, it will appear here as one action.")}
        </p>
      )}

      {notTestable.length > 0 && (
        <details className="calc">
          <summary>{notTestable.length} {tr("not directly testable")}</summary>
          <ul className="cand-list">
            {notTestable.map((candidate) => (
              <NotTestableRow tr={tr}
                key={pairKey(candidate.metric_a, candidate.metric_b)}
                candidate={candidate}
              />
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}
