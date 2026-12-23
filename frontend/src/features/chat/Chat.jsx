import Working from "../../components/Working";
import ReasoningPulse from "../../components/ReasoningPulse";
import { Fragment, useEffect, useMemo, useRef, useState, useCallback } from "react";
import { useSearchParams, Link } from "react-router-dom";
import { api, API_BASE } from "../../api/client";
import "./chat.css";
import RoaPanel from "./RoaPanel";
import Orin, { OrinGreeting } from "../../components/Orin";
import RichMessage from "../rich/RichMessage";
import { splitArtefacts } from "../rich/richText";
import { replaceFigure } from "../rich/figureRepair";
import { copyRich, copyText, messageHtml } from "../rich/clipboard";
import { exportToWord, safeFilename } from "../rich/exportWord";
import { groupByDay, timeOf, dayKey, dayLabel, stamp } from "../../lib/datetime";

/* A stored case-bound reply is the client's document plus, apart from it, the
   adviser's notes. Replies stored before the split carry both in one string; those
   are separated here the same way so no existing chat shows the trace. */
const artefactsOf = (m) => (m.issues ? { document: m.content, issues: m.issues } : splitArtefacts(m.content));


/* The SAME model is served by more than one provider — z-ai/glm-5.2 exists on
   both NVIDIA Build and OpenRouter — and they bill separately, so which one is
   selected has to be visible at a glance rather than inferred from a label the
   provider happened to choose. A flat list showed "GLM 5.2" and "Z.AI: GLM 5.2"
   as neighbours with nothing to tell them apart. */
