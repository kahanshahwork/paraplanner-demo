import { useEffect, useState } from "react";
import { api } from "../../api/client";
import "./auth.css";
import Orin from "../../components/Orin";
import Forgot from "./Forgot";

/**
 * The gate. Shows signup on a brand-new install and login on every other.
 *
 * ONE SCREEN, TWO MODES, DECIDED BY THE SERVER.
 * The client does not get to choose. It asks /api/auth/state, and the server
 * answers whether any user exists yet. Letting the browser decide would mean a
 * signup form is one edited variable away on an installation that already
 * belongs to somebody.
 */
export default function Login({ needsSetup, firm, onSignedIn }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // "signin" or "forgot": forgotten password / user ID is a screen of its own.
  const [mode, setMode] = useState("signin");

  useEffect(() => { setError(""); }, [needsSetup]);

  const submit = async (e) => {
    e?.preventDefault();
    if (!username.trim() || !password) {
      setError("Enter a username and password.");
      return;
    }
    if (needsSetup && password.length < 10) {
      setError("Choose a password of at least 10 characters.");
      return;
    }
    setBusy(true); setError("");
    try {
      if (needsSetup) {
        await api.signup({
          username: username.trim(), password,
          display_name: displayName.trim(),
        });
      } else {
        await api.login({ username: username.trim(), password });
      }
      await onSignedIn();
    } catch (err) {
      setError(String(err.message || err));
      setBusy(false);
    }
  };

  if (mode === "forgot" && !needsSetup) {
    return (
      <Forgot onBack={() => setMode("signin")}
              onDone={(name) => { if (name) setUsername(name); setPassword(""); setMode("signin"); }} />
    );
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        {/* Orin, not two letters in a box. This is the first thing
            anyone sees, and initials say nothing at all. */}
        <div className="auth-brand">
          <Orin mood={needsSetup ? "curious" : "attentive"} size="xl" bob
                alt="ParaIQ" />
        </div>
        <h1>{needsSetup ? "Set up ParaIQ" : "ParaIQ"}</h1>
        <p className="auth-sub">
          {needsSetup
            ? "This installation is activated and ready. The account you create now is the firm owner — it can manage teams and users."
            : "Sign in to continue."}
        </p>

        {needsSetup && (
          <>
            {/* NOT AN INPUT. The firm name comes from the licence, so what a
                firm sees here and what appears on our control panel are the
                same string by construction rather than by someone typing it
                carefully twice. */}
            <label>Firm</label>
            <div className="auth-readonly">{firm || "This installation"}</div>
            <label>Your name</label>
            <input value={displayName} onChange={(e) => setDisplayName(e.target.value)}
                   placeholder="Kahan Shah" autoFocus />
          </>
        )}

        <label>Username</label>
        <input value={username} onChange={(e) => setUsername(e.target.value)}
               autoComplete="username" autoFocus={!needsSetup} />

        <label>Password</label>
        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
               autoComplete={needsSetup ? "new-password" : "current-password"} />
        {needsSetup && <div className="auth-hint">At least 10 characters, and not a common password or your user ID.</div>}

        {error && <div className="auth-error">{error}</div>}

        <button type="submit" disabled={busy}>
          {busy ? "Please wait…" : needsSetup ? "Create owner account" : "Sign in"}
        </button>

        {!needsSetup && (
          <div className="auth-foot">
            <button type="button" className="auth-link" onClick={() => setMode("forgot")}>
              Forgot your password or user ID?
            </button>
          </div>
        )}

        {needsSetup && (
          <p className="auth-foot">
            This only happens once. After this account exists, the setup screen
            is closed permanently and new users are added from inside the app.
          </p>
        )}
      </form>
    </div>
  );
}
