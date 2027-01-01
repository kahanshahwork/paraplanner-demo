"""
Repositories: the only code that touches the disk store for domain objects.
Everything is read from and written to disk, so state survives restart.

CCM policy (per user decision): OVERWRITE on save — only the newest CCM is kept
in current.json. A version counter (pointer.json) increments each save so the
CCM still carries a version number (v1, v2, v3...). At SoA generation the current
CCM is FROZEN into an immutable snapshot so we can always prove which client
picture produced a given SoA.
"""
from typing import Optional
import logging
import uuid

from app.core.config import DEFAULT_FIRM
from app.models.domain import Advisor, AdvisorCreate, Client, ClientCreate, Case, CaseCreate
from app.storage import paths, disk
from app.models.domain import _now

log = logging.getLogger("paraplanner.storage")


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


# ============================================================== Advisors ======
# AdvisorRepo is GONE. Advisors moved into control.db because an advisor now
# belongs to exactly one team, and that is a constraint a JSON list cannot hold:
# nothing stops two entries claiming the same id, or an advisor ending up in no
# team at all and owning clients no session can reach. Use app.services.auth.

class ClientRepo:
    def __init__(self, team: str, firm: str = DEFAULT_FIRM):
        self.firm = firm
        self.team = team

    def list(self, advisor_id: Optional[str] = None) -> list[Client]:
        out = []
        for cid in disk.list_dirs(paths.clients_dir(self.firm, self.team)):
            meta = disk.read_json(paths.client_meta(self.firm, self.team, cid))
            if meta:
                c = Client(**{"created_at": "", **meta})
                if advisor_id is None or c.advisor_id == advisor_id:
                    out.append(c)
        return sorted(out, key=lambda c: c.created_at)

    def get(self, client_id: str) -> Optional[Client]:
        meta = disk.read_json(paths.client_meta(self.firm, self.team, client_id))
        return Client(**{"created_at": "", **meta}) if meta else None

    def create(self, data: ClientCreate) -> Client:
        client = Client(client_id=_id("cli"), **data.model_dump())
        disk.write_json(paths.client_meta(self.firm, self.team, client.client_id), client.model_dump())
        return client

    def update(self, client_id: str, patch: dict) -> Optional[Client]:
        meta = disk.read_json(paths.client_meta(self.firm, self.team, client_id))
        if not meta:
            return None
        meta.update({k: v for k, v in patch.items() if v is not None})
        meta["updated_at"] = _now()
        # CHECKED BEFORE IT IS WRITTEN. A record that cannot be read back breaks
        # every screen that shows this client; refusing the change is far better.
        client = Client(**{"created_at": "", **meta})
        disk.write_json(paths.client_meta(self.firm, self.team, client_id), meta)
        return client

    def delete(self, client_id: str) -> bool:
        d = paths.client_dir(self.firm, self.team, client_id)
        if not d.exists():
            return False
        disk.delete_tree(d)
        return True


# ================================================================= Cases ======
class CaseRepo:
    def __init__(self, team: str, firm: str = DEFAULT_FIRM):
        self.firm = firm
        self.team = team

    def list(self, client_id: str) -> list[Case]:
        out = []
        for case_id in disk.list_dirs(paths.cases_dir(self.firm, self.team, client_id)):
            meta = disk.read_json(paths.case_meta(self.firm, self.team, client_id, case_id))
            if meta:
                out.append(Case(**{"created_at": "", **meta}))
        return sorted(out, key=lambda c: (c.year, c.created_at))

    def get(self, client_id: str, case_id: str) -> Optional[Case]:
        meta = disk.read_json(paths.case_meta(self.firm, self.team, client_id, case_id))
        return Case(**{"created_at": "", **meta}) if meta else None

    def create(self, data: CaseCreate) -> Case:
        case = Case(case_id=_id("case"), **data.model_dump())
        disk.write_json(
            paths.case_meta(self.firm, self.team, case.client_id, case.case_id), case.model_dump()
        )
        # ensure sub-dirs exist
        paths.case_uploads(self.firm, self.team, case.client_id, case.case_id).mkdir(
            parents=True, exist_ok=True
        )
        return case

    def update(self, client_id: str, case_id: str, patch: dict) -> Optional[Case]:
        meta = disk.read_json(paths.case_meta(self.firm, self.team, client_id, case_id))
        if not meta:
            # SAY SO. Returning a bare None is what let a wrong team argument go
            # unnoticed: every write silently went nowhere and the app carried
            # on as though it had worked. A caller that legitimately updates a
            # deleted case still gets None and still works — this only adds a
            # line to the log, which is the difference between "the button does
            # nothing" and a one-line answer.
            log.warning("case update ignored — no case at %s (team=%s firm=%s)",
                        paths.case_meta(self.firm, self.team, client_id, case_id),
                        self.team, self.firm)
            return None
        meta.update({k: v for k, v in patch.items() if v is not None})
        meta["updated_at"] = _now()
        case = Case(**{"created_at": "", **meta})   # checked before it is written, as for clients
        disk.write_json(paths.case_meta(self.firm, self.team, client_id, case_id), meta)
        return case

    def delete(self, client_id: str, case_id: str) -> bool:
        d = paths.case_dir(self.firm, self.team, client_id, case_id)
        if not d.exists():
            return False
        disk.delete_tree(d)
        return True


