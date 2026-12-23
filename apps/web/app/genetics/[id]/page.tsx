import { getPageText } from "../../lib/i18n.server";
import { GeneticDocumentView } from "../../components/Genetics";
import { participantView } from "../../lib/api";
import { safeTimeBasis } from "../../lib/load";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const tr = await getPageText();
  if ((await participantView()).person.kind !== "primary") return <p className="card">{tr("Switch to the primary person to view genetic records.")}</p>;
  const { id } = await params;
  return <GeneticDocumentView key={id} documentId={id} basis={await safeTimeBasis()} />;
}
