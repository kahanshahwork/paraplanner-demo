import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../auth/AuthContext";
import DeleteDialog from "../../components/DeleteDialog";
import "./admin.css";

/**
 * Teams and users.
 *
 * WHAT WAS WRONG WITH THE OLD SCREEN
 * Two flat lists — every team, then every person — with the connection between
 * them reduced to a "team" column you had to read down. Answering "who is in
 * Sales?" meant scanning the whole People list by eye, and the firm's actual
 * shape (firm, then teams, then people) appeared nowhere.
 *
 * Three smaller faults came with it. The owner showed a dash where their team
 * should be, because owners genuinely belonged to no team. Role and status
 * shared one badge, so a disabled team admin had their ROLE painted red — the
 * colour said one thing and the text another. And adding somebody was six
 * unlabelled boxes in a row with placeholder text as the only guide.
 *
 * This screen shows the tree as a tree. The server still decides what is
 * allowed; this only decides what is worth showing.
 */

const TASK_ORDER = ["extraction.run", "review.run", "soa.chat", "roa.chat", "strategy.run", "fixes.run",
  "chat.message", "compliance.comprehension", "compliance.review", "compliance.chat"];
const TASK_NAMES = {
  "strategy.run": "Strategy options",
  "fixes.run": "Ready fixes",
  "compliance.comprehension": "Compliance document reading",
  "extraction.run": "Extraction",
  "review.run": "Initial review",
  "soa.chat": "SoA drafting",
  "roa.chat": "Record of advice drafting",
  "chat.message": "Chat",
  "compliance.review": "Compliance review",
  "compliance.chat": "Compliance chat",
};

function fmt(n) {
  if (!n) return "0";
  if (n >= 1000000) return (n / 1000000).toFixed(1) + "m";
  if (n >= 1000) return Math.round(n / 1000) + "k";
  return String(n);
}

/* Tokens per task for one team. A task with no runs shows zero rather than
   disappearing: "we have never run a review" is worth being able to see. */
function TeamUsage({ usage }) {
  const has = usage && Object.keys(usage).length > 0;
  return (
    <div className="team-usage">
      {TASK_ORDER.map((key) => {
        const u = (usage || {})[key];
        const total = u ? (u.tokens_in || 0) + (u.tokens_out || 0) : 0;
        return (
          <div className="usage-cell" key={key}>
            <span className="usage-num">{fmt(total)}</span>
            <span className="usage-label">{u?.label || TASK_NAMES[key]}</span>
          </div>
        );
      })}
      {!has && <div className="usage-none">No activity in this period</div>}
    </div>
  );
}

function PersonRow({ p, me, isOwner, onToggle, onPassword, onDelete }) {
  const isSelf = p.user_id === me?.user_id;
  const roleLabel = { owner: "Firm owner", team_admin: "Team admin",
                      member: "Member" }[p.role] || p.role;
  return (
    <div className={"person" + (p.status === "active" ? "" : " is-disabled")}>
      <div className="person-who">
        <strong>{p.display_name || p.username}</strong>
        <span className="person-username" title="The user ID this person signs in with">
          user ID: {p.username}
        </span>
      </div>

      {/* ROLE AND STATUS ARE SEPARATE, AND THAT IS THE POINT. They used to
          share one badge coloured by status and captioned by role, so a
          disabled team admin read as an alarming red "team admin". */}
      <span className="tag role">{roleLabel}</span>
      {p.status !== "active" && <span className="tag off">Disabled</span>}
      {isSelf && <span className="tag you">You</span>}

      <span className="spacer" />

      {/* A team admin manages the members of their own team; only the owner
          manages owners and team admins. The server enforces this too -- the
          buttons are hidden so nobody is offered something that will be refused. */}
      {!isSelf && (isOwner || p.role === "member") && (
        <div className="person-actions">
          <button className="ghost" onClick={() => onPassword(p)}
                  title="Set a temporary password if they have forgotten theirs">Reset password</button>
          {/* Disable comes before Delete on purpose: it is what somebody
              leaving usually needs, and it keeps their history intact. */}
          <button className="ghost" onClick={() => onToggle(p)}>
            {p.status === "active" ? "Disable" : "Enable"}
          </button>
          {isOwner && (
            <button className="ghost danger" onClick={() => onDelete(p)}>Delete</button>
          )}
        </div>
      )}
    </div>
  );
}

