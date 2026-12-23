import { type AnalyticalTimeBasis, localDate, localDateTime, UTC_TIME_BASIS } from "./analyticalTime";
import { english, type PageText } from "./pageText";
import type { LabImportDraft, ReviewRow } from "./labImportTypes";

export const REVIEW_DEFAULTS: ReviewRow = {
  row_id: "", specimen_datetime: "", loinc: "", marker_name: "", value: "", unit: "",
  reference_low: "", reference_high: "", lab: "", panel: "", confirmed: false,
};

export function newReviewRow(): ReviewRow {
  // getRandomValues also works on ordinary http:// LAN Observatory addresses.
  const random = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, "0")).join("");
  return { ...REVIEW_DEFAULTS, row_id: `manual-${random}` };
}

const FIELD_LABEL: Record<string, string> = {
  loinc: "Test code", marker_name: "Test name", value: "Result", unit: "Unit", reference_low: "Range low",
  reference_high: "Range high", specimen_datetime: "Sample date / time", lab: "Performing lab",
};

export function reviewFieldLabel(field: string, tr: PageText = english): string {
  return tr.label(FIELD_LABEL[field] ?? field.replaceAll("_", " "));
}

export function uploadCanRetry(status?: number): boolean {
  return status === undefined || status >= 500 || status === 408 || status === 429;
}

export function editReviewRow(row: ReviewRow, field: keyof ReviewRow, value: string | boolean): ReviewRow {
  return { ...row, [field]: value, ...(field === "confirmed" ? {} : { confirmed: false }) };
}

export function applyReviewDetails(rows: ReviewRow[], date: string, lab: string): ReviewRow[] {
  return rows.map(row => ({ ...row, specimen_datetime: date || row.specimen_datetime, lab: lab || row.lab, confirmed: false }));
}

export function pdfReviewExcerpt(rowId: string, pages: LabImportDraft["pages"]): string | null {
  const location = /^p(\d+)-l(\d+)$/.exec(rowId);
  if (!location) return null;
  const page = pages.find(page => page.page === Number(location[1]));
  return page?.text.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/)[Number(location[2]) - 1]?.trim() || null;
}

// A sample dated by day keeps its printed date. One with a time shows the date
// and clock at home.
export function reportSpecimenDate(timestamp: string, flags: string[], basis: AnalyticalTimeBasis, tr = english): string {
  if (flags.includes("date_only")) return localDate(timestamp, UTC_TIME_BASIS, tr);
  return localDateTime(timestamp, basis, tr);
}
