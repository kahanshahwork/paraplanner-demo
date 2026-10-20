import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import { useAuth } from "../auth/AuthContext";
import { whenShort, stamp } from "../../lib/datetime";

function StatCard({ label, value, tone, hint }) {
  return (
    <div className="card stat">
      <span className="stat-label">{label}</span>
      <span className={`stat-value tone-${tone}`}>{value}</span>
      <span className="stat-hint">{hint}</span>
    </div>
  );
}

export default function Dashboard() {
  const [advisors, setAdvisors] = useState([]);
  const [clients, setClients] = useState([]);
  // The five cases worked on most recently, newest first, and what was last done.
  const [recent, setRecent] = useState(null);       // null = loading
  const nav = useNavigate();
  const { user } = useAuth();
  const isOwner = user?.role === "owner";

  useEffect(() => {
    api.listAdvisors().then(setAdvisors).catch(() => {});
    // THE HEADLINE NUMBERS WERE A MIXTURE. Advisors came from every team while
    // clients came from one, so "TOTAL CLIENTS" was one team's figure sitting
    // beside the whole firm's advisor count, with nothing saying either.
    api.listClients(undefined, isOwner).then(setClients).catch(() => {});
    api.recentCases(5, isOwner).then((r) => setRecent(r.cases || [])).catch(() => setRecent([]));
  }, [isOwner]);

  const active = clients.filter((c) => c.status === "active").length;

  // Per team, so the firm's shape is on the page rather than inferred from four
  // totals. Built from the advisors list because every advisor belongs to
  // exactly one team, which is what gives each client beneath them a team.
  const teamRows = (() => {
    const m = new Map();
    advisors.forEach((a) => {
      const key = a.team_id || "";
      if (!m.has(key)) {
        m.set(key, { team_id: key, name: a.team_name || "No team",
                     advisors: 0, clients: 0, active: 0 });
      }
      m.get(key).advisors += 1;
    });
    clients.forEach((c) => {
      const a = advisors.find((x) => x.advisor_id === c.advisor_id);
      const key = c.team_id || a?.team_id || "";
      if (!m.has(key)) {
        m.set(key, { team_id: key, name: c.team_name || a?.team_name || "No team",
                     advisors: 0, clients: 0, active: 0 });
      }
      const row = m.get(key);
      row.clients += 1;
      if (c.status === "active") row.active += 1;
    });
    return [...m.values()];
  })();

  return (
    <>
      <div className="grid-cards" style={{ marginBottom: 24 }}>
        <StatCard label="ACTIVE ADVISORS" value={advisors.length} tone="blue" hint="Managing client books" />
        <StatCard label="TOTAL CLIENTS" value={clients.length} tone="green" hint="Across all advisors" />
        {/* THE LEADS CARD IS GONE WITH THE STATUS IT COUNTED. It described a
            sales pipeline this app does not have — nothing converted a lead,
            nothing changed when one became a client, and "lead" was the DEFAULT,
            so the card mostly counted clients nobody had thought to relabel. */}
        <StatCard label="ACTIVE CLIENTS" value={active} tone="green" hint="Engaged" />
        <StatCard label="INACTIVE" value={clients.length - active} tone="gray" hint="Not currently engaged" />
      </div>

      <div className="card panel" style={{ marginBottom: 24 }}>
        <div className="panel-head">
          <h3>Recently worked on</h3>
        </div>
        {recent === null ? (
          <div className="panel-empty">Loading…</div>
        ) : recent.length === 0 ? (
          <div className="panel-empty">Nothing worked on yet. Open a client and start a case.</div>
        ) : (
          recent.map((r) => (
            <div key={r.case_id} className="list-row" style={{ cursor: "pointer" }}
              onClick={() => nav(`/clients/${r.client_id}/cases/${r.case_id}`)}>
              <div className="avatar-chip">{(r.client_name || "?").slice(0, 2).toUpperCase()}</div>
              <div style={{ minWidth: 0 }}>
                <div style={{ fontWeight: 600 }}>
                  {r.client_name}
                  <span className="muted" style={{ fontWeight: 400 }}> · {r.case_name}{r.year ? ` (${r.year})` : ""}</span>
                </div>
                <div className="muted" style={{ fontSize: 13 }}>
                  {r.what}
                  {teamRows.length > 1 && r.team_name ? ` · ${r.team_name}` : ""}
                </div>
              </div>
              <div className="spacer" />
              <span className="muted" style={{ fontSize: 13, whiteSpace: "nowrap" }} title={stamp(r.at)}>
                {whenShort(r.at)}
              </span>
            </div>
          ))
        )}
      </div>

      {/* Only when the firm actually has more than one team. On a single-team
          firm this is the four cards above restated, which is clutter. */}
      {teamRows.length > 1 && (
        <div className="card panel" style={{ marginBottom: 24 }}>
          <div className="panel-head">
            <h3>By team</h3>
            <button className="btn btn-ghost btn-sm" onClick={() => nav("/advisors")}>View all →</button>
          </div>
          {teamRows.map((t) => (
            <div key={t.team_id || "none"} className="list-row">
              <div className="avatar-chip">{(t.name || "?").slice(0, 2).toUpperCase()}</div>
              <div>
                <div style={{ fontWeight: 600 }}>{t.name}</div>
                <div className="muted" style={{ fontSize: 13 }}>
                  {t.advisors} {t.advisors === 1 ? "advisor" : "advisors"}
                </div>
              </div>
              <div className="spacer" />
              <span className="badge badge-blue">{t.clients} clients</span>
              <span className="badge badge-green">{t.active} active</span>
            </div>
          ))}
        </div>
      )}

      <div className="dash-two">
        <div className="card panel">
          <div className="panel-head">
            <h3>Advisors</h3>
            <button className="btn btn-ghost btn-sm" onClick={() => nav("/advisors")}>View all →</button>
          </div>
          {advisors.length === 0 ? (
            <div className="panel-empty">No advisors yet. Add one to begin.</div>
          ) : (
            advisors.slice(0, 5).map((a) => (
              <div key={a.advisor_id} className="list-row" onClick={() => nav(`/clients?advisor=${a.advisor_id}`)} style={{ cursor: "pointer" }}>
                <div className="avatar-chip">{a.name.slice(0, 2).toUpperCase()}</div>
                <div>
                  <div style={{ fontWeight: 600 }}>{a.name}</div>
                  <div className="muted" style={{ fontSize: 13 }}>{a.email || "—"}</div>
                </div>
                <div className="spacer" />
                <span className="badge badge-green">{a.status}</span>
              </div>
            ))
          )}
        </div>

        <div className="card panel">
          <div className="panel-head">
            <h3>Recent clients</h3>
            <button className="btn btn-ghost btn-sm" onClick={() => nav("/clients")}>View all →</button>
          </div>
          {clients.length === 0 ? (
            <div className="panel-empty">No clients yet.</div>
          ) : (
            clients.slice(-5).reverse().map((c) => (
              <div key={c.client_id} className="list-row" onClick={() => nav(`/clients/${c.client_id}`)} style={{ cursor: "pointer" }}>
                <div className="avatar-chip">{c.display_name.slice(0, 2).toUpperCase()}</div>
                <div style={{ fontWeight: 600 }}>{c.display_name}</div>
                <div className="spacer" />
                <span className={`badge badge-${c.status === "active" ? "green" : "gray"}`}>{c.status}</span>
              </div>
            ))
          )}
        </div>
      </div>
    </>
  );
}
