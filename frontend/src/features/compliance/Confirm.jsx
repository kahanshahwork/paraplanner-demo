/** A figure or requirement not yet matched to its official text: check it there first. */
export default function Confirm({ items }) {
  if (!items?.length) return null;
  return (
    <div className="cp-confirm">
      <h4>Confirm before relying on it</h4>
      <ul>{items.map((c) => (
        <li key={c.id}>{c.title || c.id}
          {c.places.map((u) => <span key={u}> <a href={u} target="_blank" rel="noreferrer">{new URL(u).hostname.replace(/^www\./, "")}</a></span>)}
        </li>
      ))}</ul>
    </div>
  );
}
