import { readFileSync } from "node:fs";

// The dashboard's own secrets may come from files, so an installation can make
// them itself and nobody has to type or paste one: API_KEY_FILE and so on hold a
// path. A value given directly wins. The server and the worker do the same
// (packages/py/runtime/secret_files.py).
const FILE_SECRETS = ["API_KEY", "WEB_SESSION_SECRET", "WEB_PASSWORD"] as const;

export function loadSecretFiles(env: Record<string, string | undefined> = process.env): void {
  for (const name of FILE_SECRETS) {
    const path = env[`${name}_FILE`]?.trim();
    if (env[name]?.trim() || !path) continue;
    let value: string;
    try {
      value = readFileSync(path, "utf8").trim();
    } catch (error) {
      const reason = (error as NodeJS.ErrnoException).code ?? "unknown reason";
      throw new Error(`${name}_FILE names ${path}, but that file cannot be read (${reason}).`);
    }
    if (!value) throw new Error(`${name}_FILE names ${path}, but that file is empty.`);
    env[name] = value;
  }
}

// Without its key the dashboard would start and then fail on every page, and
// without its password it would stand open, so it stops with the reason instead.
export function loadSecretFilesOrStop(): void {
  try {
    loadSecretFiles();
  } catch (error) {
    console.error(`error: ${(error as Error).message}`);
    process.exit(1);
  }
}
