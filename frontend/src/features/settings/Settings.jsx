import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { useAuth } from "../auth/AuthContext";
import { myBuild } from "../../lib/uiBuild";
import { TermsDialog } from "../auth/LegalNotice";
import { PassphraseSettings } from "../lock/Lock";
import "./settings.css";

/**
 * Settings. Owner only.
 *
 * WHAT THIS SCREEN IS FOR. Until it existed, the OpenRouter key and the kit
 * licence lived in backend/.env and nowhere else — fine for a developer,
 * impossible for a firm, since an installed app has no .env and no adviser is
 * going to open one.
 *
 * THREE RULES IT FOLLOWS, EACH FOR A REASON
 *
 * 1. SAVE IS NEVER BLOCKED. Validate-then-save locks a firm out of the one
 *    screen they need at the worst moment: their internet hiccups and a
 *    perfectly correct key cannot be stored. Saving always writes; the status
 *    of each value appears underneath immediately afterwards.
 *
 * 2. A BLANK SECRET MEANS "LEAVE IT". The page cannot show existing keys — the
 *    server only sends a fingerprint — so every secret box starts empty. If
 *    blank meant "clear", then opening this page and pressing Save would wipe
 *    every credential the firm has.
 *
 * 3. STATUS ON OPEN, CACHED. Checking a key means real network calls, so the
 *    page asks for the cached answer on open and only forces a live check when
 *    somebody presses Re-check — which is exactly when a stale "rejected" would
 *    be the wrong thing to show.
 */

const CLEAR_ME = "__clear__";

// ONE SECTION, BECAUSE THERE IS ONE FIELD.
//
// This used to be four sections — firm name, model access, kits and licence,
// usage reporting — each with an input. Four of those five values belong to
// the supplier, not the firm, and they arrive with activation now.
//
// The sections were left behind when the API stopped returning their fields,
// so the page kept rendering four headings with nothing under them, and the
// "Model access" heading still ran its status check and announced how many
// models were available. A page advertising a catalogue the firm cannot see
// is worse than no page.
const SECTIONS = [
  {
    id: "licence",
    title: "Licence",
    blurb: "The key issued by your supplier. Everything else this " +
           "installation needs arrives when it is activated.",
    keys: ["PP_LICENCE_KEY"],
    status: "res",
  },
];

/* What activation supplied, shown as plain confirmation and never as an input.
 * An owner needs to know the installation is set up; they do not need — and
 * must not be shown — the model key or which router is behind it. */
/* The names this PC answers to, beyond the ones it always does. Most firms never
 * need this: localhost, IP addresses, the PC's own name and private names such as
 * .local all work already. It exists for a firm that reaches ParaIQ through an
 * internet-style name of its own, which the app otherwise refuses (that refusal is
 * what stops another website from talking to ParaIQ through a browser). */
function NetworkNames() {
  const [state, setState] = useState(null);
  const [draft, setDraft] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.getNetworkNames().then(setState).catch((e) => setErr(String(e.message || e)));
  }, []);
  const current = state ? state.names.join(", ") : "";
  const save = async () => {
    setBusy(true); setErr(""); setMsg("");
    try {
      const r = await api.saveNetworkNames(draft ?? current);
      setState(r); setDraft(null);
      setMsg(r.names.length ? "Saved." : "Saved. No extra names.");
    } catch (e) { setErr(String(e.message || e)); }
    setBusy(false);
  };
  return (
    <section className="card set-card">
      <div className="set-cardhead">
        <h2>Network names</h2>
        <p>
          ParaIQ answers to this PC's own name, its IP address and localhost. If your
          office opens it through a different name of its own (for example
          paraiq.yourfirm.co.uk), add that name here. Separate names with commas.
        </p>
      </div>
      {err && <div className="set-error">{err}</div>}
      {msg && <div className="set-notice">{msg}</div>}
      <div className="set-field">
        <label className="label" htmlFor="pp-hosts">Extra names</label>
        {state?.this_pc?.length > 0 && (
          <p className="set-help">Already recognised as this PC: {state.this_pc.join(", ")}</p>
        )}
        <div className="set-row">
          <input id="pp-hosts" className="input" type="text" autoComplete="off"
                 placeholder="None" value={draft ?? current} disabled={!state}
                 onChange={(e) => setDraft(e.target.value)} />
          <button className="btn btn-sm" onClick={save} disabled={busy || !state || draft === null}>
            {busy ? "Saving…" : "Save names"}
          </button>
        </div>
      </div>
    </section>
  );
}

