import OrinWork from "./OrinWork";

/**
 * The model is reasoning: shown, never read out. The server sends only a signal that
 * it is, so there is no reasoning text to show (backend/app/services/reasoning_signal.py).
 */
export default function ReasoningPulse({ since, lastAt, small }) {
  if (!since) return null;
  return <OrinWork label="Orin is reasoning" since={since} lastAt={lastAt} small={small} />;
}
