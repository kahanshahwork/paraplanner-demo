import { useEffect, useState } from "react";
import { petMood, petStatus, petGlyph, cleanName, isLongName, elapsed } from "./petLogic";
import "./pet.css";

/**
 * One pet: Orin at a little screen with a case's name on it.
 *
 *   state   working | done | failed | stopped        (what the app knows)
 *   name    the case; a long one scrolls, the full name is the hover text
 *   task    what is running ("Extraction", "Review", ...), optional
 *   seconds how long it has been working, optional
 *   look    "monitor"  Orin sits behind a small monitor and types
 *           "body"     Orin wears the screen on his front
 *
 * DRAWN, NOT PHOTOGRAPHED. The screen, bezel and paws are CSS; Orin is the
 * existing mascot (public/orin/<mood>.svg), served as <img> for the same reason
 * Orin.jsx gives: each SVG carries its own animation rules, and as an <img> they
 * cannot leak into one another when several pets are on screen.
 *
 * NOTHING IS SENT ANYWHERE. A pet shows a name that is already on this PC.
 */
export default function Pet({ name, state = "working", task = "", seconds = null, look = "monitor" }) {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (state !== "working") return undefined;
    const t = setInterval(() => setTick((n) => n + 1), 3500);
    return () => clearInterval(t);
  }, [state]);

  const shown = cleanName(name);
  const long = isLongName(shown);
  const time = state === "working" ? elapsed(seconds) : "";
  const glyph = petGlyph(state);
  const kind = look === "body" ? "body" : "monitor";

  const screen = (
    <div className="pet-screen">
      <div className="pet-status">
        {glyph && <b className="pet-glyph">{glyph}</b>}
        <span>{petStatus(state)}</span>
        {state === "working" && <span className="pet-dots" aria-hidden="true"><i /><i /><i /></span>}
        {time && <span className="pet-time">{time}</span>}
      </div>
      <div className={`pet-name${long ? " pet-long" : ""}`}>
        {long
          ? <span className="pet-marq"><span>{shown}</span><span aria-hidden="true">{shown}</span></span>
          : <span>{shown}</span>}
      </div>
      {task ? <div className="pet-task">{task}</div> : null}
      {state === "working" && <div className="pet-bar" aria-hidden="true" />}
    </div>
  );

  return (
    <div className={`pet pet-${kind} pet-${state}`} role="img"
         aria-label={`${shown}: ${petStatus(state).toLowerCase()}`} title={shown}>
      <img className="pet-blob" src={`/orin/${petMood(state, tick)}.svg`} alt="" draggable="false" aria-hidden="true" />
      {kind === "monitor" ? (
        <>
          <div className="pet-mon">
            <div className="pet-bezel">{screen}<i className="pet-led" /></div>
            <div className="pet-neck" />
            <div className="pet-base" />
          </div>
          <div className="pet-paws" aria-hidden="true"><i /><i /></div>
        </>
      ) : (
        <div className="pet-belly">{screen}</div>
      )}
    </div>
  );
}
