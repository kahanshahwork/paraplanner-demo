/** The sums the app did for this draft, each with its inputs, working and the rules used. */
export default function Figures({ calculations }) {
  return (
    <section className="dr-card">
      <p className="dr-dim">The app did these sums from the figures in the client information and the dated rules.
        Check the inputs: a wrong input gives a wrong answer.</p>
      {calculations.map((c) => (
        <details key={c.id} className="dr-figure">
          <summary>
            <b>{c.title}</b> {c.for && `· ${c.for}`} · {c.year}
            {c.example && <em className="dr-pill amber">Example only</em>}
            {c.state !== "done" && <em className="dr-pill red">Not calculated</em>}
          </summary>
          {c.purpose && <p className="dr-dim">{c.purpose}</p>}
          {c.state !== "done" ? <p>Not calculated: {c.why}.</p> : (
            <>
              <table className="dr-table"><tbody>
                {c.results.map(([name, value]) => <tr key={name}><td>{name}</td><td>{value}</td></tr>)}
              </tbody></table>
              <p className="dr-dim">Working</p>
              <ul>{c.working.map((line) => <li key={line}>{line}</li>)}</ul>
              {c.basis && <p className="dr-dim">{c.basis}</p>}
              {c.rules?.length > 0 && <p className="dr-dim">Rules used: {c.rules.map((r) =>
                `${r.topic}${r.checked ? ` (checked ${r.checked})` : ""}`).join("; ")}.</p>}
            </>
          )}
          {c.inputs?.length > 0 && (
            <>
              <p className="dr-dim">Inputs</p>
              <ul>{c.inputs.map((i, n) => <li key={n}>{i.name}: {i.value}{i.source && <span className="dr-dim"> ({i.source})</span>}</li>)}</ul>
            </>
          )}
        </details>
      ))}
    </section>
  );
}
