import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import Orin from "../../components/Orin";
import "./auth.css";
import "./legal.css";

/**
 * Forgotten password or user ID.
 *
 * STAFF are reset by their firm owner or team admin, inside the app. This screen
 * tells them so and shows where their user ID lives.
 *
 * THE FIRM OWNER has nobody above them, so the supplier is the one who says yes:
 *   1. press the button; a four-digit number appears,
 *   2. read it to the supplier by phone,
 *   3. the supplier approves; this page, which has been waiting, moves on by
 *      itself,
 *   4. choose a new password. The page also shows the user ID.
 * Nothing is typed or run by the firm. See services/recovery.py for why this is
 * safe: the approval only works for the browser that asked.
 */

const KEY = "pp_reset";          // sessionStorage: survives a reload, not a closed tab

function load() {
  try { return JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch { return null; }
}
function save(v) {
  try { v ? sessionStorage.setItem(KEY, JSON.stringify(v)) : sessionStorage.removeItem(KEY); } catch { /* private mode */ }
}

export default function Forgot({ onBack, onDone }) {
  // choose | staff | waiting | approved | done | ended
  const [step, setStep] = useState(() => (load() ? "waiting" : "choose"));
  const [req, setReq] = useState(load);
  const [owners, setOwners] = useState([]);
  const [ownerId, setOwnerId] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [endedMsg, setEndedMsg] = useState("");
  const [doneUser, setDoneUser] = useState("");
  const timer = useRef(null);

  const finishEarly = (msg) => {
    save(null); setReq(null); setEndedMsg(msg); setStep("ended");
  };

  // WAIT FOR THE SUPPLIER. One small question every four seconds; it stops the
  // moment there is an answer, and when the page is left.
  useEffect(() => {
    if (step !== "waiting" || !req) return undefined;
    let stop = false;
    const tick = async () => {
      try {
        const s = await api.forgotStatus({ request_id: req.request_id, nonce: req.nonce });
        if (stop) return;
        setError("");
        if (s.status === "approved") {
          setOwners(s.owners || []);
          setOwnerId((s.owners && s.owners[0] && s.owners[0].user_id) || "");
          setStep("approved");
          return;
        }
        if (s.status === "denied") return finishEarly("ParaIQ support did not approve this request. Please phone them.");
        if (s.status === "expired" || s.status === "unknown")
          return finishEarly("This request has run out (they last 30 minutes). Start again when you are ready to phone.");
        if (s.status === "used") return finishEarly("This request has already been used. Sign in with your new password.");
      } catch (e) {
        if (stop) return;
        const m = String(e.message || e);
        if (/not found/i.test(m)) return finishEarly("This request was not found. Start again.");
        setError(m);                       // support unreachable: keep trying, say why
      }
      if (!stop) timer.current = setTimeout(tick, 4000);
    };
    timer.current = setTimeout(tick, 1500);
    return () => { stop = true; clearTimeout(timer.current); };
  }, [step, req]);

  const ask = async () => {
    setBusy(true); setError("");
    try {
      const r = await api.forgotRequest();
      const held = { request_id: r.request_id, nonce: r.nonce, code: r.code, minutes: r.minutes };
      save(held); setReq(held); setStep("waiting");
    } catch (e) { setError(String(e.message || e)); }
    setBusy(false);
  };

  const choose = async (e) => {
    e?.preventDefault();
    if (pw.length < 10) { setError("Choose a password of at least 10 characters."); return; }
    if (pw !== pw2) { setError("The two passwords are not the same."); return; }
    setBusy(true); setError("");
    try {
      const r = await api.forgotComplete({ request_id: req.request_id, nonce: req.nonce,
                                           user_id: ownerId, password: pw });
      save(null); setDoneUser(r.username || ""); setStep("done");
    } catch (err) { setError(String(err.message || err)); }
    setBusy(false);
  };

  const chosen = owners.find((o) => o.user_id === ownerId);

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-brand"><Orin mood="curious" size="xl" bob alt="ParaIQ" /></div>

        {step === "choose" && (
          <>
            <h1>Forgot your password or user ID?</h1>
            <p className="auth-sub">Who are you?</p>
            <div className="forgot-choice">
              <button type="button" onClick={() => setStep("staff")}>
                <strong>I'm a team member</strong>
                <span>Your firm owner or team admin sorts it out in a minute.</span>
              </button>
              <button type="button" onClick={() => setStep("owner")}>
                <strong>I'm the firm owner</strong>
                <span>ParaIQ support confirms it's you, then you choose a new password.</span>
              </button>
            </div>
          </>
        )}

        {step === "staff" && (
          <>
            <h1>Ask your firm owner or team admin</h1>
            <p className="auth-sub">They can reset you straight away:</p>
            <ol className="forgot-steps">
              <li>They sign in and open <strong>Teams &amp; users</strong>.</li>
              <li>Your <strong>user ID</strong> is shown under your name there, so they can also tell you what it is.</li>
              <li>They choose <strong>Password</strong> beside your name and give you a temporary one.</li>
              <li>You sign in with it and are asked to choose your own.</li>
            </ol>
          </>
        )}

        {step === "owner" && (
          <>
            <h1>Reset the firm owner's password</h1>
            <p className="auth-sub">
              We'll ask ParaIQ support to confirm it's you. You'll see a four-digit
              number to read out when you phone them. Then you can choose a new
              password. We'll also show your user ID.
            </p>
            {error && <div className="auth-error">{error}</div>}
            <button type="button" onClick={ask} disabled={busy}>
              {busy ? "Please wait…" : "Ask ParaIQ support to reset my password"}
            </button>
          </>
        )}

        {step === "waiting" && req && (
          <>
            <h1>Phone ParaIQ support</h1>
            <p className="auth-sub">Read them this number, and keep this page open:</p>
            <div className="forgot-code" aria-label="Your confirmation number">{req.code}</div>
            <p className="auth-hint">
              This screen moves on by itself as soon as they approve it. The request
              lasts {req.minutes || 30} minutes.
            </p>
            {error && <div className="auth-error">{error}</div>}
          </>
        )}

        {step === "approved" && (
          <form onSubmit={choose}>
            <h1>Choose a new password</h1>
            <p className="auth-sub">ParaIQ support has approved this.</p>
            {owners.length > 1 && (
              <>
                <label htmlFor="own">Which owner account?</label>
                <select id="own" value={ownerId} onChange={(e) => setOwnerId(e.target.value)}>
                  {owners.map((o) => (
                    <option key={o.user_id} value={o.user_id}>{o.display_name} ({o.username})</option>
                  ))}
                </select>
              </>
            )}
            {chosen && (
              <div className="forgot-id">
                Your user ID is <code>{chosen.username}</code> — you sign in with that
                and your new password.
              </div>
            )}
            <label htmlFor="np">New password</label>
            <input id="np" type="password" autoFocus autoComplete="new-password" value={pw}
                   onChange={(e) => setPw(e.target.value)} />
            <div className="auth-hint">At least 10 characters, and not a common password or your user ID.</div>
            <label htmlFor="np2">New password again</label>
            <input id="np2" type="password" autoComplete="new-password" value={pw2}
                   onChange={(e) => setPw2(e.target.value)} />
            {error && <div className="auth-error">{error}</div>}
            <button type="submit" disabled={busy || !ownerId}>
              {busy ? "Please wait…" : "Save new password"}
            </button>
          </form>
        )}

        {step === "done" && (
          <>
            <h1>Password changed</h1>
            <div className="forgot-id">Sign in with user ID <code>{doneUser}</code> and your new password.</div>
            <button type="button" onClick={() => onDone(doneUser)}>Go to sign in</button>
          </>
        )}

        {step === "ended" && (
          <>
            <h1>Reset not completed</h1>
            <div className="auth-error">{endedMsg}</div>
            <button type="button" onClick={() => { setStep("owner"); setError(""); }}>Start again</button>
          </>
        )}

        {step !== "done" && (
          <div className="forgot-back">
            <button type="button" onClick={() => { clearTimeout(timer.current); onBack(); }}>
              Back to sign in
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
