import { useEffect, useState } from "react";
import "./working.css";

/**
 * What to look at while a model is thinking.
 *
 * WHY THIS EXISTS
 * These runs are long — an extraction over a dozen documents or an SoA draft can
 * take several minutes. A frozen screen with a spinner gives a person nothing to
 * judge, so they wonder whether it has hung, click again, or refresh and lose
 * the run. The lines rotate so the screen is visibly alive, and they name the
 * stage so the wait feels accounted for rather than merely endured.
 *
 * WHY THE LINES ARE HONEST, NOT DECORATIVE
 * Each one describes something the task genuinely does. Inventing steps — a
 * fake "checking compliance" on a job that checks nothing of the sort — would
 * be lying to somebody who is trusting the output with a client's file.
 * Cheerful is fine; untrue is not.
 *
 * The tone stays light because the wait is dull, not because the work is
 * trivial.
 */

const LINES = {
  extraction: [
    "Opening the documents…",
    "Reading every page, twice…",
    "This is the slow bit — go and put the kettle on.",
    "Still reading. Long documents are long.",
    "Meditate a bit — it's good for your brain. Incase you use it.",
    "Thanks for contributing to my evolution.",
    "You could make a coffee. I'll pretend I didn't suggest it.",
    "Still reading. Please resist the urge to refresh.",
  ],
  review: [
    "Taking a closer look Connecting the dots…",
    "Checking that everything agrees with everything else…",
    "Looking for anything unusual…",
    "Separating the useful bits from the noise…",
    "This is where I pretend to be a detective.",
    "You could stare at the screen. It won't make me faster.",
    "Your brain uses roughly 20% of your body's energy, you don't worry.",
    "Still thinking. The neurons have been notified.",
    "Checking twice. Trust issues are useful.",
    "Almost through. You may resume your coffee.",
  ],
  compliance: [
    "Reading the document from start to finish…",
    "Looking for each requirement in turn…",
    "Tracing figures back to the client information…",
    "Reading the footnotes, because somebody should…",
    "Still going. Long documents are long.",
  ],
  soa: [
    "Reading the case notes…",
    "Getting the client's situation straight…",
    "Thanks this will helpful for Robo advisors when we take over humanity.",
    "Drafting — this one takes a while, it's a long document.",
    "Doing your work, thank me later.",
    "Checking it reads like a person wrote it…",
    "I know it's taking long, since I cant copy paste like you guys do.",
    "Almost done. Reading it back.",
  ],
  roa: [
    "Reading the earlier advice…",
    "Working out what has changed since…",
    "Checking whether a record of advice is allowed here…",
    "Drafting. It's a long document, so this one takes a while.",
  ],
  chat: [
    "Thinking…",
    "Considering the question…",
    "Putting that in order…",
    "One moment…",
  ],
};

// Chat replies arrive in seconds, so its lines rotate faster. A message that
// changes every six seconds during a four-second wait is never seen at all.
const EVERY = { extraction: 6000, review: 5000, compliance: 6000, soa: 6000, roa: 6000, chat: 2600 };

export default function Working({ task = "chat", label }) {
  const lines = LINES[task] || LINES.chat;
  const [i, setI] = useState(0);
  const [shown, setShown] = useState(true);

  useEffect(() => {
    const t = setInterval(() => {
      // Faded out, swapped, faded back in — a line that snaps between texts
      // reads as a glitch rather than as progress.
      setShown(false);
      setTimeout(() => {
        setI((n) => (n + 1) % lines.length);
        setShown(true);
      }, 260);
    }, EVERY[task] || 4000);
    return () => clearInterval(t);
  }, [task, lines.length]);

  return (
    <div className="working" role="status" aria-live="polite">
      <div className="working-dots" aria-hidden="true">
        <span /><span /><span />
      </div>
      <p className={"working-line" + (shown ? " is-in" : "")}>
        {label || lines[i]}
      </p>
    </div>
  );
}
