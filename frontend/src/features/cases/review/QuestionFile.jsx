import { useRef, useState } from "react";
import { FileDown, FileUp } from "lucide-react";
import { api } from "../../../api/client";
import { tell } from "../../../lib/ask";
import AnswersImport from "./AnswersImport";
import SendToAdviser from "../SendToAdviser";

/** Every open question of the case as one Word file, and the answers read back from it.
    `only="review"` keeps the file to the initial review's own questions. */
export default function QuestionFile({ clientId, caseId, onApplied, importing: withImport = true, only = "" }) {
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);
  const file = useRef();
  const fail = (e) => tell({ title: "That did not work", body: String(e.message || e) });
  const run = async (fn) => { setBusy(true); try { await fn(); } catch (e) { await fail(e); } setBusy(false); };
  const download = () => run(() => api.downloadQuestions(clientId, caseId, only));
  const read = (e) => {
    const f = e.target.files?.[0];
    if (file.current) file.current.value = "";
    if (f) run(async () => setPreview(await api.previewAnswers(clientId, caseId, f)));
  };
  return (
    <>
      <button type="button" className="btn" onClick={download} disabled={busy}>
        <FileDown size={16} aria-hidden="true" />Questions for the adviser
      </button>
      <SendToAdviser clientId={clientId} caseId={caseId} only={only} />
      {withImport && (
        <>
          <input ref={file} type="file" accept=".docx" hidden onChange={read} />
          <button type="button" className="btn" onClick={() => file.current?.click()} disabled={busy}>
            <FileUp size={16} aria-hidden="true" />Import answers
          </button>
        </>
      )}
      {preview && (
        <AnswersImport clientId={clientId} caseId={caseId} preview={preview} onClose={() => setPreview(null)}
          onApplied={(review, n) => { setPreview(null); onApplied?.(review, n); }} />
      )}
    </>
  );
}
