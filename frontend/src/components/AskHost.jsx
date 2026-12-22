import { useState, useSyncExternalStore } from "react";
import Modal from "./Modal";
import { subscribe, waiting } from "../lib/ask";

function Question({ q }) {
  const [text, setText] = useState("");
  const no = q.field ? null : false;
  const yes = () => q.answer(q.field ? text : true);
  return (
    <Modal title={q.title} onClose={() => q.answer(no)}>
      <form onSubmit={(e) => { e.preventDefault(); if (!q.field || text.trim()) yes(); }}>
        {q.body && <p className="modal-text">{q.body}</p>}
        {q.field && (
          <div className="field">
            <label className="label" htmlFor="ask-field">{q.field.label}</label>
            <input id="ask-field" className="input" type={q.field.type || "text"} value={text}
                   autoComplete="off" onChange={(e) => setText(e.target.value)} />
          </div>
        )}
        <div className="modal-actions">
          {q.cancel && <button type="button" className="btn" onClick={() => q.answer(no)}>{q.cancel}</button>}
          <button type="submit" data-autofocus className={"btn " + (q.danger ? "btn-danger-solid" : "btn-primary")}
                  disabled={!!q.field && !text.trim()}>{q.action}</button>
        </div>
      </form>
    </Modal>
  );
}

/** Draws the question that is waiting for an answer (see lib/ask.js). */
export default function AskHost() {
  const q = useSyncExternalStore(subscribe, waiting);
  return q ? <Question key={q.title + (q.body || "")} q={q} /> : null;
}
