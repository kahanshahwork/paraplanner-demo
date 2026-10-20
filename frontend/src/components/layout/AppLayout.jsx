import { Outlet } from "react-router-dom";
import { useEffect, useState } from "react";
import { timeOf } from "../../lib/datetime";
import { api } from "../../api/client";
import { useAuth } from "../../features/auth/AuthContext";
import Sidebar from "./Sidebar";
import Orin from "../Orin";
import "./layout.css";

function moodForHour() {
  const h = new Date().getHours();
  if (h < 7 || h >= 22) return "sleepy";
  if (h < 12) return "excited";
  if (h < 17) return "attentive";
  return "curious";
}

function greeting() {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

/**
 * Which team an owner is looking at.
 *
 * An owner belongs to no team, so without this they cannot tell whose clients
 * are on screen — and previously could not see any at all once a second team
 * existed. The choice is stored on the SESSION, so it survives navigation and
 * two browsers can sit on two different teams at once.
 */
function TeamPicker() {
  const { user, refresh } = useAuth();
  const [teams, setTeams] = useState([]);
  const [current, setCurrent] = useState(user?.active_team_id || "");

  useEffect(() => {
    if (user?.role !== "owner") return;
    api.listTeams().then(setTeams).catch(() => setTeams([]));
  }, [user?.role]);

  useEffect(() => { setCurrent(user?.active_team_id || ""); }, [user?.active_team_id]);

  if (user?.role !== "owner" || teams.length < 2) return null;

  const change = async (id) => {
    setCurrent(id);
    await api.setActiveTeam(id);
    await refresh();
    // A full reload is the honest move: every open screen is showing another
    // team's data and refetching them piecemeal would leave a mix of both.
    window.location.reload();
  };

  return (
    <label className="topbar-team">
      <span>Viewing</span>
      <select value={current} onChange={(e) => change(e.target.value)}>
        {teams.map((t) => <option key={t.team_id} value={t.team_id}>{t.name}</option>)}
      </select>
    </label>
  );
}

/** Today's date and the time, kept current. The date used to be computed once
 *  when the page loaded, so a tab left open overnight still said yesterday —
 *  which matters now that runs and chats are dated. */
function useNow() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 30000);
    return () => clearInterval(t);
  }, []);
  return now;
}

export default function AppLayout() {
  const { user } = useAuth();
  const name = user?.display_name || user?.username || "";
  const now = useNow();
  const today = now.toLocaleDateString("en-GB", {
    weekday: "long", day: "numeric", month: "long", year: "numeric",
  });
  return (
    <div className="app">
      <Sidebar />
      <div className="main">
        <header className="topbar">
          {/* Orin sits with the greeting rather than the greeting sitting
              alone. The mood follows the hour: awake through the working day,
              sleepy late on. It costs nothing and it makes the top of every
              screen feel like the same character is there. */}
          <Orin mood={moodForHour()} size="md" alt="" className="topbar-orin" />
          <div>
            <h1 className="topbar-hi">{greeting()}{name ? `, ${name.split(" ")[0]}` : ""}</h1>
            <p className="topbar-date" title="Your computer's date and time">{today} · {timeOf(now)}</p>
          </div>
          <div className="spacer" />
          <TeamPicker />
          <div className="topbar-user">
            <div className="topbar-avatar">
              {(name || "?").charAt(0).toUpperCase()}
            </div>
            <div className="topbar-usertext">
              <strong>{name}</strong>
              <span>{{ owner: "Firm owner", team_admin: "Team admin",
                       member: "Paraplanner" }[user?.role] || "Paraplanner"}</span>
            </div>
          </div>
        </header>
        <div className="content">
          <Outlet />
        </div>
      </div>
    </div>
  );
}
