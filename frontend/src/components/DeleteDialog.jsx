import { useState } from "react";
import Modal from "./Modal";

/**
 * The one dialog every delete goes through.
 *
 * WHY TYPING THE NAME. A yes/no dialog is dismissed by reflex — people click
 * through them without reading, which is fine until the one time the wrong
 * client is selected. Typing the name forces a look at WHICH record is about
 * to go. The server enforces this too; doing it here as well just means the
 * refusal arrives before the request rather than after.
 *
 * WHY THE BACKUP LINE IS PROMINENT. "This cannot be undone" was the old
 * wording and it is no longer true: a copy is written before anything is
 * removed, and it can be restored. Saying so changes the decision a person is
 * making, so it belongs above the button, not in small print.
 */
export default function DeleteDialog({
  open, title, itemName, itemKind = "item", warning, onCancel, onConfirm,
  // Deleting a BACKUP takes no backup of itself, so the reassurance below has
  // to be switchable off. A false promise of recoverability is worse than no
  // promise: it is the sentence someone would rely on when deciding to click.
  showBackupNote = true,
}) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (!open) return null;

  const matches = typed.trim() === (itemName || "").trim();

  const confirm = async () => {
    if (!matches) return;
    setBusy(true);
    setError("");
    try {
      await onConfirm(typed.trim());
      setTyped("");
    } catch (err) {
      // Shown in the dialog, not an alert. The server's refusals are the
      // useful ones — "3 members are still in this team", "the backup failed
      // first, nothing was deleted" — and an alert box strips that of context.
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  };

  const close = () => { setTyped(""); setError(""); onCancel(); };

  return (
    <Modal title={title || `Delete this ${itemKind}?`} onClose={close}>
      <div className="del-dialog">
        <p className="del-what">
          You are about to delete <strong>{itemName}</strong>.
        </p>

        {warning && <p className="del-warning">{warning}</p>}

        {showBackupNote && (
          <p className="del-backup">
            A backup is saved first. You can restore it later from Backups, or
            download it to keep elsewhere.
          </p>
        )}

        <label className="label" htmlFor="del-confirm">
          Type <strong>{itemName}</strong> to confirm
        </label>
        <input
          id="del-confirm"
          className="input"
          value={typed}
          autoFocus
          autoComplete="off"
          placeholder={itemName}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && matches) confirm(); }}
        />

        {error && <p className="del-error">{error}</p>}

        <div className="del-actions">
          <button className="btn" onClick={close} disabled={busy}>Cancel</button>
          <button
            className="btn btn-danger"
            onClick={confirm}
            /* Disabled until the name matches — the button itself carries the
               rule, so there is nothing to explain after a failed press. */
            disabled={!matches || busy}
          >
            {busy ? "Deleting…" : `Delete ${itemKind}`}
          </button>
        </div>
      </div>
    </Modal>
  );
}
