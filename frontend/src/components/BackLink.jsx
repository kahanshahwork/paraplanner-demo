import { Link } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import "./backLink.css";

/** The way back, drawn as a button so it is seen. It names where it goes. */
export default function BackLink({ to, label }) {
  return (
    <Link className="back-link" to={to}><ArrowLeft size={16} aria-hidden="true" />Back to {label}</Link>
  );
}
