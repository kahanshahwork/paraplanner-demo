import { docName } from "./record";
import { countWords, docCounts, documentsLabel } from "./cites";
import "./cites.css";

/** Where an entry comes from: closed it says how many documents, open it gives each
 *  one with its page and exact words. */
export function Cites({ ccm, cites }) {
  if (!cites.length) return null;
  return (
    <details className="cites">
      <summary>{documentsLabel(cites)}</summary>
      <ul>
        {cites.map((s, i) => (
          <li key={i}>
            <strong>{docName(ccm, s.doc_id)}</strong>{s.page ? `, page ${s.page}` : ""}
            {s.excerpt && <q>{s.excerpt}</q>}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Choose one document to see only what was found in it, with its count. */
export function DocFilter({ ccm, value, onChange }) {
  const documents = ccm.documents || [];
  if (!documents.length) return null;
  const counts = docCounts(ccm);
  return (
    <div className="docfilter">
      <label>
        Document{" "}
        <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">All documents</option>
          {documents.map((d) => {
            const c = counts.get(d.doc_id);
            return <option key={d.doc_id} value={d.doc_id}>{docName(ccm, d.doc_id)} ({c.facts + c.narratives + c.observations})</option>;
          })}
        </select>
      </label>
      {value && counts.has(value) && <span className="muted">{countWords(counts.get(value))}</span>}
    </div>
  );
}
