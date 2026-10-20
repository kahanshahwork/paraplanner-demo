import { useEffect, useState } from "react";
import "./orin.css";

/**
 * Orin — the assistant's face.
 *
 * SERVED AS <img>, NOT INLINED. Each SVG animates its eyes with a CSS
 * @keyframes block INSIDE the file, and all seven use the same rule names
 * (.oeil0, .oeil1). Inline two of them on one page and the later definition
 * wins for both, so every Orin on screen blinks the same way regardless of
 * mood. An <img> is its own document: the styles cannot leak, the browser
 * caches each file once, and the animation still runs.
 *
 * MOODS ARE CHOSEN, NOT RANDOM. A face that changes for no reason is noise.
 * Each mood below maps to something the app actually knows — waiting, thinking,
 * a result arriving, an error — so the expression carries information rather
 * than decorating the page.
 */

/* Not exported: nothing outside this file uses it, and a non-component
   export here breaks fast refresh for the whole module. Export it the day
   something needs it. */
const MOODS = ["neutral", "attentive", "curious", "excited",
               "surprised", "confused", "sleepy"];

const SIZES = { xs: 20, sm: 28, md: 40, lg: 64, xl: 120, hero: 160 };

export default function Orin({
  mood = "neutral",
  size = "md",
  className = "",
  alt = "",
  bob = false,
}) {
  const px = SIZES[size] || SIZES.md;
  const safe = MOODS.includes(mood) ? mood : "neutral";
  return (
    <img
      src={`/orin/${safe}.svg`}
      width={px}
      height={px}
      /* Empty alt where Orin sits beside text that already says the same
         thing — a screen reader announcing "Orin the assistant" before every
         message would be read as noise, not help. */
      alt={alt}
      aria-hidden={alt ? undefined : "true"}
      className={`orin ${bob ? "orin-bob" : ""} ${className}`.trim()}
      draggable="false"
    />
  );
}

/**
 * Orin greeting a new chat.
 *
 * The empty state of a chat is where somebody decides whether this thing is
 * worth talking to. A blank box with a cursor says nothing; a name and one
 * honest sentence about what it can do says enough to start.
 */
export function OrinGreeting({ name = "Orin", children }) {
  // ROTATES THROUGH THE MOODS, SLOWLY. Seven expressions were drawn; showing one
  // wastes six. Eight seconds is long enough that it reads as a character
  // occasionally shifting rather than an animation demanding attention — a
  // face that changes every second is a distraction on a screen someone is
  // about to type into.
  //
  // Starts on "excited" rather than a random pick, so the first frame is always
  // the welcoming one and the sequence is the same every time. Cycling in a
  // fixed order beats shuffling: repeats look like a glitch.
  const cycle = ["excited", "curious", "attentive", "surprised",
                 "neutral", "confused", "sleepy"];
  const [i, setI] = useState(0);

  useEffect(() => {
    // Respect the system setting. Anyone who has asked for less motion gets
    // the first mood and no changes at all.
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (still) return;
    const t = setInterval(() => setI((n) => (n + 1) % cycle.length), 8000);
    return () => clearInterval(t);
  }, [cycle.length]);

  return (
    <div className="orin-greet">
      <Orin mood={cycle[i]} size="hero" bob alt="" />
      <h2 className="orin-greet-title">Hi, I'm {name}</h2>
      <p className="orin-greet-sub">
        {children || (
          <>
            Your paraplanning assistant. Ask me about a client's situation, a
            requirement, or how to word something — and attach a case when you
            want me working from its approved client information.
          </>
        )}
      </p>
    </div>
  );
}

/**
 * Orin while a reply is being written.
 *
 * "Attentive" rather than a spinner: a spinner says the machine is busy, a
 * face that is listening says the conversation is still yours.
 */
export function OrinThinking({ label = "Orin is thinking…" }) {
  return (
    <div className="orin-thinking" role="status" aria-live="polite">
      <Orin mood="attentive" size="sm" bob alt="" />
      <span>{label}</span>
    </div>
  );
}
