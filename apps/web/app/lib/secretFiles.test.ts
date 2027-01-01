import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { loadSecretFiles } from "./secretFiles.server";

let dir = "";
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "hs-secret-files-"));
});
afterEach(() => rmSync(dir, { recursive: true, force: true }));

function file(name: string, content: string): string {
  const path = join(dir, name);
  writeFileSync(path, content);
  return path;
}

describe("keys and passwords the dashboard reads from files", () => {
  test("each one arrives under its usual name, without the line end", () => {
    const env: Record<string, string | undefined> = {
      API_KEY_FILE: file("api_key", "key-from-file\n"),
      WEB_SESSION_SECRET_FILE: file("session", "session-from-file"),
      WEB_PASSWORD_FILE: file("password", "password-from-file\r\n"),
    };
    loadSecretFiles(env);
    expect(env.API_KEY).toBe("key-from-file");
    expect(env.WEB_SESSION_SECRET).toBe("session-from-file");
    expect(env.WEB_PASSWORD).toBe("password-from-file");
  });

  test("a value given directly wins, and its file is not even opened", () => {
    const env: Record<string, string | undefined> = { API_KEY: "direct", API_KEY_FILE: join(dir, "missing") };
    loadSecretFiles(env);
    expect(env.API_KEY).toBe("direct");
  });

  test("without a file setting nothing changes", () => {
    const env: Record<string, string | undefined> = { API_KEY: "", WEB_PASSWORD: "x" };
    loadSecretFiles(env);
    expect(env).toEqual({ API_KEY: "", WEB_PASSWORD: "x" });
  });

  test("an empty or missing file stops the start with a sentence that names it, not its content", () => {
    const empty = file("api_key", " \n");
    expect(() => loadSecretFiles({ API_KEY_FILE: empty })).toThrow(`API_KEY_FILE names ${empty}, but that file is empty.`);
    const missing = join(dir, "missing");
    expect(() => loadSecretFiles({ API_KEY_FILE: missing })).toThrow(
      `API_KEY_FILE names ${missing}, but that file cannot be read (ENOENT).`,
    );
  });
});
