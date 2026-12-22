import { getPageText } from "../lib/i18n.server";
import type { Metadata } from "next";
import { GeneticHome } from "../components/Genetics";
import { participantView } from "../lib/api";

export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Genetic evidence · HealthSave Observatory") };
}
export default async function Page() {
  const tr = await getPageText();
  if ((await participantView()).person.kind !== "primary") return <p className="card">{tr("Switch to the primary person to view genetic records.")}</p>;
  return <GeneticHome />;
}
