import { useState } from "react";
import { api } from "../../api/client";

const NO_CLOUD = { endpoint: "", bucket: "", key_id: "", secret: "" };
const CLOUD_BOXES = [["endpoint", "Endpoint", "ends in .r2.cloudflarestorage.com"], ["bucket", "Bucket name", ""],
  ["key_id", "Access Key ID", ""], ["secret", "Secret Access Key", ""]];

/** Who cases can be sent to: add one, check their code, remove one. */
export default function Advisers({ advisers, storeSet, busy, run, refresh }) {
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [where, setWhere] = useState("r2");
  const [store, setStore] = useState("");
  const [cloud, setCloud] = useState(NO_CLOUD);
  const [code, setCode] = useState("");
  const ready = name.trim() && (where === "folder" ? storeSet || store.trim() : Object.values(cloud).every((v) => v.trim()));

  const invite = (e) => {
    e.preventDefault();
    run(async () => {
      const place = where === "r2" ? cloud : { store: store.trim() };
      setCode((await api.inviteAdviser({ adviser: name.trim(), ...place })).invite);
      setName(""); setCloud(NO_CLOUD); setAdding(false);
      await refresh();
    });
  };

  return (
    <section className="card share-card">
      <div className="share-head">
        <h3>Advisers</h3>
        <div className="spacer" />
        <button type="button" className="btn" onClick={() => { setAdding((a) => !a); setCode(""); }}>
          {adding ? "Cancel" : "Add an adviser"}
        </button>
      </div>

      {!advisers.length && !adding && <p className="muted">No advisers yet. Add one to start sending cases.</p>}
      {advisers.map((a) => (
        <div className="share-row share-person" key={a.id}>
          <b>{a.name}</b>
          {a.status === "invited" && <span className="badge badge-gray">Invite not accepted yet</span>}
          {a.status === "check" && (
            <>
              <span>Ask them for their code. It must be</span>
              <code className="share-code">{a.code}</code>
              <button type="button" className="btn btn-sm btn-primary" disabled={busy}
                      onClick={() => run(async () => { await api.confirmAdviser(a.id); await refresh(); })}>It matches</button>
            </>
          )}
          {a.status === "paired" && <span className="badge badge-green">Code checked</span>}
          <div className="spacer" />
          <button type="button" className="btn btn-sm btn-ghost" disabled={busy}
                  onClick={() => window.confirm(`Remove ${a.name}? Every case shared with them stops being shared, and they will need a new invite.`) &&
                    run(async () => { await api.removeAdviser(a.id); await refresh(); })}>Remove</button>
        </div>
      ))}

      {adding && (
        <form className="share-form" onSubmit={invite}>
          <label>Adviser's name
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>How files travel
            <select className="input" value={where} onChange={(e) => setWhere(e.target.value)}>
              <option value="r2">Through Cloudflare R2</option>
              <option value="folder">Through a folder on this PC (testing)</option>
            </select>
          </label>
          {where === "folder" && (
            <label className="share-wide">Folder
              <input className="input" placeholder={storeSet ? "Same as last time" : ""} value={store} onChange={(e) => setStore(e.target.value)} />
            </label>
          )}
          {where === "r2" && CLOUD_BOXES.map(([key, label, hint]) => (
            <label key={key}>{label}
              <input className="input" placeholder={hint} autoComplete="new-password" type={key === "secret" ? "password" : "text"}
                     value={cloud[key]} onChange={(e) => setCloud({ ...cloud, [key]: e.target.value })} />
            </label>
          ))}
          <div className="share-wide"><button className="btn btn-primary" disabled={busy || !ready}>Make invite</button></div>
        </form>
      )}

      {code && (
        <div className="share-invite">
          <p>Send this invite to the adviser. With Cloudflare it contains the access key, so send it only to them. Give each adviser their own bucket and key, and delete the key in Cloudflare if you remove them.</p>
          <textarea className="input" readOnly rows={3} value={code} onFocus={(e) => e.target.select()} />
          <button type="button" className="btn btn-sm" onClick={() => navigator.clipboard.writeText(code)}>Copy invite</button>
        </div>
      )}
    </section>
  );
}
