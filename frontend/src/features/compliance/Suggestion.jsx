import { useState } from "react";

const SAID = { accepted: "Accepted", changed: "Changed", rejected: "Rejected" };

/** A suggestion is the adviser's to take up: accept it, change it or reject it. */
export default function SuggestionChoice({ held, busy = false, onChoose }) {
  const [changing, setChanging] = useState(false);
  const [text, setText] = useState("");
  const [working, setWorking] = useState(false);
  const off = busy || working;
  const choose = async (choice, words = "") => {
    setWorking(true);
    try { if (await onChoose(choice, words) !== false) { setChanging(false); setText(""); } }
    finally { setWorking(false); }
  };
  if (held?.choice) {
    return (
      <div className="fx-asks">
        <p className="fx-done fx-saved">{SAID[held.choice]}{held.text && `: ${held.text}`}</p>
        <button type="button" className="btn btn-sm" disabled={off} onClick={() => choose("")}>Undo</button>
      </div>
    );
  }
  return (
    <div className="fx-asks">
      <div className="fx-picks">
        <button type="button" className="btn btn-sm btn-primary" disabled={off} onClick={() => choose("accepted")}>Accept</button>
        <button type="button" className="btn btn-sm" disabled={off} aria-expanded={changing} onClick={() => setChanging(!changing)}>Change</button>
        <button type="button" className="btn btn-sm" disabled={off} onClick={() => choose("rejected")}>Reject</button>
      </div>
      {changing && (
        <>
          <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label="Your change" placeholder="Say how it should read" />
          <button type="button" className="btn btn-sm btn-primary" disabled={off || !text.trim()} onClick={() => choose("changed", text.trim())}>Save change</button>
        </>
      )}
    </div>
  );
}
