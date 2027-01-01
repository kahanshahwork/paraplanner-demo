import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/geist";
import App from "./App.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import UpdateBanner from "./components/UpdateBanner.jsx";
import "./styles/modern.css";
import { installBuildHeader, startBuildWatcher } from "./lib/uiBuild";
import { installErrorReporting } from "./lib/clientErrors";

// Before anything renders: every API call states which screen build made it, and
// a screen that breaks reports itself. See lib/uiBuild.js and lib/clientErrors.js.
installBuildHeader();
installErrorReporting();

// A notice for anyone who opens the developer tools.
try {
  console.log("%cParaIQ is proprietary, copyrighted software.",
              "font-weight:700;font-size:14px;color:#a32d2d");
  console.log("No part of it may be copied, dissected, reverse engineered, rebranded or " +
              "reproduced. Doing so is strictly prohibited and may result in legal action.");
} catch { /* console unavailable */ }

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <ErrorBoundary>
      <App />
      {/* Outside the sign-in gate: a stale page is most likely to be noticed
          on the sign-in screen itself. */}
      <UpdateBanner />
    </ErrorBoundary>
  </StrictMode>
);

startBuildWatcher();
