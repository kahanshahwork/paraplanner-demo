import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";

export default function PetClicks() {
  const navigate = useNavigate();
  const last = useRef(-1);

  useEffect(() => {
    let stopped = false;
    const look = async () => {
      if (document.visibilityState === "hidden") return;
      try {
        const r = await api.petsClick(last.current);
        if (stopped) return;
        const first = last.current < 0;
        last.current = r.id;
        if (!first && r.page) navigate(r.page);
      } catch { /* the next look tries again */ }
    };
    look();
    const timer = setInterval(look, 2000);
    document.addEventListener("visibilitychange", look);
    return () => { stopped = true; clearInterval(timer); document.removeEventListener("visibilitychange", look); };
  }, [navigate]);

  return null;
}
