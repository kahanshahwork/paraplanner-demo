import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import Pet from "./Pet";
import { SIZE_OPTIONS, overlayStatus, canChangePets, petProps } from "./petLogic";

/**
 * The real pets: the settings for the pets on the desktop, and what is running now.
 *
 * The pets on the desktop are drawn by a small separate program the tray program
 * starts (backend/app/overlay). THIS panel does not draw them: it switches them on
 * and off, picks their size, and shows the same pets here so you can see what the
 * desktop is showing.
 *
 * Only the PC the app is installed on may change these settings, because the pets
 * are drawn on that PC's screen. From any other PC the panel shows them read-only.
 */
export default function DesktopPets() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { setS(await api.petsState()); setErr(""); }
    catch (e) { setErr(e.message || "Could not read the pet settings."); }
  }, []);

  useEffect(() => {
    load();
    // Poll while the page is open and visible: cheap (one small request) and it is
    // what makes the "running now" row move as work starts and ends.
    const t = setInterval(() => { if (document.visibilityState !== "hidden") load(); }, 2500);
    return () => clearInterval(t);
  }, [load]);

  const change = async (patch) => {
    setBusy(true);
    // Shown at once, then confirmed by the server; put back if the server says no.
    const before = s;
    setS((cur) => (cur ? { ...cur, prefs: { ...cur.prefs, ...patch } } : cur));
    try {
      const r = await api.petsSetPrefs(patch);
      setS((cur) => (cur ? { ...cur, prefs: r.prefs } : cur));
      setErr("");
    } catch (e) {
      setS(before);
      setErr(e.message || "That could not be changed.");
    } finally { setBusy(false); }
  };

  const status = overlayStatus(s);
  const can = canChangePets(s);
  const prefs = (s && s.prefs) || { enabled: true, size: "medium", hide_names: false };
  const pets = ((s && s.pets) || []).map(petProps);

  return (
    <section className="card pets-real" aria-labelledby="pets-real-h">
      <h2 id="pets-real-h">On your desktop</h2>
      <p className={`pets-status pets-status-${status.tone}`} role="status">{status.text}</p>

      <div className="pets-bar">
        <button type="button" className="btn" aria-pressed={prefs.enabled} disabled={!can || busy}
                onClick={() => change({ enabled: !prefs.enabled })}>
          Desktop pets: {prefs.enabled ? "on" : "off"}
        </button>
        <div className="pets-seg" role="group" aria-label="Size of the pets on the desktop">
          {SIZE_OPTIONS.map(([v, label]) => (
            <button key={v} type="button" className={prefs.size === v ? "on" : ""} disabled={!can || busy}
                    aria-pressed={prefs.size === v} onClick={() => change({ size: v })}>{label}</button>
          ))}
        </div>
        <label className="pets-check">
          <input type="checkbox" checked={!!prefs.hide_names} disabled={!can || busy}
                 onChange={(e) => change({ hide_names: e.target.checked })} />
          Show &ldquo;Case 1, Case 2&hellip;&rdquo; instead of names (for sharing your screen)
        </label>
      </div>

      {s && !s.this_pc && (
        <p className="pets-note">
          The pets are drawn on the PC where ParaIQ is installed, so they can only be changed from that PC.
        </p>
      )}
      {err && <p className="pets-err" role="alert">{err}</p>}

      <h3>Running now</h3>
      {pets.length === 0 ? (
        <p className="pets-note">
          Nothing is running. When you start a chat reply, prepare documents, run an extraction or an initial
          review from this PC, its pet appears here and on your desktop, and stays a little after it ends
          (done 30 seconds, stopped a minute, failed a minute and a half). Drag a pet to move it, click it to
          open the case, right-click for more.
        </p>
      ) : (
        <div className="pets-live">
          {pets.map((p) => <Pet key={p.id} name={p.name} state={p.state} task={p.task} seconds={p.seconds} look="monitor" />)}
        </div>
      )}
      <p className="pets-note pets-private">
        Only work started from this PC is shown, and only on this PC&rsquo;s screen. Case names are not sent anywhere.
      </p>
    </section>
  );
}
