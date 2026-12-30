import { useState, useCallback, useMemo } from "react";

// A stable id for advisor-added items.
const uid = (p) => `${p}_${Math.random().toString(36).slice(2, 10)}`;

/**
 * Holds the working copy of the CCM during verification and exposes every
 * mutation the advisor can make. The draft/CCM is never mutated in place —
 * each change returns a fresh object so React re-renders and Approve saves the
 * whole working copy at once.
 *
 * Advisor-authored changes set authored_by:"advisor". Model-authored fields are
 * preserved. This mirrors the CCM schema (subjects / areas / narratives /
 * observations / documents).
 */
export function useCCMEditor(initial) {
  const [ccm, setCcm] = useState(() => normalize(initial));
  const [dirty, setDirty] = useState(false);
  // Spreadsheets attached to the picture by the app. Held apart from the editable
  // picture (a big workbook would be copied on every edit otherwise) and put back
  // in `full`. The only thing a person can do to one here is remove it; the server
  // keeps its own stored copy and ignores any change to a table's content.
  const [tables, setTables] = useState(() => (Array.isArray(initial?.tables) ? initial.tables : null));
  const removeTable = useCallback((tableId) => {
    setTables((ts) => (ts ? ts.filter((t) => t.table_id !== tableId) : ts));
    setDirty(true);
  }, []);
  // Supporting material is held apart the same way: it carries page text.
  const [supplementary, setSupplementary] = useState(
    () => (Array.isArray(initial?.supplementary) ? initial.supplementary : null));
  const includeSupplement = useCallback((id, included) => {
    setSupplementary((ss) => (ss ? ss.map((s) => (s.supp_id === id ? { ...s, included } : s)) : ss));
    setDirty(true);
  }, []);
  const full = useMemo(() => ({ ...ccm, ...(tables ? { tables } : {}),
    ...(supplementary ? { supplementary } : {}) }), [ccm, tables, supplementary]);

  const mutate = useCallback((fn) => {
    setCcm((prev) => {
      const next = JSON.parse(JSON.stringify(prev));
      fn(next);
      return next;
    });
    setDirty(true);
  }, []);

  // ---- parameter edits ----
  const editParam = useCallback((areaId, paramId, patch) => {
    mutate((c) => {
      const a = c.areas.find((x) => x.area_id === areaId);
      const p = a?.parameters.find((x) => x.param_id === paramId);
      if (!p) return;
      Object.assign(p, patch);
      // a hand-edited value is advisor-established
      if ("value" in patch) {
        p.status = patch.value === null || patch.value === "" ? "not_held" : "established";
        p.authored_by = "advisor";
      }
    });
  }, [mutate]);

  // Still right today, said by the person: the carried mark comes off and nothing else moves.
  const confirmCarried = useCallback((areaId, paramId = null) => {
    mutate((c) => {
      const a = c.areas.find((x) => x.area_id === areaId);
      a?.parameters.forEach((p) => { if (!paramId || p.param_id === paramId) delete p.not_rechecked; });
    });
  }, [mutate]);

  const resolveConflict = useCallback((areaId, paramId, chosenValue) => {
    mutate((c) => {
      const a = c.areas.find((x) => x.area_id === areaId);
      const p = a?.parameters.find((x) => x.param_id === paramId);
      if (!p || !p.conflict) return;
      p.conflict.resolution = chosenValue;
      p.value = chosenValue;
      p.status = "established";
      p.authored_by = "advisor";
    });
  }, [mutate]);

  const acknowledgeParam = useCallback((areaId, paramId, ack = true) => {
    mutate((c) => {
      const a = c.areas.find((x) => x.area_id === areaId);
      const p = a?.parameters.find((x) => x.param_id === paramId);
      if (p) p.acknowledged = ack;
    });
  }, [mutate]);

  const acknowledgeAllBlanks = useCallback(() => {
    mutate((c) => {
      c.areas.forEach((a) =>
        a.parameters.forEach((p) => {
          if (["not_held", "not_disclosed", "unknown"].includes(p.status)) p.acknowledged = true;
        })
      );
    });
  }, [mutate]);

  const addParam = useCallback((areaId, { label, owner, value, unit, provenance }) => {
    mutate((c) => {
      const a = c.areas.find((x) => x.area_id === areaId);
      if (!a) return;
      a.parameters.push({
        param_id: uid("p"),
        owner: owner || "joint",
        label,
        value: value === "" ? null : value,
        unit: unit || null,
        status: value === "" || value == null ? "not_held" : "established",
        provenance: provenance || [],
        corroborated_by: [],
        conflict: null,
        authored_by: "advisor",
        acknowledged: false,
      });
    });
  }, [mutate]);

  const deleteParam = useCallback((areaId, paramId) => {
    mutate((c) => {
      const a = c.areas.find((x) => x.area_id === areaId);
      if (a) a.parameters = a.parameters.filter((p) => p.param_id !== paramId);
    });
  }, [mutate]);

  // ---- area (module) edits ----
  const addArea = useCallback((label) => {
    let id;
    mutate((c) => {
      id = uid("a");
      c.areas.push({ area_id: id, label, parameters: [], area_note: null, authored_by: "advisor" });
    });
    return id;
  }, [mutate]);

  const renameArea = useCallback((areaId, label) => {
    mutate((c) => {
      const a = c.areas.find((x) => x.area_id === areaId);
      if (a) a.label = label;
    });
  }, [mutate]);

  const deleteArea = useCallback((areaId) => {
    mutate((c) => { c.areas = c.areas.filter((a) => a.area_id !== areaId); });
  }, [mutate]);

  // ---- narrative (goals / reasons / scope) edits ----
  const addNarrative = useCallback(({ kind, verbatim, subject_scope }) => {
    let id;
    mutate((c) => {
      id = uid("n");
      c.narratives.push({
        narrative_id: id,
        kind: kind || "goal",
        subject_scope: subject_scope && subject_scope.length ? subject_scope : ["joint"],
        statement: verbatim || "",
        verbatim: verbatim || "",
        sources: [],
        source: null,
        status: "as_written",
        authored_by: "advisor",
      });
    });
    return id;
  }, [mutate]);

  const editNarrative = useCallback((narrativeId, patch) => {
    mutate((c) => {
      const n = c.narratives.find((x) => x.narrative_id === narrativeId);
      if (!n) return;
      Object.assign(n, patch);
      n.authored_by = "advisor";  // any hand-edit marks it advisor-authored
    });
  }, [mutate]);

  const deleteNarrative = useCallback((narrativeId) => {
    mutate((c) => { c.narratives = c.narratives.filter((n) => n.narrative_id !== narrativeId); });
  }, [mutate]);

  // ---- subject edits ----
  const editSubject = useCallback((subjectId, patch) => {
    mutate((c) => {
      const s = c.subjects.find((x) => x.subject_id === subjectId);
      if (s) Object.assign(s, patch);
    });
  }, [mutate]);

  // ---- observation edits (acknowledge / add / delete) ----
  const acknowledgeObservation = useCallback((observationId, ack = true) => {
    mutate((c) => {
      const o = c.observations.find((x) => x.observation_id === observationId);
      if (o) o.acknowledged = ack;
    });
  }, [mutate]);

  const addObservation = useCallback((text) => {
    mutate((c) => {
      c.observations.push({
        observation_id: uid("o"), text, refers_to: { narratives: [], parameters: [] },
        kind: "advisor_note", acknowledged: false, authored_by: "advisor",
      });
    });
  }, [mutate]);

  const deleteObservation = useCallback((observationId) => {
    mutate((c) => { c.observations = c.observations.filter((o) => o.observation_id !== observationId); });
  }, [mutate]);

  // ---- derived: unresolved gates for the approve button ----
  const stats = useMemo(() => {
    let conflicts = 0, unackBlanks = 0, total = 0;
    ccm.areas.forEach((a) => a.parameters.forEach((p) => {
      total++;
      if (p.status === "conflicted" && (!p.conflict || p.conflict.resolution == null)) conflicts++;
      if (["not_held", "not_disclosed", "unknown"].includes(p.status) && !p.acknowledged) unackBlanks++;
    }));
    return { conflicts, unackBlanks, total };
  }, [ccm]);

  return {
    ccm, dirty, stats, tables, full, removeTable, includeSupplement,
    editParam, confirmCarried, resolveConflict, acknowledgeParam, acknowledgeAllBlanks,
    addParam, deleteParam, addArea, renameArea, deleteArea,
    addNarrative, editNarrative, deleteNarrative,
    editSubject,
    acknowledgeObservation, addObservation, deleteObservation,
    markSaved: () => setDirty(false),
  };
}

// Ensure the object has all top-level arrays so the UI never crashes on a
// partial draft.
function normalize(c) {
  const base = { ccm_version: "0.1", subjects: [], areas: [], narratives: [], observations: [], documents: [] };
  if (!c) return base;
  // The spreadsheets attached by the app are NOT part of the editable picture: they
  // are held apart (see useCCMEditor), so every edit does not copy them.
  const { tables: _t, supplementary: _s, ...rest } = c;
  return { ...base, ...rest,
    subjects: c.subjects || [], areas: c.areas || [],
    narratives: c.narratives || [], observations: c.observations || [], documents: c.documents || [] };
}
