const OLD_AFTER_MS = 24 * 60 * 60 * 1000;

// One rule for every place that calls a reading, device or source old.
export function isOldReading(iso: string | null | undefined): boolean {
  if (!iso) return true;
  const age = Date.now() - new Date(iso).getTime();
  return !(age <= OLD_AFTER_MS);
}
