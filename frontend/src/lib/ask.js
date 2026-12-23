/**
 * A question the app has to stop for, asked in the app's own dialog.
 *
 *   if (!await ask({ title: "Remove this file?", body: "...", action: "Remove", danger: true })) return;
 *   const pw = await ask({ title: "...", field: { label: "Temporary password" } });   // text, or null
 *   await tell({ title: "Save failed", body: "..." });
 *
 * <AskHost/> in App.jsx draws whichever question is waiting. Questions queue, so two
 * asked together are both answered.
 */
let queue = [];
const listeners = new Set();
const changed = () => listeners.forEach((f) => f());

export const waiting = () => queue[0] || null;
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }

export function ask(question) {
  return new Promise((resolve) => {
    const q = { cancel: "Cancel", action: "Continue", ...question };
    q.answer = (value) => { queue = queue.filter((x) => x !== q); changed(); resolve(value); };
    queue = [...queue, q];
    changed();
  });
}

export const tell = (message) => ask({ action: "OK", ...message, cancel: null });
