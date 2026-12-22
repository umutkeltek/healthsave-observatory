import { expect, test } from "bun:test";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";

import { formatValue, pValueLabel } from "./format";
import { pageText } from "./pageText";
import portuguese from "./pt-BR.json";

const pt = pageText("pt-BR");
const literals = new Set([
  "HealthSave", "Observatory", "HealthSave Observatory", "JSON", "CSV", "UTC", "REM", "LOINC", "HGVS:",
  "d=", "r", "r=", "r =", "· n =", "x ·", "y ·", "v2", "bpm", "0h", "6h", "12h", "18h", "23h",
  ".env", "config.yaml", "deploy/local-ai/setup-local-ai.sh", "healthsave backup", "healthsave restore FILE",
  "&ldquo;", "&rdquo;", "⌘K", "s", " is", "s are", "llama3.1:8b", "provider/model", "sk-…", "ClinVar", "(n=", "h", "p=", "d",
]);

function untranslated(file: string, source: string) {
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
  const failures: string[] = [];
  function check(node: ts.Node, text: string) {
    if (!/[a-z]/i.test(text) || literals.has(text)) return;
    const line = tree.getLineAndCharacterOfPosition(node.getStart()).line + 1;
    failures.push(`${file}:${line} ${text}`);
  }
  function checkExpression(node: ts.Expression) {
    if (ts.isStringLiteralLike(node)) check(node, node.text);
    if (ts.isConditionalExpression(node)) {
      checkExpression(node.whenTrue);
      checkExpression(node.whenFalse);
    }
    if (ts.isParenthesizedExpression(node)) checkExpression(node.expression);
    if (ts.isBinaryExpression(node) && [ts.SyntaxKind.QuestionQuestionToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.AmpersandAmpersandToken].includes(node.operatorToken.kind)) {
      checkExpression(node.right);
    }
    if (ts.isTemplateExpression(node)) {
      check(node, node.head.text.trim());
      for (const span of node.templateSpans) check(span, span.literal.text.trim());
    }
  }
  function visit(node: ts.Node) {
    if (ts.isJsxExpression(node) && node.expression && !ts.isJsxAttribute(node.parent)) checkExpression(node.expression);
    if (ts.isJsxText(node)) check(node, node.text.trim());
    if (ts.isJsxAttribute(node) && /^(aria-label|aria-valuetext|placeholder|title|ariaLabel|alt|label|hint|caption)$/.test(node.name.getText())) {
      if (node.initializer && ts.isStringLiteral(node.initializer)) check(node, node.initializer.text);
      if (node.initializer && ts.isJsxExpression(node.initializer) && node.initializer.expression) checkExpression(node.initializer.expression);
    }
    if (ts.isCallExpression(node) && node.expression.getText() === "tr") {
      const key = node.arguments[0];
      if (!key || !ts.isStringLiteral(key) || !Object.hasOwn(portuguese, key.text)) {
        failures.push(`${file}: missing ${node.getText()}`);
      }
    }
    ts.forEachChild(node, visit);
  }
  visit(tree);
  return failures;
}

test("dashboard pages and components send visible copy through the catalog", () => {
  const app = join(import.meta.dir, "..");
  const files = readdirSync(app, { recursive: true, encoding: "utf8" })
    .filter((f) => /\.tsx?$/.test(f) && !f.includes(".test."));
  expect(files.some((f) => f === "page.tsx")).toBe(true);
  expect(files.flatMap((f) => untranslated(f, readFileSync(join(app, f), "utf8")))).toEqual([]);
  expect(untranslated("page.tsx", '<p title="Missing title">Missing text {tr("Missing key")}</p>')).toHaveLength(3);
  expect(untranslated("page.tsx", '<p>{ok ? "Done" : "Try again"}{"No results"}</p>')).toHaveLength(3);
});

test("Brazilian Portuguese messages retain every field and are nonempty", () => {
  const fields = (text: string) => text.match(/\{\d+\}/g)?.sort() ?? [];
  for (const [key, value] of Object.entries(portuguese)) {
    expect(value.trim().length).toBeGreaterThan(0);
    expect(fields(value)).toEqual(fields(key));
  }
});

test("only the presentation of measurements changes with the selected language", () => {
  expect(formatValue(6137, "steps", {}, pt)).toBe("6.137 passos");
  expect(formatValue(45.3, "ms", {}, pt)).toBe("45,3 ms");
  expect(pValueLabel(0.0001, pt)).toBe("p < 0,001");
  expect(formatValue(6137, "steps")).toBe("6,137 steps");
  expect(pt.label("Resting Heart Rate")).toBe("Frequência cardíaca em repouso");
  expect(pt.label("Custom device")).toBe("Custom device");
  expect(pt.report("Ferritin was 12.5 ng/mL on 2026-12-02. Over the 30 days before, your resting heart rate averaged 56.0 bpm (Watch, 30 days)."))
    .toBe("Ferritina de 12,5 ng/mL em 02/12/2026. Nos 30 dias anteriores, a média de frequência cardíaca em repouso foi de 56,0 bpm (Watch, 30 dias).");
});

test("Portuguese report text preserves clinical numbers and source names", () => {
  expect(pt.report("Steps averaged 8,357 over the period")).toBe("A média de Passos foi de 8.357 no período");
  expect(pt.report("Steps increased by 1.7% vs your recent baseline")).toBe("Passos: aumento de 1,7% em relação à sua referência recente");
  expect(pt.report("Use at least 12 characters.")).toBe("Use pelo menos 12 caracteres.");
  expect(pt.date("2026-12-02T03:06:07Z")).toBe("02/12/2026 03:06:07 UTC");
  expect(pt.report("Only Watch was used. Watch also recorded steps; it was not averaged in.")).toContain("Watch");
  expect(pt.report("1 loci had a VCF reference allele mismatch and were not interpreted for those reference records.")).toContain("VCF divergiu");
});
