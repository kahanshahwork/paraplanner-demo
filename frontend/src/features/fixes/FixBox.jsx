import { useEffect, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";
import RichMessage from "../rich/RichMessage";
import { allRequestsText, decisionRequest, requestText } from "./fixes";
import "./fixes.css";

export function CopyButton({ text, label = "Copy request", className = "btn btn-sm" }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 2000); }
    catch { window.prompt("Copy the request", text); }
  };
  return (
    <button type="button" className={className} onClick={copy}>
      {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}{copied ? "Copied" : label}
    </button>
  );
}

export const CopyAll = ({ requests }) => requests.length > 0 && (
  <CopyButton text={allRequestsText(requests)} label={`Copy all requests (${requests.length})`} />
);

/** A box for the fact or the decision that only a person can give. */
export function Answer({ value = "", label, placeholder, busy, onSave }) {
  const [text, setText] = useState(value);
  return (
    <div className="fx-answer">
      <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label={label} placeholder={placeholder} />
      <button type="button" className="btn btn-sm btn-primary" disabled={busy || !text.trim() || text.trim() === value}
              onClick={() => onSave(text.trim())}>{label}</button>
    </div>
  );
}

/** The new wording. In a comment card only its start shows, with a way to see the rest. */
function Wording({ changes, full }) {
  const box = useRef(null);
  const [cut, setCut] = useState(false);
  const [all, setAll] = useState(false);
  useEffect(() => {
    const e = box.current;
    if (e && !full && !all) setCut(e.scrollHeight > e.clientHeight + 4);
  });
  return (
    <>
      <div ref={box} className={`fx-wording${full ? "" : ` short${all ? " open" : cut ? " cut" : ""}`}`}>
        {changes.map((c, i) => (
          <div key={i}>
            {full && <div className="fx-old"><span>Now</span><RichMessage text={c.old} /></div>}
            <div className="fx-new"><span>{full ? "Becomes" : "New wording"}</span>{c.new ? <RichMessage text={c.new} /> : <p><em>Removed</em></p>}</div>
          </div>
        ))}
      </div>
      {!full && cut && <button type="button" className="fx-more" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show less" : "Show all of the wording"}</button>}
    </>
  );
}

/**
 * The next step for one matter: apply the wording, send the request, or decide.
 * `full` shows the passage as it stands beside the new one.
 */
export default function FixBox({ fix, suggestion, answer, preparing, busy, full = false, onApply, onAnswer, onPrepare }) {
  if (preparing) return <p className="fx-wait">Orin is preparing this.</p>;
  if (!fix) {
    return (
      <div className="fx">
        {answer && <p className="fx-done">Your answer is saved: {answer}</p>}
        {full && !suggestion && onAnswer && <Answer value={answer} label="Save answer" placeholder="Your input, if this needs one" busy={busy} onSave={onAnswer} />}
        {onPrepare && <button type="button" className="btn btn-sm" disabled={busy} onClick={onPrepare}>Get ready wording</button>}
      </div>
    );
  }
  if (fix.state === "applied") return <p className="fx-done"><Check size={14} aria-hidden="true" />Applied to the document</p>;
  if (fix.state === "ready") {
    return (
      <div className="fx">
        <Wording changes={fix.changes} full={full} />
        <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={onApply}>
          {suggestion ? "Apply this suggestion" : "Apply"}
        </button>
      </div>
    );
  }
  if (fix.state === "need") {
    return (
      <div className="fx">
        <dl className="fx-need">
          <dt>Needed</dt><dd>{fix.what}</dd>
          {fix.from && <><dt>From</dt><dd>{fix.from}</dd></>}
          {fix.why && <><dt>Why</dt><dd>{fix.why}</dd></>}
          {fix.form && <><dt>As</dt><dd>{fix.form}</dd></>}
        </dl>
        <CopyButton text={requestText(fix)} />
        {answer && <p className="fx-done">Your answer is saved: {answer}</p>}
        {full && onAnswer && <Answer value={answer} label="Save answer" placeholder="Paste or type what came back" busy={busy} onSave={onAnswer} />}
      </div>
    );
  }
  if (fix.state === "decide") {
    return (
      <div className="fx">
        <p className="fx-question"><strong>The adviser decides:</strong> {fix.question}</p>
        {fix.why && <p className="fx-why">{fix.why}</p>}
        <CopyButton text={requestText(decisionRequest(fix))} />
        {answer && <p className="fx-done">Your decision is saved: {answer}</p>}
        {full && onAnswer && <Answer value={answer} label="Save decision" placeholder="Type the adviser's decision" busy={busy} onSave={onAnswer} />}
      </div>
    );
  }
  if (fix.state === "figure") {
    return (
      <div className="fx">
        <p className="fx-question">The wording states a figure that is not in the file ({fix.unheld.join(", ")}), so it cannot be applied.</p>
        {full && <Wording changes={fix.changes} full />}
        {full && onAnswer && <Answer value={answer} label="Save answer" placeholder="Say where the figure comes from, or give the right one" busy={busy} onSave={onAnswer} />}
      </div>
    );
  }
  return (
    <div className="fx">
      <p className="fx-question">{fix.state === "stale" ? "The words here have changed since this was prepared." : "Nothing came back for this one."}</p>
      {onPrepare && <button type="button" className="btn btn-sm" disabled={busy} onClick={onPrepare}>Prepare it again</button>}
    </div>
  );
}
