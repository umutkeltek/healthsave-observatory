// Settings says which release runs and how to move to a newer one. The server
// asks nobody whether there is one; the only outside address is a link.
import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";

import { pageText } from "../../lib/pageText";
import { clearSwrCache } from "../../lib/ttlCache";
import { VersionInfo } from "./SettingsSections";

const textOf = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").replace(/ ([.,])/g, "$1").trim();
const page = (api?: string, web?: string) => renderToStaticMarkup(<VersionInfo api={api} web={web} />);

describe("the version in Settings", () => {
  const realFetch = globalThis.fetch;
  const asked: string[] = [];
  beforeEach(() => {
    clearSwrCache();
    asked.length = 0;
    globalThis.fetch = (async (url: string) => {
      asked.push(url);
      return Response.json({ detail: "none" }, { status: 404 });
    }) as unknown as typeof fetch;
  });
  afterEach(() => {
    globalThis.fetch = realFetch;
  });

  test("is one line when dashboard and server are the same release", () => {
    const text = textOf(page("1.6.15", "v1.6.15"));
    expect(text).toContain("Observatory v1.6.15");
    expect(text.match(/1\.6\.15/g)).toHaveLength(1);
  });

  test("names both when they differ", () => {
    const text = textOf(page("1.6.14", "v1.6.15"));
    expect(text).toContain("This dashboard is v1.6.15 and the server behind it is v1.6.14. Update again so both are the same.");
  });

  test("a web image built by hand has no version of its own", () => {
    for (const web of [undefined, "", "main"]) {
      const text = textOf(page("1.6.15", web));
      expect(text).toContain("Observatory v1.6.15");
      expect(text).not.toContain("This dashboard is");
    }
  });

  test("a server older than its dashboard does not say its version", () => {
    expect(textOf(page(undefined, "v1.6.15"))).toContain("Dashboard v1.6.15. The server behind it is older and does not say its version.");
    expect(textOf(page(undefined, undefined))).not.toContain("Observatory v");
  });

  test("says how to update, and asks nobody for a newer version", () => {
    const out = page("1.6.15", "v1.6.15");
    expect(out).toContain("<code>./healthsave update</code>");
    expect(textOf(out)).toContain("TrueNAS");
    expect(out).toContain('href="https://github.com/umutkeltek/healthsave-observatory/releases"');
    for (const [link] of out.matchAll(/<a [^>]*>/g)) expect(link).toContain('rel="noreferrer"');
    expect(out).not.toMatch(/<(script|img|iframe|link)\b/);
    expect(asked).toEqual([]);
  });

  test("promises a backup only for a running database, in both languages", () => {
    expect(textOf(page("1.10.0", "v1.10.0"))).toContain("It saves a backup first only if the database is running.");
    const pt = textOf(renderToStaticMarkup(<VersionInfo api="1.10.0" web="v1.10.0" tr={pageText("pt-BR")} />));
    expect(pt).toContain("O comando só faz um backup antes se o banco de dados estiver em execução.");
  });

  test("says where to write, because the server reports nothing by itself", () => {
    const html = renderToStaticMarkup(<VersionInfo api="1.8.0" web="1.8.0" />);
    expect(html).toContain("https://github.com/umutkeltek/healthsave-observatory/issues/new/choose");
    expect(html).toContain("This server tells nobody how it is used.");
  });
});
