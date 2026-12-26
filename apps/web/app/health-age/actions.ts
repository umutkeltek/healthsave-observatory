"use server";

import { currentOwner, fetchHealthAge, type HealthAgeInputs, type HealthAgeSummary } from "../lib/api";

export type HealthAgeFormState = {
  inputs?: HealthAgeInputs;
  summary?: HealthAgeSummary;
  error?: string;
};

function input(form: FormData, key: string): string {
  const entry = form.get(key);
  return typeof entry === "string" ? entry.trim() : "";
}

export async function calculateHealthAge(
  owner: string | null, _previous: HealthAgeFormState, form: FormData,
): Promise<HealthAgeFormState> {
  if (owner !== await currentOwner()) {
    return { error: "The selected person changed. Reload this page before calculating." };
  }
  const age = Number(input(form, "age"));
  if (!Number.isInteger(age) || age < 18 || age > 110) return { error: "Enter an age from 18 to 110." };
  const inputs: HealthAgeInputs = { age };
  const timeZone = input(form, "time_zone");
  if (timeZone !== "") inputs.time_zone = timeZone;
  for (const key of ["steps", "sleep_hours", "cardio_minutes"] as const) {
    const entered = input(form, key);
    if (entered === "") continue;
    const number = Number(entered);
    if (!Number.isFinite(number)) return { inputs, error: "Enter a number for each changed average." };
    inputs[key] = number;
  }
  try {
    return { inputs, summary: await fetchHealthAge(inputs) };
  } catch {
    return { inputs, error: "The Health Age reading is unavailable. Check the iPhone time zone and input values." };
  }
}
