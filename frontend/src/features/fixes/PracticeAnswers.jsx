import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { dateOf } from "../../lib/datetime";

/** Answers about the practice that later runs are told, each removable when it changes. */
export default function PracticeAnswers({ clientId }) {
  const [list, setList] = useState([]);
  useEffect(() => { if (clientId) api.practiceAnswers(clientId).then((r) => setList(r.answers || [])).catch(() => {}); }, [clientId]);
  if (!list.length) return null;
  const remove = (key) => api.removePracticeAnswer(clientId, key).then((r) => setList(r.answers || [])).catch(() => {});
  return (
    <details className="fx-full no-print">
      <summary>Answers kept about the practice ({list.length})</summary>
      <p className="muted">These are used for every client of this adviser and are not asked again. Remove one when it changes.</p>
      <ul>
        {list.map((a) => (
          <li key={a.key}><b>{a.ask}</b> {a.answer} <span className="muted">({a.by}, {dateOf(a.at)})</span>{" "}
            <button type="button" className="link" onClick={() => remove(a.key)}>Remove</button></li>
        ))}
      </ul>
    </details>
  );
}
