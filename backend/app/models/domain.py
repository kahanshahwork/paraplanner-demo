"""
Domain models. Pydantic gives validation + clean JSON in/out. These mirror the
on-disk JSON exactly, so a file read straight-parses into a model.
"""
from pydantic import BaseModel, Field, field_validator
from typing import Optional, Literal, Any
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- Advisor ----
class Advisor(BaseModel):
    advisor_id: str
    name: str
    email: Optional[str] = None
    status: Literal["active", "inactive"] = "active"
    created_at: str = Field(default_factory=_now)


class AdvisorCreate(BaseModel):
    name: str
    email: Optional[str] = None


# ------------------------------------------------------------- Statuses ----
#
# "lead" WAS REMOVED. It described a sales pipeline the app does not have: there
# was no way to convert a lead, nothing changed when one became a client, and it
# was the DEFAULT — so every client ever added started life mislabelled and most
# stayed that way.
#
# Old records are read as "active" rather than rejected. Tightening a Literal
# makes Pydantic refuse any stored value no longer in the list, and the symptom
# is not a helpful message but a screen that will not load at all — on an
# upgraded install, holding a firm's real clients, which is the machine least
# available to debug.
ClientStatus = Literal["active", "inactive"]

# mode="before" so it runs BEFORE the Literal is enforced. A validator that ran
# afterwards would never see the value — Pydantic would already have rejected
# the record, which is the whole failure being prevented.
_lead_shim = field_validator("status", mode="before")


def _drop_lead(cls, value):
    return "active" if value == "lead" else value


# ----------------------------------------------------------------- Client ----
class Client(BaseModel):
    client_id: str
    advisor_id: str                       # which advisor owns this client
    display_name: str
    status: ClientStatus = "active"
    mobile: Optional[str] = None
    email: Optional[str] = None
    created_at: str = Field(default_factory=_now)
    updated_at: str = Field(default_factory=_now)

    _no_lead = _lead_shim(_drop_lead)


class ClientCreate(BaseModel):
    # Upper limits far above any real value: they stop a megabyte "name" being
    # stored and then sent to every screen that lists clients.
    advisor_id: str = Field(max_length=64)
    display_name: str = Field(max_length=200)
    mobile: Optional[str] = Field(None, max_length=60)
    email: Optional[str] = Field(None, max_length=254)
    status: ClientStatus = "active"

    _no_lead = _lead_shim(_drop_lead)


# ------------------------------------------------------------------- Case ----
class Case(BaseModel):
    case_id: str
    client_id: str
    year: str                             # e.g. "2026"
    name: str                             # case name given by advisor
    status: Literal[
        "created", "extracting", "extracted", "verified", "soa_generated"
    ] = "created"
    created_at: str = Field(default_factory=_now)
    updated_at: str = Field(default_factory=_now)
    ccm_version: int = 0                  # 0 = no CCM yet
    purpose: Optional[Literal["compliance"]] = None   # made for a compliance check of uploaded documents
    parent_case_id: Optional[str] = None  # a record of advice case made from an earlier case


class CaseCreate(BaseModel):
    purpose: Optional[Literal["compliance"]] = None
    client_id: str = Field(max_length=64)
    year: str = Field(max_length=20)
    name: str = Field(max_length=200)