function ManagedBlock({ managed, activation }) {
  if (!managed) return null;
  const firm = activation?.firm;
  const rows = [
    ["Licensed to", firm || "not activated yet"],
    ["Model access", managed.PP_OPENROUTER_API_KEY?.set ? "Supplied" : "Not supplied"],
    ["Advice content", managed.PP_RES_URL?.set ? "Supplied" : "Not supplied"],
    ["Usage reporting", managed.PP_CONTROL_URL?.set ? "On" : "Not supplied"],
  ];
  return (
    <section className="set-section">
      <h2>This installation</h2>
      <p className="set-blurb">
        Set up by your supplier. Nothing here can be changed from this computer.
      </p>
      {rows.map(([label, value]) => (
        <div key={label} className="set-row">
          <span className="set-label">{label}</span>
          <span className="set-value">{value}</span>
        </div>
      ))}
    </section>
  );
}

function StatusLine({ result, busy }) {
  if (busy) return <div className="set-status checking">Checking…</div>;
  if (!result) return null;
  const cls = result.ok ? "ok" : (result.off ? "off" : "bad");
  return (
    <div className={"set-status " + cls}>
      <span className="set-dot" aria-hidden="true" />
      <span>{result.detail}</span>
    </div>
  );
}

export default function Settings() {
  const { user, copyright, terms } = useAuth();
  const [showTerms, setShowTerms] = useState(false);
  const [config, setConfig] = useState(null);
  const [status, setStatus] = useState(null);
  const [install, setInstall] = useState(null);
  const [drafts, setDrafts] = useState({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [testing, setTesting] = useState(false);
  const [pulling, setPulling] = useState(false);
  const [pullResult, setPullResult] = useState(null);
  const [testResult, setTestResult] = useState(null);

  const load = useCallback(async () => {
    setError("");
    try {
      const [cfg, inst] = await Promise.all([api.getSettings(), api.installInfo()]);
      setConfig(cfg);
      setInstall(inst);
    } catch (err) {
      setError(String(err.message || err));
    }
  }, []);

  // Status is fetched SEPARATELY and not awaited alongside the config above.
  // It makes real provider calls, so bundling them would leave the whole page
  // blank for as long as the slowest network call takes. The fields appear
  // immediately; the green and red lines fill in behind them.
  const loadStatus = useCallback(async (refresh) => {
    setChecking(true);
    try {
      setStatus(await api.settingsStatus(refresh));
    } catch (err) {
      setError(String(err.message || err));
    }
    setChecking(false);
  }, []);

  useEffect(() => { load(); loadStatus(false); }, [load, loadStatus]);

  if (user?.role !== "owner") {
    return (
      <div className="settings">
        <h1>Settings</h1>
        <p className="set-sub">
          Only the firm owner can change these. Ask them if a key needs updating.
        </p>
      </div>
    );
  }

  const values = config?.values || {};
  const fields = config?.fields || [];
  const fieldFor = (key) => fields.find((f) => f.key === key);

  const save = async () => {
    // Only what was actually typed. Sending untouched fields would submit the
    // empty string for every secret, and the server would have to guess whether
    // that meant "unchanged" or "clear".
    const payload = {};
    for (const [key, text] of Object.entries(drafts)) {
      if (text !== undefined && text !== null && String(text).trim() !== "") {
        payload[key] = String(text).trim();
      } else if (!fieldFor(key)?.secret && text === "") {
        // A non-secret CAN be emptied on purpose — the page shows its current
        // value, so an empty box is a deliberate act rather than a starting
        // state.
        payload[key] = "";
      }
    }
    if (!Object.keys(payload).length) {
      setNotice("Nothing to save — no fields were changed.");
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    setTestResult(null);
    try {
      const res = await api.saveSettings(payload);
      setDrafts({});
      setConfig((c) => ({ ...c, values: res.values }));
      setStatus(res.status);
      const saved = res.saved || [];
      const ignored = res.ignored_environment || [];
      let msg = saved.length
        ? `Saved ${saved.map((k) => fieldFor(k)?.label || k).join(", ")}.`
        : "Nothing was changed.";
      if (ignored.length) {
        msg += ` Not saved, because these come from the .env file and it takes ` +
               `priority: ${ignored.map((k) => fieldFor(k)?.label || k).join(", ")}.`;
      }
      setNotice(msg);
      await load();
    } catch (err) {
      setError(String(err.message || err));
    }
    setSaving(false);
  };

  const clearField = async (key) => {
    const label = fieldFor(key)?.label || key;
    if (!confirm(`Remove ${label}? Anything that depends on it stops working ` +
                 `until a new value is entered.`)) return;
    setSaving(true);
    try {
      const res = await api.saveSettings({ [key]: CLEAR_ME });
      setConfig((c) => ({ ...c, values: res.values }));
      setStatus(res.status);
      setNotice(`${label} removed.`);
      await load();
    } catch (err) {
      setError(String(err.message || err));
    }
    setSaving(false);
  };

  const runTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      setTestResult(await api.testReporting());
    } catch (err) {
      setTestResult({ ok: false, detail: String(err.message || err) });
    }
    setTesting(false);
    loadStatus(false);
  };

  // THE ESCAPE HATCH. Settings arrive on their own — at startup, hourly, and
  // within about thirty seconds of any activity now that the version rides back
  // on the event batch. This is for the case that is not ordinary: somebody on
  // the phone who has just changed a model or a provider and wants it applied
  // this minute rather than explaining a wait.
  const pullSettings = async () => {
    setPulling(true);
    setPullResult(null);
    try {
      setPullResult(await api.refreshSettings());
    } catch (err) {
      setPullResult({ ok: false, detail: String(err.message || err) });
    }
    setPulling(false);
  };

  const dirty = Object.values(drafts).some((v) => v !== undefined && v !== "");

  return (
    <div className="settings">
      <header className="set-head">
        <div>
          <h1>Settings</h1>
          <p className="set-sub">
            Keys and addresses this installation needs. Saving always works —
            each value is checked afterwards and the result shown below it.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-sm" onClick={pullSettings} disabled={pulling}
                  title="Fetch the latest settings for this installation now">
            {pulling ? "Refreshing…" : "Refresh settings"}
          </button>
          <button className="btn btn-sm" onClick={() => loadStatus(true)}
                  disabled={checking}>
            {checking ? "Checking…" : "Re-check everything"}
          </button>
        </div>
      </header>

      {error && <div className="set-error">{error}</div>}
      {notice && <div className="set-notice">{notice}</div>}

      {/* Says WHAT arrived, not just that something did. "I pressed it and
          nothing looks different" is the next sentence otherwise. */}
      {pullResult && (
        <div className={pullResult.ok ? "set-notice" : "set-error"}>
          {/* NO ROUTER MACHINERY ON A FIRM'S SCREEN. My own first version of
              this line said how many tasks had "a model assigned" and how many
              "models were pinned to providers" — no names, but it still told a
              firm there is a catalogue behind the product and that somebody
              chooses from it. What a firm needs to know is whether Orin is
              ready to work; the rest is the supplier's business and is on the
              control panel where it belongs. */}
          {pullResult.ok
            ? (pullResult.assigned
                ? "Settings refreshed. Orin is ready for all four tasks."
                : "Settings refreshed, but Orin is not yet set up for every task. "
                  + "Contact your supplier if a task will not run.")
            : pullResult.detail}
        </div>
      )}

      {/* The loudest thing on the page when it happens: the app is reading a
          different folder from the one holding the firm's cases. */}
      {install?.data_warning && (
        <div className="set-error set-warn">{install.data_warning}</div>
      )}

      {!config && !error && <div className="set-loading">Loading settings…</div>}

      {config && <ManagedBlock managed={config.managed}
                               activation={config.activation} />}
      {config && SECTIONS.map((section) => (
        <section key={section.id} className="card set-card">
          <div className="set-cardhead">
            <h2>{section.title}</h2>
            <p>{section.blurb}</p>
          </div>

          {section.keys.map((key) => {
            const field = fieldFor(key);
            const value = values[key] || {};
            if (!field) return null;
            const locked = value.locked;
            return (
              <div key={key} className="set-field">
                <label className="label" htmlFor={key}>{field.label}</label>
                <p className="set-help">{field.help}</p>

                {locked ? (
                  <div className="set-locked">
                    <code>{value.hint}</code>
                    <span className="badge badge-gray">from .env</span>
                    <p>
                      Set in the .env file on the server, which takes priority
                      over anything entered here. Remove it there to make this
                      field editable.
                    </p>
                  </div>
                ) : (
                  <div className="set-row">
                    <input
                      id={key}
                      className="input"
                      type={field.secret ? "password" : "text"}
                      autoComplete={field.secret ? "new-password" : "off"}
                      placeholder={
                        field.secret
                          ? (value.set ? `Currently ${value.hint} — type to replace`
                                       : "Not set")
                          : (value.set ? "" : "Not set")
                      }
                      value={drafts[key] ?? (field.secret ? "" : (value.hint || ""))}
                      onChange={(e) =>
                        setDrafts((d) => ({ ...d, [key]: e.target.value }))}
                    />
                    {value.set && (
                      <button className="btn btn-sm btn-danger"
                              onClick={() => clearField(key)} disabled={saving}>
                        Remove
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {section.status && (
            <StatusLine result={status?.[section.status]} busy={checking && !status} />
          )}
        </section>
      ))}

      {config && (
        <div className="set-savebar">
          <button className="btn btn-primary" onClick={save} disabled={saving}>
            {saving ? "Saving…" : "Save changes"}
          </button>
          {dirty && <span className="set-help">Unsaved changes.</span>}
        </div>
      )}

      {install && (
        <section className="card set-card set-install">
          <div className="set-cardhead">
            <h2>This installation</h2>
            <p>What a support conversation starts with.</p>
          </div>
          <dl className="set-facts">
            <div><dt>Version</dt><dd>{install.app_version}</dd></div>
            <div><dt>Installation id</dt><dd><code>{install.install_id || "—"}</code></dd></div>
            <div><dt>Data folder</dt><dd><code>{install.data_root}</code></dd></div>
            <div><dt>Settings file</dt><dd><code>{install.settings_file}</code></dd></div>
            <div><dt>Teams</dt><dd>{install.teams}</dd></div>
            {/* The answer to "is this the new screen?". A version number cannot
                say; these can. */}
            <div><dt>Screens on this PC</dt><dd><code>{install.ui_build || "unknown"}</code></dd></div>
            <div><dt>Screens in this browser</dt>
              <dd><code>{myBuild()}</code>
                {install.ui_build && myBuild() !== install.ui_build && (
                  <span className="set-warn-inline"> — older than this PC holds; reload the page (Ctrl+F5)</span>)}
              </dd></div>
            <div><dt>Copyright and privacy policy</dt>
              <dd>{terms?.accepted ? `accepted by you (version ${terms.version})` : "not accepted yet"}{" "}
                <button type="button" className="auth-link" onClick={() => setShowTerms(true)}>Read</button></dd></div>
            <div><dt>Supplier connection</dt>
              <dd>{testing ? "Sending…" : (testResult?.detail || status?.reporting?.detail || "not checked")}{" "}
                <button type="button" className="auth-link" onClick={runTest} disabled={testing}>Check now</button></dd></div>
            <div><dt>Installed files</dt>
              <dd>{{ ok: "all match the build", bad: `${install.integrity?.bad_count ?? "some"} differ from the build`,
                      unknown: "not checked" }[install.integrity?.status || "unknown"]}</dd></div>
          </dl>
          <p className="set-note">
            Client data lives in the data folder and never leaves this machine.
            Back that folder up and the firm's work is safe.
          </p>
          <p className="set-note">
            {copyright} ParaIQ is proprietary software: no part of it may be copied,
            dissected, reverse engineered, rebranded or reproduced.{" "}
            <button type="button" className="auth-link" onClick={() => setShowTerms(true)}>
              Terms &amp; copyright
            </button>
          </p>
        </section>
      )}
      {config && <NetworkNames />}
      <PassphraseSettings />
      <section className="card set-card">
        <div className="set-cardhead">
          <h2>Pets <span className="set-pill">New in 0.7.17</span></h2>
          <p>A small animated Orin at a screen for each job that is running, shown on your desktop over your other programs, with the case name on it. Switch them on or off, and choose their size, here.</p>
        </div>
        <Link className="btn" to="/pets">Pet settings</Link>
      </section>
      {showTerms && <TermsDialog onClose={() => setShowTerms(false)} />}
    </div>
  );
}
