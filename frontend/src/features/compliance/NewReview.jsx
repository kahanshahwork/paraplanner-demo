import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { FileText, FolderOpen, ListChecks, Paperclip, Upload, X } from "lucide-react";
import { api } from "../../api/client";
import { useCrumbs } from "../../components/crumbs";
import BackLink from "../../components/BackLink";
import { PageHead } from "../../components/ui";
import SidePanel, { Tile } from "../draft/SidePanel";
import "../draft/draft.css";
import "./compliance.css";

const DOC_TYPES = ".docx,.pdf";
const FILE_TYPES = ".docx,.pdf,.xlsx,.txt,.md,.csv";
const typed = (f, list) => list.split(",").some((x) => f.name.toLowerCase().endsWith(x));

/** Choose or drop files. `multiple` keeps what is already there. */
function Drop({ title, hint, accept, multiple, onFiles }) {
  const [over, setOver] = useState(false);
  const input = useRef(null);
  return (
    <>
      <button type="button" className={"cr-drop" + (over ? " on" : "")} onClick={() => input.current.click()}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); onFiles([...e.dataTransfer.files]); }}>
        <Upload size={18} aria-hidden="true" /><span><strong>{title}</strong><span>{hint}</span></span>
      </button>
      <input ref={input} type="file" hidden accept={accept} multiple={multiple} onChange={(e) => { onFiles([...e.target.files]); e.target.value = ""; }} />
    </>
  );
}

const FileLine = ({ name, onRemove }) => (
  <div className="cr-file"><FileText size={17} aria-hidden="true" /><span>{name}</span>
    <button type="button" className="icon-btn" aria-label={`Remove ${name}`} onClick={onRemove}><X size={16} aria-hidden="true" /></button></div>
);

function Choice({ label, value, onChange, options }) {
  return (
    <div className="cr-choice">
      <span className="label" id={`q-${label.length}`}>{label}</span>
      <div className="seg" role="group" aria-labelledby={`q-${label.length}`}>
        {options.map(([id, text]) => <button key={id} type="button" aria-pressed={value === id} onClick={() => onChange(id)}>{text}</button>)}
      </div>
    </div>
  );
}

/** One document, the file it rests on, and two questions only the person can answer.
 *  Two ways in: work already in the app (with more uploads if wanted), or uploads only,
 *  where the client and a case are made here and the documents are read in that case. */
