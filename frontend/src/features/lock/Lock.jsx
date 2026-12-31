import { useCallback, useEffect, useState } from "react";
import { api, setPassphraseHandler } from "../../api/client";
import Orin from "../../components/Orin";
import "../auth/auth.css";
import "./lock.css";

const IDLE_LOCK = 30 * 60_000;

const Secret = ({ id, label, value, set, auto }) => (
  <>
    <label htmlFor={id}>{label}</label>
    <input id={id} type="password" autoFocus={auto} value={value} onChange={(e) => set(e.target.value)} />
  </>
);

function RecoveryKey({ value, done }) {
  const [kept, setKept] = useState(false);
  return (
    <>
      <p>Write this down or print it, and keep it away from this computer. It is shown only now.</p>
      <p><code className="lock-recovery">{value}</code></p>
      <p className="auth-hint">It is the only way back in if the passphrase is forgotten. If both are lost, the data cannot be opened by anyone.</p>
      <label className="lock-keep"><input type="checkbox" checked={kept} onChange={(e) => setKept(e.target.checked)} /> I have saved the recovery key</label>
      <button type="button" disabled={!kept} onClick={done}>Continue</button>
    </>
  );
}

/* The screen in front of everything: type the passphrase, or set the first one. */
function LockScreen({ mode: first, here, done }) {
  const [mode, setMode] = useState(first);          // "locked" | "forgot" | "new"
  const [pass, setPass] = useState("");
  const [again, setAgain] = useState("");
  const [recovery, setRecovery] = useState("");
  const [shown, setShown] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const to = (m) => { setError(""); setPass(""); setAgain(""); setMode(m); };

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (mode !== "locked" && pass !== again) return setError("The two passphrases are not the same.");
    setBusy(true);
    try {
      if (mode === "new") setShown((await api.lockSetup(pass)).recovery);
      else if (mode === "forgot") { await api.lockRecover(recovery, pass); await done(); }
      else { await api.lockUnlock(pass); await done(); }
    } catch (x) { setError(String(x.message || x)); }
    setBusy(false);
  };

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <div className="auth-brand"><Orin mood="attentive" size="xl" alt="ParaIQ" /></div>
        {shown ? (<><h1>Your recovery key</h1><RecoveryKey value={shown} done={done} /></>) : (
          <>
            <h1>{mode === "new" ? "Set a passphrase" : mode === "forgot" ? "Use your recovery key" : "ParaIQ is locked"}</h1>
            {!here && <p className="auth-sub">Ask for it to be unlocked on the computer that runs ParaIQ.</p>}
            {here && mode === "new" && <p className="auth-sub">Every case, document and setting ParaIQ keeps is locked with it. A safety copy of your data as it is now is kept until you delete it. This can take a few minutes.</p>}
            {here && (
              <>
                {mode === "forgot" && <><label htmlFor="rk">Recovery key</label>
                  <input id="rk" autoFocus value={recovery} onChange={(e) => setRecovery(e.target.value)} /></>}
                <Secret id="pp" label={mode === "locked" ? "Passphrase" : "New passphrase"} value={pass} set={setPass} auto={mode !== "forgot"} />
                {mode !== "locked" && <Secret id="pp2" label="Type it again" value={again} set={setAgain} />}
                {mode !== "locked" && <div className="auth-hint">At least 10 characters. A few unrelated words work well.</div>}
                {error && <div className="auth-error">{error}</div>}
                <button type="submit" disabled={busy || !pass}>{busy ? "Please wait…" : mode === "new" ? "Lock my data with this" : "Unlock"}</button>
                {mode === "locked" && <div className="forgot-back"><button type="button" onClick={() => to("forgot")}>Forgot the passphrase?</button></div>}
                {mode === "forgot" && <div className="forgot-back"><button type="button" onClick={() => to("locked")}>Back</button></div>}
              </>
            )}
          </>
        )}
      </form>
    </div>
  );
}

