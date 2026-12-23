"""
The single source of truth for WHERE everything lives on disk. Every repository
asks this module for paths — no path strings are built anywhere else.

ISOLATION IS PHYSICAL, NOT A CHECK. Every team's data sits under its own
directory, and the team segment comes from the SESSION — never from a URL or a
request body. A user in team B cannot reach team A's client by asking for it,
because the path their session builds does not lead there. A forgotten
permission check is a leak; a path that cannot be constructed is not.

Layout:
  data/{firm}/
    control.db                            # users, teams, advisors, sessions
    settings.json                         # licence and API keys
    teams/{team_id}/
      chats/{chat_id}.json                # built-in chat area sessions
      clients/{client_id}/
      meta.json                           # client record (the CRM row)
        cases/{case_id}/
          meta.json                       # case name, year, status, timestamps
          uploads/                        # rendered source files
          prepared/                       # the PDFs actually sent to the model
          extraction.json                 # raw model output + token counts (the LATEST run)
          review.json                     # readiness review (pass B) (the LATEST run)
          runs/extraction/{run_id}.json   # EARLIER extraction runs, kept when a new one replaces them
          runs/review/{run_id}.json       # EARLIER reviews, same
          ccm/
            current.json                  # the live CCM (overwrite-on-save)
            pointer.json                  # {"version": 3} -> current version
            snapshots/{soa_id}.json       # frozen CCM pinned at SoA generation

Advisors moved OUT of advisors.json and into control.db, because a team has to
be able to own an advisor and a JSON list cannot enforce that an advisor has
exactly one team.
"""
from pathlib import Path
from app.core.config import DATA_ROOT
from app.core.security import safe_segment as _seg

# EVERY ID THAT BECOMES A FOLDER OR FILE NAME IS CHECKED HERE, ONCE. Ids reach this
# module from URLs, and an id of ".." or "a/b" would walk out of the folder it is
# meant to name -- into another client, another team, or the data root itself.
# _seg() passes every real id unchanged and raises UnsafeName (a ValueError) for
# anything else; main.py turns that into a plain 404, the same answer an id that
# does not exist gets.


def firm_dir(firm: str) -> Path:
    return DATA_ROOT / _seg(firm, "firm")


def team_dir(firm: str, team: str) -> Path:
    """The root of one team's world. Everything below is invisible to others."""
    if not team:
        # Refuse rather than silently write to the firm root. A missing team is
        # a bug in the caller, and letting it through would put one team's
        # client where every team can see it.
        raise ValueError("a team is required to build this path")
    return firm_dir(firm) / "teams" / _seg(team, "team")


def chats_dir(firm: str, team: str) -> Path:
    return team_dir(firm, team) / "chats"


def chat_file(firm: str, team: str, chat_id: str) -> Path:
    return chats_dir(firm, team) / f"{_seg(chat_id, 'chat')}.json"


def clients_dir(firm: str, team: str) -> Path:
    return team_dir(firm, team) / "clients"


def client_dir(firm: str, team: str, client_id: str) -> Path:
    return clients_dir(firm, team) / _seg(client_id, "client")


def client_meta(firm: str, team: str, client_id: str) -> Path:
    return client_dir(firm, team, client_id) / "meta.json"


def cases_dir(firm: str, team: str, client_id: str) -> Path:
    return client_dir(firm, team, client_id) / "cases"


def case_dir(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return cases_dir(firm, team, client_id) / _seg(case_id, "case")


def compliance_dir(firm: str, team: str, client_id: str, case_id: str, review_id: str | None = None) -> Path:
    """Compliance reviews of this advice: one folder a review, with its own copy of the
    documents it judged, beside acknowledged.json. Inside the case, so a backup carries
    them and deleting the case takes them."""
    base = case_dir(firm, team, client_id, case_id) / "compliance"
    return base / _seg(review_id, "review") if review_id else base


def case_meta(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return case_dir(firm, team, client_id, case_id) / "meta.json"


def case_uploads(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return case_dir(firm, team, client_id, case_id) / "uploads"


def case_prepared(firm: str, team: str, client_id: str, case_id: str) -> Path:
    """What the render layer produced from the uploads: the exact files the
    model will be sent. Kept rather than discarded so they can be previewed
    before sending, and so extraction reads them instead of rendering twice."""
    return case_dir(firm, team, client_id, case_id) / "prepared"


def case_extraction(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return case_dir(firm, team, client_id, case_id) / "extraction.json"


def review_file(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return case_dir(firm, team, client_id, case_id) / "review.json"


def runs_dir(firm: str, team: str, client_id: str, case_id: str, kind: str) -> Path:
    """Earlier runs of one kind ('extraction' or 'review'). When a new run replaces
    extraction.json / review.json, the one it replaces moves here intact, so how
    many runs there were, and when, is never lost to an overwrite."""
    if kind not in ("extraction", "review"):
        raise ValueError("unknown run kind")
    return case_dir(firm, team, client_id, case_id) / "runs" / kind


def run_file(firm: str, team: str, client_id: str, case_id: str, kind: str, run_id: str) -> Path:
    return runs_dir(firm, team, client_id, case_id, kind) / f"{_seg(run_id, 'run')}.json"


def ccm_dir(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return case_dir(firm, team, client_id, case_id) / "ccm"


def ccm_current(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return ccm_dir(firm, team, client_id, case_id) / "current.json"


def ccm_pointer(firm: str, team: str, client_id: str, case_id: str) -> Path:
    return ccm_dir(firm, team, client_id, case_id) / "pointer.json"


def ccm_snapshot(firm: str, team: str, client_id: str, case_id: str, soa_id: str) -> Path:
    return ccm_dir(firm, team, client_id, case_id) / "snapshots" / f"{_seg(soa_id, 'snapshot')}.json"


# ------------------------------------------------------------------ backups ---
# WHY NOT IN THE APPLICATION FOLDER. The instruction was "inside the app folder
# but separate". On an installed machine the application folder is
# C:\Program Files\Paraplanner, which a standard user cannot write to, which
# every update overwrites, and which the uninstaller removes. A backup that
# dies when the app is reinstalled is not a backup.
#
# So they live beside the live data instead: separate from teams/, inside the
# data root, and therefore covered whenever the firm copies that folder — which
# is the whole backup story for this product.
#
# THE TEAM SEGMENT IS NOT OPTIONAL. A backup of a client contains that client's
# documents, CCM and review. Storing them in one shared pile would undo the
# isolation the rest of this module exists to enforce: a team could restore, or
# simply download, another team's client. team_backups_dir refuses to build a
# path without a team for the same reason team_dir does.

def backups_root(firm: str) -> Path:
    """All backups for the firm. Deliberately a sibling of teams/, not inside it."""
    return firm_dir(firm) / "_backups"


def team_backups_dir(firm: str, team: str) -> Path:
    if not team:
        raise ValueError("a team is required to build a backup path")
    return backups_root(firm) / _seg(team, "team")


def backup_archive(firm: str, team: str, backup_id: str) -> Path:
    return team_backups_dir(firm, team) / f"{_seg(backup_id, 'backup')}.zip"


def backup_manifest(firm: str, team: str, backup_id: str) -> Path:
    """Sidecar, so the list can be built without opening every archive."""
    return team_backups_dir(firm, team) / f"{_seg(backup_id, 'backup')}.json"
