import { useState } from "react";
import { compose, OTHER } from "../annotate/asks";
import "./fixes.css";

const BUTTONS = { confirm: ["Yes", "No"], send: ["Sent", "Not available"] };
const buttonsOf = (a) => (a.answer === "choose" && a.options.length ? [...a.options, OTHER] : BUTTONS[a.answer] || []);
const PROMPT = { confirm: "What is right instead?", send: "Add a note (optional)", choose: "Type the adviser's answer" };
const typed = (a, pick) => !buttonsOf(a).length || a.answer === "send" || pick === OTHER || pick === "No";

/**
 * The questions of one matter, each answered in as little as one press. Without `onSave`
 * they are only shown.
 */
export default function Asks({ asks, saved = "", busy = false, onSave }) {
  const [replies, setReplies] = useState({});
  const [sending, setSending] = useState(false);
  const set = (i, part) => setReplies((r) => ({ ...r, [i]: { ...r[i], ...part } }));
  const answer = compose(asks, asks.map((_, i) => replies[i]));
  const save = async () => {
    setSending(true);
    try { await onSave(answer); setReplies({}); }
    finally { setSending(false); }
  };
  return (
    <div className="fx-asks">
      {saved && <p className="fx-done fx-saved">The answer is saved: {saved}</p>}
      {asks.map((a, i) => {
        const pick = replies[i]?.pick || "";
        return (
          <fieldset key={i}>
            <legend>{a.ask}</legend>
            {a.known.length > 0 && <ul className="fx-known" aria-label="Already held">{a.known.map((k, n) => <li key={n}>{k}</li>)}</ul>}
            {onSave ? (
              <>
                {buttonsOf(a).length > 0 && (
                  <div className="fx-picks">
                    {buttonsOf(a).map((o) => (
                      <button key={o} type="button" className="btn btn-sm" aria-pressed={pick === o} onClick={() => set(i, { pick: o })}>{o}</button>
                    ))}
                  </div>
                )}
                {typed(a, pick) && (
                  <textarea rows={2} value={replies[i]?.text || ""} onChange={(e) => set(i, { text: e.target.value })}
                            aria-label={a.ask} placeholder={PROMPT[a.answer] || "Type the adviser's answer"} />
                )}
              </>
            ) : a.options.length > 0 && <p className="fx-known">Choices: {a.options.join(" / ")}</p>}
          </fieldset>
        );
      })}
      {onSave && (
        <button type="button" className="btn btn-sm btn-primary" disabled={busy || sending || !answer} onClick={save}>
          {saved ? "Replace answer" : "Save answer"}
        </button>
      )}
    </div>
  );
}

/** Everything behind a question, closed until wanted. */
export const FullDetail = ({ children }) => (
  <details className="fx-full"><summary>Full detail</summary>{children}</details>
);
