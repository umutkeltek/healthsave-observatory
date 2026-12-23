import { getPageText } from "../lib/i18n.server";
import { safeHabitTests } from "../lib/load";
import { HabitTodayLine } from "./HabitTests";

export async function HabitTestToday() {
  const newest = (await safeHabitTests())?.[0];
  return newest ? <HabitTodayLine tr={await getPageText()} test={newest} /> : null;
}