# =================================================================== CCM ======
class CCMRepo:
    """Overwrite-on-save with a version counter, plus SoA-time snapshots."""

    def __init__(self, team: str, firm: str = DEFAULT_FIRM):
        self.firm = firm
        self.team = team

    def _version(self, client_id: str, case_id: str) -> int:
        p = disk.read_json(paths.ccm_pointer(self.firm, self.team, client_id, case_id))
        return p["version"] if p else 0

    def get_current(self, client_id: str, case_id: str) -> Optional[dict]:
        return disk.read_json(paths.ccm_current(self.firm, self.team, client_id, case_id))

    def get_version(self, client_id: str, case_id: str) -> int:
        return self._version(client_id, case_id)

    def save(self, client_id: str, case_id: str, ccm: dict) -> int:
        """Overwrite current.json; bump the version counter; return new version."""
        new_version = self._version(client_id, case_id) + 1
        ccm = dict(ccm)
        ccm["_version"] = new_version
        ccm["_saved_at"] = _now()
        disk.write_json(paths.ccm_current(self.firm, self.team, client_id, case_id), ccm)
        disk.write_json(
            paths.ccm_pointer(self.firm, self.team, client_id, case_id), {"version": new_version}
        )
        # keep the case meta in sync so lists show the version
        #
        # CaseRepo(self.team, self.firm) — TEAM FIRST. This read CaseRepo(self.firm),
        # and since the signature is (team, firm=DEFAULT_FIRM) that passed the
        # FIRM as the TEAM. The path built was firm/teams/<firm>/clients/... —
        # a directory that does not exist — so read_json found nothing, update()
        # returned None, and the case record was never written. No exception,
        # no log line, nothing.
        #
        # The damage was invisible in exactly the wrong way: current.json and
        # pointer.json both saved correctly, so the CCM really was on disk,
        # while the case still read ccm_version 0. The Client information step
        # stayed locked and so did the SoA chat, with a fully approved CCM
        # sitting right there — and no error anywhere to explain it.
        CaseRepo(self.team, self.firm).update(
            client_id, case_id, {"ccm_version": new_version, "status": "verified"}
        )
        return new_version

    def freeze_for_soa(self, client_id: str, case_id: str, soa_id: str) -> Optional[dict]:
        """Pin the current CCM as an immutable snapshot at SoA generation."""
        current = self.get_current(client_id, case_id)
        if current is None:
            return None
        disk.write_json(
            paths.ccm_snapshot(self.firm, self.team, client_id, case_id, soa_id), current
        )
        return current


# ============================================================ Extraction ======
class ExtractionRepo:
    """Stores the raw draft-CCM output + token accounting per case."""

    def __init__(self, team: str, firm: str = DEFAULT_FIRM):
        self.firm = firm
        self.team = team

    def uploads_dir(self, client_id: str, case_id: str):
        d = paths.case_uploads(self.firm, self.team, client_id, case_id)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_result(self, client_id: str, case_id: str, record: dict) -> None:
        from app.services import run_history
        record = dict(record)
        record["saved_at"] = _now()
        # The run being replaced is kept, whole, before the new one is written —
        # extraction.json always holds the latest run and nothing reads it
        # differently, but how many runs there were is no longer lost.
        run_history.archive_current("extraction", self.team, client_id, case_id, self.firm)
        record.setdefault("run_id", run_history.new_run_id("extraction"))
        disk.write_json(paths.case_extraction(self.firm, self.team, client_id, case_id), record)
        # reflect state on the case
        # Team first — same bug as CCMRepo.save above. This is why a finished
        # extraction left the case reading "extracting" forever: the status
        # update was written into a path that does not exist.
        CaseRepo(self.team, self.firm).update(client_id, case_id, {"status": "extracted"})

    def get_result(self, client_id: str, case_id: str):
        return disk.read_json(paths.case_extraction(self.firm, self.team, client_id, case_id))