/* Sits above sign-in. While the lock is closed nothing else is drawn or asked for. */
export default function PassphraseGate({ children }) {
  const [state, setState] = useState(null);
  const look = useCallback(async () => {
    try { setState(await api.lockStatus()); }
    catch { setState({ set: false, locked: false, here: false }); }   // the sign-in screen says if the server is away
  }, []);
  useEffect(() => { look(); }, [look]);
  useEffect(() => {
    setPassphraseHandler(() => look());
    return () => setPassphraseHandler(null);
  }, [look]);

  // Locks itself after half an hour with nobody at this screen.
  const watching = !!state && state.set && !state.locked && state.here;
  useEffect(() => {
    if (!watching) return undefined;
    let t;
    const again = () => {
      clearTimeout(t);
      t = setTimeout(async () => { try { await api.lockNow(); look(); } catch { again(); } }, IDLE_LOCK);
    };
    again();
    const kinds = ["pointerdown", "keydown", "pointermove", "wheel"];
    kinds.forEach((k) => window.addEventListener(k, again, { passive: true }));
    return () => { clearTimeout(t); kinds.forEach((k) => window.removeEventListener(k, again)); };
  }, [watching, look]);

  if (!state) return <div className="auth-booting" />;
  if (state.locked) return <LockScreen mode="locked" here={state.here} done={look} />;
  return children({ ...state, look });
}

/* The first passphrase, asked of the firm owner once signed in (and on a new install). */
export function FirstPassphrase({ done }) {
  return <LockScreen mode="new" here done={done} />;
}

/* In Settings, for the firm owner on the computer that runs ParaIQ. */
export function PassphraseSettings() {
  const [status, setStatus] = useState(null);
  const [now, setNow] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [shown, setShown] = useState("");
  const [old, setOld] = useState("");
  const [said, setSaid] = useState("");
  useEffect(() => {
    api.lockStatus().then((s) => {
      setStatus(s);
      if (s.set && s.here) api.lockOldCopy().then((o) => setOld(o.path)).catch(() => {});
    }).catch(() => {});
  }, []);
  if (!status?.set || !status.here) return null;
  const run = async (fn) => { setSaid(""); try { await fn(); } catch (e) { setSaid(String(e.message || e)); } };

  return (
    <section className="card set-card lock-settings">
      <div className="set-cardhead">
        <h2>Passphrase</h2>
        <p>Everything ParaIQ keeps on this computer is locked with it.</p>
      </div>
      {said && <p role="status">{said}</p>}
      {old && (
        <div className="lock-row">
          <p>A copy of your data from before the passphrase is still here, readable by anyone: <code>{old}</code>. Check your cases and documents open, then delete it.</p>
          <button type="button" className="btn btn-primary" onClick={() => window.confirm("Delete the readable copy? Do this only once your cases open.") &&
            run(async () => { await api.lockDeleteOldCopy(); setOld(""); setSaid("The readable copy is deleted."); })}>Delete the readable copy</button>
        </div>
      )}
      <div className="lock-row">
        <Secret id="ls1" label="Passphrase now" value={now} set={setNow} />
        <Secret id="ls2" label="New passphrase" value={next} set={setNext} />
        <Secret id="ls3" label="New passphrase again" value={again} set={setAgain} />
        <button type="button" className="btn" disabled={!now || !next} onClick={() => run(async () => {
          if (next !== again) throw new Error("The two new passphrases are not the same.");
          await api.lockChange(now, next); setNow(""); setNext(""); setAgain(""); setSaid("Passphrase changed. The recovery key stays the same.");
        })}>Change passphrase</button>
      </div>
      <div className="lock-row">
        {shown ? <RecoveryKey value={shown} done={() => setShown("")} /> : (
          <>
            <p>A new recovery key replaces the old one. Type the passphrase under "Passphrase now" first.</p>
            <button type="button" className="btn" disabled={!now} onClick={() => run(async () => { setShown((await api.lockNewRecovery(now)).recovery); setNow(""); })}>Make a new recovery key</button>
          </>
        )}
      </div>
    </section>
  );
}

/* In the top bar: close the lock now. */
export function LockButton() {
  const [on, setOn] = useState(false);
  const [said, setSaid] = useState("");
  useEffect(() => { api.lockStatus().then((s) => setOn(s.set && s.here)).catch(() => {}); }, []);
  if (!on) return null;
  return (
    <button type="button" className="btn btn-sm" title={said || "Lock ParaIQ with your passphrase"}
            onClick={async () => { try { await api.lockNow(); await api.lockStatus(); window.location.reload(); } catch (e) { setSaid(String(e.message || e)); window.alert(String(e.message || e)); } }}>
      Lock
    </button>
  );
}
