import { getPageText } from "../../lib/i18n.server";
import type { Metadata } from "next";
import { LabImport } from "../../components/LabImport";
import { participantView } from "../../lib/api";
export async function generateMetadata(): Promise<Metadata> {
  const tr = await getPageText();
  return { title: tr("Import blood tests · HealthSave Observatory") };
}
export default async function Page() {
  const tr = await getPageText();
  if ((await participantView()).person.kind !== "primary") return <p className="card">{tr("Switch to the primary person to view lab documents.")}</p>;
  return <LabImport />;
}