/* Short form for the collapsed pill, where the full name would crowd the bar. */
/* Providers first in this order; anything new falls in after, alphabetically. */
const PROVIDER_ORDER = ["nvidia", "openrouter", "openai", "anthropic"];
const fmtElapsed = (ms) => {
  const s = Math.max(0, Math.round(ms / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
};

/* THE RAIL IS GROUPED, NOT A FLAT LIST. By client first (the question is nearly
   always "that client's chat"), then by day within each client. A chat with no case
   is under General; one whose case was deleted keeps its place under Deleted case,
   last, so it neither vanishes nor pretends to belong to someone. Clients are ordered
   by their most recent activity, so the people being worked on today are at the top. */
function groupChats(sessions) {
  const by = new Map();
  for (const s of sessions) {
    const key = s.client_id || (s.client_name === "Deleted case" ? "~deleted" : "~general");
    if (!by.has(key)) by.set(key, { key, name: s.client_name || "General", chats: [], latest: "" });
    const g = by.get(key);
    g.chats.push(s);
    if ((s.updated_at || "") > g.latest) g.latest = s.updated_at || "";
  }
  const rank = (g) => (g.key === "~deleted" ? 2 : g.key === "~general" ? 1 : 0);
  return [...by.values()]
    .sort((a, b) => rank(a) - rank(b) || (a.latest < b.latest ? 1 : -1))
    .map((g) => ({
      ...g,
      days: groupByDay(
        [...g.chats].sort((a, b) => ((a.updated_at || "") < (b.updated_at || "") ? 1 : -1)),
        (c) => c.updated_at || c.created_at),
    }));
}

const COLLAPSE_KEY = "paraiq.chat.collapsed";
function loadCollapsed() {
  try { return JSON.parse(localStorage.getItem(COLLAPSE_KEY) || "{}") || {}; } catch { return {}; }
}

export default function Chat() {
  const [params, setParams] = useSearchParams();
  const [sessions, setSessions] = useState([]);
  const [models, setModels] = useState([]);
  const [cases, setCases] = useState([]);
  const [chat, setChat] = useState(null);
  const [input, setInput] = useState("");
  const [roaReady, setRoaReady] = useState(false);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const [ctx, setCtx] = useState(null);
  const [editing, setEditing] = useState(null);
  const [editDraft, setEditDraft] = useState("");
  const [renaming, setRenaming] = useState(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [copied, setCopied] = useState(null);
  const [menu, setMenu] = useState(null);          // "model" | "effort" | null
  const [exporting, setExporting] = useState(null);  // message index being turned into a Word file
  const [notice, setNotice] = useState("");
  const [collapsed, setCollapsed] = useState(loadCollapsed);   // client key → true

  /* Streaming state is bound to a chat id, so switching chats mid-answer shows
     the other conversation at rest and the reply still lands where it belongs. */
  const [live, setLive] = useState(null);
  // live = { chatId, content, reasoning, startedAt, lastAt }
  const [tick, setTick] = useState(0);             // drives the elapsed timer

  const abortRef = useRef(null);
  const runIdRef = useRef(null);
  const threadRef = useRef(null);
  const bottomRef = useRef(null);
  const taRef = useRef(null);
  const atBottom = useRef(true);

  const streaming = live !== null;
  const liveHere = chat && live?.chatId === chat.chat_id;

  const refreshSessions = useCallback(
    () => api.listChats().then(setSessions).catch(() => {}), []);

  useEffect(() => {
    Promise.all([
      api.listChats().then(setSessions).catch(() => {}),
      api.listModels().then(setModels).catch(() => {}),
      api.listChatCases().then(setCases).catch(() => {}),
    ]).finally(() => setReady(true));
  }, []);

  useEffect(() => {
    if (!streaming) return;
    const t = setInterval(() => setTick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [streaming]);

  const wantCase = params.get("case");
  useEffect(() => {
    if (!ready || !wantCase || !models.length) return;
    const asked = params.get("mode") === "roa" ? "roa" : "soa";
    const existing = sessions.find((s) => s.case_id === wantCase && (s.mode === "roa" ? "roa" : "soa") === asked);
    (existing ? api.getChat(existing.chat_id)
      : api.createChat({ model_id: models[0].id, case_id: wantCase, mode: asked }))
      .then((c) => { setChat(c); setParams({}, { replace: true }); refreshSessions(); })
      .catch((e) => setError(String(e.message || e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, wantCase, models.length]);

  // Readiness belongs to the case on screen.
  useEffect(() => { setRoaReady(false); }, [chat?.case_id]);

  useEffect(() => {
    if (!chat) { setCtx(null); return; }
    api.chatContext(chat.chat_id).then(setCtx).catch(() => setCtx(null));
  }, [chat?.chat_id, chat?.model_id, chat?.case_id, chat?.messages?.length]);

  const onScroll = () => {
    const el = threadRef.current;
    if (el) atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 140;
  };
  // A long chat has nothing between "scroll" and "scroll for a while" — these
  // two jump straight to either end. Scrolling to the top also turns off the
  // auto-follow (atBottom), the same way reading upward by hand already does,
  // so a new token streaming in does not immediately drag the view back down.
  const jumpToTop = () => {
    atBottom.current = false;
    threadRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  };
  const jumpToBottom = () => {
    atBottom.current = true;
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  };
  useEffect(() => {
    if (atBottom.current) bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat?.messages?.length, live?.content, live?.thinkSince]);

  useEffect(() => {
    const el = threadRef.current;
    if (!el) return;
    const onClick = (e) => {
      const btn = e.target.closest(".code-copy");
      if (!btn) return;
      copyText(decodeURIComponent(btn.dataset.code)).then((ok) => {
        btn.textContent = ok ? "Copied" : "Select and copy";
        setTimeout(() => { btn.textContent = "Copy"; }, 1500);
      });
    };
    el.addEventListener("click", onClick);
    return () => el.removeEventListener("click", onClick);
  }, [chat?.chat_id]);

  useEffect(() => {
    const close = () => setMenu(null);
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);

  const model = models.find((m) => m.id === chat?.model_id) || models[0];
  const effort = chat?.reasoning_effort ?? model?.default_reasoning ?? null;
  const boundCase = cases.find((c) => c.id === chat?.case_id);
  // A case-bound chat writes an SoA, or a record of advice on earlier advice.
  const roa = Boolean(chat?.case_id) && chat?.mode === "roa";
  const needsInputs = roa && !roaReady;
  const rail = groupChats(sessions);
  const toggleClient = (key) => setCollapsed((c) => {
    const next = { ...c, [key]: !c[key] };
    try { localStorage.setItem(COLLAPSE_KEY, JSON.stringify(next)); } catch { /* private window */ }
    return next;
  });
  const msgs = chat?.messages || [];
  const lastIsAssistant = msgs.length > 0 && msgs[msgs.length - 1].role === "assistant";

  // Models grouped by the provider that will actually serve — and bill for —
  // the call, in a stable order so the menu doesn't reshuffle between loads.
  const modelGroups = (() => {
    const by = {};
    models.forEach((m) => { (by[m.provider] ||= []).push(m); });
    return Object.keys(by)
      .sort((a, b) => {
        const ia = PROVIDER_ORDER.indexOf(a), ib = PROVIDER_ORDER.indexOf(b);
        return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
      })
      .map((p) => [p, by[p]]);
  })();

  // ── session actions ─────────────────────────────────────────────────────
  const openChat = (id) => {
    if (id === chat?.chat_id) return;
    api.getChat(id).then((c) => { setChat(c); setError(""); atBottom.current = true; }).catch(() => {});
  };
  const newChat = async () => {
    const model_id = chat?.model_id || models[0]?.id;
    if (!model_id) { setError("No models available."); return; }
    const created = await api.createChat({ model_id, case_id: null });
    setChat(created); setError(""); refreshSessions();
  };
  const removeChat = async (e, id) => {
    e.stopPropagation();
    if (live?.chatId === id) return;
    await api.deleteChat(id);
    if (chat?.chat_id === id) setChat(null);
    refreshSessions();
  };
  const saveRename = async (id) => {
    const title = renameDraft.trim(); setRenaming(null);
    if (!title) return;
    await api.patchChat(id, { title });
    if (chat?.chat_id === id) setChat((c) => ({ ...c, title }));
    refreshSessions();
  };
  const patchChat = async (patch) => {
    if (!chat) return;
    const updated = await api.patchChat(chat.chat_id, patch);
    setChat((c) => ({ ...c, ...patch, ...updated }));
    refreshSessions();
  };

  // ── streaming ───────────────────────────────────────────────────────────
  const runStream = async (target, url, body, optimisticUser) => {
    const chatId = target.chat_id;
    setError("");
    setLive({ chatId, content: "", thinkSince: null, startedAt: Date.now(),
              lastAt: Date.now() });
    if (optimisticUser != null) {
      setChat((c) => (c && c.chat_id === chatId
        ? { ...c, messages: [...(c.messages || []), { role: "user", content: optimisticUser, ts: new Date().toISOString() }] } : c));
    }

    const controller = new AbortController();
    abortRef.current = controller;
    const rid = api.newRunId();
    runIdRef.current = rid;
    let acc = "", usage = null, failed = null;
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // run_id travels with the turn so the server can be told to stop it.
        body: JSON.stringify({ ...body, run_id: rid }),
        signal: controller.signal,
      });
      if (!res.ok) {
        let d = await res.text();
        try { d = JSON.parse(d).detail || d; } catch { /* plain */ }
        throw new Error(d);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const frames = buf.split("\n\n");
        buf = frames.pop();
        for (const frame of frames) {
          if (frame.trimStart().startsWith(":")) continue;   // keep-alive
          if (!frame.startsWith("data:")) continue;
          const data = frame.slice(5).trim();
          if (data === "[DONE]") continue;
          try {
            const o = JSON.parse(data);
            if (o.delta) acc += o.delta;
            if (o.done) usage = o.done;
            if (o.error) failed = o.error;
            if (o.phase === "notes") {
              // The client document is complete; the model is now writing the
              // adviser notes and checks, which are held back until the end.
              // Each of these is proof the run is alive, so it resets the silence
              // clock exactly as a token would.
              setLive((l) => (l && l.chatId === chatId
                ? { ...l, phase: "notes", notesAt: l.notesAt || Date.now(), lastAt: Date.now() } : l));
            }
            if (o.delta || o.reasoning) {
              // lastAt IS THE POINT. A reasoning signal is proof the run is
              // alive, so it resets the silence clock exactly as answer
              // tokens do — see the escalation below for what went wrong
              // when only the start time was tracked. The signal carries no
              // text (0.7.22): the screen is told THAT the model is
              // reasoning, never what.
              const t = Date.now();
              setLive((l) => (l && l.chatId === chatId
                ? { ...l, content: acc, lastAt: t,
                    thinkSince: o.reasoning ? (l.thinkSince || t) : l.thinkSince } : l));
            }
          } catch { /* partial frame */ }
        }
      }
    } catch (e) {
      if (e.name !== "AbortError") failed = String(e.message || e);
    } finally {
      setLive(null);
      if (failed) setError(failed);
      if (acc && !failed) {
        // `document` and `issues` come back with the finished reply: the client's
        // document exactly as stored, and the adviser's notes kept apart from it.
        const { document: doc, issues, ...counts } = usage || {};
        const msg = { role: "assistant", content: doc ?? acc, issues: issues || undefined,
                      model: target.model_id, effort, ts: new Date().toISOString(), ...counts };
        setChat((c) => {
          if (!c || c.chat_id !== chatId) return c;
          const messages = [...(c.messages || []), msg];
          return {
            ...c, messages,
            totals: {
              tokens_in: (c.totals?.tokens_in || 0) + (usage?.tokens_in || 0),
              tokens_out: (c.totals?.tokens_out || 0) + (usage?.tokens_out || 0),
            },
          };
        });
      }
      refreshSessions();
    }
  };

  const send = async () => {
    const message = input.trim();
    if (!message || streaming || needsInputs) return;
    let active = chat;
    if (!active) {
      const model_id = models[0]?.id;
      if (!model_id) { setError("No models available."); return; }
      active = await api.createChat({ model_id, case_id: null });
      setChat(active);
    }
    setInput("");
    if (taRef.current) taRef.current.style.height = "auto";
    atBottom.current = true;
    await runStream(active, `${API_BASE}/api/chat/sessions/${active.chat_id}/send`, { message }, message);
  };

  const regenerate = async () => {
    if (!chat || streaming || !msgs.length) return;
    if (msgs[msgs.length - 1].role === "assistant") {
      setChat((c) => ({ ...c, messages: c.messages.slice(0, -1) }));
    }
    await runStream(chat, `${API_BASE}/api/chat/sessions/${chat.chat_id}/regenerate`, {}, null);
  };

  const resendEdited = async (index) => {
    const text = editDraft.trim(); setEditing(null);
    if (!text || !chat) return;
    await api.truncateChat(chat.chat_id, index);
    const fresh = { ...chat, messages: chat.messages.slice(0, index) };
    setChat(fresh);
    await runStream(fresh, `${API_BASE}/api/chat/sessions/${chat.chat_id}/send`, { message: text }, text);
  };

  /* ABORTING THE FETCH WAS NOT STOPPING ANYTHING. It tore down the browser's
     connection; the server generator carried on, the provider kept producing
     tokens, and they were still billed. A case-bound turn sends ~172,000
     tokens, so the run has to be told to stop as well as ignored. */
  const stop = () => {
    abortRef.current?.abort();
    if (runIdRef.current) {
      api.cancelRun(runIdRef.current).catch(() => {});
    }
    setLive(null);
  };
  const copyMessage = async (i, text) => {
    setCopied((await copyText(text)) ? i : null);
    setTimeout(() => setCopied(null), 1500);
  };
  // A reply is copied as formatted content AND as text, so pasting into Word or
  // Google Docs gives headings and real tables, and pasting into a plain box
  // gives the markdown.
  const copyAssistant = async (i, text, e) => {
    const root = e.currentTarget.closest(".assistant-body")?.querySelector(".rich-root");
    const ok = root ? await copyRich(messageHtml(root), text)
      : await copyText(text);
    setCopied(ok ? i : null);
    setTimeout(() => setCopied(null), 1500);
  };
  // A diagram or chart was put right (rules or the model, checked on this screen) and stored by
  // the server; swap the corrected text into the messages held here so it is drawn in place.
  const figureChatId = chat?.chat_id;
  const figureFix = useMemo(() => !figureChatId ? null : {
    chatId: figureChatId,
    onFixed: (kind, original, repaired) => setChat((c) => {
      if (!c || c.chat_id !== figureChatId) return c;
      let touched = false;
      const messages = c.messages.map((m) => {
        if (m.role !== "assistant") return m;
        const next = { ...m };
        for (const f of ["content", "raw", "issues"]) {
          const t = m[f] ? replaceFigure(m[f], kind, original, repaired) : null;
          if (t !== null) { next[f] = t; touched = true; }
        }
        return next;
      });
      return touched ? { ...c, messages } : c;
    }),
  }, [figureChatId]);

  const exportWord = async (i, markdown, kind) => {
    setExporting(i); setNotice(""); setError("");
    try {
      const label = boundCase?.label || chat?.title || "";
      const base = kind === "notes" ? "Adviser notes" : roa ? "Record of Advice" : "Statement of Advice";
      const warnings = await exportToWord(
        kind === "notes" ? `# Adviser notes\n\n${markdown}` : markdown,
        `${safeFilename(`${base} - ${label}`) || base}.docx`,
        { footerLeft: label });
      if (warnings.length) setNotice(warnings.join(" "));
    } catch (e) {
      setError(`The Word file could not be made: ${e.message || e}`);
    } finally { setExporting(null); }
  };
  const onKey = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };
  const autoGrow = (e) => {
    e.target.style.height = "auto";
    e.target.style.height = Math.min(e.target.scrollHeight, 200) + "px";
  };

  // THE ESCALATION MEASURES SILENCE, NOT ELAPSED TIME.
  //
  // It measured Date.now() - startedAt, so a healthy run said "Nothing
  // received for 2 minutes — you can stop and retry" at the two minute mark
  // WHILE REASONING WAS STREAMING ON THE SAME SCREEN. The message was not
  // merely unhelpful, it was false, and it invited someone to kill a working
  // SoA draft. A long reasoning pass is normal; silence is not, and only
  // silence is worth escalating over.
  const idle = live ? Date.now() - (live.lastAt || live.startedAt) : 0;
  const streamingReasoning = Boolean(live && live.thinkSince && idle < 45000);
  // After the document the notes are written out of sight. Said plainly, so a
  // finished-looking reply with no movement is not mistaken for a stuck run; the
  // silence warnings below still apply (the heartbeat keeps `idle` honest).
  const inNotes = Boolean(live && live.phase === "notes");
  const notesLabel = idle >= 120000 ? "Nothing received for 2 minutes — you can stop and retry"
    : idle >= 45000 ? "Still working…"
    : "Client document complete — now writing the adviser notes and checks…";
  const waitLabel = idle >= 120000
    ? "Nothing received for 2 minutes — you can stop and retry"
    : idle >= 45000 ? "Still working…"
    : streamingReasoning ? "Reasoning…"
    : effort === "none" ? "Responding…" : "Thinking…";

  return (
    <div className="chatpage">
      {/* ── history rail ── */}
      <aside className="chatlist">
        <button className="btn btn-primary chatlist-new" onClick={newChat}>+ New chat</button>
        <div className="chatlist-items">
          {rail.map((g) => {
            const open = !collapsed[g.key] || g.chats.some((c) => c.chat_id === chat?.chat_id);
            return (
              <div key={g.key} className="chatgroup">
                <button className="chatgroup-head" onClick={() => toggleClient(g.key)}
                  aria-expanded={open}>
                  <span className="chatgroup-caret">{open ? "▾" : "▸"}</span>
                  <span className="chatgroup-name">{g.name}</span>
                  <span className="chatgroup-count">{g.chats.length}</span>
                </button>
                {open && g.days.map((day) => (
                  <div key={day.key} className="chatday">
                    <div className="chatday-label">{day.label}</div>
                    {day.items.map((s) => (
                      <div key={s.chat_id}
                        className={"chatlist-item" + (chat?.chat_id === s.chat_id ? " active" : "")}
                        onClick={() => openChat(s.chat_id)}
                        onDoubleClick={() => { setRenaming(s.chat_id); setRenameDraft(s.title); }}>
                        {renaming === s.chat_id ? (
                          <input className="chatlist-rename" autoFocus value={renameDraft}
                            onClick={(e) => e.stopPropagation()}
                            onChange={(e) => setRenameDraft(e.target.value)}
                            onBlur={() => saveRename(s.chat_id)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") saveRename(s.chat_id);
                              if (e.key === "Escape") setRenaming(null);
                            }} />
                        ) : (
                          <>
                            <div className="chatlist-title">{s.title}</div>
                            <div className="chatlist-sub">
                              {s.case_name ? `◆ ${s.case_name} · ` : ""}{s.message_count} msg
                              {" · "}<span title={stamp(s.updated_at)}>{timeOf(s.updated_at)}</span>
                              {live?.chatId === s.chat_id && <span className="chatlist-live"> · answering</span>}
                            </div>
                            <button className="chatlist-del" title="Delete"
                              onClick={(e) => removeChat(e, s.chat_id)}>×</button>
                          </>
                        )}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            );
          })}
          {sessions.length === 0 && <div className="chatlist-empty">No chats yet</div>}
        </div>
      </aside>

      {/* ── thread ── */}
      <section className="chatmain">
        <header className="chatbar" onClick={(e) => e.stopPropagation()}>
          {/* NO MODEL, NO REASONING CONTROL, NO PROVIDER TAG.
              Both pickers lived here and both are gone. The model and the
              reasoning effort are assigned by the supplier and delivered with
              the licence — the server ignores anything this page sends. Left
              in place they disclosed the router by name on the first screen a
              firm opens, and offered a catalogue nobody here is allowed to
              choose from. The case picker stays: attaching a case is the
              firm's decision and always was. */}

          {/* case picker */}
          <select className={"chatbar-select" + (chat?.case_id ? " case-on" : "")}
            value={chat?.case_id || ""}
            onChange={(e) => patchChat({ case_id: e.target.value })}
            disabled={!chat || streaming}>
            <option value="">No case — general chat</option>
            {cases.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
          {/* Documents are written in the SoA and RoA section. A chat answers about the
              case or about compliance; one already writing a record of advice keeps it. */}
          {chat && (
            <select className="chatbar-select" aria-label="Kind of chat"
              value={chat.mode === "compliance" ? "compliance" : roa ? "roa" : chat.case_id ? "soa" : "general"}
              onChange={(e) => patchChat({ mode: e.target.value })} disabled={streaming}>
              {chat.case_id ? <option value="soa">About the case</option>
                : <option value="general">General questions</option>}
              {roa && <option value="roa">Record of Advice</option>}
              <option value="compliance">Compliance questions</option>
            </select>
          )}

          <div className="spacer" />

          {chat?.created_at && (
            <span className="chatbar-started" title={`Last message ${stamp(chat.updated_at || chat.created_at)}`}>
              Started {stamp(chat.created_at)}
            </span>
          )}

          {chat?.totals && (chat.totals.tokens_in > 0 || chat.totals.tokens_out > 0) && (
            <span className="chatbar-tokens" title="Whole-chat token totals">
              in {chat.totals.tokens_in.toLocaleString()} · out {chat.totals.tokens_out.toLocaleString()}
            </span>
          )}
        </header>

        {/* ROOM LEFT, AND ONLY WHEN IT MATTERS. The prompt grows every turn
            because the whole chat is resent, so the space for an answer
            shrinks. NOTHING IS EVER REMOVED from the conversation to make
            room — a chat that quietly forgets its early turns is worse than
            one that says it is full, because the forgetting is invisible. */}
        {ctx?.warn && (
          <div className={ctx.full ? "chat-room chat-room-full" : "chat-room"}>
            <strong>{ctx.full ? "This chat is full." : "This chat is getting full."}</strong>{" "}
            Ask for a summary of this chat, then start a new chat on this case
            and paste it in. Nothing here is lost.
          </div>
        )}

        {roa && <RoaPanel key={chat.case_id} caseId={chat.case_id} onReady={setRoaReady} />}

        <div className="chatthread" ref={threadRef} onScroll={onScroll}>
          {/* AN EMPTY THREAD, not "no chat selected". This was `!chat`, so the
              greeting vanished the moment a chat row existed — and pressing
              New chat creates one immediately. The result was that the only
              way to see Orin was to have no chat at all, which is not a state
              anyone lands in after their first message. An empty thread is an
              empty thread however it got there. */}
          {msgs.length === 0 && !streaming && (
            <div className="chat-hello">
              {/* Orin introduces himself once, in the empty state. A blank box
                  with a cursor tells a new user nothing about what this can
                  actually do for them. */}
              {/* NO MENTION OF KITS OR WHAT RIDES ALONG. That sentence
                  described the plumbing — which the firm neither chose nor
                  needs — and read like release notes. What they want to know is
                  whether it is worth talking to. */}
              <OrinGreeting>
                Paraplanning's second pair of eyes. Ask me anything, or bring a
                client case along and I'll already know the details.
              </OrinGreeting>
              <p className="chat-hello-hint">
                Cases open here from <Link to="/clients">a case's pipeline</Link>.
              </p>
            </div>
          )}

          {chat && msgs.length === 0 && boundCase && (
            <div className="chat-attached">
              <strong>{boundCase.label}</strong> attached — CCM v
              {boundCase.ccm_version} is included with every message.
            </div>
          )}

          {msgs.map((m, i) => (
            <Fragment key={i}>
            {/* A DAY HEADING whenever the day changes, so a long chat reads
                against the calendar: what was asked on the 14th and what on the 15th. */}
            {m.ts && dayKey(m.ts) && (i === 0 || dayKey(msgs[i - 1].ts) !== dayKey(m.ts)) && (
              <div className="msg-day"><span>{dayLabel(m.ts)}</span></div>
            )}
            <article className={`message ${m.role}`}>
              {m.role === "user" ? (
                editing === i ? (
                  <div className="msg-edit">
                    <textarea className="input" rows={3} autoFocus value={editDraft}
                      onChange={(e) => setEditDraft(e.target.value)} />
                    <div className="msg-editbtns">
                      <button className="btn btn-primary btn-sm" onClick={() => resendEdited(i)}>Send</button>
                      <button className="btn btn-sm" onClick={() => setEditing(null)}>Cancel</button>
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="user-bubble">{m.content}</div>
                    {m.ts && <div className="msg-time" title={stamp(m.ts)}>{timeOf(m.ts)}</div>}
                    <div className="msg-actions">
                      <button onClick={() => copyMessage(i, m.content)}>{copied === i ? "Copied" : "Copy"}</button>
                      {!streaming && (
                        <button onClick={() => { setEditDraft(m.content); setEditing(i); }}>Edit</button>
                      )}
                    </div>
                  </>
                )
              ) : (
                <div className="assistant-body">
                  <div className="assistant-label">
                    {/* ORIN, AND NOTHING ELSE. This used to read "Orin ·
                        OpenAI: GPT-5.6 Luna · High" on every stored reply. The
                        reasoning was that an adviser checking which model wrote
                        something needs it on the record — but the model is
                        still on the record, in the usage ledger and on the
                        control plane. It does not need to be on the firm's
                        screen, where it names the router on every message. */}
                    <Orin mood="neutral" size="xs" alt="" />
                    <strong>Orin</strong>
                  </div>

                  <div className="markdown">
                    <RichMessage text={artefactsOf(m).document} figureFix={figureFix} />
                  </div>

                  {artefactsOf(m).issues && (
                    <details className="adv-notes">
                      <summary>Adviser notes <small>for you — not part of the client's document</small></summary>
                      <div className="adv-body markdown"><RichMessage text={artefactsOf(m).issues} figureFix={figureFix} /></div>
                      <div className="adv-actions">
                        <button onClick={() => exportWord(`n${i}`, artefactsOf(m).issues, "notes")}
                          disabled={exporting === `n${i}`}>
                          {exporting === `n${i}` ? "Preparing…" : "Export Word"}
                        </button>
                      </div>
                    </details>
                  )}

                  {/* "length" means the provider CUT THIS OFF. An answer that
                      stops early looks exactly like one that finished, so it is
                      said plainly here rather than left to the provider's logs. */}
                  {m.finish_reason === "length" && (
                    <div className="msg-cut">
                      Cut off — this answer hit the output ceiling before it
                      finished{m.reasoning_tokens
                        ? `, after ${m.reasoning_tokens.toLocaleString()} tokens of reasoning`
                        : ""}. It is incomplete.
                    </div>
                  )}

                  {(m.tokens_in || m.tokens_out) ? (
                    <div className="msg-tokens">
                      in <strong>{(m.tokens_in || 0).toLocaleString()}</strong> · out{" "}
                      <strong>{(m.tokens_out || 0).toLocaleString()}</strong> · total{" "}
                      <strong>{((m.tokens_in || 0) + (m.tokens_out || 0)).toLocaleString()}</strong>
                      {m.reasoning_tokens ? (
                        <> · reasoning <strong>{m.reasoning_tokens.toLocaleString()}</strong></>
                      ) : null}
                      {m.cached_tokens ? (
                        <> · <span className="tok-cached" title="Billed at the cached rate, not full input price">
                          cached <strong>{m.cached_tokens.toLocaleString()}</strong>
                        </span></>
                      ) : null}
                      {m.finish_reason && m.finish_reason !== "stop" && m.finish_reason !== "length"
                        ? <> · stopped on <strong>{m.finish_reason}</strong></> : null}
                    </div>
                  ) : null}

                  {m.ts && <div className="msg-time" title={stamp(m.ts)}>{timeOf(m.ts)}</div>}

                  <div className="msg-actions">
                    <button onClick={(e) => copyAssistant(i, artefactsOf(m).document, e)}>{copied === i ? "Copied" : "Copy"}</button>
                    {chat?.case_id && (
                      <button onClick={() => exportWord(i, artefactsOf(m).document, "doc")}
                        disabled={exporting === i}>
                        {exporting === i ? "Preparing…" : "Export Word"}
                      </button>
                    )}
                    {i === msgs.length - 1 && !streaming && (
                      <button onClick={regenerate}>Regenerate</button>
                    )}
                  </div>
                </div>
              )}
            </article>
            </Fragment>
          ))}

          {liveHere && (
            <article className="message assistant">
              <div className="assistant-body">
                <div className="assistant-label">
                  <Orin mood="attentive" size="xs" bob alt="" />
                  {/* ORIN, AND NOTHING ELSE. The model name and the effort
                      used to sit here on every reply, which named the router
                      hundreds of times a day on the screen a firm stares at
                      most. */}
                  <strong>Orin</strong>
                </div>

                {/* THE WAITING MESSAGE STAYS UP WHILE THE MODEL THINKS.
                    It used to vanish the moment the first reasoning token
                    arrived, which is the exact moment the longest wait begins —
                    leaving a blinking cursor and no sign of life for minutes on
                    a case-bound turn. Reasoning is not the answer, so it does
                    not end the wait. The first ANSWER token does. */}
                {!live.content && (
                  /* The escalating label still wins once something is
                     genuinely wrong — "nothing for 2 minutes" is information,
                     and burying it under a cheerful rotation would be hiding a
                     fault behind decoration. Otherwise the lines rotate. */
                  <div className="thinking">
                    {/* A case-bound turn is an SoA draft and takes minutes,
                        so it gets the longer lines and the slower rotation.
                        The chat lines are written for a few seconds. */}
                    <Working task={chat?.mode === "compliance" ? "compliance" : chat?.case_id ? (roa ? "roa" : "soa") : "chat"}
                             label={idle >= 45000 ? waitLabel : undefined} />
                    <small>{fmtElapsed(Date.now() - live.startedAt)}</small>
                  </div>
                )}
                {/* The model's reasoning is never shown — only that it is
                    happening, from the first signal until the answer starts. */}
                {live.thinkSince && !live.content && (
                  <ReasoningPulse since={live.thinkSince} lastAt={live.lastAt} />
                )}
                {live.content && (
                  <div className="markdown">
                    <RichMessage text={live.content} streaming={!inNotes} />
                    {inNotes ? (
                      <div className={"notes-phase" + (idle >= 45000 ? " slow" : "")} role="status" aria-live="polite">
                        <span className="notes-spin" aria-hidden="true" />
                        <span>{notesLabel}</span>
                        <small>{fmtElapsed(Date.now() - (live.notesAt || live.startedAt))}</small>
                      </div>
                    ) : (
                      <span className="cursor">▍</span>
                    )}
                  </div>
                )}
              </div>
            </article>
          )}

          {notice && (
            <div className="chat-notice">
              <div>{notice}</div>
              <button className="btn btn-sm" onClick={() => setNotice("")}>Dismiss</button>
            </div>
          )}
          {error && (
            <div className="chat-error">
              <div>{error}</div>
              <button className="btn btn-sm" onClick={() => setError("")}>Dismiss</button>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* JUMP TO EITHER END. Added back for long chats — the only way to
            reach the first message before this was scrolling by hand through
            everything in between. Shown only once there is a thread worth
            jumping around in. */}
        {chat && chat.messages?.length > 0 && (
          <div className="chat-jump">
            <button className="chat-jumpbtn" title="Jump to the top" aria-label="Scroll to top of chat"
              onClick={jumpToTop}>↑</button>
            <button className="chat-jumpbtn" title="Jump to the latest message" aria-label="Scroll to bottom of chat"
              onClick={jumpToBottom}>↓</button>
          </div>
        )}

        <footer className="chatcomposer">
          {chat && lastIsAssistant && !streaming && (
            <div className="chat-regen">
              <button className="btn btn-sm" onClick={regenerate}>↻ Regenerate</button>
            </div>
          )}
          <div className="chatcomposer-box">
            <textarea ref={taRef} className="chatcomposer-input" rows={1}
              placeholder={needsInputs ? "Add the earlier advice and the adviser's confirmation above first" : boundCase
                ? `Message about ${boundCase.label}…`
                : "Message… (Enter to send, Shift+Enter for a new line)"}
              value={input} disabled={streaming}
              onChange={(e) => { setInput(e.target.value); autoGrow(e); }}
              onKeyDown={onKey} />
            {streaming
              ? <button className="btn chatcomposer-btn stop" onClick={stop}>■ Stop</button>
              : <button className="btn btn-primary chatcomposer-btn" onClick={send}
                  disabled={!input.trim() || needsInputs}>Send</button>}
          </div>
          <div className="chatcomposer-hint">
            {streaming && !liveHere
              ? "Another chat is still answering — its reply saves there."
              : boundCase
                ? "The case picture is included with every message and never appears in the chat."
                : "No case attached — the model holds no client facts."}
          </div>
        </footer>
      </section>
    </div>
  );
}
