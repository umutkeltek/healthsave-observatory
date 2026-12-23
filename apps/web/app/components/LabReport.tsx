"use client";
import { usePageText } from "./I18nProvider";

import { useEffect, useState } from "react";
import type { LabImportReport } from "../lib/labImportTypes";
import { type AnalyticalTimeBasis, localDate } from "../lib/analyticalTime";
import { reportSpecimenDate } from "../lib/labReview";
import { reportRange, reportValue } from "../lib/labs";
import { DeleteLabDocument } from "./DeleteLabDocument";

export function LabReport({ documentId, basis }: { documentId: string; basis: AnalyticalTimeBasis }) {
  const tr = usePageText();
  const [report, setReport] = useState<LabImportReport | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    fetch(`/api/lab-imports/${encodeURIComponent(documentId)}/report`, { cache: "no-store", signal: abort.signal })
      .then(async response => { const body = await response.json(); if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : tr("The report could not be loaded.")); return body as LabImportReport; })
      .then(setReport).catch(e => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, [documentId]);

  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }));
    const link = document.createElement("a"); link.href = url; link.download = "healthsave-lab-report.json"; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  if (error) return <div className="card" role="alert"><p>{tr.error(error)}</p><a href="/labs/import">{tr("Back to documents")}</a></div>;
  if (!report) return <p className="card" role="status">{tr("Opening your report…")}</p>;
  return <article className="lab-report">
    <header className="prov-intro labs-intro"><a href="/labs">{tr("← Blood tests")}</a><h2>{tr("Your reviewed lab record")}</h2><p>{report.file_name} · {report.results.length} {tr("result")}{report.results.length === 1 ? "" : "s"}</p>
      <div className="lab-import-actions lab-no-print"><a className="btn btn-ghost" href={`/api/lab-imports/${report.id}/original`}>{tr("Download original")}</a><button className="btn btn-ghost" onClick={download}>{tr("Download JSON")}</button><button className="btn" onClick={() => window.print()}>{tr("Print / Save PDF")}</button><a href="/labs/import">{tr("Import another report")}</a></div>
    </header>
    <section className="card"><h3>{tr("What this report can tell you")}</h3><p>{tr.label(report.review_status)}</p><ul>{report.limitations.map(line => <li key={line}>{tr.label(line)}</li>)}</ul></section>
    {report.results.map((result, index) => <section className="card lab-report-result" key={`${result.loinc}-${index}`}>
      <div className="lab-import-heading"><h3>{tr.label(result.marker)}</h3><strong className="mono">{reportValue(result, tr)}</strong></div>
      <p>{result.lab} · {reportSpecimenDate(result.specimen_at, result.quality_flags, basis, tr)} {tr("· Lab range:")} {reportRange(result, tr)}</p>
      <p className="lab-report-observation">{tr.label(result.observation)}</p>
      <dl className="lab-report-evidence"><dt>{tr("Measurement quality")}</dt><dd>{tr.label(result.measurement_quality)}</dd><dt>{tr("Personal pattern")}</dt><dd>{tr.report(result.personal_pattern)}</dd><dt>{tr("Medical evidence")}</dt><dd>{tr.label(result.medical_evidence)}</dd></dl>
      {result.source_excerpt ? <blockquote><p>{result.source_excerpt}</p><footer>{tr("Original source")}{result.source_page ? tr(" · page {0}", result.source_page) : ""}</footer></blockquote> : <p>{tr("Entered manually; no source excerpt was attached.")}</p>}
      <p className="lab-no-print"><a href={`/labs?marker=${encodeURIComponent(result.loinc)}`}>{tr("Compare this marker with your history →")}</a></p>
    </section>)}
    <section className="card"><h3>{tr("Scientific sources and scope")}</h3>{report.sources.map(source => <div key={source.id}><p><a href={source.url} target="_blank" rel="noreferrer">{tr.label(source.title)}</a></p><p>{tr.label(source.scope)}</p><p>{tr("Source checked")} {tr.date(source.accessed_on)}{tr(". This does not constitute clinical validation.")}</p></div>)}
      <details><summary>{tr("Record provenance")}</summary><p>{tr("Imported")} {localDate(report.imported_at, basis, tr)} {tr("· Report version")} {report.report_version}</p><p className="lab-report-hash">{tr("Original SHA-256:")} {report.sha256}</p></details>
    </section>
    <DeleteLabDocument documentId={report.id} />
  </article>;
}
