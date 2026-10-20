import { useState } from "react";
import { api } from "../../api/client";
import { forgetLegalNotice } from "../../lib/legalCache";
import { useAuth } from "./AuthContext";
import { NoticeBox, TermsText, useLegal } from "./LegalNotice";
import "./legal.css";

/**
 * Between a sign-in and the app, once per person per version of the terms.
 *
 * The notice and the terms are shown in full; the button stays off until the box
 * is ticked. The supplier can change the terms at any time; a new VERSION brings
 * this screen back for everybody, a typo fix does not.
 */
export default function TermsGate({ onAccepted }) {
  const { signOut, user } = useAuth();
  const legal = useLegal();
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // The version of the text ON SCREEN. If the supplier has changed the terms
  // since this page loaded, the server refuses (409) rather than record
  // acceptance of words the person never saw, and the text is fetched again.
  const version = legal?.terms?.version;

  const accept = async () => {
    setBusy(true); setError("");
    try {
      await api.acceptTerms(version);
      await onAccepted();
    } catch (e) {
      forgetLegalNotice();
      setError(String(e.message || e) + " Reload this page to read the latest terms.");
      setBusy(false);
    }
  };

  return (
    <div className="legal-gate">
      <div className="legal-gate-card">
        <h1>Before you start</h1>
        <p className="sub">
          {user?.display_name ? `${user.display_name}, please ` : "Please "}
          read and accept the copyright and privacy policy.
        </p>
        <NoticeBox legal={legal} />
        <TermsText legal={legal} />
        <label className="legal-agree">
          <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
          <span>
            I have read the copyright notice and the policy, and I accept them on behalf of
            myself and my firm. I will not copy, dissect, reverse engineer, rebrand or
            reproduce any part of ParaIQ.
          </span>
        </label>
        {error && <div className="auth-error" style={{ marginTop: 10 }}>{error}</div>}
        <div className="legal-gate-actions">
          <button type="button" className="primary" disabled={!agree || busy || !version} onClick={accept}>
            {busy ? "Please wait…" : "Accept and continue"}
          </button>
          <button type="button" className="quiet" onClick={signOut}>Sign out</button>
        </div>
      </div>
    </div>
  );
}
