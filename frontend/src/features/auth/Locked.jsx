import { useState } from "react";
import { api } from "../../api/client";
import "./auth.css";

/**
 * Shown when the control plane has paused or withdrawn this installation's
 * licence, or when the app has been unable to reach it for longer than the
 * grace period.
 *
 * WHY THIS IS NOT THE LOGIN SCREEN WITH A MESSAGE ON IT
 * A login screen invites you to sign in, and here signing in cannot possibly
 * work. Somebody would type their password three times, conclude they had
 * forgotten it, reset it, and still be locked out — turning a billing
 * conversation into a support one.
 *
 * WHY THERE IS A LICENCE BOX ON IT
 * Because without one there was NO WAY BACK IN. A firm whose licence lapsed and
 * was reissued could not enter the new key: the licence field lives in Settings,
 * Settings requires being signed in, and being signed in is exactly what the
 * lock prevents. The activation screen was no help either — it only appears when
 * the app holds no licence at all, and theirs still held the dead one. The only
 * remedy was deleting their data folder by hand, which destroys every case and
 * account they own, to fix a billing problem.
 *
 * The activation endpoint requires no session — it cannot, since on a first run
 * nobody has an account yet — so the same mechanism is reused here. Pasting a
 * key is not an attack surface: a valid key only ever comes from the supplier.
 *
 * WHAT IT DELIBERATELY DOES NOT SAY
 * Nothing about their data being deleted. Their cases are ordinary files in
 * ordinary folders on their own machine and are untouched by any of this. The
 * app will not open them; that is the whole of what has happened, and claiming
 * more would be untrue.
 */
export default function Locked({ reason, firm, onActivated }) {
  const generic = !reason || reason === "locked";
  const [showKey, setShowKey] = useState(false);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(null);

  const submit = async (e) => {
    e?.preventDefault();
    if (!key.trim()) { setError("Enter the licence key you were sent."); return; }
    setBusy(true); setError(""); setPending(null);
    try {
      const r = await api.activate({ licence_key: key.trim() });
      if (r.ok) {
        // A fresh key clears the lock, but the cached verdict is still sitting
        // in memory saying "revoked". Reloading is the honest way to start from
        // the new state rather than teaching every screen to forget the old one.
        window.location.reload();
        return;
      }
      if (r.pending) setPending(r);
      else setError(r.detail || "That licence key was not accepted.");
    } catch (err) {
      setError(String(err.message || err));
    }
    setBusy(false);
  };

  return (
    <div className="auth-shell">
      <div className="auth-card locked-card">
        <h1>This installation is locked</h1>
        {firm && <p className="auth-firm">{firm}</p>}

        <p className="locked-reason">
          {generic ? "This installation's licence is no longer active." : reason}
        </p>

        <p className="auth-help">
          Your work has not been removed. The files on this computer are
          untouched — the app will not open them until access is restored.
        </p>

        {!showKey ? (
          <>
            <p className="auth-help">
              Access returns on its own once the licence is active again, or once
              this machine can reach the licence service.
            </p>
            <button type="button" className="auth-link"
                    onClick={() => setShowKey(true)}>
              I have a new licence key
            </button>
          </>
        ) : pending ? (
          /* Approval is a person at the other end, not a delay to wait out.
             Saying "checking…" would be a lie about what happens next. */
          <div className="auth-pending">
            <p><strong>Waiting to be approved.</strong></p>
            <p className="auth-help">
              {pending.detail ||
               "Your supplier needs to approve this computer. Try again once they have."}
            </p>
            <button type="button" onClick={submit} disabled={busy}>
              Check again
            </button>
          </div>
        ) : (
          <form onSubmit={submit}>
            <label htmlFor="newkey">New licence key</label>
            <input id="newkey" value={key} autoFocus autoComplete="off"
                   placeholder="pp1."
                   onChange={(e) => setKey(e.target.value)} />
            <p className="auth-help">
              Paste the whole key, including the part after the first full stop —
              it carries the address this installation reports to.
            </p>
            {error && <div className="auth-error">{error}</div>}
            <button type="submit" disabled={busy}>
              {busy ? "Checking…" : "Activate"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
