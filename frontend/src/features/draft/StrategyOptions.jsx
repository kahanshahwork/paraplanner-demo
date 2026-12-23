import { ANSWER, SCORE, VERDICT } from "./drafting";

function Score({ n }) {
  if (n === null || n === undefined) return <em className="dr-pill">No score</em>;
  return <span className="st-score" data-n={n} title={SCORE[n]}>{[0, 1, 2, 3].map((i) => <i key={i} className={i < n ? "on" : ""} />)}<b>{n}</b> {SCORE[n]}</span>;
}
const Facts = ({ facts }) => (facts?.length ? <small>Rests on: {facts.join("; ")}</small> : null);
const Pill = ({ label, v }) => <em className={`dr-pill ${ANSWER[v.answer].tone}`} title={v.reason}>{label}: {ANSWER[v.answer].label}</em>;

/** One row a strategy, one column a goal, so they can be compared; the reasons open below.
    No total is worked out: goals are not equal, and weighing them is the adviser's. */
const READY = { ready: { label: "Ready", tone: "green" }, depends: { label: "Depends on facts", tone: "amber" }, not_allowed: { label: "Not allowed", tone: "red" } };
const WHY = { adviser: "Given by you", documents: "From the client's documents", proposed: "Proposed, for you to accept" };
const range = (x) => (x?.score_high ? `${x.score}–${x.score_high}` : x?.score ?? "–");

/** A strategy the client's notes already direct is in the advice; it is not added again. */
function Take({ s, onUse, used }) {
  if (s.directed) return <em className="dr-pill">In your notes</em>;
  if (used.includes(s.name)) return <em className="dr-pill green">Added</em>;
  const no = s.can_be_done.answer === "no" || s.readiness === "not_allowed";
  const proposed = s.why?.text && s.why.source === "proposed";
  return (
    <span className="st-take">
      <button type="button" className="btn btn-sm" onClick={() => onUse(s, !proposed)} disabled={no}>Add</button>
      {proposed && <button type="button" className="btn btn-sm" onClick={() => onUse(s, true)} disabled={no || s.switches_product}
                           title={s.switches_product ? "Read the reason, then add it yourself for a switch." : s.why.text}>Add with reason</button>}
    </span>
  );
}

export default function StrategyOptions({ result, onUse, used = [] }) {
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
              <td><em className={`dr-pill ${VERDICT[s.verdict].tone}`}>{VERDICT[s.verdict].label}</em>
                {READY[s.readiness] && <em className={`dr-pill ${READY[s.readiness].tone}`}>{READY[s.readiness].label}</em>}</td>
              <td><em className={`dr-pill ${ANSWER[s.can_be_done.answer].tone}`}>{ANSWER[s.can_be_done.answer].label}</em></td>
              <td><em className={`dr-pill ${ANSWER[s.in_scope.answer].tone}`}>{ANSWER[s.in_scope.answer].label}</em></td>
              {goals.map((g) => { const x = scoreFor(s, g); return <td key={g.goal_id} className={`st-cell s${x?.score ?? "x"}`} title={x?.turns_on ? `${x.reason} Turns on: ${x.turns_on}` : x?.reason || ""}>{range(x)}</td>; })}
              <td><Take s={s} onUse={onUse} used={used} /></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="dr-dim">Scores: {SCORE.map((t, i) => `${i} ${t.toLowerCase()}`).join(", ")}.</p>
      {strategies.map((s) => (
        <details key={s.strategy_id} id={`st-${s.strategy_id}`} className="st-detail">
          <summary><strong>{s.name}</strong><span>{s.verdict_reason}</span></summary>
          <p>{s.summary}</p>
          {s.why?.text && <p><b>Why</b> <em className="dr-pill">{WHY[s.why.source]}</em> {s.why.text}</p>}
          {s.works_if && <p><b>Works if</b> {s.works_if}</p>}
          {s.ruled_out_if && <p><b>Ruled out if</b> {s.ruled_out_if}</p>}
          {s.ask_adviser?.length > 0 && <><h4>Only you would know</h4><ul>{s.ask_adviser.map((q, i) => <li key={i}>{q}</li>)}</ul></>}
          <p className="dr-status"><Pill label="Allowed" v={s.can_be_done} /><Pill label="In scope" v={s.in_scope} /></p>
          <ul className="st-why">
            <li><b>Allowed</b> {s.can_be_done.reason}</li>
            <li><b>Scope</b> {s.in_scope.reason}</li>
            {s.changes && <li><b>Change to make</b> {s.changes}</li>}
          </ul>
          <h4>Against each goal</h4>
          <ul className="st-why">{s.goal_fit.map((x, i) => (
            <li key={i}><b>{goals.find((g) => g.goal_id === x.goal_id)?.goal || x.goal_id}</b> <Score n={x.score} />{x.score_high ? <em className="dr-pill amber">up to {x.score_high}{x.turns_on ? `, turns on ${x.turns_on}` : ""}</em> : null}<p>{x.reason}</p><Facts facts={x.facts} /></li>))}</ul>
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
