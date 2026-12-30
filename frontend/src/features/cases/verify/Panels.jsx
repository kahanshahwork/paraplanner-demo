import { useState } from "react";
import { matterGroups, isGroup } from "../matters";
import "../matters.css";

/** Editable panels: goals/reasons/scope (verbatim), observations, subjects. */

const KIND_LABEL = {
  goal: "Goal",
  reason_for_advice: "Reason for advice",
  scope_statement: "Scope",
  adviser_instruction: "Adviser instruction",
  note: "Note",
};
const KINDS = Object.keys(KIND_LABEL);

// ------------------------------------------------------------- Subjects -----
export function SubjectsPanel({ subjects, editor }) {
  if (!subjects.length) return <div className="empty">No subjects identified.</div>;
  return (
    <div className="card" style={{ padding: 8 }}>
      {subjects.map((s) => (
        <SubjectRow key={s.subject_id} s={s} editor={editor} />
      ))}
    </div>
  );
}

function SubjectRow({ s, editor }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(s.display_name || "");
  const [role, setRole] = useState(s.role || "client");
  const save = () => { editor.editSubject(s.subject_id, { display_name: name, role }); setEditing(false); };
  return (
    <div className="list-row">
      <div className="avatar-chip">{(s.display_name || "?").slice(0, 2).toUpperCase()}</div>
      {editing ? (
        <div className="hstack" style={{ flex: 1, gap: 8 }}>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
          <select className="input" style={{ maxWidth: 130 }} value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="client">client</option>
            <option value="partner">partner</option>
            <option value="dependant">dependant</option>
            <option value="entity">entity</option>
          </select>
          <button className="btn btn-primary btn-sm" onClick={save}>Save</button>
          <button className="btn btn-sm" onClick={() => setEditing(false)}>Cancel</button>
        </div>
      ) : (
        <>
          <div>
            <div style={{ fontWeight: 600 }}>{s.display_name}</div>
            <div className="muted" style={{ fontSize: 13 }}>
              {s.role}{s.name_variants?.length > 1 ? ` · also: ${s.name_variants.map((v) => v.value).join(", ")}` : ""}
            </div>
          </div>
          <div className="spacer" />
          <span className={`badge badge-${s.status === "conflicted" ? "red" : "green"}`}>{s.status}</span>
          <button className="btn btn-sm" onClick={() => setEditing(true)}>Edit</button>
        </>
      )}
    </div>
  );
}

// ----------------------------------------------------------- Narratives -----
export function NarrativesPanel({ narratives, matters, subjects, editor }) {
  const [adding, setAdding] = useState(false);
  const owners = [
    ...subjects.map((s) => ({ key: s.subject_id, name: s.display_name })),
    { key: "joint", name: "Joint" },
  ];

  return (
    <div className="vstack">
      <div className="hstack" style={{ justifyContent: "flex-end" }}>
        <button className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>+ Add goal / reason / scope</button>
      </div>

      {adding && (
        <NarrativeEditor
          owners={owners}
          onCancel={() => setAdding(false)}
          onSave={(data) => { editor.addNarrative(data); setAdding(false); }}
        />
      )}

      {narratives.length === 0 && !adding && (
        <div className="empty">No goals, reasons, or scope statements captured. Add any the documents state.</div>
      )}

      {matterGroups(narratives, matters).map((g) => {
        const cards = g.items.map((n) => <NarrativeCard key={n.narrative_id} n={n} owners={owners} editor={editor} />);
        if (!isGroup(g)) return cards[0];
        return (
          <section key={g.id} className="matter">
            <div className="matter-head"><strong>{g.title || "Same matter"}</strong>
              <span className="muted">{g.items.length} statement{g.items.length === 1 ? "" : "s"}</span></div>
            {g.differs && <div className="matter-differs">{g.differs}</div>}
            <div className="vstack">{cards}</div>
          </section>
        );
      })}

      <p className="muted" style={{ fontSize: 12 }}>
        Goals, reasons, and scope are carried verbatim from the documents. Add any the model missed, or correct wording to match the source exactly.
      </p>
    </div>
  );
}

