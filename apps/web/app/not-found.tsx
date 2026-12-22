import { getPageText } from "./lib/i18n.server";
import Link from "next/link";

export default async function NotFound() {
  const tr = await getPageText();
  return (
    <section className="lead">
      <article className="card">
        <h2>{tr("Not found")}</h2>
        <div className="big">404</div>
        <p className="empty">{tr("That view doesn't exist in this console.")}</p>
        <div className="exp-action">
          <Link className="btn" href="/">
            {tr("Back to Overview")}
          </Link>
        </div>
      </article>
    </section>
  );
}
