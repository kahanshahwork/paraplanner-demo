import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import Modal from "../../components/Modal";
import DeleteDialog from "../../components/DeleteDialog";
import { useAuth } from "../auth/AuthContext";
import { created } from "../../lib/datetime";

const statusBadge = (s) =>
  s === "active" ? "badge-green" : "badge-gray";

export default function Clients() {
  const { user } = useAuth();
  const isOwner = user?.role === "owner";
  const [confirmClient, setConfirmClient] = useState(null);
  const [clients, setClients] = useState([]);
  const [advisors, setAdvisors] = useState([]);
  const [params, setParams] = useSearchParams();
  const advisorFilter = params.get("advisor") || "";
  const [query, setQuery] = useState("");
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ display_name: "", advisor_id: "", mobile: "", email: "", status: "active" });
  const nav = useNavigate();

  const load = async () => {
    setAdvisors(await api.listAdvisors());
    // An owner sees the whole firm. The server enforces that — asking for it
    // as anyone else quietly returns your own team, which is the right
    // outcome: the scope is not theirs to widen.
    setClients(await api.listClients(advisorFilter || undefined, isOwner));
  };
  useEffect(() => { load(); }, [advisorFilter, isOwner]);

  const advisorName = (id) => advisors.find((a) => a.advisor_id === id)?.name || "Unassigned";
  // The client row carries its own team when the list spans several. Falling
  // back to the advisor's team keeps a single-team response labelled too,
  // rather than showing a blank where every other row has a name.
  const teamName = (c) =>
    c.team_name || advisors.find((a) => a.advisor_id === c.advisor_id)?.team_name || "";

  const filtered = clients.filter((c) =>
    c.display_name.toLowerCase().includes(query.toLowerCase()) ||
    (c.mobile || "").includes(query)
  );

  const clientRow = (c) => (
    <div key={c.client_id} className="list-row" style={{ cursor: "pointer" }}
      onClick={() => nav(`/clients/${c.client_id}`)}>
      <div className="avatar-chip">{c.display_name.slice(0, 2).toUpperCase()}</div>
      <div>
        <div style={{ fontWeight: 600 }}>{c.display_name}</div>
        <div className="muted" style={{ fontSize: 13 }}>
          {[advisorName(c.advisor_id), c.mobile, created(c.created_at)].filter(Boolean).join(" · ")}
        </div>
      </div>
      <div className="spacer" />
      <span className={`badge ${statusBadge(c.status)}`}>{c.status}</span>
      {isOwner && (
        <button className="btn btn-danger btn-sm"
                onClick={(e) => remove(c, e)}>Delete</button>
      )}
    </div>
  );

  const _byTeam = new Map();
  filtered.forEach((c) => {
    const key = c.team_id || "";
    if (!_byTeam.has(key)) {
      _byTeam.set(key, { team_id: key, team_name: teamName(c) || "No team", rows: [] });
    }
    _byTeam.get(key).rows.push(c);
  });
  const clientGroups = [..._byTeam.values()];

  const add = async () => {
    if (!form.display_name.trim() || !form.advisor_id) return;
    await api.createClient(form);
    setForm({ display_name: "", advisor_id: "", mobile: "", email: "", status: "active" });
    setAdding(false);
    load();
  };

  // Was a bare confirm() and an unguarded delete — which any member could
  // reach. The server now requires the client's name typed exactly and refuses
  // anyone but the owner, and it writes a backup before removing anything, so
  // "cannot be undone" was no longer the right thing to tell someone either.
  const remove = (c, e) => {
    e.stopPropagation();
    setConfirmClient(c);
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h2 className="page-title">Clients</h2>
          <p className="page-sub">
            {advisorFilter ? `Clients of ${advisorName(advisorFilter)}` : "Manage your client book"} · {clients.length} total
          </p>
        </div>
        <div className="spacer" />
        <button className="btn btn-primary" onClick={() => setAdding(true)}>+ Add client</button>
      </div>

      <div className="card" style={{ padding: 16, marginBottom: 20 }}>
        <div className="hstack">
          <input className="input" placeholder="Search by name or mobile…" value={query}
            onChange={(e) => setQuery(e.target.value)} />
          <select className="input" style={{ maxWidth: 220 }} value={advisorFilter}
            onChange={(e) => {
              const v = e.target.value;
              setParams(v ? { advisor: v } : {});
            }}>
            <option value="">All advisors</option>
            {advisors.map((a) => <option key={a.advisor_id} value={a.advisor_id}>{a.name}</option>)}
          </select>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="empty">No clients match. Add a client to get started.</div>
      ) : (
        /* Grouped only when the list actually spans more than one team, so a
           single-team firm keeps the flat list it has always had. */
        clientGroups.length > 1 ? clientGroups.map((g) => (
          <section className="team-group" key={g.team_id || "none"}>
            <header className="team-group-head">
              <h3>{g.team_name}</h3>
              <span className="muted">
                {g.rows.length} {g.rows.length === 1 ? "client" : "clients"}
              </span>
            </header>
            <div className="card">{g.rows.map(clientRow)}</div>
          </section>
        )) : <div className="card">{filtered.map(clientRow)}</div>
      )}

      {adding && (
        <Modal title="Add client" onClose={() => setAdding(false)}>
          <div className="field">
            <label className="label">Name</label>
            <input className="input" autoFocus value={form.display_name}
              onChange={(e) => setForm({ ...form, display_name: e.target.value })}
              />
          </div>
          <div className="field">
            <label className="label">Advisor</label>
            <select className="input" value={form.advisor_id}
              onChange={(e) => setForm({ ...form, advisor_id: e.target.value })}>
              <option value="">Select advisor…</option>
              {advisors.map((a) => <option key={a.advisor_id} value={a.advisor_id}>{a.name}</option>)}
            </select>
          </div>
          <div className="hstack">
            <div className="field" style={{ flex: 1 }}>
              <label className="label">Mobile</label>
              <input className="input" value={form.mobile}
                onChange={(e) => setForm({ ...form, mobile: e.target.value })} />
            </div>
            <div className="field" style={{ flex: 1 }}>
              <label className="label">Status</label>
              <select className="input" value={form.status}
                onChange={(e) => setForm({ ...form, status: e.target.value })}>
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
              </select>
            </div>
          </div>
          <div className="hstack" style={{ justifyContent: "flex-end", marginTop: 8 }}>
            <button className="btn" onClick={() => setAdding(false)}>Cancel</button>
            <button className="btn btn-primary" onClick={add}>Add client</button>
          </div>
        </Modal>
      )}
    <DeleteDialog
      open={!!confirmClient}
      itemKind="client"
      itemName={confirmClient?.display_name || ""}
      warning="Every case for this client goes too — documents, extractions, reviews and approved client information."
      onCancel={() => setConfirmClient(null)}
      onConfirm={async (typed) => {
        await api.deleteClient(confirmClient.client_id, typed);
        setConfirmClient(null);
        load();
      }}
    />
    </>
  );
}
