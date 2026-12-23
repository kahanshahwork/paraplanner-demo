"""
ChatRepo — disk-backed chat sessions for the built-in chat area (the Open WebUI
replacement). Same versioned-JSON-on-disk pattern as every other repository:
nothing is lost on restart.

Layout (see storage/paths.py):
  data/{firm}/chats/{chat_id}.json
    { chat_id, title, model_id, case_id|null, created_at, updated_at,
      messages: [ {role, content, ts}, ... ] }

A chat MAY be bound to a case (case_id set): then the SoA kit + that case's CCM
are injected server-side on every completion. Unbound chats are plain
assistant chats on the selected model. The kit never appears in the stored
messages and never leaves the backend.
"""
from datetime import datetime, timezone
from typing import Optional
import uuid

from app.core.config import DEFAULT_FIRM
from app.storage import paths, disk


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _totals(messages: list[dict]) -> dict:
    """Running in/out token totals for the whole conversation."""
    return {
        "tokens_in": sum(m.get("tokens_in", 0) for m in messages),
        "tokens_out": sum(m.get("tokens_out", 0) for m in messages),
    }


class ChatRepo:
    def __init__(self, team: str, firm: str = DEFAULT_FIRM):
        self.firm = firm
        self.team = team

    def _file(self, chat_id: str):
        return paths.chat_file(self.firm, self.team, chat_id)

    def list(self) -> list[dict]:
        """Newest first; messages omitted (list is for the sidebar)."""
        out = []
        d = paths.chats_dir(self.firm, self.team)
        if d.exists():
            for p in d.glob("*.json"):
                data = disk.read_json(p)
                if data:
                    out.append({k: data.get(k) for k in
                                ("chat_id", "title", "model_id", "case_id", "mode",
                                 "created_at", "updated_at")}
                               | {"message_count": len(data.get("messages", [])),
                                  "totals": data.get("totals",
                                                     _totals(data.get("messages", [])))})
        return sorted(out, key=lambda c: c.get("updated_at") or "", reverse=True)

    def get(self, chat_id: str) -> Optional[dict]:
        return disk.read_json(self._file(chat_id), default=None)

    def create(self, model_id: str, case_id: Optional[str] = None,
               title: str = "New chat", mode: Optional[str] = None) -> dict:
        chat = {
            "chat_id": f"chat_{uuid.uuid4().hex[:10]}",
            "title": title,
            "model_id": model_id,
            "case_id": case_id,
            # "roa": a case-bound chat that writes a record of advice. None: as before.
            "mode": mode,
            "reasoning_effort": None,
            "created_at": _now(),
            "updated_at": _now(),
            "messages": [],
            "totals": {"tokens_in": 0, "tokens_out": 0},
        }
        disk.write_json(self._file(chat["chat_id"]), chat)
        return chat

    def update(self, chat_id: str, patch: dict) -> Optional[dict]:
        chat = self.get(chat_id)
        if not chat:
            return None
        for k in ("title", "model_id", "case_id", "mode", "reasoning_effort"):
            if k in patch:
                chat[k] = patch[k]
        chat["updated_at"] = _now()
        disk.write_json(self._file(chat_id), chat)
        return chat

    def append(self, chat_id: str, role: str, content: str,
               tokens_in: int = 0, tokens_out: int = 0,
               finish_reason: Optional[str] = None,
               reasoning_tokens: int = 0, cached_tokens: int = 0,
               raw: Optional[str] = None, issues: Optional[str] = None,
               render_issues: Optional[dict] = None) -> Optional[dict]:
        """Token counts are stored ON the assistant message, so the per-message
        and per-chat totals survive a reload instead of living only in the
        streaming response.

        raw and issues exist for a case-bound reply that the model split into
        its three artefacts (the client's document, the adviser's issue summary,
        the trace). `content` is then ONLY the client's document — it is what
        the chat shows and what a Word export carries. `raw` is everything the
        model actually wrote, kept because the model's own earlier turns are
        resent to it unchanged (history reads `raw`), and `issues` is the adviser
        notes, kept so the chat can show them apart from the document.

        finish_reason is stored for the same reason. "length" means the provider
        CUT THE ANSWER OFF; every other value means it chose to stop. Those two
        look identical in a chat transcript, and telling them apart after the
        fact previously meant opening the provider's own logs.
        """
        chat = self.get(chat_id)
        if not chat:
            return None
        msg = {"role": role, "content": content, "ts": _now()}
        if tokens_in or tokens_out:
            msg["tokens_in"] = tokens_in
            msg["tokens_out"] = tokens_out
        if finish_reason:
            msg["finish_reason"] = finish_reason
        if reasoning_tokens:
            msg["reasoning_tokens"] = reasoning_tokens
        if cached_tokens:
            msg["cached_tokens"] = cached_tokens
        if raw is not None and raw != content:
            msg["raw"] = raw
        if issues:
            msg["issues"] = issues
        if render_issues:
            # what the reply's tables / figures needed repairing (render_lint); the
            # screen repairs them either way, this only records that it had to
            msg["render_issues"] = render_issues
        chat["messages"].append(msg)
        # first user message names the chat
        if chat["title"] == "New chat" and role == "user":
            chat["title"] = (content.strip().split("\n")[0][:60]) or "New chat"
        chat["totals"] = _totals(chat["messages"])
        chat["updated_at"] = _now()
        disk.write_json(self._file(chat_id), chat)
        return chat

    def truncate(self, chat_id: str, keep: int) -> Optional[dict]:
        """Keep the first `keep` messages, drop the rest. Backs regenerate
        (drop the last assistant turn) and edit-and-resend (drop from the
        edited message onward)."""
        chat = self.get(chat_id)
        if not chat:
            return None
        chat["messages"] = chat.get("messages", [])[:keep]
        chat["totals"] = _totals(chat["messages"])
        chat["updated_at"] = _now()
        disk.write_json(self._file(chat_id), chat)
        return chat

    # ------------------------------------------------------------ figures ----
    # A figure the model wrote badly is put right by the screen (see
    # services/figure_repair.py and the frontend's figureRepair.js). These two
    # methods are how the corrected text, or the fact that a figure was given up
    # on, reaches the stored message. They touch nothing outside a ```mermaid /
    # ```chart fence, leave `updated_at` alone (a repair is not activity and must
    # not reorder the sidebar), and keep counts and opaque ids only.

    _TEXT_FIELDS = ("content", "raw", "issues")      # `raw` is what the model reads back as its own history

    def patch_figure(self, chat_id: str, kind: str, original: str, repaired: str,
                     how: str = "model") -> Optional[dict]:
        """Replace the figure whose source is `original` with `repaired`, in every stored
        field that holds it. Returns {"changed": messages_changed} or None for no such chat.
        Changes nothing (changed == 0) when the exact figure is not there."""
        from app.services import figure_repair as fr
        chat = self.get(chat_id)
        if not chat:
            return None
        changed = 0
        for m in chat.get("messages", []):
            if m.get("role") != "assistant":
                continue
            hit = False
            for f in self._TEXT_FIELDS:
                new = fr.replace_figure(m.get(f), kind, original, repaired)
                if new is not None:
                    m[f] = new
                    hit = True
            if hit:
                m["render_issues"] = fr.bump(m.get("render_issues"), how)
                changed += 1
        if changed:
            disk.write_json(self._file(chat_id), chat)
        return {"changed": changed}

    def figure_given_up(self, chat_id: str, kind: str, source: str, record: bool = False) -> Optional[bool]:
        """Was this figure already given up on? With record=True, note that it now is.
        None for no such chat."""
        from app.services import figure_repair as fr
        chat = self.get(chat_id)
        if not chat:
            return None
        d = fr.digest(kind, source)
        found, dirty = False, False
        for m in chat.get("messages", []):
            if m.get("role") != "assistant":
                continue
            if not any(fr.contains(m.get(f), kind, source) for f in self._TEXT_FIELDS):
                continue
            if d in (m.get("fig_dropped") or []):
                found = True
            elif record:
                m["fig_dropped"] = [*(m.get("fig_dropped") or []), d]
                m["render_issues"] = fr.bump(m.get("render_issues"), "dropped")
                found, dirty = True, True
        if dirty:
            disk.write_json(self._file(chat_id), chat)
        return found

    def delete(self, chat_id: str) -> bool:
        f = self._file(chat_id)
        if f.exists():
            f.unlink()
            return True
        return False