export default function Admin() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const isOwner = user?.role === "owner";
  const [confirmTeam, setConfirmTeam] = useState(null);
  const [confirmUser, setConfirmUser] = useState(null);

  const [teamName, setTeamName] = useState("");
  const [showAdd, setShowAdd] = useState(null);
  const [nu, setNu] = useState({ username: "", password: "", display_name: "",
                                 role: "member" });

  const load = async () => {
    setError("");
    try {
      setData(await api.structure(30));
    } catch (err) { setError(String(err.message || err)); }
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, []);

  const addTeam = async () => {
    if (!teamName.trim()) return;
    setBusy(true);
    try {
      await api.createTeam(teamName.trim());
      setTeamName("");
      await load();
    } catch (err) { setError(String(err.message || err)); }
    setBusy(false);
  };

  const addUser = async (teamId) => {
    if (!nu.username.trim() || nu.password.length < 10) {
      setError("A username and a password of at least 10 characters are required.");
      return;
    }
    setBusy(true);
    try {
      await api.createUser({
        username: nu.username.trim(),
        password: nu.password,
        display_name: nu.display_name.trim(),
        role: nu.role,
        team_id: teamId,
      });
      setNu({ username: "", password: "", display_name: "", role: "member" });
      setShowAdd(null);
      await load();
    } catch (err) { setError(String(err.message || err)); }
    setBusy(false);
  };

  const toggle = async (u) => {
    const next = u.status === "active" ? "disabled" : "active";
    if (next === "disabled" &&
        !confirm(`Disable ${u.username}? They will be signed out immediately.`)) return;
    try {
      await api.setUserStatus(u.user_id, next);
      await load();
    } catch (err) { setError(String(err.message || err)); }
  };

  const resetPassword = async (u) => {
    const pw = prompt(`Temporary password for ${u.display_name || u.username} (user ID: ${u.username}). ` +
                      `At least 10 characters. They will be asked to choose their own when they sign in.`);
    if (!pw) return;
    try {
      await api.setPassword(u.user_id, pw);
      alert(`Done. Give ${u.display_name || u.username} the temporary password and their user ID (${u.username}). ` +
            `They have been signed out of any open sessions and must choose their own password at their next sign-in.`);
    } catch (err) { setError(String(err.message || err)); }
  };

  if (!data) {
    return (
      <div className="admin">
        <h1>Teams &amp; users</h1>
        {error ? <div className="admin-error">{error}</div>
               : <p className="muted">Loading…</p>}
      </div>
    );
  }

  // The owner's own team first, then the rest alphabetically. It is the team
  // every firm has, and the one the reader is most often looking for.
  const teams = [...(data.teams || [])].sort((a, b) => {
    if (a.is_owner_team !== b.is_owner_team) return a.is_owner_team ? -1 : 1;
    return (a.name || "").localeCompare(b.name || "");
  });

  const people = teams.reduce((n, t) => n + (t.people?.length || 0), 0);

  return (
    <div className="admin">
      <h1>Teams &amp; users</h1>

      <div className="firm-head">
        <div className="firm-name">{data.firm}</div>
        <div className="muted">
          {teams.length} {teams.length === 1 ? "team" : "teams"} · {people}{" "}
          {people === 1 ? "person" : "people"} · usage over the last {data.days} days
        </div>
      </div>

      {error && <div className="admin-error">{error}</div>}

      {teams.map((t) => (
        <section className={"team-card" + (t.is_owner_team ? " is-owner" : "")}
                 key={t.team_id}>
          <header className="team-head">
            <div className="team-title">
              <strong>{t.name}</strong>
              {t.is_owner_team && <span className="tag owner-tag">Firm owner</span>}
            </div>
            <span className="muted">
              {t.people?.length || 0}{" "}
              {(t.people?.length || 0) === 1 ? "person" : "people"}
              {t.advisors
                ? ` · ${t.advisors} ${t.advisors === 1 ? "advisor" : "advisors"}`
                : ""}
            </span>
            <span className="spacer" />
            {/* The owner's own team is not offered for deletion: it would leave
                the firm's principal with nowhere to file work. */}
            {isOwner && !t.is_owner_team && (
              <button className="ghost danger" onClick={() => setConfirmTeam(t)}>
                Delete team
              </button>
            )}
          </header>

          <TeamUsage usage={t.usage} />

          <div className="team-people">
            {(t.people || []).map((p) => (
              <PersonRow key={p.user_id} p={p} me={user} isOwner={isOwner}
                         onToggle={toggle} onPassword={resetPassword}
                         onDelete={setConfirmUser} />
            ))}
            {!(t.people || []).length && (
              <div className="person muted">Nobody in this team yet.</div>
            )}
          </div>

          {showAdd === t.team_id ? (
            /* A LABELLED FORM, NOT A ROW OF BOXES. Which team they join is not
               asked, because the form was opened from inside that team. */
            <div className="add-person">
              <div className="field">
                <label htmlFor={"u-" + t.team_id}>Username</label>
                <input id={"u-" + t.team_id} value={nu.username} autoFocus
                       onChange={(e) => setNu({ ...nu, username: e.target.value })} />
              </div>
              <div className="field">
                <label htmlFor={"n-" + t.team_id}>Full name</label>
                <input id={"n-" + t.team_id} value={nu.display_name}
                       onChange={(e) => setNu({ ...nu, display_name: e.target.value })} />
              </div>
              <div className="field">
                <label htmlFor={"p-" + t.team_id}>Password</label>
                <input id={"p-" + t.team_id} type="password" value={nu.password}
                       onChange={(e) => setNu({ ...nu, password: e.target.value })} />
                <span className="hint">At least 10 characters, and not a common password or your user ID.</span>
              </div>
              <div className="field">
                <label htmlFor={"r-" + t.team_id}>Role</label>
                <select id={"r-" + t.team_id} value={nu.role}
                        onChange={(e) => setNu({ ...nu, role: e.target.value })}>
                  <option value="member">Member</option>
                  <option value="team_admin">Team admin</option>
                </select>
                <span className="hint">
                  {nu.role === "team_admin"
                    ? "Can add and manage people in this team."
                    : "Can work on this team's clients and cases."}
                </span>
              </div>
              <div className="add-actions">
                <button onClick={() => addUser(t.team_id)} disabled={busy}>
                  Add to {t.name}
                </button>
                <button className="ghost" onClick={() => setShowAdd(null)}>Cancel</button>
              </div>
            </div>
          ) : (
            <button className="ghost add-link" onClick={() => {
              setNu({ username: "", password: "", display_name: "", role: "member" });
              setShowAdd(t.team_id);
            }}>
              + Add someone to {t.name}
            </button>
          )}
        </section>
      ))}

      {/* People with no team: accounts made before owners had teams. Shown
          rather than hidden — somebody who exists but appears nowhere is what
          gets discovered a year later. */}
      {!!(data.unassigned || []).length && (
        <section className="team-card is-orphan">
          <header className="team-head">
            <div className="team-title"><strong>Not in a team</strong></div>
            <span className="muted">
              These accounts predate teams. Their work is reported separately.
            </span>
          </header>
          <div className="team-people">
            {data.unassigned.map((p) => (
              <PersonRow key={p.user_id} p={p} me={user} isOwner={isOwner}
                         onToggle={toggle} onPassword={resetPassword}
                         onDelete={setConfirmUser} />
            ))}
          </div>
        </section>
      )}

      {isOwner && (
        <div className="add-team">
          <div className="field">
            <label htmlFor="newteam">New team</label>
            <input id="newteam" value={teamName} placeholder="e.g. Paraplanning"
                   onChange={(e) => setTeamName(e.target.value)} />
          </div>
          <button onClick={addTeam} disabled={busy || !teamName.trim()}>Add team</button>
        </div>
      )}

      <DeleteDialog
        open={!!confirmTeam}
        itemKind="team"
        itemName={confirmTeam?.name || ""}
        warning="Every client and case belonging to this team is removed with it."
        onCancel={() => setConfirmTeam(null)}
        onConfirm={async (typed) => {
          await api.deleteTeam(confirmTeam.team_id, typed);
          setConfirmTeam(null);
          load();
        }}
      />

      <DeleteDialog
        open={!!confirmUser}
        itemKind="person"
        itemName={confirmUser?.display_name || confirmUser?.username || ""}
        warning="They are signed out immediately and cannot sign in again. Their team's clients and cases are not affected. To stop access without removing the account, use Disable instead."
        onCancel={() => setConfirmUser(null)}
        onConfirm={async (typed) => {
          await api.deleteUser(confirmUser.user_id, typed);
          setConfirmUser(null);
          load();
        }}
      />
    </div>
  );
}
