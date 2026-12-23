import "./askOrin.css";

/** The Orin mark: always the same, wherever AI does the work. */
export const OrinMark = ({ size = 18 }) => (
  <span className="ao-mark" style={{ width: size, height: size }} aria-hidden="true">
    <img src="/orin/neutral.svg" alt="" draggable="false" />
  </span>
);

/** A button that hands a task to Orin. */
export function OrinButton({ children, small = false, secondary = false, className = "", ...rest }) {
  return (
    <button type="button" className={`btn ${small ? "btn-sm " : ""}${secondary ? "" : "btn-primary "}ao-btn ${className}`} {...rest}>
      <OrinMark size={small ? 16 : 20} />{children}
    </button>
  );
}

/** A part of a page where AI is used, under one header. */
export default function AskOrin({ children, note, className = "" }) {
  return (
    <section className={`ao ${className}`}>
      <header><OrinMark size={24} /><strong>Ask Orin</strong>{note && <span>{note}</span>}</header>
      <div className="ao-body">{children}</div>
    </section>
  );
}
