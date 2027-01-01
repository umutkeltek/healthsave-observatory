import { validQuestion, type Question, type Rule } from "./questions";

// Restore only the plan. The file cannot attest to its author, forecast date,
// readings or result. Replay recomputes the week against the current streams.
export function planFromFile(text: string, today: string): Question {
  const file = JSON.parse(text);
  if (file?.schema !== "healthsave.question.v1" || file.sample !== false || !Array.isArray(file.targets))
    throw new Error("Invalid question file");
  const question: Question = {
    title: "",
    reference: null,
    start: file.start,
    review: file.review,
    recorded: file.recorded,
    zone: file.time_zone,
    expected: file.expected_days,
    rules: file.targets.map(({ metric, source, unit, boundary, min, max }: Rule) => ({
      metric,
      source,
      unit,
      boundary,
      min,
      max,
    })),
  };
  if (!validQuestion(question) || question.recorded > today) throw new Error("Invalid plan");
  return question;
}

// An earlier preview stored questions without an unlock. Never read the
// contents. Only the person at this browser can choose to remove those keys.
export function previousQuestionKeys(store: Storage) {
  const keys: string[] = [];
  for (let i = 0; i < store.length; i++) {
    const key = store.key(i);
    if (key?.startsWith("healthsave.replay.question.v1.")) keys.push(key);
  }
  return keys;
}
