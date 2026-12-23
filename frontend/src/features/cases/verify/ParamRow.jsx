import { useState } from "react";
import { money } from "../format";

const STATUS = {
  established:   { label: "Established",   cls: "badge-green" },
  not_disclosed: { label: "Not disclosed", cls: "badge-amber" },
  not_held:      { label: "Not held",      cls: "badge-gray" },
  conflicted:    { label: "Conflicted",    cls: "badge-red" },
  unknown:       { label: "Unknown",       cls: "badge-amber" },
};

function displayValue(p) {
  if (p.value === null || p.value === undefined || p.value === "") return "—";
  if (p.unit === "AUD") return money(p.value);
  if (p.unit === "percent") return `${p.value}%`;
  return String(p.value);
}

export default function ParamRow({ areaId, param, editor, mark, tablesByDoc = {}, onOpenTable }) {
  // The picture refers to documents by id; the person knows them by name.
  const docName = (id) => editor.ccm.documents?.find((d) => d.doc_id === id)?.filename || id;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(param.value ?? "");
  const [editingLabel, setEditingLabel] = useState(false);
  const [labelDraft, setLabelDraft] = useState(param.label);
  const st = STATUS[param.status] || STATUS.unknown;
  const isBlank = ["not_held", "not_disclosed", "unknown"].includes(param.status);
  const isConflict = param.status === "conflicted" && (!param.conflict || param.conflict.resolution == null);

  const save = () => {
    editor.editParam(areaId, param.param_id, { value: draft === "" ? null : coerce(draft, param.unit) });
    setEditing(false);
  };

  const saveLabel = () => {
    if (labelDraft.trim()) editor.editParam(areaId, param.param_id, { label: labelDraft.trim() });
    setEditingLabel(false);
  };

  return (
    <div className={`prow ${isConflict ? "prow-conflict" : ""} ${isBlank && !param.acknowledged ? "prow-blank" : ""}`}>
      <div className="prow-main">
        <div className="prow-label">
          {editingLabel ? (
            <span className="prow-labeledit">
              <input className="input" autoFocus value={labelDraft}
                onChange={(e) => setLabelDraft(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") saveLabel(); if (e.key === "Escape") setEditingLabel(false); }} />
              <button className="btn btn-primary btn-sm" onClick={saveLabel}>Save</button>
              <button className="btn btn-sm" onClick={() => setEditingLabel(false)}>Cancel</button>
            </span>
          ) : (
            <span className="prow-labeltext" title="Click to rename this field"
              onClick={() => { setLabelDraft(param.label); setEditingLabel(true); }}>
              {param.label}<span className="prow-renameicon">✎</span>
            </span>
          )}
          {param.authored_by === "advisor" && <span className="prow-tag">advisor</span>}
          {param.not_rechecked && <span className="prow-tag prow-changed">not rechecked since {param.not_rechecked}</span>}
          {mark === "new" && <span className="prow-tag prow-new">new</span>}
          {mark === "changed" && <span className="prow-tag prow-changed">updated</span>}
        </div>

        {editing ? (
          <div className="prow-edit">
            <input className="input" autoFocus value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && save()} />
            <button className="btn btn-primary btn-sm" onClick={save}>Save</button>
            <button className="btn btn-sm" onClick={() => setEditing(false)}>Cancel</button>
          </div>
        ) : (
          <div className="prow-value" onClick={() => { setDraft(param.value ?? ""); setEditing(true); }}>
            {displayValue(param)}
            <span className="prow-editicon">✎</span>
          </div>
        )}
      </div>

      <div className="prow-side">
        <span className={`badge ${st.cls}`}>{st.label}</span>
        {param.not_rechecked && <button className="btn btn-sm" onClick={() => editor.confirmCarried(areaId, param.param_id)}>Still correct</button>}
        {isBlank && (
          <button className={`btn btn-sm ${param.acknowledged ? "btn-ghost" : ""}`}
            onClick={() => editor.acknowledgeParam(areaId, param.param_id, !param.acknowledged)}>
            {param.acknowledged ? "✓ Acknowledged" : "Acknowledge"}
          </button>
        )}
        <button className="btn btn-danger btn-sm" onClick={() => editor.deleteParam(areaId, param.param_id)}>Delete</button>
      </div>

      {/* provenance */}
      {param.provenance?.length > 0 && (
        <div className="prow-prov">
          {param.provenance.map((pr, i) => (
            <span key={i} className="prow-provitem">
              📎 {docName(pr.doc_id)}{pr.page ? ` · p${pr.page}` : ""}{pr.excerpt ? ` · "${pr.excerpt}"` : ""}
            </span>
          ))}
        </div>
      )}

      {/* the whole workbook this value was read from, when one is attached */}
      {onOpenTable && (() => {
        const seen = new Set();
        const ids = [...(param.provenance || []).map((pr) => pr.doc_id),
                     ...((param.conflict?.values || []).map((v) => v.doc_id))];
        const ts = ids.map((d) => tablesByDoc[d]).filter((t) => t && !seen.has(t.table_id) && seen.add(t.table_id));
        return ts.length ? (
          <div className="prow-prov">
            {ts.map((t) => (
              <button key={t.table_id} className="prow-tablelink" onClick={() => onOpenTable(t.table_id)}>
                ▦ Full table: {t.name}
              </button>
            ))}
          </div>
        ) : null;
      })()}

      {/* conflict resolver */}
      {param.conflict && (
        <div className="prow-conflictbox">
          <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>
            {param.conflict.resolution != null ? "Resolved to:" : "Two values disagree — pick one:"}
          </div>
          <div className="prow-conflictopts">
            {param.conflict.values.map((v, i) => (
              <button key={i}
                className={`btn btn-sm ${param.conflict.resolution === v.value ? "btn-primary" : ""}`}
                onClick={() => editor.resolveConflict(areaId, param.param_id, v.value)}>
                {v.unit === "AUD" || param.unit === "AUD" ? money(v.value) : String(v.value)}
                <span className="muted" style={{ marginLeft: 6, fontSize: 11 }}>({docName(v.doc_id)})</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function coerce(v, unit) {
  if (unit === "AUD" || unit === "percent" || unit === "years") {
    const n = Number(String(v).replace(/[^0-9.\-]/g, ""));
    return Number.isNaN(n) ? v : n;
  }
  return v;
}
