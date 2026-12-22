import { getPageText } from "../../../lib/i18n.server";
import { LabImport } from "../../../components/LabImport";
import { participantView } from "../../../lib/api";
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const tr = await getPageText();
  if ((await participantView()).person.kind !== "primary") return <p className="card">{tr("Switch to the primary person to view lab documents.")}</p>;
  return <LabImport documentId={(await params).id} />;
}