function NarrativeCard({ n, owners, editor }) {
  const [editing, setEditing] = useState(false);
  if (editing) {
    return (
      <NarrativeEditor
        owners={owners}
        initial={n}
        onCancel={() => setEditing(false)}
        onSave={(data) => { editor.editNarrative(n.narrative_id, data); setEditing(false); }}
      />
    );
  }
  return (
    <div className="card narr">
      <div className="narr-head">
        <span className="badge badge-blue">{KIND_LABEL[n.kind] || n.kind}</span>
        <span className="muted" style={{ fontSize: 12 }}>{(n.subject_scope || []).join(", ")}</span>
        {n.authored_by === "advisor" && <span className="prow-tag">advisor</span>}
        <div className="spacer" />
        <button className="btn btn-sm" onClick={() => setEditing(true)}>Edit</button>
        <button className="btn btn-danger btn-sm" onClick={() => { if (confirm("Delete this narrative?")) editor.deleteNarrative(n.narrative_id); }}>Delete</button>
      </div>
      <blockquote className="narr-verbatim">"{n.verbatim}"</blockquote>
      {n.source && <div className="muted" style={{ fontSize: 12 }}>Source: {n.source.doc_id}{n.source.page ? ` · p${n.source.page}` : ""}</div>}
    </div>
  );
}

function NarrativeEditor({ owners, initial, onSave, onCancel }) {
  const [kind, setKind] = useState(initial?.kind || "goal");
  const [verbatim, setVerbatim] = useState(initial?.verbatim || "");
  const [scope, setScope] = useState(initial?.subject_scope?.[0] || "joint");
  return (
    <div className="card narr" style={{ borderColor: "var(--accent)" }}>
      <div className="hstack" style={{ gap: 8, marginBottom: 10 }}>
        <select className="input" style={{ maxWidth: 200 }} value={kind} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
        </select>
        <select className="input" style={{ maxWidth: 180 }} value={scope} onChange={(e) => setScope(e.target.value)}>
          {owners.map((o) => <option key={o.key} value={o.key}>{o.name}</option>)}
        </select>
      </div>
      <textarea className="input" rows={4} value={verbatim} autoFocus
        placeholder="Paste the goal / reason / scope EXACTLY as written in the document (verbatim)."
        onChange={(e) => setVerbatim(e.target.value)} />
      <div className="hstack" style={{ justifyContent: "flex-end", marginTop: 10 }}>
        <button className="btn btn-sm" onClick={onCancel}>Cancel</button>
        <button className="btn btn-primary btn-sm" disabled={!verbatim.trim()}
          onClick={() => onSave({ kind, verbatim: verbatim.trim(), subject_scope: [scope] })}>Save</button>
      </div>
    </div>
  );
}

// --------------------------------------------------------- Observations -----
export function ObservationsPanel({ observations, editor }) {
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  return (
    <div className="vstack">
      <div className="hstack" style={{ justifyContent: "flex-end" }}>
        <button className="btn btn-primary btn-sm" onClick={() => setAdding((v) => !v)}>+ Add observation</button>
      </div>
      {adding && (
        <div className="card" style={{ padding: 14 }}>
          <textarea className="input" rows={2} value={text} autoFocus
            placeholder="A neutral flag for the adviser (e.g. two documents disagree on X)."
            onChange={(e) => setText(e.target.value)} />
          <div className="hstack" style={{ justifyContent: "flex-end", marginTop: 8 }}>
            <button className="btn btn-sm" onClick={() => setAdding(false)}>Cancel</button>
            <button className="btn btn-primary btn-sm" disabled={!text.trim()}
              onClick={() => { editor.addObservation(text.trim()); setText(""); setAdding(false); }}>Add</button>
          </div>
        </div>
      )}
      {observations.length === 0 && !adding && <div className="empty">No observations flagged.</div>}
      {observations.map((o) => (
        <div key={o.observation_id} className="card obs">
          <span className="obs-icon">⚠</span>
          <div style={{ flex: 1 }}>{o.text}</div>
          <button className={`btn btn-sm ${o.acknowledged ? "btn-ghost" : ""}`}
            onClick={() => editor.acknowledgeObservation(o.observation_id, !o.acknowledged)}>
            {o.acknowledged ? "✓ Acknowledged" : "Acknowledge"}
          </button>
          <button className="btn btn-danger btn-sm"
            onClick={() => { if (confirm("Delete this observation?")) editor.deleteObservation(o.observation_id); }}>Delete</button>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------ Documents -----
export function DocumentsPanel({ documents }) {
  if (!documents.length) return <div className="empty">No documents recorded.</div>;
  return (
    <div className="card" style={{ padding: 8 }}>
      {documents.map((d) => (
        <div key={d.doc_id} className="list-row">
          <div className="avatar-chip">📄</div>
          <div>
            <div style={{ fontWeight: 600 }}>{d.filename}</div>
            <div className="muted" style={{ fontSize: 13 }}>{d.kind_hint} · {d.role}</div>
          </div>
          <div className="spacer" />
          <span className="badge badge-gray">{d.doc_id}</span>
        </div>
      ))}
    </div>
  );
}
