import "./runhistory.css";

/* THE ADVISER'S OWN NOTE FOR ONE RUN.
 *
 * An optional box on Extraction and on Initial review. Whatever is written here
 * goes to the model with that run, is kept on that run's record, and is shown
 * beside that run in the history. It is not a chat: each run carries its own
 * note, and a later run with a different note leaves the earlier one as it was.
 *
 * The limit matches the server's (services/run_instruction.py). The box stops
 * the typing at the limit rather than cutting a note short afterwards, because
 * a note that loses its last sentence says something different.
 */
export const RUN_MESSAGE_MAX = 1500;

export default function RunMessage({ value, onChange, disabled, kind }) {
  const left = RUN_MESSAGE_MAX - (value || "").length;
  const what = kind === "review"
    ? "Anything you want the review to look at harder, or to know about this case."
    : "Anything the model should know about these documents — which is which, whose they are, what to take care over.";
  return (
    <div className="rm">
      <label className="rm-label" htmlFor={`rm-${kind}`}>
        Message for this run <span className="muted">(optional)</span>
      </label>
      <textarea
        id={`rm-${kind}`}
        className="rm-box"
        rows={3}
        maxLength={RUN_MESSAGE_MAX}
        value={value}
        disabled={disabled}
        placeholder={what}
        onChange={(e) => onChange(e.target.value)}
      />
      <div className="rm-foot muted">
        <span>
          Sent with this run and kept on it. It guides the model; it is not a source,
          and it does not replace entering a fact in Verify.
        </span>
        <span className={left < 100 ? "rm-low" : ""}>{left.toLocaleString()} left</span>
      </div>
    </div>
  );
}
