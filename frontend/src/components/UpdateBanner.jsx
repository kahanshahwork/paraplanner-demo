import { useEffect, useState } from "react";
import { getBanner, subscribe, reloadNow } from "../lib/uiBuild";

/**
 * Shown when the server holds a newer screen than this page is running.
 * A floating card, not a bar: it must never push the layout around or cover the
 * controls somebody is in the middle of using.
 */
export default function UpdateBanner() {
  const [b, setB] = useState(getBanner());
  useEffect(() => subscribe(setB), []);
  if (!b) return null;
  return (
    <div role="status" className="update-banner"
         style={{ position: "fixed", right: 16, bottom: 16, zIndex: 2000, maxWidth: 360,
                  background: "#3b2f12", color: "#ffe9b3", padding: "12px 16px",
                  borderRadius: 10, boxShadow: "0 6px 24px rgba(0,0,0,.4)",
                  display: "flex", gap: 12, alignItems: "center", fontSize: 14 }}>
      <span>
        {b.reason === "epoch"
          ? "ParaIQ has been refreshed. Reload to use the latest screens."
          : "A newer version of this screen is ready."}
      </span>
      <button onClick={reloadNow}
              style={{ padding: "6px 12px", borderRadius: 6, border: 0, cursor: "pointer",
                       whiteSpace: "nowrap" }}>
        Reload now
      </button>
    </div>
  );
}
