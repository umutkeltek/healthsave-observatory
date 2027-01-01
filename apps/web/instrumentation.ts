// Next calls this once when the server starts, before it answers a request.
export async function register() {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    const { loadSecretFilesOrStop } = await import("./app/lib/secretFiles.server");
    loadSecretFilesOrStop();
  }
}
