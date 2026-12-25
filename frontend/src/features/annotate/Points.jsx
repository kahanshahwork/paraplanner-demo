import { points } from "./words";

/** Words shown as points. One point alone is a line, not a list. */
export default function Points({ text = "", list = null }) {
  const all = list || points(text);
  if (!all.length) return null;
  return all.length === 1 ? <p>{all[0]}</p> : <ul>{all.map((p, i) => <li key={i}>{p}</li>)}</ul>;
}
