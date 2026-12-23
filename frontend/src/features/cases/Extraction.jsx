import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { api } from "../../api/client";
import Modal from "../../components/Modal";
import Working from "../../components/Working";
import ReasoningPulse from "../../components/ReasoningPulse";
import RunHistory from "./RunHistory";
import RunMessage from "./RunMessage";
import MergeReport from "./MergeReport";
import ValueChecks from "./ValueChecks";
import { stamp, whenShort, timeOf, dayKey } from "../../lib/datetime";
import "./extraction.css";

/* A checkbox that can also sit half-ticked. `indeterminate` is a DOM property,
   not an attribute, so React cannot set it declaratively — it needs the ref. */
function TriCheckbox({ checked, indeterminate, ...rest }) {
  const ref = useRef();
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = !checked && !!indeterminate;
  }, [checked, indeterminate]);
  return <input ref={ref} type="checkbox" checked={checked} {...rest} />;
}

const KIND_LABEL = { pdf: "PDF", sheet: "spreadsheet", image: "image", markdown: "markdown", text: "text" };

export default function Extraction() {
  const { clientId, caseId } = useParams();
  const [uploads, setUploads] = useState([]);
  const [manifest, setManifest] = useState(null);
  const [selected, setSelected] = useState(new Set());
  const [collapsed, setCollapsed] = useState(new Set());
  const [preparing, setPreparing] = useState(false);
  const [running, setRunning] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [preview, setPreview] = useState(null);   // the manifest row being viewed
  // The structural preview for a kind="sheet" row: the exact grid written at
  // prepare time, fetched once when that row's preview is opened. Kept
  // separate from `preview` itself so switching preview rows always starts
  // from a clean "loading" state rather than briefly showing the previous
  // file's table.
  const [grid, setGrid] = useState(null);
  const [gridTab, setGridTab] = useState(0);
  const [gridLoading, setGridLoading] = useState(false);
  const [gridError, setGridError] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  // Every extraction this case has had, newest first, and how the next one runs.
  const [runs, setRuns] = useState([]);
  const [mode, setMode] = useState(null);         // "add" | "fresh" | null = not chosen yet
  const [linked, setLinked] = useState(false);
  useEffect(() => { api.getCase(clientId, caseId).then((c) => setLinked(!!c.parent_case_id)).catch(() => {}); },
    [clientId, caseId]);
  // The adviser's own note for the NEXT run. Sent with it, kept on its record and
  // shown beside it in the history. Emptied when a run finishes so the next run
  // starts blank: a note sent twice by accident would read as if it were meant.
  const [message, setMessage] = useState("");
  const fileRef = useRef();
  const nav = useNavigate();

  const load = async () => {
    const u = await api.listUploads(clientId, caseId);
    setUploads(u.files);
    const m = await api.getPrepared(clientId, caseId);
    if (m && m.source_count) {
      setManifest(m);
      setSelected(new Set(m.selected || []));
    }
    const ex = await api.getExtraction(clientId, caseId);
    if (ex.exists) setResult(ex);
    try { setRuns((await api.listExtractionRuns(clientId, caseId)).runs || []); }
    catch { setRuns([]); }
  };

  useEffect(() => {
    load();
  }, [clientId, caseId]);

  // ---- upload: one file at a time, so it can be stopped ------------------
  // A long upload used to be a single request that nothing could interrupt.
  // Sent file by file, "Cancel" stops the ones not yet sent and aborts the one
  // in flight; whatever already arrived is kept.
  const [uploadProg, setUploadProg] = useState(null);   // {done, total, current}
  const uploadAbort = useRef(null);
  const [notice, setNotice] = useState("");

  const stopUpload = () => uploadAbort.current?.abort();

  const onFiles = async (e) => {
    const files = [...e.target.files];
    if (fileRef.current) fileRef.current.value = "";
    if (!files.length) return;
    setError(""); setNotice("");
    const ctrl = new AbortController();
    uploadAbort.current = ctrl;
    const replaced = [];
    let done = 0;
    let stopped = false;
    try {
      for (const f of files) {
        if (ctrl.signal.aborted) { stopped = true; break; }
        setUploadProg({ done, total: files.length, current: f.name });
        try {
          const r = await api.uploadOne(clientId, caseId, f, ctrl.signal);
          replaced.push(...(r.replaced || []));
          done += 1;
        } catch (err) {
          if (err.name === "AbortError") { stopped = true; break; }
          throw err;
        }
      }
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      uploadAbort.current = null;
      setUploadProg(null);
    }
    if (stopped) {
      setNotice(`Upload stopped — ${done} of ${files.length} file${files.length !== 1 ? "s" : ""} added. The rest were not uploaded.`);
    } else if (replaced.length) {
      setNotice(`${replaced.join(", ")} replaced the earlier copy with the same name — only that file is converted again.`);
    }
    await load();
    if (done > 0) prepare();   // streams; converts only what is new
  };

  // Converting a real client pack takes minutes — Office opens each document,
  // lays it out and exports it, and a thirty-sheet workbook is slow honest work.
  // So the queue is shown draining rather than hidden behind a spinner: the
  // file being worked on, and every one already done, as it happens.
  const [progress, setProgress] = useState(null);   // {done, total, current, rows[]}
  const esRef = useRef(null);

  // An EventSource left open does not stop when the screen goes: the browser
  // keeps it alive and re-issues the GET when the response ends. On this
  // endpoint the GET is the conversion, so that would silently re-convert the
  // whole pack. Closed on unmount, and closed on the server's terminator.
  useEffect(() => () => { esRef.current?.close(); esRef.current = null; }, []);

  // Named so it can be cancelled: the server checks between documents. The one
  // being converted when Cancel is pressed finishes (Office cannot be
  // interrupted part-way); everything prepared so far is kept.
  const prepRunRef = useRef(null);
  const [cancellingPrep, setCancellingPrep] = useState(false);

  const stopPrepare = async () => {
    if (!prepRunRef.current) return;
    setCancellingPrep(true);
    try { await api.cancelRun(prepRunRef.current); }
    catch { /* already finished */ }
  };

  // mode "add": convert only what is new, changed or failed. "redo": everything.
  const prepare = (mode = "add") => {
    setPreparing(true); setError(""); setCancellingPrep(false);
    setProgress({ done: 0, total: 0, current: "", kept: 0, rows: [] });
    const runId = `prep_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
    prepRunRef.current = runId;

    esRef.current?.close();
    const es = new EventSource(api.prepareStreamUrl(clientId, caseId, { mode, runId }));
    esRef.current = es;
    const stop = () => {
      es.close();
      if (esRef.current === es) esRef.current = null;
      setPreparing(false);
    };

    es.onmessage = (e) => {
      let ev;
      try { ev = JSON.parse(e.data); }
      catch { setError("The prepare stream sent an unreadable frame."); stop(); return; }

      if (ev.type === "end") {
        stop();
      } else if (ev.type === "start") {
        setProgress((p) => ({ ...p, total: ev.total }));
        if (!ev.office && ev.office_detail) setError(ev.office_detail);
      } else if (ev.type === "file_start") {
        setProgress((p) => ({ ...p, current: ev.source, total: ev.total }));
      } else if (ev.type === "file_done") {
        // A document already prepared is carried over, not converted: it counts
        // toward the total but is not listed as work done.
        setProgress((p) => ({
          ...p, current: "", done: (p?.done || 0) + 1,
          kept: (p?.kept || 0) + (ev.kept ? 1 : 0),
          rows: ev.kept ? (p?.rows || []) : [...(p?.rows || []), ev.item],
        }));
      } else if (ev.type === "complete") {
        setManifest(ev.manifest);
        setSelected(new Set(ev.manifest.selected || []));
        setProgress(null);
        if (ev.cancelled) {
          setNotice("Stopped. Everything already prepared is kept. Press “Prepare new documents” to finish the rest.");
        }
      } else if (ev.type === "error") {
        setError(ev.error || "Preparing the documents failed.");
      }
    };
    es.onerror = () => {
      const finished = es.readyState === EventSource.CLOSED;
      stop();
      if (!finished) setError("The prepare connection dropped.");
    };
  };

  const redoAll = () => {
    if (!confirm("Convert every document again?\n\nUse this only if conversions look wrong. Documents you have removed stay removed.")) return;
    setNotice("");
    prepare("redo");
  };

  // ---- selection ---------------------------------------------------------
  // Grouped by the zip each file came out of, loose uploads together. A group
  // is only a heading: what ships is the set of ticked file ids.
  const selectable = manifest?.selection_supported;

  const groups = useMemo(() => {
    if (!manifest?.items) return [];
    const by = new Map();
    for (const it of manifest.items) {
      const g = it.group || "Uploaded files";
      if (!by.has(g)) by.set(g, []);
      by.get(g).push(it);
    }
    return [...by.entries()].map(([name, items]) => ({
      name,
      items,
      ids: items.filter((i) => i.ok && i.id).map((i) => i.id),
    }));
  }, [manifest]);

  const allIds = useMemo(() => groups.flatMap((g) => g.ids), [groups]);
  // Conversions that failed (not duplicates, which are not failures). The next
  // prepare tries these again and leaves everything else alone.
  const failedCount = useMemo(
    () => (manifest?.items || []).filter((i) => !i.ok && i.outcome === "failed").length, [manifest]);

  const sendable = useMemo(
    () => (manifest?.items || []).filter(
      (it) => it.ok && (selectable ? selected.has(it.id) : true)),
    [manifest, selected, selectable]);

  // Persist immediately: the ticks are what extraction reads server-side, so a
  // choice that only lived in this tab would not survive a reload — nor reach
  // the streaming endpoint, which is a GET and carries no body.
  const persist = async (next) => {
    setSelected(next);
    try {
      await api.saveSelection(clientId, caseId, [...next]);
    } catch (err) { setError(`Could not save selection — ${err.message || err}`); }
  };

  const toggleFile = (id) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    persist(next);
  };

  const toggleGroup = (g) => {
    const next = new Set(selected);
    const allOn = g.ids.length > 0 && g.ids.every((id) => next.has(id));
    g.ids.forEach((id) => (allOn ? next.delete(id) : next.add(id)));
    persist(next);
  };

  const toggleCollapse = (name) => {
    const next = new Set(collapsed);
    if (next.has(name)) next.delete(name); else next.add(name);
    setCollapsed(next);
  };

  // ---- preview -----------------------------------------------------------
  // Shows the RENDERED file — what the model is handed, not the original. Two
  // same-named files out of one zip are guaranteed to differ (identical ones
  // are collapsed to a single row by content hash), so the only open question
  // is which is which, and only opening one answers it.
  const openPreview = (it) => {
    setPreview(it);
    setGrid(null);
    setGridTab(0);
    setGridError("");
    // A spreadsheet row has no PDF to show — fetch its grid instead. Fetched
    // fresh each open rather than cached: cheap (it is the file prepare
    // already wrote, not a re-conversion), and it means a re-prepared case
    // can never show a stale table under an unchanged-looking row.
    if (it.kind === "sheet") {
      setGridLoading(true);
      api.previewGrid(clientId, caseId, it.id)
        .then(setGrid)
        .catch((e) => setGridError(e.message || "Could not load the spreadsheet preview."))
        .finally(() => setGridLoading(false));
    }
  };

  // ---- run ---------------------------------------------------------------
  const [stream, setStream] = useState(null);
  const [stopping, setStopping] = useState(false);
  const runIdRef = useRef(null);

  /* CLOSING THE EventSource IS NOT ENOUGH. It stops the browser listening; the
     model carries on and the tokens are still billed. Extraction averages 106
     seconds on real cases, so this is worth a real request. */
  const stopRun = async () => {
    if (!runIdRef.current) return;
    setStopping(true);
    try { await api.cancelRun(runIdRef.current); }
    catch { /* already finished — the stream will end on its own */ }
  };

  const run = () => {
    setConfirming(false);
    setRunning(true); setError("");
    setStream({ stage: "starting", message: "Starting…", text: "", thinkSince: null });

    // Named before it starts, so Stop has something to point at.
    const rid = api.newRunId();
    runIdRef.current = rid;
    // NO MODEL OR EFFORT IN THE URL. The server ignores both now — they are
    // assigned per task on the control panel — and sending them would only
    // suggest to whoever reads the address bar that editing them does
    // something.
    const url = api.extractStreamUrl(clientId, caseId, rid, adding ? "add" : "fresh", message);
    const es = new EventSource(url);

    es.onmessage = (e) => {
      let ev;
      try { ev = JSON.parse(e.data); } catch { return; }
      if (ev.type === "cancelled") {
        // Stopped on purpose. Not an error banner — nothing went wrong, and
        // colouring a deliberate act red teaches people to distrust red.
        es.close();
        setRunning(false); setStopping(false);
        setStream((s0) => ({ ...(s0 || {}), stage: "cancelled",
                             message: "Stopped. Nothing was saved — run it again when ready." }));
        return;
      }
      if (ev.type === "status") {
        setStream((s) => ({ ...s, stage: ev.stage, message: ev.message }));
      } else if (ev.type === "delta") {
        setStream((s) => ({ ...s, stage: "reading", text: (s?.text || "") + ev.text }));
      } else if (ev.type === "reasoning") {
        // A SIGNAL, NO TEXT (0.7.22). The server says THAT the model is reasoning,
        // never what; the screen shows "Orin is reasoning" from the first signal,
        // which is the proof the request reached the model and it is working.
        const t = Date.now();
        setStream((s) => ({ ...s, thinkSince: s?.thinkSince || t, thinkAt: t }));
      } else if (ev.type === "error") {
        setError(ev.error);
        setStream((s) => ({ ...s, stage: "error", message: ev.error, done: true }));
        es.close(); setRunning(false);
      } else if (ev.type === "complete") {
        setStream((s) => ({
          ...s, stage: ev.ok ? "done" : "failed", done: true, ok: ev.ok,
          tokens_in: ev.tokens_in, tokens_out: ev.tokens_out,
          message: ev.ok ? (adding ? "The documents are added to the picture." : "Draft client picture ready.")
                         : (ev.error || "Failed."),
        }));
        es.close(); setRunning(false);
        // Kept when the run failed, so the note is not lost with the attempt.
        if (ev.ok) setMessage("");
        load(); // pull the saved extraction result
      }
    };
    es.onerror = () => {
      setError("Stream connection lost.");
      es.close(); setRunning(false);
      setStream((s) => (s ? { ...s, stage: "error", done: true } : null));
    };
  };

  // Removes an uploaded file and ONLY the documents prepared from it. The rest
  // stay as they are — nothing is converted again.
  const removeFile = async (filename) => {
    if (!confirm(`Remove “${filename}” and the documents prepared from it?\n\nYour original file isn't touched — only ParaIQ's copy is removed.`)) return;
    setError(""); setNotice("");
    try {
      await api.deleteUpload(clientId, caseId, filename);
      const u = await api.listUploads(clientId, caseId);
      setUploads(u.files);
      const m = await api.getPrepared(clientId, caseId);
      if (m && m.source_count) { setManifest(m); setSelected(new Set(m.selected || [])); }
      else { setManifest(null); setSelected(new Set()); }
    } catch (err) { setError(String(err.message || err)); }
  };

  // Removes ONE prepared document from the app. Taken out of ParaIQ's stored
  // copy as well, so it cannot come back — removing means removing.
  const removeDoc = async (it) => {
    if (!confirm(`Remove “${it.source}” from this case?\n\nYour original file isn't touched — only ParaIQ's copy is removed. It will not be read in future extractions.`)) return;
    setError(""); setNotice("");
    try {
      const out = await api.deletePrepared(clientId, caseId, it.id);
      if (out.manifest?.items?.length) {
        setManifest(out.manifest);
        setSelected(new Set(out.manifest.selected || []));
      } else {
        setManifest(null); setSelected(new Set());
      }
      const u = await api.listUploads(clientId, caseId);
      setUploads(u.files);
      setNotice(`Removed ${out.removed}.` + (out.source_removed ? ""
        : " The stored upload could not be edited, so it may return if you redo all conversions."));
    } catch (err) { setError(String(err.message || err)); }
  };

  const clearAll = async () => {
    if (!confirm("Remove all uploaded files and prepared documents from this case?\n\nYour originals aren't touched — only ParaIQ's copies are removed.")) return;
    setError("");
    try {
      await api.clearUploads(clientId, caseId);
      setManifest(null);
      setSelected(new Set());
      setUploads([]);
    } catch (err) { setError(String(err.message || err)); }
  };

  const outcomeClass = (o) =>
    o?.startsWith("skipped") ? "mani-skip" : o?.includes("PDF") ? "mani-pdf" :
    o?.includes("Markdown") ? "mani-md" : "mani-pass";

  const tally = sendable.reduce((acc, it) => {
    const k = KIND_LABEL[it.kind] || it.kind || "file";
    acc[k] = (acc[k] || 0) + 1;
    return acc;
  }, {});

  // ---- adding to a picture that already exists ------------------------------
  // A picture exists once any extraction has produced one. Which documents have
  // already been read is taken from the runs themselves (by the same ids the
  // list uses), so the list can say so row by row.
  const hasPicture = runs.some((r) => r.ok);
  const readWhen = useMemo(() => {
    const m = new Map();                       // document id → when it was last read
    for (const r of runs) {
      if (!r.ok) continue;
      for (const id of r.read_ids || []) {
        if (!m.has(id) || (r.at || "") > m.get(id)) m.set(id, r.at);
      }
    }
    return m;
  }, [runs]);
  const newIds = allIds.filter((id) => !readWhen.has(id));
  const selectedRead = [...selected].filter((id) => readWhen.has(id));
  const selectedNew = [...selected].filter((id) => !readWhen.has(id));
  // The suggestion, never the decision: with a picture and unread documents the
  // likely wish is to add them; otherwise a fresh picture. The person can switch.
  const suggested = hasPicture && newIds.length > 0 ? "add" : "fresh";
  // A case made from an earlier one only ever adds to the copied picture.
  const effectiveMode = linked ? "add" : !hasPicture ? "fresh" : (mode || suggested);
  const adding = effectiveMode === "add";
  const onlyNew = () => persist(new Set(newIds));

  const canRun = !running && !!manifest &&
    (selectable ? selected.size > 0 : manifest.rendered_count > 0);

  return (
    <>
      <div className="crumb">
        <Link to={`/clients/${clientId}/cases/${caseId}`}>← Case pipeline</Link>
      </div>

      <div className="page-head" style={{ margin: "0 0 20px" }}>
        <div>
          <h2 className="page-title">Extraction</h2>
          <p className="page-sub">Upload the client's documents, choose which of them to send, then read them with a model.</p>
        </div>
      </div>

      {error && <div className="ext-error">{error}</div>}
      {notice && (
        <div className="ext-notice">
          <span>{notice}</span>
          <button className="ext-notice-x" onClick={() => setNotice("")} aria-label="Dismiss">✕</button>
        </div>
      )}

      <div className="ext-grid">
        {/* upload + manifest */}
        <div className="card ext-panel">
          <h3>1 · Documents</h3>
          <div className="ext-drop" onClick={() => fileRef.current.click()}>
            <input ref={fileRef} type="file" multiple hidden onChange={onFiles}
              accept=".pdf,.png,.jpg,.jpeg,.webp,.doc,.docx,.xls,.xlsx,.csv,.txt,.md,.zip" />
            <div className="ext-drop-icon">⬆</div>
            <div><strong>Click to upload</strong> — files or a .zip</div>
            <div className="muted" style={{ fontSize: 12 }}>PDF, images, Word, Excel, CSV, or a zip (nested zips ok)</div>
          </div>

          {uploads.length > 0 && (
            <div className="ext-uploadrow">
              <span className="muted" style={{ fontSize: 13 }}>Uploaded:</span>
              {uploads.map((f) => (
                <span key={f} className="ext-chip">
                  {f}
                  <button className="ext-chip-x" title="Remove" onClick={() => removeFile(f)}>✕</button>
                </span>
              ))}
              <button className="btn btn-sm" onClick={() => prepare("add")} disabled={preparing || !!uploadProg}>
                {preparing ? "Preparing…" : failedCount ? `Retry ${failedCount} failed` : "Prepare new documents"}
              </button>
              <button className="btn btn-sm" onClick={redoAll} disabled={preparing || !!uploadProg}
                title="Convert every document again — only if conversions look wrong">Redo all conversions</button>
              <button className="btn btn-danger btn-sm" onClick={clearAll} disabled={preparing || !!uploadProg}>Clear all</button>
            </div>
          )}

          {uploadProg && (
            <div className="prep">
              <div className="prep-head">
                <strong>Uploading — {uploadProg.done} of {uploadProg.total}</strong>
                <div className="spacer" />
                <span className="muted prep-current">{uploadProg.current}</span>
                <button className="btn btn-sm" onClick={stopUpload}>Cancel</button>
              </div>
              <div className="prep-bar">
                <div className="prep-fill" style={{ width: `${Math.round((uploadProg.done / uploadProg.total) * 100)}%` }} />
              </div>
            </div>
          )}

          {/* live conversion progress: the queue draining, one file at a time */}
          {progress && (
            <div className="prep">
              <div className="prep-head">
                <strong>
                  Preparing — {progress.done} of {progress.total || "…"}
                </strong>
                {progress.kept > 0 && (
                  <span className="muted" style={{ fontSize: 12 }}>
                    {progress.kept} already prepared, carried over
                  </span>
                )}
                <div className="spacer" />
                {progress.current && (
                  <span className="muted prep-current">{progress.current}</span>
                )}
                <button className="btn btn-sm" onClick={stopPrepare} disabled={cancellingPrep}
                  title="Stops after the document being converted. Everything already prepared is kept.">
                  {cancellingPrep ? "Stopping…" : "Cancel"}
                </button>
              </div>
              <div className="prep-bar">
                <div className="prep-fill" style={{
                  width: progress.total
                    ? `${Math.round((progress.done / progress.total) * 100)}%`
                    : "0%",
                }} />
              </div>
              {progress.rows.length > 0 && (
                <div className="prep-rows">
                  {progress.rows.slice().reverse().map((r, i) => (
                    <div key={i} className={"prep-row" + (r.ok ? "" : " prep-row-bad")}>
                      <span className="prep-tick">{r.ok ? "✓" : "✕"}</span>
                      <span className="prep-name">{r.source}</span>
                      <span className="muted prep-out">
                        {r.ok ? (r.check?.pages ? `${r.check.pages} page${r.check.pages > 1 ? "s" : ""}` : r.outcome)
                              : (r.error || r.outcome)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* the render manifest — what the zip held, what each became, and
              which of them this run will actually send */}
          {manifest && (
            <div className="mani">
              <div className="mani-summary">
                {manifest.archive_count > 0 && <span className="mani-stat"><strong>{manifest.archive_count}</strong> archive{manifest.archive_count > 1 ? "s" : ""} expanded</span>}
                <span className="mani-stat"><strong>{manifest.source_count}</strong> file{manifest.source_count !== 1 ? "s" : ""} found</span>
                <span className="mani-stat"><strong>{manifest.rendered_count}</strong> prepared for reading</span>
              </div>
              {manifest.last_prepare && (
                <div className="mani-last muted">
                  Last prepared {stamp(manifest.last_prepare.at)}
                  {manifest.last_prepare.mode === "redo"
                    ? " — every document converted again"
                    : ` — ${manifest.last_prepare.converted} new or changed, ${manifest.last_prepare.kept} carried over`}
                  {manifest.last_prepare.cancelled && " · stopped before the end"}
                </div>
              )}

              {selectable ? (
                <div className="sel-bar">
                  <span className={`sel-count ${selected.size ? "" : "sel-count-none"}`}>
                    <strong>{selected.size}</strong> of {allIds.length} selected to send
                  </span>
                  <div className="spacer" />
                  <button className="btn btn-sm" onClick={() => persist(new Set(allIds))}
                    disabled={selected.size === allIds.length}>Select all</button>
                  <button className="btn btn-sm" onClick={() => persist(new Set())}
                    disabled={selected.size === 0}>Select none</button>
                </div>
              ) : (
                <div className="sel-legacy">
                  This case was prepared before document selection existed, so extraction will
                  send every prepared document. Redo all conversions to choose individually.
                </div>
              )}

              {groups.map((g) => {
                const on = g.ids.filter((id) => selected.has(id)).length;
                const isOpen = !collapsed.has(g.name);
                return (
                  <div key={g.name} className="sel-group">
                    <div className="sel-group-head">
                      {selectable && (
                        <TriCheckbox
                          checked={g.ids.length > 0 && on === g.ids.length}
                          indeterminate={on > 0 && on < g.ids.length}
                          disabled={g.ids.length === 0}
                          onChange={() => toggleGroup(g)}
                        />
                      )}
                      <button className="sel-caret" onClick={() => toggleCollapse(g.name)}
                        aria-label={isOpen ? "Collapse" : "Expand"}>
                        {isOpen ? "▾" : "▸"}
                      </button>
                      <span className="sel-group-name">{g.name}</span>
                      <span className="muted sel-group-count">
                        {selectable ? `${on}/${g.ids.length} selected`
                          : `${g.ids.length} file${g.ids.length !== 1 ? "s" : ""}`}
                      </span>
                    </div>

                    {isOpen && (
                      <table className="mani-table sel-table">
                        <tbody>
                          {g.items.map((it, i) => (
                            <tr key={it.id || i} className={it.ok ? "" : "sel-row-off"}>
                              {selectable && (
                                <td className="sel-cell">
                                  <input type="checkbox"
                                    checked={!!(it.id && selected.has(it.id))}
                                    disabled={!it.ok || !it.id}
                                    onChange={() => toggleFile(it.id)} />
                                </td>
                              )}
                              <td>
                                {it.source}
                                {/* Read before, or new since the last run — so a
                                    second batch of documents is obvious at a glance. */}
                                {hasPicture && it.ok && it.id && (
                                  readWhen.has(it.id)
                                    ? <span className="doc-badge read" title={`Read ${stamp(readWhen.get(it.id))}`}>Read {whenShort(readWhen.get(it.id))}</span>
                                    : <span className="doc-badge new">New</span>
                                )}
                                {it.rel_path && it.rel_path !== it.source && (
                                  <div className="sel-path">{it.rel_path}</div>
                                )}
                                <div className="sel-when">
                                  {it.uploaded_at || it.prepared_at ? (
                                    <span title={[it.uploaded_at && `Uploaded ${stamp(it.uploaded_at)}`,
                                                  it.prepared_at && `Prepared ${stamp(it.prepared_at)}`].filter(Boolean).join(" · ")}>
                                      {it.uploaded_at && <>Uploaded {whenShort(it.uploaded_at)}</>}
                                      {it.uploaded_at && it.prepared_at && " · "}
                                      {/* same day as the upload: the time is enough */}
                                      {it.prepared_at && <>Prepared {it.uploaded_at && dayKey(it.uploaded_at) === dayKey(it.prepared_at)
                                        ? timeOf(it.prepared_at) : whenShort(it.prepared_at)}</>}
                                    </span>
                                  ) : "Date not recorded"}
                                  {it.replaced && (
                                    <span className="doc-badge replaced"
                                      title="A file with this name was uploaded again; the earlier copy was replaced">
                                      Replaced the copy from {whenShort(it.replaced.uploaded_at || it.replaced.prepared_at)}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td>
                                <span className={`mani-outcome ${outcomeClass(it.outcome)}`}>{it.outcome}</span>
                                {/* The conversion check, in the row. "Converted"
                                    on its own is not an answer to "did it convert
                                    properly" — a PDF that opens and is missing a
                                    column looks identical to one that isn't. */}
                                {it.check?.pages > 0 && (
                                  <span className="mani-check muted">
                                    {" · "}{it.check.pages}p
                                    {it.check.images > 0 && ` · ${it.check.images} img`}
                                    {typeof it.check.text_retained === "number" &&
                                      ` · ${Math.round(it.check.text_retained * 100)}% text`}
                                  </span>
                                )}
                                {it.error && <span className="mani-error"> · {it.error}</span>}
                                {it.note && <span className="mani-note"> · {it.note}</span>}
                              </td>
                              <td className="sel-preview-cell">
                                {it.ok && it.id && (
                                  <button className="sel-preview" onClick={() => openPreview(it)}
                                    title="See what the model will be sent">Preview</button>
                                )}
                              </td>
                              <td className="sel-remove-cell">
                                {it.id && (
                                  <button className="doc-x" onClick={() => removeDoc(it)} disabled={preparing || !!uploadProg}
                                    title="Remove from this case — your original file is not touched"
                                    aria-label={`Remove ${it.source}`}>✕</button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                );
              })}

              {manifest.notes?.length > 0 && (
                <div className="ext-notes">{manifest.notes.map((n, i) => <div key={i}>⚠ {n}</div>)}</div>
              )}
            </div>
          )}
        </div>

        {/* model + run */}
        <div className="card ext-panel">
          <h3>2 · Read</h3>
          {/* No model choice here any more — see Review.jsx. The note that
              used to explain vision-capable filtering went with it: the
              supplier assigns a model that can read documents, and a firm has
              nothing to get wrong. */}
          {/* WHEN A PICTURE ALREADY EXISTS the person chooses how this run relates
              to it. Nothing is ever replaced silently: either the new documents
              are folded into what is there, or a new picture is started and the
              earlier one stays in the history. */}
          {hasPicture && (
            <div className="mode-box">
              <h4>This case already has a picture</h4>
              <label className={"mode-opt" + (adding ? " on" : "")}>
                <input type="radio" name="mode" checked={adding} onChange={() => setMode("add")} />
                <div>
                  <strong>Add to the existing picture</strong>
                  <span>Read only the selected documents and fold what they say into the picture you already have. Anything you have checked, answered or settled stays as you left it.</span>
                </div>
              </label>
              {!linked && <label className={"mode-opt" + (!adding ? " on" : "")}>
                <input type="radio" name="mode" checked={!adding} onChange={() => setMode("fresh")} />
                <div>
                  <strong>Start a fresh picture</strong>
                  <span>Read the selected documents as a new picture from scratch. The earlier picture stays in the history.</span>
                </div>
              </label>}
              {adding && selectedRead.length > 0 && (
                <p className="mode-hint warn">
                  {selectedRead.length === 1
                    ? "1 of the selected documents was read before. It will be read again, which costs more, but nothing will be duplicated."
                    : `${selectedRead.length} of the selected documents were read before. They will be read again, which costs more, but nothing will be duplicated.`}
                  {newIds.length > 0 && (
                    <> <button className="mr-toggle" onClick={onlyNew}>Select only the {newIds.length} new one{newIds.length === 1 ? "" : "s"}</button></>
                  )}
                </p>
              )}
              {adding && selectedRead.length === 0 && selectedNew.length > 0 && (
                <p className="mode-hint">{selectedNew.length} new document{selectedNew.length === 1 ? "" : "s"} will be added.</p>
              )}
              {!adding && selectedNew.length > 0 && selectedRead.length === 0 && (
                <p className="mode-hint warn">
                  Only new documents are selected. A fresh picture will be built from these alone —
                  choose “Add to the existing picture” to keep what is already there.
                </p>
              )}
              {adding && newIds.length === 0 && (
                <p className="mode-hint">Every uploaded document has already been read. Upload the new ones first.</p>
              )}
            </div>
          )}

          <RunMessage kind="extraction" value={message} onChange={setMessage} disabled={running} />

          <button className="btn btn-primary" style={{ marginTop: 16, width: "100%" }}
            disabled={!canRun} onClick={() => setConfirming(true)}>
            {running ? (adding ? "Adding documents…" : "Reading documents…")
              : selectable && selected.size
                ? (adding
                    ? `Review & add ${selected.size} document${selected.size !== 1 ? "s" : ""}`
                    : `Review & send ${selected.size} document${selected.size !== 1 ? "s" : ""}`)
                : "Run extraction"}
          </button>
          {!manifest && (
            <p className="muted" style={{ fontSize: 12, marginTop: 8 }}>Upload and prepare at least one readable document first.</p>
          )}
          {manifest && selectable && selected.size === 0 && (
            <p className="muted" style={{ fontSize: 12, marginTop: 8 }}>
              Nothing is selected yet — tick the documents this run should read.
            </p>
          )}
        </div>
      </div>

      {/* preview: the rendered document, exactly as the model receives it */}
      {preview && (
        <div className="pv-backdrop" onClick={() => setPreview(null)}>
          <div className="pv" onClick={(e) => e.stopPropagation()}>
            <div className="pv-head">
              <div>
                <div className="pv-title">{preview.rendered || preview.source}</div>
                <div className="pv-sub">
                  {preview.rel_path}
                  {preview.rel_path !== preview.source && <> · from {preview.group}</>}
                </div>
              </div>
              <div className="spacer" />
              <a className="btn btn-sm" target="_blank" rel="noreferrer"
                href={api.previewUrl(clientId, caseId, preview.id)}>Open in new tab</a>
              <button className="btn btn-sm" onClick={() => setPreview(null)}>Close</button>
            </div>

            <div className="pv-body">
              {preview.kind === "sheet" ? (
                /* A spreadsheet has no PDF — this table IS the rendered
                   file, not a re-render of it: every cell shown here comes
                   from the same grid, built in the same pass, as the
                   Markdown text the model reads (see sheet_grid.py). */
                <div className="pv-sheet">
                  {gridLoading && <p className="muted pv-sheet-msg">Loading…</p>}
                  {gridError && <p className="mani-error pv-sheet-msg">{gridError}</p>}
                  {grid && (
                    <>
                      <div className="pv-sheet-tabs">
                        {grid.sheets.map((s, i) => (
                          <button key={s.name} type="button"
                            className={`pv-sheet-tab ${i === gridTab ? "active" : ""}`}
                            onClick={() => setGridTab(i)}>
                            {s.name}
                          </button>
                        ))}
                      </div>
                      <div className="pv-sheet-scroll">
                        <table className="pv-sheet-table">
                          <thead>
                            <tr>
                              <th />
                              {grid.sheets[gridTab].col_letters.map((l) => <th key={l}>{l}</th>)}
                            </tr>
                          </thead>
                          <tbody>
                            {grid.sheets[gridTab].rows.map((r) => (
                              <tr key={r.row}>
                                <th>{r.row}</th>
                                {r.cells.map((c, i) => <td key={i}>{c}</td>)}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <p className="pv-sheet-legend muted">{grid.legend}</p>
                    </>
                  )}
                </div>
              ) : (
                /* Every other kind is a PDF. What is shown here is
                   byte-for-byte the file that goes to the model — not a
                   re-render of it, and not the original. */
                <iframe className="pv-frame" title="preview"
                  src={api.previewUrl(clientId, caseId, preview.id)} />
              )}
            </div>

            <div className="pv-foot">
              <span className="muted">
                {preview.kind === "sheet"
                  ? "This table is exactly what the model will read, cell for cell."
                  : "This is the rendered file the model will read."}
              </span>
              <div className="spacer" />
              {selectable && (
                <button className={`btn btn-sm ${selected.has(preview.id) ? "" : "btn-primary"}`}
                  onClick={() => toggleFile(preview.id)}>
                  {selected.has(preview.id) ? "Remove from send list" : "Add to send list"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* confirm exactly what is about to be sent */}
      {confirming && (
        <Modal title={adding ? "Add these documents?" : "Send these documents?"} onClose={() => setConfirming(false)}>
          {adding && (
            <p className="muted" style={{ fontSize: 13, marginTop: -8 }}>
              They will be read together with the picture you already have, and one
              complete picture comes back. Your earlier work in it is kept.
            </p>
          )}
          <p className="muted" style={{ fontSize: 13, marginTop: adding ? 0 : -8 }}>
            {sendable.length} document{sendable.length !== 1 ? "s" : ""} will be read
            {Object.keys(tally).length > 0 && (
              <> — {Object.entries(tally).map(([k, n]) => `${n} ${k}`).join(", ")}</>
            )}.
          </p>
          <div className="confirm-list">
            {groups.map((g) => {
              const rows = g.items.filter(
                (it) => it.ok && (selectable ? selected.has(it.id) : true));
              if (!rows.length) return null;
              return (
                <div key={g.name} className="confirm-group">
                  <div className="confirm-group-name">{g.name}</div>
                  {rows.map((it, i) => (
                    <div key={it.id || i} className="confirm-row">
                      <span className="confirm-file">{it.source}</span>
                      <span className="muted">{it.outcome}</span>
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
          {message.trim() && (
            <div className="rh-msg">
              <span className="rh-msg-label">Your message, sent with this run</span>
              {message.trim()}
            </div>
          )}
          {selectable && allIds.length > selected.size && (
            <p className="confirm-excluded">
              {allIds.length - selected.size} prepared document
              {allIds.length - selected.size !== 1 ? "s" : ""} will not be sent.
            </p>
          )}
          <div className="confirm-actions">
            <button className="btn" onClick={() => setConfirming(false)}>Cancel</button>
            <button className="btn btn-primary" onClick={run} disabled={sendable.length === 0}>
              {adding ? "Add to the picture" : "Send to model"}
            </button>
          </div>
        </Modal>
      )}

      {/* live streaming view of the extraction */}
      {stream && (
        <div className="card stream-panel">
          <div className="stream-head">
            <div className="stream-stages">
              {["preparing", "reading", "parsing", "done"].map((st) => {
                const order = ["starting", "preparing", "reading", "parsing", "done"];
                const cur = order.indexOf(stream.stage === "failed" || stream.stage === "error" ? "reading" : stream.stage);
                const idx = order.indexOf(st);
                const state = stream.stage === "error" || stream.stage === "failed"
                  ? (idx <= cur ? "err" : "idle")
                  : (idx < cur || stream.done ? "done" : idx === cur ? "active" : "idle");
                const labels = { preparing: "Prepare", reading: "Read", parsing: "Parse", done: "Done" };
                return (
                  <div key={st} className={`stream-stage stream-${state}`}>
                    <span className="stream-dot" />{labels[st]}
                  </div>
                );
              })}
            </div>
            <div className="spacer" />
            {running && <span className="stream-spinner" />}
            {running && (
              <button className="btn btn-sm stream-stop" onClick={stopRun}
                      disabled={stopping}>
                {stopping ? "Stopping…" : "■ Stop"}
              </button>
            )}
          </div>

          <div className="stream-msg">{stream.message}</div>

          {/* NOTHING HAS ARRIVED YET, WHICH IS THE LONGEST PART. A dozen
              documents can take minutes before the first token, and an empty
              panel during that is what makes people click again or refresh and
              lose the run. Reasoning does NOT end the wait — it is the model
              thinking, not the model answering, so the message stays up until
              the first real output token. */}
          {running && !stream.text && !stream.thinkSince && <Working />}

          {/* The model's reasoning is never shown — only that it is happening. */}
          {running && stream.thinkSince && !stream.text && (
            <ReasoningPulse since={stream.thinkSince} lastAt={stream.thinkAt} />
          )}

          {stream.text && (
            <pre className="stream-output">
              {stream.text.slice(-4000)}
              {running && <span className="stream-caret">▊</span>}
            </pre>
          )}

          {stream.done && stream.ok && (
            <div className="stream-footer">
              <span className="badge badge-green">✓ {stream.message}</span>
              <span className="muted" style={{ fontSize: 13 }}>
                in {stream.tokens_in?.toLocaleString?.() ?? stream.tokens_in} · out {stream.tokens_out?.toLocaleString?.() ?? stream.tokens_out} tokens
              </span>
              <div className="spacer" />
              <button className="btn btn-primary btn-sm"
                onClick={() => nav(`/clients/${clientId}/cases/${caseId}/review`)}>
                Continue to initial review →
              </button>
            </div>
          )}
        </div>
      )}

      {/* extraction result */}
      {result && (
        <div className="card ext-result">
          <div className="ext-result-head">
            <h3>
              Extraction result
              {result.saved_at && <small className="muted ext-when"> · {stamp(result.saved_at)}</small>}
            </h3>
            {result.mode === "add" && <span className="badge badge-blue">Added documents</span>}
            <span className={`badge badge-${result.ok ? "green" : result.error === "cancelled" ? "gray" : "amber"}`}>
              {result.ok ? "Draft CCM ready" : result.error === "cancelled" ? "Stopped" : "Failed"}
            </span>
          </div>
          {/* NO MODEL NAME. A firm buys an outcome, not a router.
              Every other surface already knows this — the usage page dropped a
              whole "by model" tab over it, the chat header shows Orin and
              nothing else, and the pickers were removed from here and from
              Review. This card printed openrouter:openai/gpt-5.6-luna-pro in
              bold: which service is behind the product, what it costs to run,
              and that it could be bought directly. The token counts stay,
              because those are the firm's own usage and their own bill. */}
          <div className="ext-tokens">
            <div className="ext-token"><span className="muted">Read by</span><strong>Orin</strong></div>
            <div className="ext-token"><span className="muted">In tokens</span><strong>{result.tokens_in?.toLocaleString?.() ?? result.tokens_in}</strong></div>
            <div className="ext-token"><span className="muted">Out tokens</span><strong>{result.tokens_out?.toLocaleString?.() ?? result.tokens_out}</strong></div>
            <div className="ext-token"><span className="muted">Files read</span><strong>{result.files_read?.length || 0}</strong></div>
          </div>
          {/* WHAT THE MODEL WROTE THAT BREAKS ITS OWN RULES. Never edited or
              hidden — the picture is stored as returned — only named, so the
              paraplanner knows which rows to look at before relying on them. */}
          {result.ok && result.mode === "add" && <MergeReport report={result.merge_report} />}
          {result.ok && <ValueChecks checks={result.output_checks} />}
          {result.ok ? (
            <button className="btn btn-primary" style={{ marginTop: 16 }}
              onClick={() => nav(`/clients/${clientId}/cases/${caseId}/review`)}>
              Continue to initial review →
            </button>
          ) : result.error === "cancelled" ? (
            // Stopped on purpose, same wording as the live view above. There is
            // no model output to show — nothing ran long enough to be worth it.
            <p className="muted" style={{ marginTop: 16 }}>
              Stopped before finishing. Nothing was saved — run it again when ready.
            </p>
          ) : (
            <div className="ext-raw">
              <div className="muted" style={{ fontSize: 12, marginBottom: 6 }}>Model output (for debugging):</div>
              <pre>{result.raw_text || result.error}</pre>
            </div>
          )}
        </div>
      )}

      {/* every extraction this case has had */}
      <RunHistory kind="extraction" runs={runs} clientId={clientId} caseId={caseId} />
    </>
  );
}
