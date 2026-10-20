import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../auth/AuthContext";
import DeleteDialog from "../../components/DeleteDialog";
import "./backups.css";

/**
 * Backups.
 *
 * Every copy this team holds, newest first, with when it was taken and by whom.
 * Anyone can take one; only the owner can restore or remove one.
 *
 * THE LIST IS THE POINT. A backup you cannot see is a backup you do not trust,
 * and a firm asked to rely on one needs to look at the list and recognise the
 * thing they remember deleting. So each row carries the real name, the exact
 * time, the person, and whether it exists because somebody chose to make it or
 * because something was removed.
 */

function when(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  // The firm's own clock, not UTC. Someone checking whether a backup covers
  // the work they did this afternoon should not have to convert anything.
  return d.toLocaleString(undefined, {
    year: "numeric", month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function size(bytes) {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1048576).toFixed(1)} MB`;
}

const KIND_LABEL = { case: "Case", client: "Client", team: "Team", user: "Member" };

export default function Backups() {
  const { user } = useAuth();
  const isOwner = user?.role === "owner";

  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(null);

  const load = useCallback(async () => {
    setError("");
    try {
      const res = await api.listBackups();
      setRows(res.backups || []);
    } catch (err) {
      setError(String(err.message || err));
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const backupTeam = async () => {
    setBusy(true); setError(""); setNotice("");
    try {
      const m = await api.backupTeam();
      setNotice(`Backed up everything in this team — ${m.files} files, ` +
                `${size(m.archive_bytes)}.`);
      await load();
    } catch (err) { setError(String(err.message || err)); }
    setBusy(false);
  };

  const restore = async (row) => {
    // Restoring writes over the live tree, so it asks — but it does not need
    // the name typed, because a refused restore costs nothing and a restore
    // that overwrites is impossible: the server refuses if the target exists.
    if (!confirm(`Restore "${row.label}"?\n\nThis puts the files back where ` +
                 `they were. If something with the same name already exists, ` +
                 `the restore will stop rather than merge the two.`)) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const res = await api.restoreBackup(row.backup_id);
      setNotice(`Restored ${res.restored}.`);
      await load();
    } catch (err) { setError(String(err.message || err)); }
    setBusy(false);
  };

  return (
    <div className="backups">
      <header className="bk-head">
        <div>
          <h1>Backups</h1>
          <p className="bk-sub">
            Copies of your team's work, kept on this machine. One is saved
            automatically before anything is deleted.
          </p>
        </div>
        <button className="btn btn-sm" onClick={backupTeam} disabled={busy}>
          {busy ? "Working…" : "Back up everything"}
        </button>
      </header>

      {error && <div className="bk-error">{error}</div>}
      {notice && <div className="bk-notice">{notice}</div>}

      {rows === null && <p className="bk-empty">Loading…</p>}

      {rows?.length === 0 && (
        <div className="bk-empty">
          <p>No backups yet.</p>
          <p>
            One is saved automatically whenever something is deleted. You can
            also take one at any time — from a client or case page, or with the
            button above.
          </p>
        </div>
      )}

      {rows?.length > 0 && (
        <table className="bk-table">
          <thead>
            <tr>
              <th>What</th>
              <th>Taken</th>
              <th>By</th>
              <th>Size</th>
              <th aria-label="actions" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.backup_id} className={r.available ? "" : "bk-missing"}>
                <td>
                  <div className="bk-label">{r.label}</div>
                  <div className="bk-meta">
                    <span className="badge badge-gray">
                      {KIND_LABEL[r.kind] || r.kind}
                    </span>
                    {r.reason === "before-delete" && (
                      /* Worth distinguishing: this copy exists because
                         something was removed, which is the one a person
                         hunting for lost work is looking for. */
                      <span className="badge badge-amber">before delete</span>
                    )}
                    {!r.available && (
                      <span className="badge badge-red">file missing</span>
                    )}
                  </div>
                </td>
                <td className="bk-when">{when(r.taken_at)}</td>
                <td>{r.taken_by_name || "—"}</td>
                <td className="bk-size">
                  {size(r.archive_bytes)}
                  {r.files ? <span className="bk-files"> · {r.files} files</span> : null}
                </td>
                <td className="bk-actions">
                  {r.available && (
                    <a className="btn btn-sm"
                       href={api.backupDownloadUrl(r.backup_id)}>
                      Download
                    </a>
                  )}
                  {isOwner && r.available && r.kind !== "user" && (
                    <button className="btn btn-sm" disabled={busy}
                            onClick={() => restore(r)}>
                      Restore
                    </button>
                  )}
                  {isOwner && (
                    <button className="btn btn-sm btn-danger" disabled={busy}
                            onClick={() => setConfirmDelete(r)}>
                      Delete
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {rows?.length > 0 && (
        <p className="bk-note">
          Backups live in this installation's data folder and are included
          whenever that folder is copied. Download the ones that matter if you
          want a copy somewhere this machine is not.
        </p>
      )}

      <DeleteDialog
        open={!!confirmDelete}
        title="Delete this backup?"
        itemKind="backup"
        itemName={confirmDelete?.label || ""}
        showBackupNote={false}
        warning={
          confirmDelete?.reason === "before-delete"
            ? "This is the only copy of something that was already deleted. " +
              "Removing it destroys that work permanently."
            : "The backup file will be removed. Anything it holds that is " +
              "still live is unaffected."
        }
        onCancel={() => setConfirmDelete(null)}
        onConfirm={async () => {
          await api.deleteBackup(confirmDelete.backup_id);
          setConfirmDelete(null);
          setNotice("Backup removed.");
          await load();
        }}
      />
    </div>
  );
}
