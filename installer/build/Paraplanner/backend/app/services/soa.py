"""
The SoA reasoning call. Assembles the message in the load-bearing order:

  system = SoA kit (whole, in order)          — the stable cached prefix
  user   = the frozen CCM (rendered to text)  — this client's verified picture
           + the adviser's instruction        — what to write

Then calls the model seam (server-configured reasoning model) and streams the
SoA back. This is TEXT ONLY — the reasoning call never re-reads the source
documents (handoff §2: once documents become the CCM, the CCM is the single
representation of the client). No files, no images. That is what makes the kit
prefix cacheable and the call cheap on multi-turn.

Identity seam: Open WebUI sends only a case_id (in the request's `model` field).
The store is keyed firm → client → case, so we resolve the bare case_id to its
client here, then load that case's CURRENT CCM (or a frozen snapshot at SoA time).
"""
from typing import Optional
import json

from app.core.config import DEFAULT_FIRM
from app.storage import paths, disk
from app.storage.repositories import ClientRepo, CaseRepo, CCMRepo
from app.services.soa_kit import soa_system_prompt
from app.services import ccm_tables
from app.services.model_router import router


# --------------------------------------------------------------- case lookup --
def resolve_case(case_id: str, team: str, firm: str = DEFAULT_FIRM) -> Optional[dict]:
    """Find which client owns this case, within ONE team.

    The caller knows only a case_id, so the team's clients are walked to find
    the owner. Scoped to the team on purpose: searching the whole firm would
    let a case_id from another team resolve, and that id is all a request
    carries.

    `team` is required and has no default. It used to receive `firm` in this
    position — every repository call then looked under teams/<firm-name>/,
    a folder that does not exist, so every list came back empty and the chat
    case picker had nothing in it.
    """
    clients = ClientRepo(team, firm).list()
    crepo = CaseRepo(team, firm)
    for c in clients:
        case = crepo.get(c.client_id, case_id)
        if case:
            return {"client_id": c.client_id, "case": case}
    return None


def list_case_models(team: str, firm: str = DEFAULT_FIRM) -> list[dict]:
    """The identity seam. Every case that HAS an approved CCM becomes a selectable
    "model" in Open WebUI's dropdown — labelled by client + case so the adviser
    picks a person, never types an id. The case_id is the OpenAI `model` string;
    the request carries it straight back to us. Cases with no CCM yet are hidden
    (nothing to write advice from)."""
    out = []
    clients = ClientRepo(team, firm).list()
    crepo = CaseRepo(team, firm)
    ccmrepo = CCMRepo(team, firm)
    for cl in clients:
        for case in crepo.list(cl.client_id):
            version = ccmrepo.get_version(cl.client_id, case.case_id)
            if version <= 0:
                continue  # no approved CCM -> nothing to advise on
            out.append({
                "id": case.case_id,
                "label": f"{cl.display_name} — {case.name} ({case.year})",
                "client_id": cl.client_id,
                "ccm_version": version,
            })
    return out


# ------------------------------------------------------------- CCM rendering --
def render_ccm_for_prompt(ccm: dict) -> str:
    """Render the CCM JSON into a compact, readable text block for the reasoning
    call. The kit's output_spec teaches the model the CCM schema, so we hand it
    the data faithfully (JSON) inside a labelled envelope — no interpretation,
    no reshaping. Kept deterministic so it doesn't disturb the cached prefix
    (it sits AFTER the kit, in the user turn)."""
    # Spreadsheets attached to the picture (services/ccm_tables.py) ride after it:
    # the CCM text carries a slim index, the full tables follow the END marker.
    # A case with none produces exactly the text it always did.
    body, tables_block = ccm_tables.dump_with_tables(ccm, 2)
    text = (
        "===== CLIENT CASE MEMORY (CCM) =====\n"
        "This is the verified, adviser-approved client picture for this case. "
        "It is the single source of client facts — reason only from what it "
        "states; treat every value's status and provenance as given.\n\n"
        + body
        + "\n===== END CCM ====="
    )
    return text + ("\n\n" + tables_block if tables_block else "")


def build_messages(ccm: dict, instruction: str, history: Optional[list] = None) -> list[dict]:
    """Assemble kit → CCM → instruction in the cache-safe order. History (prior
    turns of THIS conversation) rides after the CCM so the kit+CCM prefix stays
    stable across a multi-turn chat and caches."""
    system = soa_system_prompt()
    ccm_block = render_ccm_for_prompt(ccm)

    messages = [{"role": "system", "content": system}]
    # CCM as the first user turn (stable across the conversation)
    messages.append({"role": "user", "content": ccm_block})
    messages.append({
        "role": "assistant",
        "content": "The client case memory is loaded. Provide your instruction.",
    })
    # prior conversation turns (if any) then the new instruction
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": instruction})
    return messages


# ------------------------------------------------------------- the SoA call ---
def stream_soa(case_id: str, instruction: str, model_id: str,
               history: Optional[list] = None, *, team: str,
               firm: str = DEFAULT_FIRM, max_tokens: int = 32000):
    """Resolve the case, load its CCM, assemble the prompt, stream the SoA.
    Yields the same event dicts the model seam yields (delta/done/error) so the
    OpenAI-compatible endpoint can translate them to SSE chunks."""
    resolved = resolve_case(case_id, team, firm)
    if not resolved:
        yield {"type": "error", "error": f"No case found for id '{case_id}'."}
        return

    client_id = resolved["client_id"]
    ccm = CCMRepo(team, firm).get_current(client_id, case_id)
    if ccm is None:
        yield {"type": "error",
               "error": "This case has no approved CCM yet — verify and approve it first."}
        return

    messages = build_messages(ccm, instruction, history)

    # Reasoning models (GLM 5.x, DeepSeek V3.2/V4) stream their chain-of-thought
    # as separate "reasoning" events (from the model's reasoning_content field).
    # We DROP those from the SoA output — the adviser gets only the document —
    # but count them so token usage stays honest. Plain models emit no reasoning
    # events and pass straight through.
    reasoning_chars = 0
    for ev in router.stream(model_id=model_id, messages=messages,
                            max_tokens=max_tokens, temperature=0.0):
        if ev["type"] == "reasoning":
            reasoning_chars += len(ev["text"])
            continue  # never goes into the SoA
        yield ev
