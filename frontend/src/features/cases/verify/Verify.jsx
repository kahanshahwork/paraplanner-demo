import { useEffect, useMemo, useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { api } from "../../../api/client";
import { useCCMEditor } from "./useCCMEditor";
import AreaView from "./AreaView";
import { SubjectsPanel, NarrativesPanel, ObservationsPanel, DocumentsPanel } from "./Panels";
import FindingsRail from "./FindingsRail";
import MergeReport from "../MergeReport";
import TablesPanel from "../TablesPanel";
import { tablesOf, tableByDoc, tableAttention } from "../tables";
import { isBlank, isOpen, paramMatches } from "./filters";
import { DocFilter } from "../SourceList";
import SupportingPanel from "../SupportingPanel";
import { supplementsOf, supplementAttention } from "../supplements";
import { inDoc } from "../cites";
import Find, { hit } from "../../annotate/Find";
import { stamp } from "../../../lib/datetime";
import "./verify.css";


export default function Verify() {
  const { clientId, caseId } = useParams();
  const [loaded, setLoaded] = useState(null);   // {source, version, ccm, newer_draft, merge}
  const [error, setError] = useState("");
  const nav = useNavigate();

  useEffect(() => {
    api.getVerifySource(clientId, caseId).then(setLoaded).catch((e) => setError(String(e.message || e)));
  }, [clientId, caseId]);

  // A NEWER EXTRACTION IS OFFERED, NEVER SWAPPED IN. The saved picture is what
  // loads, because it carries the paraplanner's approved work; a later extraction
  // (typically after adding documents) is opened only when asked for, and the
  // saved picture stays on disk until that one is approved.
  const switchTo = async (prefer) => {
    try { setLoaded(await api.getVerifySource(clientId, caseId, prefer)); }
    catch (e) { setError(String(e.message || e)); }
  };

  if (error) return <div className="empty">{error}</div>;
  if (!loaded) return <div className="empty">Loading client picture…</div>;
  if (loaded.source === "none")
    return (
      <div className="empty">
        No draft to verify yet. <Link to={`/clients/${clientId}/cases/${caseId}/extract`}>Run extraction first →</Link>
      </div>
    );

  return <VerifyInner key={`${loaded.source}:${loaded.merge?.run_id || loaded.newer_draft?.run_id || ""}`}
    clientId={clientId} caseId={caseId} loaded={loaded} nav={nav} switchTo={switchTo} />;
}

function VerifyInner({ clientId, caseId, loaded, nav, switchTo }) {
  const editor = useCCMEditor(loaded.ccm);
  const [active, setActive] = useState(loaded.ccm.areas?.[0]?.area_id || "subjects");
  const [addingArea, setAddingArea] = useState(false);
  const [newArea, setNewArea] = useState("");
  const [saving, setSaving] = useState(false);
  const [filter, setFilter] = useState("all");
  const [doc, setDoc] = useState("");
  const [find, setFind] = useState("");

  const { ccm, stats } = editor;
  const from = inDoc(ccm, doc);
  const shows = (p) => paramMatches(p, filter, marks) && from.param(p) && hit(find, p);
  const narrowed = filter !== "all" || doc !== "" || find.trim() !== "";
  const narratives = ccm.narratives.filter((n) => from.narrative(n) && hit(find, n));
  const observations = ccm.observations.filter((o) => from.observation(o) && hit(find, o));
  // the picture with its attached spreadsheets, for the Tables section and the links
  const withTables = editor.full;
  const tableList = tablesOf(withTables);
  const tableMeta = loaded.tables_meta || null;
  const attention = tableAttention(withTables, tableMeta);
  const [focusTable, setFocusTable] = useState(null);
  const openTable = (id) => { setActive("tables"); setFocusTable(id); };
  const supporting = supplementsOf(withTables);

  // What the just-added documents introduced (new) or changed (touched), by id.
  const marks = useMemo(() => {
    const m = {};
    if (loaded.source !== "draft" || !loaded.merge) return m;
    (loaded.merge.touched_param_ids || []).forEach((id) => { m[id] = "changed"; });
    (loaded.merge.added_param_ids || []).forEach((id) => { m[id] = "new"; });
    return m;
  }, [loaded]);
  const hasMarks = Object.keys(marks).length > 0;

  // Counts for the chips, over every module.
  const tally = useMemo(() => {
    const t = { all: 0, blanks: 0, open: 0, new: 0 };
    ccm.areas.forEach((a) => a.parameters.forEach((p) => {
      t.all++;
      if (isBlank(p)) t.blanks++;
      if (isOpen(p)) t.open++;
      if (marks[p.param_id]) t.new++;
    }));
    return t;
  }, [ccm, marks]);

  const shownIn = (a) => a.parameters.filter(shows).length;
  const visibleAreas = narrowed ? ccm.areas.filter((a) => shownIn(a) > 0) : ccm.areas;
  const hiddenAreas = ccm.areas.length - visibleAreas.length;

  // A filter must not leave the screen on a module it has emptied.
  useEffect(() => {
    if (!narrowed) return;
    const cur = ccm.areas.find((a) => a.area_id === active);
    if (cur && shownIn(cur) === 0 && visibleAreas.length) setActive(visibleAreas[0].area_id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter, doc, find]);

  const fixed = [
    { key: "subjects", label: "Subjects", count: ccm.subjects.length },
    { key: "narratives", label: "Goals & narratives", count: narratives.length },
    { key: "observations", label: "Observations", count: observations.length },
    { key: "documents", label: "Documents", count: ccm.documents.length },
    ...(tableList.length ? [{ key: "tables", label: "Tables", count: tableList.length, flag: attention.any }] : []),
    ...(supporting.length ? [{ key: "supporting", label: "Supporting material",
      count: supporting.filter((e) => e.included).length, flag: supplementAttention(withTables, tableMeta) }] : []),
  ];

  const [savedVersion, setSavedVersion] = useState(loaded?.version || 0);

  const save = async () => {
    setSaving(true);
    try {
      const res = await api.saveCCM(clientId, caseId, editor.full);
      editor.markSaved();
      setSavedVersion(res.version);   // stay on the page; show the new version
    } catch (e) {
      alert("Save failed: " + (e.message || e));
    } finally { setSaving(false); }
  };

  const approve = async () => {
    setSaving(true);
    try {
      const res = await api.saveCCM(clientId, caseId, editor.full);
      editor.markSaved();
      nav(`/clients/${clientId}/cases/${caseId}`, { state: { savedVersion: res.version, approved: true } });
    } catch (e) {
      alert("Save failed: " + (e.message || e));
    } finally { setSaving(false); }
  };

  const activeArea = ccm.areas.find((a) => a.area_id === active);

  return (
    <>
      <div className="crumb">
        <button className="btn btn-ghost btn-sm" onClick={() => nav(`/clients/${clientId}/cases/${caseId}`)}>← Back to case pipeline</button>
      </div>

      <div className="page-head" style={{ margin: "0 0 20px" }}>
        <div>
          <h2 className="page-title">Verify client picture</h2>
          <p className="page-sub">
            {loaded.source === "draft" ? "Reviewing the extracted draft" : "Editing saved CCM"}
            {loaded.source === "draft" && loaded.merge?.at ? ` (${stamp(loaded.merge.at)})` : ""} ·
            Review every value, resolve conflicts, acknowledge blanks, then approve.
          </p>
        </div>
        <div className="spacer" />
        <div className="verify-versionchip">
          {savedVersion > 0
            ? <>Saved · <strong>v{savedVersion}</strong>{editor.dirty && <span className="verify-unsaved"> · unsaved changes</span>}</>
            : <span className="muted">Not yet saved</span>}
        </div>
        <button className="btn" onClick={editor.acknowledgeAllBlanks}>Acknowledge all blanks</button>
        <button className="btn" disabled={saving || !editor.dirty} onClick={save}>
          {saving ? "Saving…" : "Save"}
        </button>
        <button className="btn btn-primary" disabled={saving} onClick={approve}>
          {saving ? "Working…" : "Approve"}
        </button>
      </div>

      <Find value={find} onChange={setFind} label="Search the queries, values, goals and observations" />

      {/* summary cards */}
      <div className="grid-cards" style={{ marginBottom: 20 }}>
        <div className="card stat"><span className="stat-label">PARAMETERS</span><span className="stat-value tone-blue">{stats.total}</span><span className="stat-hint">Across all modules</span></div>
        <div className="card stat"><span className="stat-label">OPEN CONFLICTS</span><span className={`stat-value tone-${stats.conflicts ? "red" : "green"}`}>{stats.conflicts}</span><span className="stat-hint">Need resolution</span></div>
        <div className="card stat"><span className="stat-label">UNACK. BLANKS</span><span className={`stat-value tone-${stats.unackBlanks ? "amber" : "green"}`}>{stats.unackBlanks}</span><span className="stat-hint">Not-held / unknown</span></div>
        <div className="card stat"><span className="stat-label">MODULES</span><span className="stat-value tone-blue">{ccm.areas.length}</span><span className="stat-hint">Model + advisor</span></div>
      </div>

      {/* A LATER EXTRACTION EXISTS */}
      {loaded.newer_draft && (
        <div className="verify-newer">
          <div>
            <strong>A newer extraction from {stamp(loaded.newer_draft.at)} is available.</strong>{" "}
            {loaded.newer_draft.mode === "add"
              ? "It added documents to the picture, keeping your earlier work."
              : "It was a fresh picture, so it does not contain the edits in the saved version."}{" "}
            You are looking at the saved picture (v{loaded.version}); nothing changes until you open the
            newer one and approve it.
          </div>
          <button className="btn btn-sm btn-primary" onClick={() => {
            if (editor.dirty && !confirm("You have unsaved changes on this screen. Open the newer extraction anyway?")) return;
            switchTo("draft");
          }}>Open the newer extraction</button>
        </div>
      )}
      {loaded.source === "draft" && loaded.replaces_saved && (
        <div className="verify-newer">
          <div>
            <strong>You are looking at a newer extraction, not the saved picture.</strong>{" "}
            Approving it saves it as the next version and replaces the saved picture.
          </div>
          <button className="btn btn-sm" onClick={() => {
            if (editor.dirty && !confirm("You have unsaved changes on this screen. Go back to the saved picture anyway?")) return;
            switchTo();
          }}>Back to the saved picture</button>
        </div>
      )}
      {loaded.source === "draft" && loaded.merge && <MergeReport report={loaded.merge} />}

      {/* comprehension on the left, phase 1B beside it — one screen, per the
          pipeline: the queries are answered against the very fields they concern */}
      <FindingsRail clientId={clientId} caseId={caseId} find={find} />

      {attention.any && (
        <div className="verify-warn">
          {attention.updated.length > 0 && <span>{attention.updated.length} attached spreadsheet(s) changed since they were read. </span>}
          {attention.gone.length > 0 && <span>{attention.gone.length} attached spreadsheet(s) no longer in the case. </span>}
          <button className="btn btn-sm" onClick={() => setActive("tables")}>See the Tables</button>
        </div>
      )}

      {(stats.conflicts > 0 || stats.unackBlanks > 0) && (
        <div className="verify-warn">
          {stats.conflicts > 0 && <span>{stats.conflicts} unresolved conflict(s). </span>}
          {stats.unackBlanks > 0 && <span>{stats.unackBlanks} blank(s) not yet acknowledged. </span>}
          You can still approve, but resolving these first gives a cleaner CCM.
        </div>
      )}

      {/* FILTER — see only what still needs attention. Counts are over the whole
          picture; the module list narrows to the modules that have any. */}
      <div className="verify-filter" role="group" aria-label="Show">
        {[
          ["all", "All", tally.all],
          ["blanks", "Blanks", tally.blanks],
          ["open", "Open items", tally.open],
          ...(hasMarks ? [["new", "New / changed", tally.new]] : []),
        ].map(([key, label, n]) => (
          <button key={key} className={"vf-chip" + (filter === key ? " on" : "")}
            onClick={() => setFilter(key)} aria-pressed={filter === key}>
            {label} <span className="vf-n">{n}</span>
          </button>
        ))}
        {filter === "blanks" && <span className="muted vf-hint">Every value the picture does not hold, acknowledged or not.</span>}
        {filter === "open" && <span className="muted vf-hint">Unresolved conflicts and blanks not yet acknowledged.</span>}
        {(filter !== "all" || find) && hiddenAreas > 0 && (
          <span className="muted vf-hint">{hiddenAreas} module{hiddenAreas === 1 ? "" : "s"} with none are hidden.</span>
        )}
      </div>

      <DocFilter ccm={ccm} value={doc} onChange={setDoc} />
      {doc && <p className="muted vf-hint">Entries you add yourself have no document, so they show under All documents.</p>}

      <div className="verify-body">
        {/* left rail */}
        <aside className="verify-rail card">
          <div className="verify-rail-group">
            <div className="verify-rail-head">Modules</div>
            {visibleAreas.map((a) => (
              <button key={a.area_id} className={`verify-rail-item ${active === a.area_id ? "active" : ""}`}
                onClick={() => setActive(a.area_id)}>
                <span>{a.label}</span>
                <span className="verify-rail-count">
                  {narrowed ? `${shownIn(a)}/${a.parameters.length}` : a.parameters.length}
                </span>
              </button>
            ))}
            {narrowed && visibleAreas.length === 0 && (
              <div className="muted vf-none">Nothing matches this filter.</div>
            )}
            {addingArea ? (
              <div className="hstack" style={{ padding: 8 }}>
                <input className="input" placeholder="Module name" autoFocus value={newArea}
                  onChange={(e) => setNewArea(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && newArea.trim()) { const id = editor.addArea(newArea.trim()); setActive(id); setNewArea(""); setAddingArea(false); } }} />
              </div>
            ) : (
              <button className="verify-rail-add" onClick={() => setAddingArea(true)}>+ Add module</button>
            )}
          </div>

          <div className="verify-rail-group">
            <div className="verify-rail-head">Sections</div>
            {fixed.map((f) => (
              <button key={f.key} className={`verify-rail-item ${active === f.key ? "active" : ""}`}
                onClick={() => setActive(f.key)}>
                <span>{f.label}{f.flag && <span className="verify-rail-flag" title="Needs a look"> ●</span>}</span>
                <span className="verify-rail-count">{f.count}</span>
              </button>
            ))}
          </div>
        </aside>

        {/* active view */}
        <section className="verify-content">
          {activeArea && <AreaView area={activeArea} subjects={ccm.subjects} editor={editor}
            filter={narrowed ? "narrowed" : "all"} marks={marks} matches={shows}
            tablesByDoc={tableByDoc(withTables)} onOpenTable={openTable} />}
          {active === "subjects" && <SubjectsPanel subjects={ccm.subjects} editor={editor} />}
          {active === "narratives" && <NarrativesPanel ccm={ccm} narratives={narratives} subjects={ccm.subjects} editor={editor} filtered={!!doc || !!find} />}
          {active === "observations" && <ObservationsPanel observations={observations} editor={editor} filtered={!!doc || !!find} />}
          {active === "documents" && <DocumentsPanel documents={ccm.documents} />}
          {active === "supporting" && (
            <SupportingPanel ccm={withTables} meta={tableMeta} doc={doc} clientId={clientId} caseId={caseId}
              editor={editor} />
          )}
          {active === "tables" && (
            <TablesPanel ccm={withTables} meta={tableMeta} onRemove={editor.removeTable} focusId={focusTable}
              onOpenParam={(p) => { setActive(p.area_id); }} />
          )}
        </section>
      </div>
    </>
  );
}
