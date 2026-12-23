import { getPageText } from "../../../../lib/i18n.server";
import { LabReport } from "../../../../components/LabReport";
import { participantView } from "../../../../lib/api";
import { safeTimeBasis } from "../../../../lib/load";
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const tr = await getPageText();
  if ((await participantView()).person.kind !== "primary") return <p className="card">{tr("Switch to the primary person to view lab documents.")}</p>;
  return <LabReport documentId={(await params).id} basis={await safeTimeBasis()} />;
}
