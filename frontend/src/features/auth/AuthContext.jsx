import { createContext, useContext, useCallback, useEffect, useState } from "react";
import { api, setUnauthorizedHandler, setLockedHandler } from "../../api/client";

/**
 * Who is signed in, available anywhere in the app.
 *
 * The session itself is an http-only cookie the browser holds and this code
 * cannot read — which is the point: a token JavaScript can read is a token any
 * injected script can steal. What lives here is only the user's identity, and
 * the server is asked for it rather than trusted from local storage. Local
 * storage would keep claiming somebody is an owner long after the account was
 * disabled.
 */
const AuthContext = createContext(null);

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

export function AuthProvider({ children }) {
  const [state, setState] = useState({ loading: true, user: null, needsSetup: false,
                                      needsActivation: false, firm: null,
                                      // Which app this is. "live" is what clients
                                      // have; anything else gets a visible badge.
                                      channel: "live", channelLabel: "",
                                      // Set when the control plane has paused or
                                      // withdrawn this installation's licence.
                                      // Holds the reason, so the lock screen can
                                      // say which of the two it is.
                                      locked: null,
                                      // Who owns this software: shown on every screen.
                                      copyright: "",
                                      // True while the password in use is a temporary
                                      // one somebody else set.
                                      mustChange: false,
                                      // The terms in force and whether THIS person
                                      // has accepted that version. Null signed out.
                                      terms: null });

  const refresh = useCallback(async () => {
    try {
      const s = await api.authState();
      setState({ loading: false, user: s.user, needsSetup: s.needs_setup,
                  // ASKED BEFORE ANYTHING ELSE. An unlicensed install must show
                  // a licence box, not a signup form — an account created on a
                  // machine with no configuration opens an app that cannot do
                  // anything, and says why nowhere.
                  needsActivation: s.needs_activation === true,
                  firm: s.firm || null,
                  channel: s.channel || "live",
                  channelLabel: s.channel_label || "",
                  copyright: s.copyright || "",
                  mustChange: s.must_change_password === true,
                  terms: s.terms || null });
    } catch {
      // The server is unreachable. Treat it as signed out rather than crashing
      // to a blank page — the login screen at least says something.
      setState((prev) => ({ loading: false, user: null, needsSetup: false,
                            needsActivation: false, firm: null,
                            channel: prev.channel, channelLabel: prev.channelLabel,
                            copyright: prev.copyright, mustChange: false, terms: null }));
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  // Any 401 from anywhere drops straight back to the login screen. Without
  // this, an expired session shows up as an error on whichever page happened
  // to be open, and the user has no idea they simply need to sign in again.
  useEffect(() => {
    setUnauthorizedHandler(() => setState((s) => ({ ...s, user: null })));
    // THE LICENCE LOCK IS NOT A SIGN-OUT, EVEN THOUGH IT ENDS THE SESSION.
    // Dropping to the login screen would invite them to sign in again, which
    // cannot possibly work and makes it look like they have forgotten their
    // password. The lock screen says what actually happened instead.
    setLockedHandler((reason) =>
      setState((s) => ({ ...s, user: null, locked: reason || "locked" })));
    return () => { setUnauthorizedHandler(null); setLockedHandler(null); };
  }, []);

  const signOut = useCallback(async () => {
    try { await api.logout(); } catch { /* signing out locally regardless */ }
    setState((s) => ({ ...s, user: null }));
  }, []);

  return (
    <AuthContext.Provider value={{ ...state, refresh, signOut }}>
      {children}
    </AuthContext.Provider>
  );
}
