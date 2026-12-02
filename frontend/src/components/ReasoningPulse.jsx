import { useEffect, useState } from "react";
import "./reasoningPulse.css";

/**
 * The model is reasoning — shown, not read out.
 *
 * WHY THIS REPLACED THE REASONING TEXT. Extraction, the initial review and the chat
 * (SoA drafts included) used to stream the model's reasoning onto the screen. That
 * text is the model talking to itself about our instructions; on a firm's screen it
 * shows how ParaIQ works underneath and tells an adviser nothing they can use. The
 * server no longer sends it at all (backend/app/services/reasoning_signal.py) —
 * only a signal, the moment reasoning starts and about once a second after.
 *
 * What this shows instead is the one thing the text was really good for: proof that
 * the request reached the model and it is working. It appears with the first
 * signal, animates while signals keep arriving, and says plainly when they stop —
 * a quiet model is information, not something to hide behind an animation.
 *
 * Props
 *   since   when reasoning started (ms timestamp) — the clock counts from here
 *   lastAt  when the last signal arrived (ms timestamp)
 *   quietAfter  ms without a signal before it says the model has gone quiet
 */
const fmt = (ms) => {
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
};

export default function ReasoningPulse({ since, lastAt, quietAfter = 45000 }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  if (!since) return null;
  const quiet = now - (lastAt || since) > quietAfter;
  return (
    <div className={"rpulse" + (quiet ? " is-quiet" : "")} role="status" aria-live="polite">
      <span className="rpulse-wave" aria-hidden="true">
        <i /><i /><i /><i /><i />
      </span>
      <span className="rpulse-label">
        {quiet ? "Orin has gone quiet — still waiting on the model" : "Orin is reasoning"}
      </span>
      <small className="rpulse-time">{fmt(now - since)}</small>
    </div>
  );
}
