import { useCallback, useEffect, useRef, useState } from "react";
import Pet from "./Pet";
import DesktopPets from "./DesktopPets";
import { PET_STATES, clamp, demoState, demoSeconds, petsEnabled, setPetsEnabled } from "./petLogic";
import { myBuild } from "../../lib/uiBuild";
import "./pets.css";

/**
 * The pet, on its own. A PREVIEW: the sample cases below are invented and nothing
 * here is connected to a real run, so you can see the pet without running a case.
 *
 * What it shows: each case gets its own pet with its name on the screen; a pet can
 * be dragged anywhere on the stage (or moved with the arrow keys); play mode walks
 * three samples through working, done, failed and stopped; and pet mode can be
 * switched off (remembered in this browser).
 */

const SAMPLE = [
  { id: "a", name: "Patel review", task: "Extraction" },
  { id: "b", name: "Anderson SoA draft", task: "Review" },
  { id: "c", name: "Fitzgerald-Montgomery trust restructure, 2026 annual review", task: "Chat reply" },
];
const PET_W = 250, PET_H = 236, GAP = 16;   // the larger look; the other fits inside
const LABEL = { working: "Working", done: "Done", failed: "Failed", stopped: "Stopped" };

export default function PetPreview() {
  const [look, setLook] = useState("monitor");
  const [on, setOn] = useState(() => petsEnabled());
  const [play, setPlay] = useState(true);
  const [clock, setClock] = useState(0);                    // seconds, drives play mode and timers
  const [manual, setManual] = useState({});                 // id -> {state, since}
  const [pos, setPos] = useState(() => Object.fromEntries(SAMPLE.map((c, i) => [c.id, { x: 8 + i * (PET_W + GAP), y: 20 + (i % 2) * 30 }])));
  const stage = useRef(null);
  const drag = useRef(null);

  useEffect(() => {
    const t = setInterval(() => setClock((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);

  const toggleOn = () => { const next = !on; setOn(next); setPetsEnabled(next); };

  const stateOf = (c, i) => (play ? demoState(i, clock) : (manual[c.id]?.state || "working"));
  const secondsOf = (c, i) => (play ? demoSeconds(i, clock)
    : ((manual[c.id]?.state || "working") === "working" ? clock - (manual[c.id]?.since ?? 0) : null));

  const setState = (id, state) => { setPlay(false); setManual((m) => ({ ...m, [id]: { state, since: clock } })); };

  const bounds = useCallback(() => {
    const r = stage.current?.getBoundingClientRect();
    return { w: r ? r.width : 900, h: r ? r.height : 480, left: r ? r.left : 0, top: r ? r.top : 0 };
  }, []);
  const place = useCallback((id, x, y) => {
    const b = bounds();
    setPos((p) => ({ ...p, [id]: { x: clamp(x, 0, b.w - PET_W), y: clamp(y, 0, b.h - PET_H) } }));
  }, [bounds]);

  const onDown = (e, id) => {
    if (e.button != null && e.button !== 0) return;
    const b = bounds();
    drag.current = { id, dx: e.clientX - b.left - pos[id].x, dy: e.clientY - b.top - pos[id].y };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const b = bounds();
    place(d.id, e.clientX - b.left - d.dx, e.clientY - b.top - d.dy);
  };
  const onUp = () => { drag.current = null; };
  const onKey = (e, id) => {
    const step = e.shiftKey ? 40 : 10;
    const move = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (!move) return;
    e.preventDefault();
    place(id, pos[id].x + move[0], pos[id].y + move[1]);
  };

  return (
    <div className="pets">
      <div className="pets-head">
        <h1>Pets <span className="pets-new">New in 0.7.17</span></h1>
        <p className="pets-sub">
          Each job that is running gets its own small pet: Orin at a screen, with the case name on it. It shows on
          your desktop, over your other programs, while the work runs, and tells you when it is done, stopped or
          failed. Below, you can switch the desktop pets on and off and see what is running now; further down is a
          preview with sample cases, where nothing is connected to a real run.
        </p>
        <p className="pets-build">Screens on this page: <code>{myBuild()}</code></p>
      </div>

      <DesktopPets />

      <h2 className="pets-h2">Preview with sample cases</h2>
      <div className="pets-bar">
        <div className="pets-seg" role="group" aria-label="Look">
          <button type="button" className={look === "monitor" ? "on" : ""} onClick={() => setLook("monitor")}>Orin at a monitor</button>
          <button type="button" className={look === "body" ? "on" : ""} onClick={() => setLook("body")}>Orin wears the screen</button>
        </div>
        <button type="button" className="btn" onClick={() => setPlay((p) => !p)}>{play ? "Pause the demo" : "Play the demo"}</button>
        <button type="button" className="btn" onClick={toggleOn} aria-pressed={on}>Sample pets: {on ? "shown" : "hidden"}</button>
      </div>

      <div className="pets-stage" ref={stage} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
        {!on && (
          <div className="pets-off">
            <p>The sample pets are hidden. (This button only affects this preview; the desktop pets are set above.)</p>
            <button type="button" className="btn btn-primary" onClick={toggleOn}>Show the sample pets</button>
          </div>
        )}
        {on && SAMPLE.map((c, i) => (
          <div key={c.id} className="pets-slot" tabIndex={0}
               aria-label={`${c.name}. Drag, or use the arrow keys, to move.`}
               style={{ transform: `translate(${pos[c.id].x}px, ${pos[c.id].y}px)` }}
               onPointerDown={(e) => onDown(e, c.id)} onKeyDown={(e) => onKey(e, c.id)}>
            <Pet name={c.name} task={c.task} state={stateOf(c, i)} seconds={secondsOf(c, i)} look={look} />
          </div>
        ))}
        {on && <div className="pets-hint">Drag a pet anywhere on this stage.</div>}
      </div>

      <div className="card pets-cases">
        <h2>Sample cases</h2>
        <p className="pets-note">Pick a state to see it. Choosing one pauses the demo.</p>
        {SAMPLE.map((c, i) => {
          const s = stateOf(c, i);
          return (
            <div key={c.id} className="pets-case">
              <span className="pets-case-name" title={c.name}>{c.name}</span>
              <span className="pets-case-btns" role="group" aria-label={`State of ${c.name}`}>
                {PET_STATES.map((st) => (
                  <button key={st} type="button" className={`pets-chip${s === st ? " on" : ""}`}
                          onClick={() => setState(c.id, st)}>{LABEL[st]}</button>
                ))}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
