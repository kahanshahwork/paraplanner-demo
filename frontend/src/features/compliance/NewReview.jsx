import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { FileText, Upload, X } from "lucide-react";
import { api } from "../../api/client";
import { useCrumbs } from "../../components/crumbs";
import BackLink from "../../components/BackLink";
import { PageHead } from "../../components/ui";
import AskOrin, { OrinButton } from "../../components/AskOrin";
import OrinWork from "../../components/OrinWork";
import { KIND } from "../draft/drafting";
import { dateOf } from "../../lib/datetime";
import "../draft/draft.css";
import "./compliance.css";

const DOC_TYPES = ".docx,.pdf";
const FILE_TYPES = ".docx,.pdf,.xlsx,.xlsm,.xls,.xlsb,.ods,.txt,.md,.csv,.tsv";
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

/** Two ways in. Work done in the app: the SoA or RoA is taken from the case, with its approved
 *  client information and the answers already given, so nothing is uploaded or sent again and
 *  the only thing to add is instructions. Advice written elsewhere: the document and the file
 *  it rests on are uploaded, and the client is made here. */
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
  const [drafts, setDrafts] = useState(null);           // the SoAs and RoAs written in this case
  const [draftId, setDraftId] = useState("");
  const [instructions, setInstructions] = useState("");
  const [doc, setDoc] = useState(null);
  const [files, setFiles] = useState([]);
  const [mode, setMode] = useState("");
  const [supplied, setSupplied] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useCrumbs([{ to: "/compliance", label: "Compliance" }]);

  useEffect(() => { api.listClients().then(setClients).catch((e) => setError(String(e.message || e))); }, []);
  useEffect(() => { api.listAdvisors().then(setAdvisors).catch(() => {}); }, []);
  useEffect(() => { setCases([]); if (client) api.listCases(client).then(setCases).catch(() => {}); }, [client]);
  useEffect(() => {
    let live = true;                                   // a slow answer for the last case must not land on this one
    setDrafts(null); setDraftId("");
    if (client && kase) api.listDrafts({ client, case: kase }).then((r) => {
      if (!live) return;
      const written = (r.drafts || []).filter((d) => d.state === "done");
      setDrafts(written); setDraftId(written[0]?.draft_id || "");
    }).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [client, kase]);

  const take = (list, types, then) => {
    const good = list.filter((f) => typed(f, types));
    const wrong = list.find((f) => !typed(f, types));
    setError(wrong ? `“${wrong.name}” cannot be read here. Use ${types === DOC_TYPES ? "Word (.docx) or PDF" : "Word (.docx), PDF, Excel or text"}.` : "");
    if (good.length) then(good);
  };
  const uploads = from === "uploads";
  const missing = !uploads ? (!client || !kase ? "Choose the client and the case." : !draftId ? "This case has no SoA or RoA written here yet." : "")
    : !newName.trim() ? "Type the client's name." : !advisor ? "Choose the adviser." : !doc ? "Add the document to check."
    : !mode ? "Say whether the advice has been given." : !supplied ? "Say whether these are all the client's documents." : "";

  const start = async () => {
    setBusy(true); setError("");
    try {
      let review_id;
      if (uploads) {
        const m = made.current || (made.current = { sent: new Set() });
        if (!m.client) m.client = (await api.createClient({ display_name: newName.trim(), advisor_id: advisor })).client_id;
        if (!m.kase) m.kase = (await api.createCase(m.client, { client_id: m.client, year: String(new Date().getFullYear()), name: "Compliance check", purpose: "compliance" })).case_id;
        // The client's documents only. The advice being checked never feeds the client information.
        for (const f of files) if (!m.sent.has(f)) { await api.uploadOne(m.client, m.kase, f); m.sent.add(f); }
        ({ review_id } = await api.createComplianceReview({ client: m.client, kase: m.kase, caseDocuments: [], usePicture: true,
                                                            document: doc, files, mode, supplied }));
      } else {
        ({ review_id } = await api.checkDraftCompliance(draftId, instructions));
      }
      // If it cannot start, its own page says why and offers to try again. Uploaded
      // client documents are read and approved first, so those wait on that page.
      if (!(uploads && files.length)) await api.runComplianceReview(review_id).catch(() => {});
      nav(`/compliance/${review_id}`, { replace: true });
    } catch (e) { setError(String(e.message || e)); setBusy(false); }
  };

  return (
    <div className="cr">
      <BackLink to="/compliance" label="Compliance" />
      <PageHead title="New review" sub="It takes several minutes. You can leave the page and come back." />

      <section>
        <Choice label="Which advice should be checked?" value={from} onChange={setFrom}
                options={[["app", "Work in ParaIQ"], ["uploads", "Advice written elsewhere"]]} />
      </section>

      {uploads ? (
        <>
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
          </section>
          <section>
            <h2>The SoA or RoA to check</h2>
            {doc ? <FileLine name={doc.name} onRemove={() => setDoc(null)} />
              : <Drop title="Drop the document here, or click to choose" hint="Word or PDF" accept={DOC_TYPES} onFiles={(l) => take(l.slice(0, 1), DOC_TYPES, (g) => setDoc(g[0]))} />}
            <Choice label="Has the advice been given to the client?" value={mode} onChange={setMode} options={[["draft", "Not yet"], ["given", "Yes"]]} />
          </section>
          <section>
            <h2>The documents it rests on</h2>
            <p className="field-hint cr-lead">Every figure and fact in the advice is looked for here.</p>
            {files.map((x, i) => <FileLine key={i} name={x.name} onRemove={() => setFiles((l) => l.filter((_, n) => n !== i))} />)}
            <Drop title="Add documents" hint="Fact find, file notes, statements, product documents, fee consent" accept={FILE_TYPES} multiple onFiles={(l) => take(l, FILE_TYPES, (g) => setFiles((x) => [...x, ...g]))} />
            <Choice label="Are these all the documents on the client's file?" value={supplied} onChange={setSupplied} options={[["whole", "Yes, all of them"], ["part", "No, some of them"], ["not_stated", "Not sure"]]} />
          </section>
        </>
      ) : (
        <section>
          <h2>Which case?</h2>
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
          {drafts?.length > 0 && (
            <div className="field">
              <label className="label" htmlFor="cr-draft">Orin will check</label>
              <select id="cr-draft" className="input" value={draftId} onChange={(e) => setDraftId(e.target.value)}>
                {drafts.map((d) => <option key={d.draft_id} value={d.draft_id}>{KIND[d.kind]}, {dateOf(d.at)}{d.by ? `, by ${d.by}` : ""}</option>)}
              </select>
              <p className="field-hint">As it stands now, with this case's approved client information and your answers. Nothing to upload.</p>
            </div>
          )}
          {drafts && !drafts.length && <p className="field-hint">No SoA or RoA has been written in this case. <Link to={`/drafts/new?case=${kase}`}>Make one</Link>, or choose “Advice written elsewhere”.</p>}
          <div className="field">
            <label className="label" htmlFor="cr-notes">Instructions (optional)</label>
            <textarea id="cr-notes" className="input" rows={3} maxLength={4000} value={instructions} onChange={(e) => setInstructions(e.target.value)}
                      placeholder="Anything Orin should look at closely" />
          </div>
        </section>
      )}

      {error && <p className="field-error" role="alert">{error}</p>}
      <AskOrin>
        <OrinButton disabled={!!missing || busy} onClick={start}>Ask Orin to check compliance</OrinButton>
        {missing && <span className="muted">{missing}</span>}
        {busy && <OrinWork small label={uploads ? "Reading the documents" : "Starting the check"} />}
      </AskOrin>
    </div>
  );
}
