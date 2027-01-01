import type { Review } from "./questions";

export const topics = ["met", "missed", "unknown"] as const;
export type Topic = (typeof topics)[number];

export function cite(review: Review, topic: Topic) {
  const value = topic === "met" ? true : topic === "missed" ? false : null;
  return review.rows.filter((row) => row.met === value);
}

type LocalModel = {
  availability(): Promise<string>;
  create(): Promise<{ prompt(text: string): Promise<string>; destroy(): void }>;
};

export function browserModel(): LocalModel | undefined {
  return (globalThis as typeof globalThis & { LanguageModel?: LocalModel }).LanguageModel;
}

// The model only routes a question. Never give it readings, prior answers,
// the journal or notes. An answer must be one of our checkable operations.
export async function findTopic(model: LocalModel, question: string): Promise<Topic | null> {
  if ((await model.availability()) !== "available") return null;
  const session = await model.create();
  try {
    const result = (
      await session.prompt(
        "Choose exactly one word for this question. met: days that met every goal. missed: days outside a goal. unknown: dates missing data. other: anything else, including causes and treatments. Question: " +
          question.slice(0, 240),
      )
    ).trim();
    return topics.find((t) => t === result) ?? null;
  } finally {
    session.destroy();
  }
}
