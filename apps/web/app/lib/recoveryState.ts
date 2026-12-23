import type { Message } from "./pageText";

type RecoveryState = {
  min: number;
  label: Message;
  cls: string;
  tone: "good" | "warn" | "muted";
};

const STATES: RecoveryState[] = [
  { min: 60, label: "Steady", cls: "state-steady", tone: "good" },
  { min: 45, label: "Worth watching", cls: "state-caution", tone: "warn" },
  { min: 0, label: "Low", cls: "state-suppressed", tone: "muted" },
];

/** The one word for a score; the headline beside it uses the same word. */
export function recoveryState(score: number): RecoveryState {
  return STATES.find((state) => score >= state.min) ?? STATES[STATES.length - 1];
}

/** Heart rate variability, resting heart rate, respiratory rate, temperature. */
export const RECOVERY_SIGNALS = 4;

export const RECOVERY_SIGNALS_NOTE: Message =
  "The score uses heart rate variability, resting heart rate, respiratory rate and temperature. Sleep is not part of it.";
