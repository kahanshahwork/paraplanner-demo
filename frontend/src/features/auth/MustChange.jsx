import { useState } from "react";
import { api } from "../../api/client";
import Orin from "../../components/Orin";
import { useAuth } from "./AuthContext";
import "./auth.css";
import "./legal.css";

/**
 * Held here after signing in with a TEMPORARY password: one an owner or team
 * admin set for you. Choosing your own is the only way forward.
 */
export default function MustChange({ onDone }) {
  const { signOut, user } = useAuth();
  const [cur, setCur] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (e) => {
    e?.preventDefault();
    if (!cur) { setError("Enter the temporary password you were given."); return; }
    if (pw.length < 10) { setError("Choose a password of at least 10 characters."); return; }
    if (pw !== pw2) { setError("The two new passwords are not the same."); return; }
    setBusy(true); setError("");
    try {
      await api.changeOwnPassword(cur, pw);
      await onDone();
    } catch (err) { setError(String(err.message || err)); setBusy(false); }
  };

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <div className="auth-brand"><Orin mood="curious" size="xl" bob alt="ParaIQ" /></div>
        <h1>Choose your own password</h1>
        <p className="auth-sub">
          {user?.display_name ? `${user.display_name}, you ` : "You "}
          signed in with a temporary password. Choose one only you know.
        </p>
        <label htmlFor="cp">Temporary password</label>
        <input id="cp" type="password" autoFocus autoComplete="current-password" value={cur}
               onChange={(e) => setCur(e.target.value)} />
        <label htmlFor="n1">New password</label>
        <input id="n1" type="password" autoComplete="new-password" value={pw}
               onChange={(e) => setPw(e.target.value)} />
        <div className="auth-hint">At least 10 characters, and not a common password or your user ID.</div>
        <label htmlFor="n2">New password again</label>
        <input id="n2" type="password" autoComplete="new-password" value={pw2}
               onChange={(e) => setPw2(e.target.value)} />
        {error && <div className="auth-error">{error}</div>}
        <button type="submit" disabled={busy}>{busy ? "Please wait…" : "Save and continue"}</button>
        <div className="forgot-back">
          <button type="button" onClick={signOut}>Sign out</button>
        </div>
      </form>
    </div>
  );
}
