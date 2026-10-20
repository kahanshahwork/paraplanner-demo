import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../auth/AuthContext";
import "./usage.css";

/**
 * Usage — what this firm is actually spending, and on what.
 *
 * WHY IT EXISTS. The only view was the control plane's, and it read
 * `team_8814a57647 · 5 runs · 700,287 tokens` — cumulative across every firm on
 * the Worker. An id is not an answer to "which team is spending this", and a
 * total that mixes five firms together is not an answer to anything.
 *
 * FOUR TABS, BECAUSE THERE ARE FOUR QUESTIONS. What kind of work is costing
 * money, which team, which person, and which model. Each is a different
 * decision — trim a workflow, talk to a team, help someone, or switch models —
 * so each gets its own view rather than one table trying to serve all of them.
 */

const nf = new Intl.NumberFormat();

function tokens(n) {
  if (!n) return "0";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 10_000) return `${Math.round(n / 1000)}k`;
  return nf.format(n);
}

function duration(sec) {
  if (!sec) return "—";
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  return `${(sec / 3600).toFixed(1)}h`;
}

/** Runs, with failures and cancellations kept apart. */
function RunCell({ row }) {
  return (
    <span className="u-runs">
      {nf.format(row.runs)}
      {row.failed > 0 && <em className="u-failed">{row.failed} failed</em>}
      {/* Cancelled is not failed. A person stopping a run they no longer
          needed is the system working; colouring it as a fault would make a
          busy afternoon look like a broken install. */}
      {row.cancelled > 0 && <em className="u-cancelled">{row.cancelled} stopped</em>}
    </span>
  );
}

