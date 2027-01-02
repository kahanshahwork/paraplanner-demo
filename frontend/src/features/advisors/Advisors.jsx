import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import Modal from "../../components/Modal";
import { useAuth } from "../auth/AuthContext";

export default function Advisors() {
  const [advisors, setAdvisors] = useState([]);
  const [counts, setCounts] = useState({});
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ name: "", email: "", team_id: "" });
  const [teams, setTeams] = useState([]);
  const nav = useNavigate();
  const { user } = useAuth();
  const isOwner = user?.role === "owner";

  const load = async () => {
    const a = await api.listAdvisors();
    setAdvisors(a);
    // ACROSS EVERY TEAM FOR AN OWNER, because list_advisors already returns
    // every team's advisors. Counting one team's clients against all teams'
    // advisors is what showed "0 clients" beside everyone outside whichever
    // team happened to be selected — a wrong number, not a missing one.
    const clients = await api.listClients(undefined, isOwner);
    const c = {};
    clients.forEach((cl) => { c[cl.advisor_id] = (c[cl.advisor_id] || 0) + 1; });
    setCounts(c);
  };
  useEffect(() => { load(); }, [isOwner]);
  // Only an owner may file an advisor into a team other than their own, so only
  // an owner needs the list.
  useEffect(() => {
    if (!isOwner) return;
    api.listTeams().then(setTeams).catch(() => setTeams([]));
  }, [isOwner]);

  const add = async () => {
    if (!form.name.trim()) return;
    await api.createAdvisor(form);
    setForm({ name: "", email: "", team_id: "" });
    setAdding(false);
    load();
  };

  const remove = async (id, e) => {
    e.stopPropagation();
    if (!confirm("Delete this advisor? Their clients remain but become unassigned.")) return;
    await api.deleteAdvisor(id);
    load();
  };

  const row = (a) => (
    <div key={a.advisor_id} className="list-row" style={{ cursor: "pointer" }}
      onClick={() => nav(`/clients?advisor=${a.advisor_id}`)}>
      <div className="avatar-chip">{a.name.slice(0, 2).toUpperCase()}</div>
      <div>
        <div style={{ fontWeight: 600 }}>{a.name}</div>
        <div className="muted" style={{ fontSize: 13 }}>{a.email || "No email"}</div>
      </div>
      <div className="tile-pills">
        <span className="badge badge-blue">{counts[a.advisor_id] || 0} clients</span>
        <span className="badge badge-green">{a.status}</span>
        <span className="spacer" />
        <button className="btn btn-danger btn-sm" onClick={(e) => remove(a.advisor_id, e)}>Delete</button>
      </div>
    </div>
  );

  // Insertion order, which the server already sorted by team then name — so the
  // grouping follows the same order as the list and nothing jumps about.
  // An advisor whose team was deleted still appears, under its own heading,
  // rather than vanishing from the only screen that could fix it.
  const byTeam = new Map();
  advisors.forEach((a) => {
    const key = a.team_id || "";
    if (!byTeam.has(key)) {
      byTeam.set(key, { team_id: key, team_name: a.team_name || "No team", rows: [] });
    }
    byTeam.get(key).rows.push(a);
  });
  const groups = [...byTeam.values()];

  return (
    <>
      <div className="page-head">
        <div>
          <h2 className="page-title">Advisors</h2>
          <p className="page-sub">Manage the advisors whose clients you paraplan for · {advisors.length} total</p>
        </div>
        <div className="spacer" />
        <button className="btn btn-primary" onClick={() => setAdding(true)}>+ Add advisor</button>
      </div>

      {advisors.length === 0 ? (
        <div className="empty">No advisors yet. Add your first advisor to start building client books.</div>
      ) : (
        /* GROUPED BY TEAM, AND ONLY WORTH GROUPING WHEN THERE IS MORE THAN ONE.
           A single-team firm gets the flat list it always had; a heading saying
           "Team" above the only team is noise. A member sees one group and so
           never sees a heading either. */
        groups.length > 1 ? groups.map((g) => (
          <section className="team-group" key={g.team_id || "none"}>
            <header className="team-group-head">
              <h3>{g.team_name}</h3>
              <span className="muted">
                {g.rows.length} {g.rows.length === 1 ? "advisor" : "advisors"} ·{" "}
                {g.rows.reduce((n, a) => n + (counts[a.advisor_id] || 0), 0)} clients
              </span>
            </header>
            <div className="tiles">{g.rows.map(row)}</div>
          </section>
        )) : <div className="tiles">{advisors.map(row)}</div>
      )}

      {adding && (
        <Modal title="Add advisor" onClose={() => setAdding(false)}>
          <div className="field">
            <label className="label">Name</label>
            <input className="input" value={form.name} autoFocus
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
          </div>
          <div className="field">
            <label className="label">Email (optional)</label>
            <input className="input" value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
              />
          </div>
          {/* AN OWNER COULD NOT CHOOSE. The field existed on the request body
              and the server ignored it, so every advisor an owner added landed
              in the owner's own team whatever they intended — which is why the
              firm looked unsegregated however many teams it had. Left blank it
              falls back to the team being viewed, as before. */}
          {isOwner && teams.length > 0 && (
            <div className="field">
              <label className="label">Team</label>
              <select className="input" value={form.team_id}
                onChange={(e) => setForm({ ...form, team_id: e.target.value })}>
                <option value="">— the team you are viewing —</option>
                {teams.map((t) => (
                  <option key={t.team_id} value={t.team_id}>{t.name}</option>
                ))}
              </select>
            </div>
          )}
          <div className="hstack" style={{ justifyContent: "flex-end", marginTop: 8 }}>
            <button className="btn" onClick={() => setAdding(false)}>Cancel</button>
            <button className="btn btn-primary" onClick={add}>Add advisor</button>
          </div>
        </Modal>
      )}
    </>
  );
}
