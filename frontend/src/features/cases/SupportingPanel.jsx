import { useState } from "react";
import { api } from "../../api/client";
import { docName } from "./record";
import { byTopic, inDocument, pagesLabel, supplementsOf, TEXT_NOTE } from "./supplements";
import "./tables.css";

/**
 * The detail behind the picture: what each item shows, what it connects to, and the
 * original pages. `editor` (Verify only) lets a person take an item out, put a
 * left-out one in, or add something from it to the picture.
 */
export default function SupportingPanel({ ccm, meta, doc, clientId, caseId, editor }) {
  const all = inDocument(supplementsOf(ccm), doc);
  const used = all.filter((e) => e.included);
  const left = all.filter((e) => !e.included);

  if (!all.length) {
    return <div className="card"><p className="muted tbl-note" style={{ margin: 0 }}>
      {doc ? "No supporting material from that document."
        : "No supporting material is kept with this picture."}</p></div>;
  }

  const card = (e) => (
    <Item key={e.supp_id} e={e} ccm={ccm} state={meta?.supplements?.[e.supp_id]?.state}
      clientId={clientId} caseId={caseId} editor={editor} />
  );

  return (
    <div>
      <p className="muted tbl-note">
        Detail that stands behind the values: listings, schedules, charts and figures that connect to this case.
        The review and the draft are given each item's description and the text of its pages.
      </p>
      {byTopic(used).map((g) => (
        <section key={g.topic} className="supp-group">
          <h3 className="supp-topic">{g.topic} <span className="muted">({g.items.length})</span></h3>
          {g.items.map(card)}
        </section>
      ))}
      {left.length > 0 && (
        <details className="supp-left">
          <summary>Left out ({left.length})</summary>
          {left.map(card)}
        </details>
      )}
    </div>
  );
}

function Item({ e, ccm, state, clientId, caseId, editor }) {
  const [adding, setAdding] = useState(null);   // the words being added, or null
  const note = TEXT_NOTE[e.text_state];
  const page = e.first_page ? `#page=${e.first_page}` : "";
  return (
    <div className="tbl-card">
      <div className="tbl-head">
        <span className="tbl-title">{e.title}</span>
        <span className="muted tbl-when">{docName(ccm, e.doc_id)}{pagesLabel(e) ? `, ${pagesLabel(e)}` : ""}</span>
        {note && <span className="tbl-badge warn">{note}</span>}
        {state === "updated" && <span className="tbl-badge warn">Document updated since: read it again to refresh</span>}
        {state === "removed" && <span className="tbl-badge bad">Document no longer in the case</span>}
        {e.sel_id && state !== "removed" && (
          <a className="btn btn-sm tbl-toggle" target="_blank" rel="noreferrer"
            href={api.previewUrl(clientId, caseId, e.sel_id) + page}>See the original</a>
        )}
        {editor && (
          <button className="btn btn-sm" onClick={() => editor.includeSupplement(e.supp_id, !e.included)}>
            {e.included ? "Leave out" : "Include"}
          </button>
        )}
      </div>
      <div className="supp-body">
        {e.connection && <p><strong>Connects to:</strong> {e.connection}</p>}
        {e.left_out && <p><strong>{e.included ? "Put back by you. It had been left out as:" : "Why it was left out:"}</strong> {e.left_out}</p>}
        <details className="supp-more">
        <summary>Details</summary>
        {e.shows && <p>{e.shows}</p>}
        {[["Stands out", e.notable], ["Printed on it", e.printed]].map(([head, lines]) => lines?.length > 0 && (
          <div key={head}>
            <strong>{head}:</strong>
            <ul>
              {lines.map((x, i) => (
                <li key={i}>{x}
                  {editor && <button className="prow-tablelink" onClick={() => setAdding(x)}>Add to picture</button>}
                </li>
              ))}
            </ul>
          </div>
        ))}
        {Object.entries(e.pages || {}).some(([, t]) => t) && (
          <details className="supp-text">
            <summary>Text of the pages</summary>
            {Object.entries(e.pages).map(([n, t]) => t && <pre key={n}>{`Page ${n}\n${t}`}</pre>)}
          </details>
        )}
        {editor && adding === null && (
          <button className="prow-tablelink" onClick={() => setAdding("")}>+ Add something from this to the picture</button>
        )}
        {editor && adding !== null && (
          <AddForm key={adding} words={adding} e={e} ccm={ccm} editor={editor} onClose={() => setAdding(null)} />
        )}
        </details>
      </div>
    </div>
  );
}

function AddForm({ words, e, ccm, editor, onClose }) {
  const areas = ccm.areas || [];
  const [form, setForm] = useState({ label: "", value: "", excerpt: words, owner: "joint", area: areas[0]?.area_id || "" });
  const set = (k) => (ev) => setForm((f) => ({ ...f, [k]: ev.target.value }));
  const add = () => {
    editor.addParam(form.area, {
      label: form.label.trim(), owner: form.owner, value: form.value.trim(),
      provenance: [{ doc_id: e.doc_id, page: e.first_page || null, excerpt: form.excerpt.trim() }],
    });
    onClose();
  };
  return (
    <div className="supp-add">
      <input className="input" placeholder="What it is" value={form.label} onChange={set("label")} autoFocus />
      <input className="input" placeholder="Value" value={form.value} onChange={set("value")} />
      <input className="input supp-words" placeholder="Exact words on the page" value={form.excerpt} onChange={set("excerpt")} />
      <select className="input" value={form.owner} onChange={set("owner")} aria-label="Whose">
        <option value="joint">Joint</option>
        {(ccm.subjects || []).map((s) => <option key={s.subject_id} value={s.subject_id}>{s.display_name || s.name}</option>)}
      </select>
      <select className="input" value={form.area} onChange={set("area")} aria-label="Module">
        {areas.map((a) => <option key={a.area_id} value={a.area_id}>{a.label}</option>)}
      </select>
      <button className="btn btn-sm btn-primary" disabled={!form.label.trim() || !form.value.trim() || !form.area} onClick={add}>Add</button>
      <button className="btn btn-sm" onClick={onClose}>Cancel</button>
    </div>
  );
}
