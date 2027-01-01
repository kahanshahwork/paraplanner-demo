import { useCallback, useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { LogOut, FileText, Menu, X } from "lucide-react";
import { useAuth } from "../../features/auth/AuthContext";
import { TermsDialog } from "../../features/auth/LegalNotice";
import { headersFor } from "./nav";
import useDismiss from "./useDismiss";
import "../../features/auth/legal.css";

const ROLE_LABEL = { owner: "Firm owner", team_admin: "Team admin", member: "Paraplanner" };

const within = (path, to) => (to === "/" ? path === "/" : path === to || path.startsWith(`${to}/`));

/** The menu: one button at the bottom of the window. Pressed, it opens out into
 *  a pill, and a header with several places opens them above itself. */
export default function Dock() {
  const { user, signOut, copyright } = useAuth();
  const [shown, setShown] = useState(false);
  const [open, setOpen] = useState("");
  const [showTerms, setShowTerms] = useState(false);
  const { pathname } = useLocation();
  const close = useCallback(() => { setOpen(""); setShown(false); }, []);
  const ref = useDismiss(shown, close);
  useEffect(close, [pathname, close]);
  const name = user?.display_name || user?.username || "";
  const flip = (label) => setOpen((o) => (o === label ? "" : label));

  return (
    <>
      <nav className={`dock${shown ? "" : " shut"}`} aria-label="Menu" ref={ref}>
        {!shown && (
          <button type="button" className="dock-open" aria-expanded="false" aria-label="Open the menu" title="Menu" onClick={() => setShown(true)}>
            <Menu size={20} aria-hidden="true" />
          </button>
        )}
        {shown && (<>
        {headersFor(user?.role).map((h) => {
          const Icon = h.icon;
          if (h.to) {
            return (
              <NavLink key={h.label} to={h.to} end={h.to === "/"} onClick={close} className={({ isActive }) => `dock-item${isActive && !open ? " on" : ""}`}>
                <Icon size={17} aria-hidden="true" /><span>{h.label}</span>
              </NavLink>
            );
          }
          const here = h.items.some((i) => within(pathname, i.to));
          return (
            <div className="dock-slot" key={h.label}>
              {open === h.label && (
                <div className="dock-pop">
                  {h.items.map((i) => (
                    <NavLink key={i.to} to={i.to} onClick={close} className={({ isActive }) => `dock-row${isActive ? " on" : ""}`}>
                      <span className="dock-ico"><i.icon size={17} aria-hidden="true" /></span>
                      <span><b>{i.label}</b><small>{i.sub}</small></span>
                    </NavLink>
                  ))}
                </div>
              )}
              <button type="button" aria-expanded={open === h.label} onClick={() => flip(h.label)}
                      className={`dock-item${open === h.label || (!open && here) ? " on" : ""}`}>
                <Icon size={17} aria-hidden="true" /><span>{h.label}</span>
              </button>
            </div>
          );
        })}
        <span className="dock-sep" />
        <div className="dock-slot">
          {open === "me" && (
            <div className="dock-pop dock-pop-end">
              <div className="dock-who"><b>{name}</b><small>{ROLE_LABEL[user?.role] || "Paraplanner"}</small></div>
              <button type="button" className="dock-row" onClick={() => { close(); setShowTerms(true); }}>
                <span className="dock-ico"><FileText size={17} aria-hidden="true" /></span><span><b>Policy</b><small>Terms of use</small></span>
              </button>
              <button type="button" className="dock-row" onClick={signOut}>
                <span className="dock-ico"><LogOut size={17} aria-hidden="true" /></span><span><b>Sign out</b><small>Leave this session</small></span>
              </button>
            </div>
          )}
          <button type="button" aria-expanded={open === "me"} onClick={() => flip("me")} className={`dock-item dock-me${open === "me" ? " on" : ""}`}>
            <span className="dock-initial">{(name || "?").charAt(0).toUpperCase()}</span><span>{name.split(" ")[0]}</span>
          </button>
        </div>
        <button type="button" className="dock-item dock-close" aria-label="Close the menu" title="Close" onClick={close}><X size={17} aria-hidden="true" /></button>
        </>)}
      </nav>
      <div className="dock-copy">{copyright}</div>
      {showTerms && <TermsDialog onClose={() => setShowTerms(false)} />}
    </>
  );
}
