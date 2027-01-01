import { useEffect, useState } from "react";
import { FileText } from "lucide-react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { api } from "../../api/client";
import Modal from "../../components/Modal";
import DeleteDialog from "../../components/DeleteDialog";
import { useAuth } from "../auth/AuthContext";
import { created } from "../../lib/datetime";

const caseStatusBadge = {
  created: "badge-gray",
  extracting: "badge-amber",
  extracted: "badge-blue",
  verified: "badge-green",
  soa_generated: "badge-green",
};

export default function ClientDetail() {
  const { clientId } = useParams();
  const { user } = useAuth();
  const isOwner = user?.role === "owner";
  const [confirmCase, setConfirmCase] = useState(null);
  const [client, setClient] = useState(null);
  const [cases, setCases] = useState([]);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ year: String(new Date().getFullYear()), name: "" });
  const nav = useNavigate();

  const load = async () => {
    setClient(await api.getClient(clientId));
    setCases(await api.listCases(clientId));
  };
  useEffect(() => { load(); }, [clientId]);

  const add = async () => {
    if (!form.name.trim() || !form.year.trim()) return;
    const created = await api.createCase(clientId, { client_id: clientId, ...form });
    setAdding(false);
    setForm({ year: String(new Date().getFullYear()), name: "" });
    nav(`/clients/${clientId}/cases/${created.case_id}`);
  };

  // The bare confirm() that used to be here would now fail outright: the
  // server requires the case name typed exactly, and refuses anyone but the
  // owner. It also said "this cannot be undone", which is no longer true — a
  // backup is written before anything is removed.
  const removeCase = (c, e) => {
    e.stopPropagation();
    setConfirmCase(c);
  };

  if (!client) return <div className="empty">Loading…</div>;

  const byYear = {};
  cases.forEach((c) => { (byYear[c.year] ||= []).push(c); });
  const years = Object.keys(byYear).sort().reverse();

  return (
    <>
      <div className="crumb">
        <Link to="/clients">← All clients</Link>
      </div>

      <div className="card" style={{ padding: 24, marginBottom: 24 }}>
        <div className="hstack">
          <div className="avatar-chip" style={{ width: 56, height: 56, fontSize: 18, borderRadius: 16 }}>
            {client.display_name.slice(0, 2).toUpperCase()}
          </div>
          <div>
            <h2 style={{ margin: 0, fontSize: 22 }}>{client.display_name}</h2>
            <div className="hstack" style={{ marginTop: 6 }}>
              <span className={`badge badge-${client.status === "active" ? "green" : "gray"}`}>{client.status}</span>
              <span className="muted">{[client.mobile || "No mobile", created(client.created_at)].filter(Boolean).join(" · ")}</span>
            </div>
          </div>
        </div>
      </div>

      <div className="page-head" style={{ margin: "0 0 20px" }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 18 }}>Cases</h3>
          <p className="page-sub">Each case is one SoA engagement — upload documents, verify, generate.</p>
        </div>
        <div className="spacer" />
        <button className="btn btn-primary" onClick={() => setAdding(true)}>+ New case</button>
      </div>

      {cases.length === 0 ? (
        <div className="empty">No cases yet. Create a case to begin document extraction.</div>
      ) : (
        years.map((year) => (
          <div key={year} style={{ marginBottom: 24 }}>
            <div className="year-head">{year}</div>
            <div className="tiles">
              {byYear[year].map((c) => (
                <div key={c.case_id} className="list-row" style={{ cursor: "pointer" }}
                  onClick={() => nav(`/clients/${clientId}/cases/${c.case_id}`)}>
                  <div className="avatar-chip"><FileText size={17} aria-hidden="true" /></div>
                  <div>
                    <div style={{ fontWeight: 600 }}>{c.name}</div>
                    <div className="muted" style={{ fontSize: 13 }}>
                      {[c.ccm_version > 0 ? `CCM v${c.ccm_version}` : "No CCM yet", created(c.created_at)].filter(Boolean).join(" · ")}
                    </div>
                  </div>
                  <div className="tile-pills">
                  <span className={`badge ${caseStatusBadge[c.status] || "badge-gray"}`}>
                    {c.status.replace("_", " ")}
                  </span>
                  <span className="spacer" />
                  {/* Owner only. A button that always answers 403 teaches
                      people to distrust the buttons that do work. */}
                  {isOwner && (
                    <button className="btn btn-danger btn-sm"
                            onClick={(e) => removeCase(c, e)}>Delete</button>
                  )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))
      )}

      {adding && (
        <Modal title="New case" onClose={() => setAdding(false)}>
          <div className="hstack">
            <div className="field" style={{ width: 120 }}>
              <label className="label">Year</label>
              <input className="input" value={form.year}
                onChange={(e) => setForm({ ...form, year: e.target.value })} />
            </div>
            <div className="field" style={{ flex: 1 }}>
              <label className="label">Case name</label>
              <input className="input" autoFocus value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="e.g. Retirement SoA" />
            </div>
          </div>
          <div className="hstack" style={{ justifyContent: "flex-end", marginTop: 8 }}>
            <button className="btn" onClick={() => setAdding(false)}>Cancel</button>
            <button className="btn btn-primary" onClick={add}>Create & continue</button>
          </div>
        </Modal>
      )}
    <DeleteDialog
      open={!!confirmCase}
      itemKind="case"
      itemName={confirmCase?.name || ""}
      warning="The uploaded documents, the extraction, the review and the approved client information all go with it."
      onCancel={() => setConfirmCase(null)}
      onConfirm={async (typed) => {
        await api.deleteCase(clientId, confirmCase.case_id, typed);
        setConfirmCase(null);
        load();
      }}
    />
    </>
  );
}
