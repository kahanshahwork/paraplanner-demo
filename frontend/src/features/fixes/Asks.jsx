import { useState } from "react";
import { compose, partsOf, OTHER } from "../annotate/asks";
import "./fixes.css";

const BUTTONS = { confirm: ["Yes", "No"], send: ["Sent", "Not available"] };
const buttonsOf = (a) => (a.answer === "choose" && a.options.length ? [...a.options, OTHER] : BUTTONS[a.answer] || []);
const PROMPT = { confirm: "What is right instead?", send: "Add a note (optional)", choose: "Type the adviser's answer" };
const typed = (a, pick) => !buttonsOf(a).length || a.answer === "send" || pick === OTHER || pick === "No";

/**
 * The questions of one matter, each answered in as little as one press. Without `onSave`
 * they are only shown.
 */
export default function Asks({ asks, saved = "", parts = null, linked = "", titled = "", busy = false, onSave }) {
  const [replies, setReplies] = useState({});
  const [sending, setSending] = useState(false);
  const set = (i, part) => setReplies((r) => ({ ...r, [i]: { ...r[i], ...part } }));
  const now = partsOf(asks, asks.map((_, i) => replies[i]));
  const given = Object.keys(now).length;
  const held = parts || {};
  const all = { ...held, ...now };
  const done = Object.keys(held).length;
  const save = async () => {
    setSending(true);
    // `onSave` gets each reply under its question, the words they come to, and whether all are in.
    try { await onSave(now, compose(asks, all), asks.every((_, i) => all[i])); setReplies({}); }
    finally { setSending(false); }
  };
  return (
    <div className="fx-asks">
      {linked && <p className="fx-known">{linked}</p>}
      {saved && !done && <p className="fx-done fx-saved">The answer is saved: {saved}</p>}
      {done > 0 && done < asks.length && <p className="fx-known">{done} of {asks.length} answered.</p>}
      {asks.map((a, i) => {
        const pick = replies[i]?.pick || "";
        return (
          <fieldset key={i}>
            {/* Where the line above already asks it, it is not shown a second time. */}
            <legend className={a.ask === titled ? "sr-only" : undefined}>{a.label ? `${a.label}. ` : ""}{a.ask}</legend>
            {a.known.length > 0 && <ul className="fx-known" aria-label="Already held">{a.known.map((k, n) => <li key={n}>{k}</li>)}</ul>}
            {held[i] && <p className="fx-done fx-saved">Saved: {held[i]}</p>}
            {a.practice && <p className="fx-known">About the practice. Your answer is kept for other clients too.</p>}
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
        <button type="button" className="btn btn-sm btn-primary" disabled={busy || sending || !given} onClick={save}>
          {saved && !done ? "Replace answer" : "Save answer"}
        </button>
      )}
    </div>
  );
}

/** Everything behind a question, closed until wanted. */
export const FullDetail = ({ children }) => (
  <details className="fx-full"><summary>Full detail</summary>{children}</details>
);
