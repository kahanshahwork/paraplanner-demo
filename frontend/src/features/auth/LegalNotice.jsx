import { useEffect, useState } from "react";
import { useAuth } from "./AuthContext";
import { legalNotice } from "../../lib/legalCache";
import { parseBlocks, parseInline } from "../../lib/legalMarkup";
import "./legal.css";

/**
 * The copyright notice and the terms of use.
 *
 * The notice is fixed in the build and shown BEFORE anybody signs in: a bar along
 * the bottom of every sign-in, activation and lock screen. The terms are the
 * supplier's, replaced from the admin panel, and shown in full (a) when a person
 * has to accept them, (b) from the "Terms" link here and in Settings.
 */

export function useLegal() {
  const [data, setData] = useState(null);
  useEffect(() => {
    let alive = true;
    legalNotice().then((v) => { if (alive) setData(v); }).catch(() => {});
    return () => { alive = false; };
  }, []);
  return data;
}

/** What nobody may do. Used on the terms screen and the sign-in bar. */
export function NoticeBox({ legal }) {
  if (!legal) return null;
  return (
    <div className="legal-notice" role="note">
      <strong>{legal.headline}</strong>
      <p>{legal.body}</p>
      <span className="legal-copy">{legal.copyright}</span>
    </div>
  );
}

/** One line of policy text with its **bold** and *italic*. Text nodes only: no HTML. */
function Inline({ text }) {
  return parseInline(text).map((p, i) =>
    p.t === "b" ? <strong key={i}>{p.v}</strong>
      : p.t === "i" ? <em key={i}>{p.v}</em>
        : <span key={i}>{p.v}</span>);
}

/** The policy, drawn from its small markup (headings, lists, tables). */
export function PolicyBody({ text }) {
  const blocks = parseBlocks(text);
  return (
    <div className="legal-terms-text">
      {blocks.map((b, i) => {
        if (b.type === "h2") return <h4 key={i}>{b.text}</h4>;
        if (b.type === "ul") return <ul key={i}>{b.items.map((t, j) => <li key={j}><Inline text={t} /></li>)}</ul>;
        if (b.type === "ol") return <ol key={i}>{b.items.map((t, j) => <li key={j}><Inline text={t} /></li>)}</ol>;
        if (b.type === "table") {
          return (
            <div className="legal-table-wrap" key={i}>
              <table>
                {b.head && <thead><tr>{b.head.map((c, j) => <th key={j}>{c}</th>)}</tr></thead>}
                <tbody>{b.rows.map((r, j) => (
                  <tr key={j}>{r.map((c, k) => <td key={k}><Inline text={c} /></td>)}</tr>))}
                </tbody>
              </table>
            </div>
          );
        }
        return <p key={i}><Inline text={b.text} /></p>;
      })}
    </div>
  );
}

/** The terms text, scrollable, as written by the supplier. */
export function TermsText({ legal }) {
  if (!legal) return <p className="legal-loading">Loading…</p>;
  return (
    <div className="legal-terms" tabIndex={0} aria-label={legal.terms?.title || "Copyright and privacy policy"}>
      <h3>{legal.terms?.title || "Copyright and privacy policy"}</h3>
      <PolicyBody text={legal.terms?.text} />
    </div>
  );
}

/** A modal showing the notice and the terms, from any "Terms" link. */
export function TermsDialog({ onClose }) {
  const legal = useLegal();
  return (
    <div className="legal-backdrop" onClick={onClose}>
      <div className="legal-modal" onClick={(e) => e.stopPropagation()}
           role="dialog" aria-modal="true" aria-label="Copyright and privacy policy">
        <NoticeBox legal={legal} />
        <TermsText legal={legal} />
        <div className="legal-actions">
          <button type="button" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}

/**
 * The bar along the bottom of the screens people see before signing in.
 * Fixed-position, so it needs no change to the layout of any of them.
 */
export function LegalBar() {
  const { copyright } = useAuth();
  const legal = useLegal();
  const [open, setOpen] = useState(false);
  return (
    <footer className="legal-bar">
      <span className="legal-bar-line">
        <strong>{legal?.headline || "ParaIQ is proprietary, copyrighted software."}</strong>{" "}
        {legal?.short ||
          "No part of it may be copied, dissected, reverse engineered, rebranded or reproduced."}
      </span>
      <span className="legal-bar-meta">
        {copyright || legal?.copyright}{" "}
        <button type="button" className="legal-link" onClick={() => setOpen(true)}>
          Copyright &amp; privacy policy
        </button>
      </span>
      {open && <TermsDialog onClose={() => setOpen(false)} />}
    </footer>
  );
}
