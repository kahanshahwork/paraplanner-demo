import { Component } from "react";
import { reportError } from "../lib/clientErrors";
import { reloadNow } from "../lib/uiBuild";

/**
 * The last line of defence: a screen that throws while rendering used to leave a
 * blank page. Now it says so plainly, tells the supplier, and offers a reload.
 * A "failed to load module" error is the signature of a page from an older build
 * asking for files that were replaced, so that one reloads itself, once.
 */
export default class ErrorBoundary extends Component {
  state = { failed: false };

  static getDerivedStateFromError() { return { failed: true }; }

  componentDidCatch(error) {
    const message = (error && error.message) || String(error || "");
    reportError({ cls: (error && error.name) || "RenderError", message });
    if (/dynamically imported module|Importing a module script failed|Failed to fetch dynamically/i.test(message)) {
      try {
        if (!window.sessionStorage.getItem("pp_chunk_reload")) {
          window.sessionStorage.setItem("pp_chunk_reload", "1");
          reloadNow();
        }
      } catch { /* ignore */ }
    }
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" style={{ maxWidth: 520, margin: "12vh auto", padding: 24,
                                  fontFamily: "system-ui, sans-serif", color: "#e8e8ea" }}>
        <h2 style={{ marginTop: 0 }}>Something went wrong on this screen</h2>
        <p>Your work has not been lost. The problem has been reported, and reloading
           usually clears it.</p>
        <button onClick={reloadNow}
                style={{ padding: "8px 16px", borderRadius: 8, border: 0, cursor: "pointer" }}>
          Reload
        </button>
      </div>
    );
  }
}
