import Link from "next/link";

import { getPageText } from "../../lib/i18n.server";
import { safeCandidates, safeExperiments, safeHabitTestChoices, safeHabitTests } from "../../lib/load";
import { ExperimentsCard } from "../ExperimentsCard";
import { HabitTestForm } from "../HabitTestForm";
import { HabitTestsCard } from "../HabitTests";

export async function HabitTestsSection() {
  const [tr, tests] = await Promise.all([getPageText(), safeHabitTests()]);
  if (tests === null) return null; // unreachable, which the card below says, or another person's page
  return (
    <section className="lead">
      <HabitTestsCard tr={tr} tests={tests} />
    </section>
  );
}

export async function ExperimentsListSection() {
  const tr = await getPageText();
  const [experiments, candidates] = await Promise.all([safeExperiments(), safeCandidates()]);
  return (
    <section className="lead">
      <ExperimentsCard tr={tr} experiments={experiments} candidates={candidates} />
    </section>
  );
}

export async function HabitTestFormSection({ preset }: { preset: string | null }) {
  const [tr, tests, options] = await Promise.all([getPageText(), safeHabitTests(), safeHabitTestChoices()]);
  const running = tests?.some((test) => test.status === "running");
  return (
    <section className="lead">
      <article className="card habit-tests">
        <Link className="habit-back" href="/experiments">{tr("← Experiments")}</Link>
        <h2>{tr("Test a habit")}</h2>
        {running ? (
          <p className="empty">{tr("A test is running. Finish or stop it first: two tests at once would mix their effects.")}</p>
        ) : options ? (
          <HabitTestForm options={options} preset={preset} />
        ) : (
          <p className="empty">{tr("The Observatory API did not answer, so a test cannot be started right now.")}</p>
        )}
      </article>
    </section>
  );
}
