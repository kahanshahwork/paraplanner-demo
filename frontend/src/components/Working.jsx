import "./working.css";

/**
 * A model is at work: three moving dots and nothing to read.
 *
 * Lines of text used to rotate here. They told a person nothing about the run, so
 * they are gone. Words appear only when there is something true to say, passed as
 * `label` (for example, that nothing has arrived for two minutes).
 */
export default function Working({ label }) {
  return (
    <div className="working" role="status" aria-live="polite">
      <div className="working-dots" aria-hidden="true">
        <span /><span /><span />
      </div>
      <p className={label ? "working-line" : "working-sr"}>{label || "Working"}</p>
    </div>
  );
}
