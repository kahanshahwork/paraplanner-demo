import { useState } from "react";
import { NavLink } from "react-router-dom";
import Orin from "../Orin";
import { useAuth } from "../../features/auth/AuthContext";
import { TermsDialog } from "../../features/auth/LegalNotice";
import "./sidebar.css";
import "../../features/auth/legal.css";

const nav = [
  {
    heading: "Overview",
    items: [{ to: "/", label: "Dashboard", icon: "grid" }],
  },
  {
    heading: "Workspace",
    items: [
      { to: "/drafts", label: "SoA and RoA", icon: "pen" },
      { to: "/strategy", label: "Strategy", icon: "branch" },
      { to: "/compliance", label: "Compliance", icon: "shield" },
      { to: "/chat", label: "Chat", icon: "chat" },
      { to: "/sharing", label: "Sharing", icon: "send" },
      // Not under Manage: anyone may take a backup of their own team's work,
      // and filing it beside team administration would suggest they need
      // permission they already have.
      { to: "/backups", label: "Backups", icon: "archive" },
      // Usage is not an admin screen. A paraplanner who can see that
      // one review costs 166k tokens stops re-running it to see if the
      // wording changes; hiding the number teaches nobody anything.
      { to: "/usage", label: "Usage", icon: "gauge" },
    ],
  },
  // The System > Models page is gone. It was a developer's console — a live
  // catalog check, a probe runner, per-model test calls — and a firm has no use
  // for a screen that offers to spend their tokens proving a model answers.
  // Model DISCOVERY still happens; it just has no page of its own.
  {
    heading: "People",
    items: [
      { to: "/advisors", label: "Advisors", icon: "users" },
      { to: "/clients", label: "Clients", icon: "user" },
    ],
  },
];

// Shown only to those who can act on it. A member seeing a Settings link that
// always refuses them is worse than no link at all.
const adminNav = {
  heading: "Manage",
  items: [{ to: "/admin", label: "Teams & users", icon: "users" }],
};

// OWNER ONLY, and a separate group from the one above. Teams and users are a
// team admin's job; keys and licences are not, and putting them in the same
// section would suggest otherwise to whoever reads the sidebar.
const ownerNav = {
  heading: "Installation",
  items: [{ to: "/settings", label: "Settings", icon: "cog" }],
};

const Icon = ({ name }) => {
  const paths = {
    send: "M22 2 11 13M22 2l-7 20-4-9-9-4z",
    grid: "M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z",
    users: "M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
    user: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
    chat: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
    cpu: "M4 4h16v16H4zM9 9h6v6H9zM9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3",
    branch: "M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9",
    pen: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
    shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10zM9 12l2 2 4-4",
    archive: "M21 8v13H3V8M1 3h22v5H1zM10 12h4",
    gauge: "M12 20a8 8 0 1 0-8-8M12 20a8 8 0 0 0 8-8M12 12l4-4",
    cog: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3H10a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9V10a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  };
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
};

const ROLE_LABEL = { owner: "Firm owner", team_admin: "Team admin", member: "Paraplanner" };
// "Paraplanner" stays as the ROLE — it is the person's job title, and
// renaming it to ParaIQ would rename the profession after the software.

export default function Sidebar() {
  const { user, signOut, copyright } = useAuth();
  const [showTerms, setShowTerms] = useState(false);
  // Two separate additions, not one: a team admin manages people, the owner
  // also manages the installation. Everyone else never learns either exists.
  const groups = [...nav];
  if (user?.role === "owner" || user?.role === "team_admin") groups.push(adminNav);
  if (user?.role === "owner") groups.push(ownerNav);
  return (
    <aside className="rail">
      <div className="rail-brand">
        <div className="rail-logo"><Orin mood="neutral" size="md" alt="" /></div>
        <div className="rail-brandtext">
          <strong>ParaIQ</strong>
          <span>Workbench</span>
        </div>
      </div>

      <div className="rail-search">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <circle cx="11" cy="11" r="8" /><path d="m21 21-4.3-4.3" />
        </svg>
        <input placeholder="Search advisors, clients…" />
      </div>

      <nav className="rail-nav">
        {groups.map((group) => (
          <div key={group.heading} className="rail-group">
            <div className="rail-heading">{group.heading}</div>
            {group.items.map((it) => (
              <NavLink
                key={it.to}
                to={it.to}
                end={it.to === "/"}
                className={({ isActive }) =>
                  "rail-item" + (isActive ? " active" : "")
                }
              >
                <Icon name={it.icon} />
                <span>{it.label}</span>
              </NavLink>
            ))}
          </div>
        ))}
      </nav>

      {/* The real signed-in user, not a hardcoded name — and the way out.
          Without a sign-out control the only way to leave a session on a shared
          office machine is to clear cookies, which nobody will do. */}
      <div className="rail-user">
        <div className="rail-avatar">
          {(user?.display_name || user?.username || "?").charAt(0).toUpperCase()}
        </div>
        <div className="rail-usertext">
          <strong>{user?.display_name || user?.username}</strong>
          <span>{ROLE_LABEL[user?.role] || "Paraplanner"}</span>
        </div>
        <button className="rail-signout" onClick={signOut} title="Sign out">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
               stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
          </svg>
        </button>
      </div>
      {/* THE COPYRIGHT STAMP, on every screen of the app. */}
      <div className="rail-copy">
        {copyright}{" "}
        <button type="button" onClick={() => setShowTerms(true)}>Policy</button>
      </div>
      {showTerms && <TermsDialog onClose={() => setShowTerms(false)} />}
    </aside>
  );
}
