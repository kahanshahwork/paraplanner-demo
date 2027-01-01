import { useEffect } from "react";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { AuthProvider, useAuth } from "./features/auth/AuthContext";
import Login from "./features/auth/Login";
import Activate from "./features/auth/Activate";
import Locked from "./features/auth/Locked";
import PassphraseGate, { FirstPassphrase } from "./features/lock/Lock";
import MustChange from "./features/auth/MustChange";
import TermsGate from "./features/auth/TermsGate";
import { LegalBar } from "./features/auth/LegalNotice";
import AppLayout from "./components/layout/AppLayout";
import Dashboard from "./features/dashboard/Dashboard";
import Advisors from "./features/advisors/Advisors";
import Clients from "./features/clients/Clients";
import ClientDetail from "./features/clients/ClientDetail";
import CaseDetail from "./features/cases/CaseDetail";
import Extraction from "./features/cases/Extraction";
import Verify from "./features/cases/verify/Verify";
import Review from "./features/cases/review/Review";
import CCM from "./features/cases/ccm/CCM";
import Chat from "./features/chat/Chat";
import Admin from "./features/admin/Admin";
import Settings from "./features/settings/Settings";
import Backups from "./features/backups/Backups";
import Usage from "./features/usage/Usage";
import Sharing from "./features/sharing/Sharing";
import CaseSharing from "./features/sharing/CaseSharing";
import PetPreview from "./features/pets/PetPreview";
import PetClicks from "./features/pets/PetClicks";
import DraftList from "./features/draft/DraftList";
import NewDraft from "./features/draft/NewDraft";
import DraftPage from "./features/draft/DraftPage";
import StrategyPage from "./features/draft/StrategyPage";
import ComplianceList from "./features/compliance/ComplianceList";
import NewReview from "./features/compliance/NewReview";
import ReviewPage from "./features/compliance/ReviewPage";
import AskHost from "./components/AskHost";
import "./styles/drafting-base.css";

import "./styles/theme.css";
import "./features/dashboard/dashboard.css";

/**
 * The gate sits ABOVE the router, not inside it.
 *
 * Putting it inside would mean every route renders, fires its data calls, and
 * collects a 401 before anything redirects — a burst of failed requests and a
 * flash of broken screens on every expired session. Above the router, a signed
 * out user simply never reaches a page that asks for data.
 */
function Gate({ lock }) {
  const { loading, user, needsSetup, needsActivation, firm, locked, refresh,
          mustChange, terms } = useAuth();
  if (loading) return <div className="auth-booting" />;
  // THE LOCK COMES BEFORE EVERYTHING, INCLUDING ACTIVATION. A firm whose
  // licence was withdrawn must not be shown the activation box: that reads as
  // "type your key again", they would, it would be refused, and they would
  // conclude the app was broken rather than that their licence had ended.
  //
  // THE COPYRIGHT NOTICE IS ON EVERY SCREEN A PERSON SEES BEFORE SIGNING IN
  // (LegalBar), so it is read before anything is typed.
  if (locked) return <><Locked reason={locked} firm={firm} /><LegalBar /></>;
  // ACTIVATION COMES FIRST, ALWAYS. Not a mode of the login screen but a
  // screen ahead of it: there is nothing useful to show a machine that has
  // not been licensed, and offering a signup form would produce an account
  // that cannot be used.
  if (!user && needsActivation) return <><Activate onActivated={refresh} /><LegalBar /></>;
  if (!user) return <><Login needsSetup={needsSetup} firm={firm} onSignedIn={refresh} /><LegalBar /></>;
  // A TEMPORARY PASSWORD ENDS HERE: nothing else opens until the person has
  // chosen their own. Then the terms, once per person per version.
  if (mustChange) return <><MustChange onDone={refresh} /><LegalBar /></>;
  if (terms && terms.accepted === false) return <TermsGate onAccepted={refresh} />;
  // THE DATA IS LOCKED WITH A PASSPHRASE FROM HERE ON. The owner sets it once, on the
  // computer that runs ParaIQ.
  if (!lock.set && lock.here && user.role === "owner") return <FirstPassphrase done={lock.look} />;
  return (
    <BrowserRouter>
      <PetClicks />
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/advisors" element={<Advisors />} />
          <Route path="/clients" element={<Clients />} />
          <Route path="/chat" element={<Chat />} />
          <Route path="/drafts" element={<div className="ported"><DraftList /></div>} />
          <Route path="/drafts/new" element={<div className="ported"><NewDraft /></div>} />
          <Route path="/drafts/:draftId" element={<div className="ported"><DraftPage /></div>} />
          <Route path="/strategy" element={<div className="ported"><StrategyPage /></div>} />
          <Route path="/compliance" element={<div className="ported"><ComplianceList /></div>} />
          <Route path="/compliance/new" element={<div className="ported"><NewReview /></div>} />
          <Route path="/compliance/:reviewId" element={<div className="ported"><ReviewPage /></div>} />
          <Route path="/admin" element={<Admin />} />
          {/* No route guard. The page itself checks the role, and the API
              refuses a non-owner regardless — a guard here would only decide
              which of the two says no first. */}
          <Route path="/settings" element={<Settings />} />
          {/* Anyone may see their own team's backups; the page
              hides the owner-only actions itself. */}
          <Route path="/backups" element={<Backups />} />
          {/* Everyone can see usage; the page scopes itself. */}
          <Route path="/usage" element={<Usage />} />
          <Route path="/sharing" element={<Sharing />} />
          <Route path="/sharing/:clientId/:caseId" element={<CaseSharing />} />
          {/* A preview with sample cases; not connected to any real run. */}
          <Route path="/pets" element={<PetPreview />} />
          <Route path="/clients/:clientId" element={<ClientDetail />} />
          <Route path="/clients/:clientId/cases/:caseId" element={<CaseDetail />} />
          <Route path="/clients/:clientId/cases/:caseId/extract" element={<Extraction />} />
          <Route path="/clients/:clientId/cases/:caseId/verify" element={<Verify />} />
          <Route path="/clients/:clientId/cases/:caseId/review" element={<Review />} />
          <Route path="/clients/:clientId/cases/:caseId/ccm" element={<CCM />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

/**
 * A DEMO app must never be mistaken for the live one. Both look identical by
 * design (the demo is an exact copy), so the only thing standing between "I tried
 * it on the demo" and "I changed a client's thing" is being able to see which
 * window you are in. Renders nothing at all for the live app.
 */
function ChannelBadge() {
  const { channel, channelLabel } = useAuth();
  const label = channelLabel || channel.toUpperCase();
  useEffect(() => {
    document.title = channel === "live" ? "ParaIQ" : `ParaIQ ${label}`;
  }, [channel, label]);
  useEffect(() => {
    document.body.classList.toggle("has-badge", channel !== "live");
  }, [channel]);
  if (channel === "live") return null;
  return (
    <div role="status" aria-label={`${label} environment`}
         style={{ position: "fixed", left: 12, bottom: 12, zIndex: 9999,
                  padding: "4px 10px", borderRadius: 999, fontSize: 12,
                  fontWeight: 700, letterSpacing: "0.08em", pointerEvents: "none",
                  background: "#b45309", color: "#fff",
                  boxShadow: "0 1px 4px rgba(0,0,0,.35)" }}>
      {label}
    </div>
  );
}

export default function App() {
  return (
    <PassphraseGate>
      {(lock) => (
        <AuthProvider>
          <div className="ported"><AskHost /></div>
          <ChannelBadge />
          <Gate lock={lock} />
        </AuthProvider>
      )}
    </PassphraseGate>
  );
}
