import { useEffect, useRef, useState } from "react";
import "./orinWork.css";

/**
 * Orin is at work: a turning globe with Orin inside it. It can be spun by dragging
 * and leans towards the pointer. It never shows anything the model is thinking.
 */
const POINTS = (() => {                       // evenly spread over a sphere
  const n = 240, turn = Math.PI * (3 - Math.sqrt(5));
  return Array.from({ length: n }, (_, i) => {
    const y = 1 - (2 * (i + 0.5)) / n, r = Math.sqrt(1 - y * y);
    return [Math.cos(turn * i) * r, y, Math.sin(turn * i) * r];
  });
})();

export function Globe({ size = 132, still = false }) {
  const canvas = useRef(null);
  const spin = useRef({ a: 0, tilt: 0.45, speed: 0.012, drag: null });

  useEffect(() => {
    const c = canvas.current, ctx = c?.getContext?.("2d");
    if (!ctx) return undefined;
    const ratio = window.devicePixelRatio || 1;
    c.width = c.height = size * ratio;
    ctx.scale(ratio, ratio);
    const calm = still || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    const mid = size / 2, R = size * 0.42;
    let frame = 0, t = 0;
    const draw = () => {
      const s = spin.current;
      if (!s.drag) { s.a += calm ? 0 : s.speed; s.speed += (0.012 - s.speed) * 0.02; }
      t += calm ? 0 : 1;
      ctx.clearRect(0, 0, size, size);
      const cos = Math.cos(s.a), sin = Math.sin(s.a), ct = Math.cos(s.tilt), st = Math.sin(s.tilt);
      const wave = Math.sin(t / 38);                        // a band of light that travels pole to pole
      for (const [x, y, z] of POINTS) {
        const x1 = x * cos + z * sin, z1 = z * cos - x * sin;
        const y1 = y * ct - z1 * st, z2 = z1 * ct + y * st;
        const near = (z2 + 1) / 2, lit = Math.max(0, 1 - Math.abs(y - wave) * 4);
        ctx.fillStyle = `rgba(${Math.round(70 + 90 * lit)},${Math.round(30 + 30 * lit)},${Math.round(130 + 100 * lit)},${0.12 + 0.75 * near})`;
        ctx.beginPath();
        ctx.arc(mid + x1 * R, mid + y1 * R, 0.6 + 1.3 * near + lit, 0, 7);
        ctx.fill();
      }
      ctx.strokeStyle = "rgba(122,43,191,.45)";             // an orbit with something travelling on it
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.ellipse(mid, mid, R * 1.16, R * 0.36, -0.35, 0, 7); ctx.stroke();
      const p = t / 22, ex = Math.cos(p) * R * 1.16, ey = Math.sin(p) * R * 0.36;
      ctx.fillStyle = "#7a2bbf";
      ctx.beginPath(); ctx.arc(mid + ex * Math.cos(-0.35) - ey * Math.sin(-0.35), mid + ex * Math.sin(-0.35) + ey * Math.cos(-0.35), 3, 0, 7); ctx.fill();
      if (!calm) frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [size, still]);

  const move = (e) => {
    const s = spin.current, box = e.currentTarget.getBoundingClientRect();
    if (s.drag) {
      const d = (e.clientX - s.drag) / 80;
      s.a += d; s.speed = Math.max(-0.2, Math.min(0.2, d)); s.drag = e.clientX;
    }
    s.tilt = 0.45 + ((e.clientY - box.top) / box.height - 0.5) * 0.8;
  };

  return (
    <span className="ow-globe" style={{ width: size, height: size }} aria-hidden="true"
          onPointerDown={(e) => { spin.current.drag = e.clientX; e.currentTarget.setPointerCapture?.(e.pointerId); }}
          onPointerUp={() => { spin.current.drag = null; }} onPointerMove={move}
          onDoubleClick={() => { spin.current.speed = 0.2; }}>
      <canvas ref={canvas} style={{ width: size, height: size }} />
      <img src="/orin/attentive.svg" alt="" draggable="false" style={{ width: size * 0.34, height: size * 0.34 }} />
    </span>
  );
}

const clock = (ms) => {
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
};

/** `label` says what Orin is doing. `lastAt` is the last sign from the model, if there is one. */
export default function OrinWork({ label = "Orin is working", since, lastAt, small = false, quietAfter = 45000, children }) {
  const [began] = useState(() => Date.now());
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const quiet = lastAt && now - lastAt > quietAfter;
  return (
    <div className={`ow${small ? " small" : ""}${quiet ? " quiet" : ""}`} role="status" aria-live="polite">
      <Globe size={small ? 56 : 132} />
      <div className="ow-words">
        <strong>{quiet ? "Orin has gone quiet. Still waiting for a reply." : label}</strong>
        <small aria-hidden="true">{clock(now - (since || began))}</small>
        {children}
      </div>
    </div>
  );
}
