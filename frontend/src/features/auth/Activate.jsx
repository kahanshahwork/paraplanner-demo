import { useState } from "react";
import { api } from "../../api/client";
import "./auth.css";
import Orin from "../../components/Orin";

/**
 * The screen before the screen. One box: the licence key.
 *
 * WHAT THIS REPLACES. Setting an installation up used to mean signing up, then
 * finding Settings, then typing five values — a firm name, a model key, a kit
 * address, a licence key and a reporting address — four of which belong to the
 * supplier and one of which is a live credential. Every one of them could be
 * mistyped, and the reporting address could be left blank deliberately, which
 * produced an installation that worked perfectly and reported nothing.
 *
 * Now the person who installs it is handed one key and types it here.
 * Everything else arrives with it.
 *
 * PENDING IS NOT AN ERROR AND MUST NOT LOOK LIKE ONE. A new machine is MEANT
 * to arrive unapproved — that is the seat control working. Showing red here
 * would send somebody hunting for a fault that does not exist, so waiting for
 * approval gets its own calm state with nothing to fix and nothing to retype.
 */
export default function Activate({ onActivated }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(null);
  // The manual escape hatch, hidden until asked for. A licence key normally
  // carries the address to activate against; this is for the day a control
  // plane has moved and an install missed the heartbeat that would have moved
  // it with everyone else. Hidden, because a visible address box is a box
  // somebody will eventually fill in wrongly.
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [controlUrl, setControlUrl] = useState("");

  const submit = async (e) => {
    e?.preventDefault();
    if (!key.trim()) { setError("Enter the licence key you were sent."); return; }
    setBusy(true); setError(""); setPending(null);
    try {
      const r = await api.activate({
        licence_key: key.trim(),
        control_url: controlUrl.trim() || undefined,
      });
      if (r.ok) { await onActivated(); return; }
      // A refusal is not an exception. The server answers with a sentence
      // written to be read by whoever is standing at this machine, and that
      // sentence is the entire content of this screen — there is nothing else
      // here to fall back on.
      if (r.pending) setPending(r);
      else setError(r.detail || "That licence key was not accepted.");
    } catch (err) {
      setError(String(err.message || err));
    }
    setBusy(false);
  };

  if (pending) {
    return (
      <div className="auth-page">
        <div className="auth-card">
          <div className="auth-brand">
            <Orin mood="attentive" size="xl" alt="ParaIQ" />
          </div>
          <h1>Almost there</h1>
          <p className="auth-sub">{pending.detail}</p>
          {pending.firm && (
            <p className="auth-hint">Licensed to {pending.firm}.</p>
          )}
          <button type="button" onClick={() => { setPending(null); submit(); }}
                  disabled={busy}>
            {busy ? "Checking…" : "Check again"}
          </button>
          <p className="auth-foot">
            Nothing needs to be typed again. This computer has been registered
            and is waiting to be approved.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <div className="auth-brand">
          <Orin mood="curious" size="xl" bob alt="ParaIQ" />
        </div>
        <h1>Activate ParaIQ</h1>
        <p className="auth-sub">
          Enter the licence key you were sent. Everything else this
          installation needs will be set up for you.
        </p>

        <label>Licence key</label>
        <input value={key} onChange={(e) => setKey(e.target.value)}
               placeholder="pp1.…" autoFocus spellCheck={false}
               autoComplete="off" />

        {error && <div className="auth-error">{error}</div>}

        <button type="submit" disabled={busy}>
          {busy ? "Activating…" : "Activate"}
        </button>

        {!showAdvanced ? (
          <p className="auth-foot">
            <button type="button" className="auth-link"
                    onClick={() => setShowAdvanced(true)}>
              Activation address
            </button>
            {" — only if you were asked to set one."}
          </p>
        ) : (
          <>
            <label>Activation address</label>
            <input value={controlUrl} onChange={(e) => setControlUrl(e.target.value)}
                   placeholder="Leave blank unless you were given one"
                   spellCheck={false} autoComplete="off" />
            <div className="auth-hint">
              Your licence key normally contains this. Only fill it in if your
              supplier has asked you to.
            </div>
          </>
        )}
      </form>
    </div>
  );
}
