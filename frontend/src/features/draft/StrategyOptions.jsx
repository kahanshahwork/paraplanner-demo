import { ANSWER, SCORE, VERDICT } from "./drafting";

function Score({ n }) {
  if (n === null || n === undefined) return <em className="dr-pill">No score</em>;
  return <span className="st-score" data-n={n} title={SCORE[n]}>{[0, 1, 2, 3].map((i) => <i key={i} className={i < n ? "on" : ""} />)}<b>{n}</b> {SCORE[n]}</span>;
}
const Facts = ({ facts }) => (facts?.length ? <small>Rests on: {facts.join("; ")}</small> : null);
const Pill = ({ label, v }) => <em className={`dr-pill ${ANSWER[v.answer].tone}`} title={v.reason}>{label}: {ANSWER[v.answer].label}</em>;

/** One row a strategy, one column a goal, so they can be compared; the reasons open below.
    No total is worked out: goals are not equal, and weighing them is the adviser's. */
export default function StrategyOptions({ result, onUse }) {
  const { goals, strategies, interactions, needed_first: needed } = result;
  const name = (id) => strategies.find((s) => s.strategy_id === id)?.name || id;
  const scoreFor = (s, g) => s.goal_fit.find((x) => x.goal_id === g.goal_id);
  return (
    <div className="st-options">
      <div className="st-scroll">
        <table className="dr-table st-matrix">
          <thead><tr><th>Strategy</th><th>Verdict</th><th>Allowed</th><th>In scope</th>
            {goals.map((g) => <th key={g.goal_id}>{g.goal}</th>)}<th /></tr></thead>
          <tbody>{strategies.map((s) => (
            <tr key={s.strategy_id}>
              <td><a href={`#st-${s.strategy_id}`}><strong>{s.name}</strong></a><span>{s.origin === "adviser" ? "Adviser's" : "Suggested by Orin"}</span></td>
              <td><em className={`dr-pill ${VERDICT[s.verdict].tone}`}>{VERDICT[s.verdict].label}</em></td>
              <td><em className={`dr-pill ${ANSWER[s.can_be_done.answer].tone}`}>{ANSWER[s.can_be_done.answer].label}</em></td>
              <td><em className={`dr-pill ${ANSWER[s.in_scope.answer].tone}`}>{ANSWER[s.in_scope.answer].label}</em></td>
              {goals.map((g) => { const x = scoreFor(s, g); return <td key={g.goal_id} className={`st-cell s${x?.score ?? "x"}`} title={x?.reason || ""}>{x?.score ?? "–"}</td>; })}
              <td><button type="button" className="btn btn-sm" onClick={() => onUse(s)} disabled={s.can_be_done.answer === "no"}>Add to flow</button></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="dr-dim">Scores: {SCORE.map((t, i) => `${i} ${t.toLowerCase()}`).join(", ")}.</p>
      {strategies.map((s) => (
        <details key={s.strategy_id} id={`st-${s.strategy_id}`} className="st-detail">
          <summary><strong>{s.name}</strong><span>{s.verdict_reason}</span></summary>
          <p>{s.summary}</p>
          <p className="dr-status"><Pill label="Allowed" v={s.can_be_done} /><Pill label="In scope" v={s.in_scope} /></p>
          <ul className="st-why">
            <li><b>Allowed</b> {s.can_be_done.reason}</li>
            <li><b>Scope</b> {s.in_scope.reason}</li>
            {s.changes && <li><b>Change to make</b> {s.changes}</li>}
          </ul>
          <h4>Against each goal</h4>
          <ul className="st-why">{s.goal_fit.map((x, i) => (
            <li key={i}><b>{goals.find((g) => g.goal_id === x.goal_id)?.goal || x.goal_id}</b> <Score n={x.score} /><p>{x.reason}</p><Facts facts={x.facts} /></li>))}</ul>
          {s.considerations.length > 0 && <><h4>What else bears on it</h4>
            <ul className="st-why">{s.considerations.map((c, i) => <li key={i}><b>{c.name}</b> <em className="dr-pill">{c.effect}</em><p>{c.reason}</p><Facts facts={c.facts} /></li>)}</ul></>}
          {s.needs.length > 0 && <><h4>Needed before it can be advised</h4><ul>{s.needs.map((n, i) => <li key={i}>{n}</li>)}</ul></>}
        </details>
      ))}
      {interactions.length > 0 && <><h4>How they affect each other</h4>
        <ul className="st-why">{interactions.map((x, i) => <li key={i}><b>{(x.between || []).map(name).join(" and ")}</b> <em className="dr-pill">{x.kind}</em><p>{x.reason}</p></li>)}</ul></>}
      {needed.length > 0 && <><h4>What would change this most</h4><ul>{needed.map((n, i) => <li key={i}>{n}</li>)}</ul></>}
    </div>
  );
}