export default function NewReview() {
  const [params, setParams] = useSearchParams();
  const client = params.get("client") || "", kase = params.get("case") || "";
  const [from, setFrom] = useState("app");              // "app" or "uploads"
  const [newName, setNewName] = useState("");
  const made = useRef(null);                            // kept so a second try does not add the client twice
  const nav = useNavigate();
  const [clients, setClients] = useState([]);
  // A client belongs to the adviser the work is for, so a new one needs theirs.
  const [advisors, setAdvisors] = useState([]);
  const [advisor, setAdvisor] = useState("");
  const [cases, setCases] = useState([]);
  const [held, setHeld] = useState(null);             // what the case already has
  const [picked, setPicked] = useState([]);
  const [usePicture, setUsePicture] = useState(true);
  const [doc, setDoc] = useState(null);
  const [files, setFiles] = useState([]);
  const [mode, setMode] = useState("");
  const [supplied, setSupplied] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [panel, setPanel] = useState("");
  useCrumbs([{ to: "/compliance", label: "Compliance" }]);

  useEffect(() => { api.listClients().then(setClients).catch((e) => setError(String(e.message || e))); }, []);
  useEffect(() => { api.listAdvisors().then(setAdvisors).catch(() => {}); }, []);
  useEffect(() => { setCases([]); if (client) api.listCases(client).then(setCases).catch(() => {}); }, [client]);
  useEffect(() => {
    let live = true;                                   // a slow answer for the last case must not land on this one
    setHeld(null); setPicked([]);
    if (client && kase) api.complianceMaterial(client, kase).then((m) => { if (live) { setHeld(m); setPicked(m.documents.map((d) => d.id)); } }).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [client, kase]);

  const take = (list, types, then) => {
    const good = list.filter((f) => typed(f, types));
    const wrong = list.find((f) => !typed(f, types));
    setError(wrong ? `“${wrong.name}” cannot be read here. Use ${types === DOC_TYPES ? "Word (.docx) or PDF" : "Word (.docx), PDF, Excel (.xlsx) or text"}.` : "");
    if (good.length) then(good);
  };
  const uploads = from === "uploads";
  const missing = uploads && !newName.trim() ? "Type the client's name." : uploads && !advisor ? "Choose the adviser." : !uploads && (!client || !kase) ? "Choose the client and the advice." : !doc ? "Add the document to check."
    : !mode ? "Say whether the advice has been given." : uploads && !supplied ? "Say whether this is the whole file." : "";

  const start = async () => {
    setBusy(true); setError("");
    try {
      if (uploads) {
        const m = made.current || (made.current = { sent: new Set() });
        if (!m.client) m.client = (await api.createClient({ display_name: newName.trim(), advisor_id: advisor })).client_id;
        if (!m.kase) m.kase = (await api.createCase(m.client, { client_id: m.client, year: String(new Date().getFullYear()), name: "Compliance check", purpose: "compliance" })).case_id;
        // The client's documents only. The SoA being checked never feeds the client information.
        for (const f of files) if (!m.sent.has(f)) { await api.uploadOne(m.client, m.kase, f); m.sent.add(f); }
      }
      const target = uploads ? { client: made.current.client, kase: made.current.kase, caseDocuments: [], usePicture: true }
        : { client, kase, caseDocuments: picked, usePicture: usePicture && !!held?.picture_version };
      // Working from the app, nobody has to answer: unanswered is recorded as not stated.
      const { review_id } = await api.createComplianceReview({ ...target, document: doc, files, mode, supplied: supplied || "not_stated" });
      // If it cannot start, its own page says why and offers to try again. Uploaded
      // client documents are read and approved first, so those wait on that page.
      if (!(uploads && files.length)) await api.runComplianceReview(review_id).catch(() => {});
      nav(`/compliance/${review_id}`, { replace: true });
    } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };

  const moreFiles = (
    <>
      {files.map((x, i) => <FileLine key={i} name={x.name} onRemove={() => setFiles((l) => l.filter((_, n) => n !== i))} />)}
      <Drop title="Add documents" hint="Fact find, file notes, statements, product documents, fee consent" accept={FILE_TYPES} multiple onFiles={(l) => take(l, FILE_TYPES, (g) => setFiles((x) => [...x, ...g]))} />
    </>
  );
  const wholeFile = <Choice label="Is that everything on the client's file?" value={supplied} onChange={setSupplied} options={[["whole", "Yes, the whole file"], ["part", "No, part of it"], ["not_stated", "Not sure"]]} />;
  const holds = held && (held.documents.length > 0 || held.picture_version);
  const inCase = holds ? picked.length + (usePicture && held.picture_version ? 1 : 0) : 0;

  return (
    <div className="cr">
      <BackLink to="/compliance" label="Compliance" />
      <PageHead title="New review" sub="It takes several minutes. You can leave the page and come back." />

      <section>
        <Choice label="What should it be checked with?" value={from} onChange={setFrom}
                options={[["app", "Work in ParaIQ"], ["uploads", "Uploaded documents only"]]} />
      </section>

      <div className={uploads ? undefined : "sp-layout"}>
      <div>
      {uploads ? (
        <section>
          <h2>Who is the client?</h2>
          <div className="field">
            <label className="label" htmlFor="cr-name">Client name</label>
            <input id="cr-name" className="input" maxLength={200} value={newName} onChange={(e) => { setNewName(e.target.value); made.current = null; }} />
          </div>
          <div className="field">
            <label className="label" htmlFor="cr-adviser">Adviser</label>
            <select id="cr-adviser" className="input" value={advisor} onChange={(e) => { setAdvisor(e.target.value); made.current = null; }}>
              <option value="">Choose the adviser this is for</option>
              {advisors.map((a) => <option key={a.advisor_id} value={a.advisor_id}>{a.name || a.display_name}</option>)}
            </select>
          </div>
          <p className="field-hint">The client is added for you, so the report and documents are kept together.</p>
        </section>
      ) : (
      <section>
        <h2>Which advice is it?</h2>
        <div className="field-row">
          <div className="field">
            <label className="label" htmlFor="cr-client">Client</label>
            <select id="cr-client" className="input" value={client} onChange={(e) => setParams(e.target.value ? { client: e.target.value } : {}, { replace: true })}>
              <option value="">Choose a client</option>
              {clients.map((c) => <option key={c.client_id} value={c.client_id}>{c.display_name}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="label" htmlFor="cr-case">Case</label>
            <select id="cr-case" className="input" value={kase} disabled={!client} onChange={(e) => setParams({ client, case: e.target.value }, { replace: true })}>
              <option value="">Choose a case</option>
              {cases.map((c) => <option key={c.case_id} value={c.case_id}>{c.name}, {c.year}</option>)}
            </select>
          </div>
        </div>
        <p className="field-hint">Not in ParaIQ yet? Choose “Uploaded documents only” above.</p>
      </section>
      )}

      <section>
        <h2>The document to check</h2>
        {doc ? <FileLine name={doc.name} onRemove={() => setDoc(null)} />
          : <Drop title="Drop the SoA here, or click to choose" hint="Word or PDF" accept={DOC_TYPES} onFiles={(l) => take(l.slice(0, 1), DOC_TYPES, (g) => setDoc(g[0]))} />}
        <Choice label="Has the advice been given to the client?" value={mode} onChange={setMode} options={[["draft", "Not yet"], ["given", "Yes"]]} />
      </section>

      </div>
      {!uploads && (
        <aside className="sp-rail" aria-label="Add if you want to">
          <p>Add if you want to</p>
          {holds && <Tile icon={FolderOpen} title="Case files" summary={`${inCase} included`} onOpen={() => setPanel("case")} />}
          <Tile icon={Paperclip} title="More files" summary={files.length ? `${files.length} added` : ""} onOpen={() => setPanel("files")} />
          <Tile icon={ListChecks} title="Whole file?" summary={{ whole: "Yes", part: "Part of it", not_stated: "Not sure" }[supplied] || ""} onOpen={() => setPanel("whole")} />
        </aside>
      )}
      </div>
      {!uploads && (
        <>
          <SidePanel title="Case files" open={panel === "case"} onClose={() => setPanel("")}>
            <p className="field-hint">These go with the document. Untick any that should not.</p>
        {holds && (
          <fieldset className="cr-held">
            <legend>Already in this case</legend>
            {held.picture_version && (
              <label><input type="checkbox" checked={usePicture} onChange={(e) => setUsePicture(e.target.checked)} />Approved client information, version {held.picture_version}</label>
            )}
            {held.documents.map((d) => (
              <label key={d.id}><input type="checkbox" checked={picked.includes(d.id)}
                onChange={(e) => setPicked((p) => (e.target.checked ? [...p, d.id] : p.filter((x) => x !== d.id)))} />{d.name}</label>
            ))}
          </fieldset>
        )}
          </SidePanel>
          <SidePanel title="More files" open={panel === "files"} onClose={() => setPanel("")}>
            <p className="field-hint">Only if something is missing from the case.</p>
            {moreFiles}
          </SidePanel>
          <SidePanel title="Is this the whole file?" open={panel === "whole"} onClose={() => setPanel("")}>
            <p className="field-hint">What is not supplied is reported as not checked.</p>
            {wholeFile}
          </SidePanel>
        </>
      )}

      {uploads && (
        <section>
          <h2>The file it rests on</h2>
          <p className="field-hint cr-lead">Every figure and fact in the document is looked for here. What is not supplied is reported as not checked.</p>
          {moreFiles}
          {wholeFile}
        </section>
      )}

      {error && <p className="field-error" role="alert">{error}</p>}
      <div className="cr-go">
        <button type="button" className="btn btn-primary" disabled={!!missing || busy} onClick={start}>{busy ? "Reading the documents" : "Start the review"}</button>
        {missing && <span className="muted">{missing}</span>}
      </div>
    </div>
  );
}
