import { fillTemplate, type Locale } from "./i18n";
import portuguese from "./pt-BR.json";

export type Message = keyof typeof portuguese;

const reportTemplates = [
  "{0} increased by {1}% vs your recent baseline",
  "{0} decreased by {1}% vs your recent baseline",
  "{0} unchanged ({1}%) vs your recent baseline",
  "{0} averaged {1} over the period",
  "Worth an experiment — Alternate ~{0} days of higher {1} with ~{2} days at your usual level (ABAB, {3} blocks), measuring {4}.",
  "Use at least {0} characters.",
  "{0} loci had a VCF reference allele mismatch and were not interpreted for those reference records.",
  "This report includes {0} of {1} matched annotations. Use a smaller input file to inspect the omitted matches.",
  "Alternate ~{0} days of higher {1} with ~{2} days at your usual level (ABAB, {3} blocks), measuring {4}.",
  "{0} is a behavior you can change. Measure its effect on {1}.",
  "Not enough data yet to measure {0}.",
  "{0} was about the same during {1} (d={2}).",
  "{0} was {1} {2} during {3} (d={4}).",
  "Not enough data in both phases yet \u2014 need at least {0} days each of baseline (A) and intervention (B).",
  "Not enough overlapping history to compare high- vs low-lever days yet ({0}/{1} days).",
  "n-of-1 daily measurements are autocorrelated; the randomization test treats each block as the unit to account for that. Only {0} block(s) carry data \u2014 too few for a trustworthy p-value, so this is descriptive (effect size) only. Run more A/B blocks for a significance test.",
  "{0} was {1} {2} on {3}. Over the {4} days before, your {5} averaged {6} {7} ({8}, {9} days).",
  "{0} went from {1} to {2} {3} ({4} to {5}). Over the {6} days before each draw, your {7} averaged {8} then {9} {10} ({11}).",
  "Blood draws are sparse: {0} of {1} have their own {2}-day window with {3}+ days of {4}.",
  "A draw is one moment; the {0} value is the average of the {1} days before it.",
  "Only {0} was used. {1} also recorded {2}; it was not averaged in.",
  "Add your next {0} result to see whether it and your {1} keep moving together.",
  "Change of {0} {1} from {2} on {3} in this lab. A numerical change does not establish its cause or medical importance.",
  "Recovery score {0}",
  "{0} unavailable",
  "{0} was {1}σ {2} your personal baseline",
  "{0} was {1}. Your usual range is {2} to {3}.",
  "{0} was below your usual range.",
  "{0} was above your usual range.",
  "Does {0} return to your usual range over the next few days?",
  "{0} is trending {1} over the last {2} days",
  "{0} and {1} moved {2} (ρ={3}) over {4} days",
  "Is this {0} trend tied to a recent change worth pinning on your timeline?",
  "last {0} days",
] satisfies Message[];

function createPageText(pt: boolean) {
  const locale = pt ? "pt-BR" : "en-US";
  function label(source: string) {
    return pt && Object.hasOwn(portuguese, source) ? portuguese[source as Message] : source;
  }
  function translate(source: Message, ...values: (string | number | undefined | null)[]) {
    const template = label(source);
    return values.length ? fillTemplate(template, Object.fromEntries(values.map((v, index) => [index, String(v)]))) : template;
  }
  function decimal(formatted: string) {
    return pt ? formatted.replace(".", ",") : formatted;
  }
  function number(value: number | null | undefined) {
    return value == null ? "—" : decimal(String(value));
  }
  function date(value: string) {
    if (!pt) return value;
    return value.replace(/^(\d{4})-(\d{2})-(\d{2})/, "$3/$2/$1").replace(/T(?=\d{2}:)/, " ").replace(/(\d)Z$/, "$1 UTC");
  }
  function error(value: string, fallback: Message = "This request could not be completed.") {
    if (!pt || Object.hasOwn(portuguese, value)) return label(value);
    if (Object.values(portuguese).includes(value)) return value;
    return translate(fallback);
  }
  function report(value: string) {
    if (!pt || Object.hasOwn(portuguese, value)) return label(value);
    for (const template of reportTemplates) {
      const parts = template.split(/\{\d+\}/);
      if (!value.startsWith(parts[0]) || !value.endsWith(parts.at(-1)!)) continue;
      const fields: string[] = [];
      let pos = parts[0].length;
      for (const part of parts.slice(1)) {
        const last = fields.length === parts.length - 2;
        const end = last ? value.length - part.length : value.indexOf(part, pos);
        if (end <= pos) break;
        const field = value.slice(pos, end);
        const sourceName = (part === ", " && template.startsWith("{0} was {1} {2} on")) ||
          (part === ")." && template.includes("before each draw")) ||
          (template.startsWith("Only {0} was used.") && fields.length < 2);
        const period = /^high-(.+) days$/.exec(field);
        if (sourceName) fields.push(field);
        else if (period) fields.push(translate("days of higher {0}", label(period[1])));
        else if (/^\d{1,3}(,\d{3})+$/.test(field)) fields.push(field.replaceAll(",", "."));
        else fields.push(/^[+−-]?\d+\.\d+(e[+-]?\d+)?$/i.test(field) ? decimal(field) : date(label(field)));
        pos = end + part.length;
      }
      if (pos === value.length && fields.length === parts.length - 1) return translate(template, ...fields);
    }
    return value;
  }
  return Object.assign(translate, { label, locale, decimal, pt, date, number, error, report });
}

export const english = createPageText(false);
const brazilian = createPageText(true);
export type PageText = typeof english;

export function pageText(locale: Locale): PageText {
  return locale === "pt-BR" ? brazilian : english;
}
