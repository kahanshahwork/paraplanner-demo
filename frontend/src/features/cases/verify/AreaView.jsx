import { useState, useEffect } from "react";
import ParamRow from "./ParamRow";

/**
 * Renders one area (module). Parameters are fanned into per-owner sub-sections
 * (each subject, then joint) — a sub-section only appears if it has content
 * (never an empty owner section). Advisor can add a parameter, rename the area,
 * or delete it.
 */
export default function AreaView({ area, subjects, editor, filter = "all", marks = {}, matches = () => true,
                                   tablesByDoc = {}, onOpenTable }) {
  const [adding, setAdding] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [areaLabel, setAreaLabel] = useState(area.label);
  const [form, setForm] = useState({ label: "", owner: subjects[0]?.subject_id || "joint", value: "", unit: "" });

  // keep the rename draft in sync when the selected module changes
  useEffect(() => { setAreaLabel(area.label); setRenaming(false); }, [area.area_id, area.label]);

  // group params by owner
  const owners = [...subjects.map((s) => ({ key: s.subject_id, name: s.display_name })), { key: "joint", name: "Joint" }];
  const byOwner = {};
  const shown = area.parameters.filter(matches);
  shown.forEach((p) => { (byOwner[p.owner] ||= []).push(p); });
  // A parameter whose owner matches no listed subject would otherwise vanish.
  const known = new Set(owners.map((o) => o.key));
  const strays = [...new Set(shown.filter((p) => !known.has(p.owner)).map((p) => p.owner))]
    .map((k) => ({ key: k, name: k || "Unassigned" }));
  owners.push(...strays);

  const addParam = () => {
    if (!form.label.trim()) return;
    editor.addParam(area.area_id, form);
    setForm({ label: "", owner: subjects[0]?.subject_id || "joint", value: "", unit: "" });
    setAdding(false);
  };

  const saveRename = () => { if (areaLabel.trim()) editor.renameArea(area.area_id, areaLabel.trim()); setRenaming(false); };

  return (
    <div className="card area">
      <div className="area-head">
        {renaming ? (
          <div className="hstack">
            <input className="input" value={areaLabel} autoFocus
              onChange={(e) => setAreaLabel(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") saveRename(); if (e.key === "Escape") setRenaming(false); }} />
            <button className="btn btn-primary btn-sm" onClick={saveRename}>Save</button>
            <button className="btn btn-sm" onClick={() => { setAreaLabel(area.label); setRenaming(false); }}>Cancel</button>
          </div>
        ) : (
          <h3 className="area-title">
            {area.label} <span className="area-count">
              {filter === "all" ? area.parameters.length : `${shown.length} of ${area.parameters.length}`}
            </span>
            <button className="area-rename" title="Rename this module" onClick={() => setRenaming(true)}>✎ Rename</button>
          </h3>
        )}
        <div className="spacer" />
        <button className="btn btn-sm" onClick={() => setAdding((v) => !v)}>+ Parameter</button>
        <button className="btn btn-danger btn-sm" onClick={() => {
          if (confirm(`Delete the "${area.label}" module and all its parameters?`)) editor.deleteArea(area.area_id);
        }}>Delete module</button>
      </div>

      {adding && (
        <div className="area-addform">
          <input className="input" placeholder="Parameter name (e.g. Annual salary)" value={form.label}
            onChange={(e) => setForm({ ...form, label: e.target.value })} />
          <select className="input" value={form.owner} onChange={(e) => setForm({ ...form, owner: e.target.value })}>
            {owners.map((o) => <option key={o.key} value={o.key}>{o.name}</option>)}
          </select>
          <input className="input" placeholder="Value" value={form.value}
            onChange={(e) => setForm({ ...form, value: e.target.value })} />
          <select className="input" value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })}>
            <option value="">No unit</option>
            <option value="AUD">AUD</option>
            <option value="percent">%</option>
            <option value="years">years</option>
            <option value="date">date</option>
          </select>
          <button className="btn btn-primary" onClick={addParam}>Add</button>
        </div>
      )}

      {area.parameters.some((p) => p.not_rechecked) && (
        <button className="btn btn-sm" onClick={() => editor.confirmCarried(area.area_id)}>
          Everything in this module is still correct ({area.parameters.filter((p) => p.not_rechecked).length} not rechecked)</button>
      )}

      {area.parameters.length === 0 ? (
        <div className="area-empty">No parameters yet. Add one, or this module can be deleted.</div>
      ) : shown.length === 0 ? (
        <div className="area-empty">Nothing in this module matches the filter.</div>
      ) : (
        owners.map((o) =>
          byOwner[o.key]?.length ? (
            <div key={o.key} className="owner-block">
              <div className="owner-head">{o.name}</div>
              {byOwner[o.key].map((p) => (
                <ParamRow key={p.param_id} areaId={area.area_id} param={p} editor={editor} mark={marks[p.param_id]}
                  tablesByDoc={tablesByDoc} onOpenTable={onOpenTable} />
              ))}
            </div>
          ) : null
        )
      )}
    </div>
  );
}