function Table({ cols, rows, empty }) {
  if (!rows?.length) return <p className="u-empty">{empty}</p>;
  return (
    <table className="u-table">
      <thead>
        <tr>{cols.map((c) => <th key={c.key} className={c.numeric ? "u-num" : ""}>{c.label}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>
            {cols.map((c) => (
              <td key={c.key} className={c.numeric ? "u-num" : ""}>{c.render(r)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function Usage() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [days, setDays] = useState(30);
  const [team, setTeam] = useState("");
  const [tab, setTab] = useState("activity");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setData(await api.getUsage(days, team));
    } catch (err) {
      setError(String(err.message || err));
    }
  }, [days, team]);

  useEffect(() => { load(); }, [load]);

  const t = data?.totals;
  const scopeName = data?.scope === "team"
    ? (data.team_name || "this team")
    : (data?.firm_name || "this firm");

  const TABS = [
    { id: "activity", label: "By activity" },
    ...(data?.scope === "firm" ? [{ id: "teams", label: "By team" }] : []),
    { id: "people", label: "By person" },
    // NO "BY MODEL" TAB, DELIBERATELY. A firm buys an outcome, not a router.
    // Naming the model tells them which service is behind the product, what it
    // costs to run, and that they could buy it directly — none of which is
    // theirs to know, and all of which this tab printed in a monospace font.
  ];

  return (
    <div className="usage">
      <header className="u-head">
        <div>
          <h1>Usage</h1>
          <p className="u-sub">
            What {scopeName} has used over the last {days} days. Counts only —
            no client names or documents are recorded here.
          </p>
        </div>
        <div className="u-controls">
          {data?.can_pick_team && (
            <select className="input u-select" value={team}
                    onChange={(e) => setTeam(e.target.value)}>
              <option value="">Whole firm</option>
              {(data.all_teams || []).map((x) => (
                <option key={x.team_id} value={x.team_id}>{x.name}</option>
              ))}
            </select>
          )}
          <div className="u-days">
            {[7, 30, 90].map((d) => (
              <button key={d} className={"u-day " + (days === d ? "on" : "")}
                      onClick={() => setDays(d)}>{d}d</button>
            ))}
          </div>
        </div>
      </header>

      {error && <div className="u-error">{error}</div>}
      {!data && !error && <p className="u-empty">Loading…</p>}

      {t && (
        <div className="u-cards">
          <div className="u-card"><span>Runs</span><strong>{nf.format(t.runs)}</strong></div>
          <div className="u-card"><span>Tokens in</span><strong>{tokens(t.tokens_in)}</strong></div>
          <div className="u-card"><span>Tokens out</span><strong>{tokens(t.tokens_out)}</strong></div>
          {/* Cached tokens are usually billed at a fraction of the rest, so a
              big number here is good news and worth showing next to the bill. */}
          <div className="u-card"><span>Cached</span><strong>{tokens(t.cached_tokens)}</strong></div>
          <div className="u-card"><span>Model time</span><strong>{duration(t.seconds)}</strong></div>
          {data.scope === "firm" && (
            <div className="u-card"><span>Teams</span><strong>{t.teams ?? 0}</strong></div>
          )}
          <div className="u-card"><span>People</span><strong>{t.people ?? 0}</strong></div>
        </div>
      )}

      {data && (
        <>
          <nav className="u-tabs">
            {TABS.map((x) => (
              <button key={x.id} className={"u-tab " + (tab === x.id ? "on" : "")}
                      onClick={() => setTab(x.id)}>{x.label}</button>
            ))}
          </nav>

          {tab === "activity" && (
            <Table
              empty="Nothing has run yet in this period."
              rows={data.activities}
              cols={[
                { key: "l", label: "Activity", render: (r) => <strong>{r.label}</strong> },
                { key: "r", label: "Runs", render: (r) => <RunCell row={r} /> },
                { key: "ti", label: "Tokens in", numeric: true, render: (r) => tokens(r.tokens_in) },
                { key: "to", label: "Tokens out", numeric: true, render: (r) => tokens(r.tokens_out) },
                { key: "avg", label: "Avg / run", numeric: true,
                  render: (r) => tokens(r.runs ? Math.round(r.tokens / r.runs) : 0) },
                { key: "t", label: "Time", numeric: true, render: (r) => duration(r.seconds) },
              ]} />
          )}

          {tab === "teams" && (
            <Table
              empty="No team has used anything in this period."
              rows={data.teams}
              cols={[
                { key: "n", label: "Team", render: (r) => (
                  <>
                    <strong>{r.name}</strong>
                    {/* Support conversations happen in ids, so the id stays
                        visible under the name rather than replacing it. */}
                    <code className="u-id">{r.team_id}</code>
                  </>
                ) },
                { key: "p", label: "People", numeric: true, render: (r) => r.people },
                { key: "r", label: "Runs", render: (r) => <RunCell row={r} /> },
                { key: "tk", label: "Tokens", numeric: true, render: (r) => tokens(r.tokens) },
                { key: "t", label: "Time", numeric: true, render: (r) => duration(r.seconds) },
              ]} />
          )}

          {tab === "people" && (
            <Table
              empty="Nobody has used anything in this period."
              rows={data.members}
              cols={[
                { key: "n", label: "Person", render: (r) => (
                  <>
                    <strong className={r.exists ? "" : "u-gone"}>{r.name}</strong>
                    <span className="u-sub2">{r.team_name}</span>
                  </>
                ) },
                { key: "r", label: "Runs", render: (r) => <RunCell row={r} /> },
                { key: "tk", label: "Tokens", numeric: true, render: (r) => tokens(r.tokens) },
                { key: "t", label: "Time", numeric: true, render: (r) => duration(r.seconds) },
              ]} />
          )}

          {data.failures?.length > 0 && (
            <section className="u-fails">
              <h2>Recent problems</h2>
              <p className="u-sub">
                The last {data.failures.length} runs that did not finish.
              </p>
              <ul>
                {data.failures.map((f, i) => (
                  <li key={i}>
                    <span className={"badge " + (f.cancelled ? "badge-gray" : "badge-red")}>
                      {f.cancelled ? "stopped" : "failed"}
                    </span>
                    <strong>{f.label}</strong>
                    <span className="u-sub2">{f.who} · {f.team}</span>
                    {f.error && !f.cancelled && <span className="u-err">{f.error}</span>}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}
