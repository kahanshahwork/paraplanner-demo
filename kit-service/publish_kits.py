#!/usr/bin/env python3
"""
Assembles the three kits from app/kits/ and publishes them to the kit service.

THIS SCRIPT IS THE ONLY PLACE ASSEMBLY HAPPENS.
The ordering rules used to live in three modules inside the backend. They now
live here, run once at publish time, and the result is stored assembled. That
is the point: the client cannot re-assemble, so the client cannot drift.

Run it whenever a kit file changes:

    python publish_kits.py --dry-run          # assemble, show what would ship
    python publish_kits.py                    # assemble and upload to KV

With two Workers (demo and live) name the one you mean, from ParaIQ-targets.json:

    python publish_kits.py --target demo      # try it on the demo Worker first
    python publish_kits.py --target live      # then the one clients use (asks first)

The two compliance kits come from the knowledge base folder, not from this repo, and are
published on their own. Look first, then publish.

    python publish_kits.py --compliance --dry-run
    python publish_kits.py --compliance --target demo

Uploading goes over plain HTTPS to the Worker's admin endpoint — no wrangler,
no npm, no login. Set two environment variables once:

    setx PP_KIT_ADMIN_URL    https://your-worker.workers.dev
    setx PP_KIT_ADMIN_SECRET your-admin-secret

The Worker re-derives the checksum on arrival and refuses the upload if it does
not match, so a truncated transfer can never become the kit every firm reads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import compliance_kits
import targets

KITS_DIR = Path(__file__).resolve().parent.parent / "backend" / "app" / "res_local"
ADMIN_URL = os.getenv("PP_KIT_ADMIN_URL", "").rstrip("/")
ADMIN_SECRET = os.getenv("PP_KIT_ADMIN_SECRET", "")

# ---------------------------------------------------------------------------
# Assembly — the ordering rules, in one place
# ---------------------------------------------------------------------------

# NO KIT CARRIES THE DOCTRINE.
#
# The no-hardcoding doctrine is a standard for BUILDING a knowledge base — the
# discipline an author or auditor works under while writing kits. It is not
# instruction for a run. Every one of these three calls USES the knowledge base;
# none of them authors it.
#
# It used to be prepended to readiness and soa, which spent ~3,500 tokens on
# every single call telling the model how to audit files it was not being asked
# to audit, and framed a review or a drafting job as a kit-authoring one. The
# comprehension kit had already been fixed for exactly this reason; the other
# two had not.
#
# Order is load-bearing in all three. Do not sort, do not glob: an alphabetical
# listing happens to be correct today and would silently stop being correct the
# first time a file is renamed.
SPECS = {
    "comprehension": {
        "files": ["1_identity_and_craft.md", "2_guards.md", "3_output_spec.md"],
    },
    "readiness": {
        "files": ["1_identity_and_craft.md", "2_guards.md",
                  "requirement_index.json", "3_output_spec.md"],
    },
    "soa": {
        "files": None,      # discovered below, in layer order
    },
    "roa": {
        "files": None,      # likewise. Copied in from the knowledge base, never committed
    },
}

INDEX_BANNER = (
    "========================================================================\n"
    "REQUIREMENT INDEX — generated from the writer kit; the ONLY source of\n"
    "requirements (guard RG-5). JSON follows.\n"
    "========================================================================\n"
)


def _layer_files(kit: str) -> list[str]:
    """The six layer files of a writer kit, in layer order.

    Sorted by the leading layer number rather than by name, so layer10 would
    not sort between layer1 and layer2 if the kit ever grows that far.
    """
    folder = KITS_DIR / kit
    if not folder.is_dir():
        raise SystemExit(f"MISSING: {folder} — copy kits\\{kit} from the knowledge base. "
                         f"Refusing to publish without it.")
    found = sorted(
        (p for p in folder.iterdir() if p.is_file() and p.name.startswith("layer")),
        key=lambda p: int("".join(c for c in p.name.split("_")[0] if c.isdigit()) or 0),
    )
    return [p.name for p in found]


def assemble(name: str) -> tuple[str, list[str]]:
    """Return (assembled_text, files_used) for one kit."""
    spec = SPECS[name]
    files = spec["files"] or _layer_files(name)
    kit_dir = KITS_DIR / name

    parts: list[str] = []
    for fname in files:
        path = kit_dir / fname
        if not path.is_file():
            raise SystemExit(f"MISSING: {path} — refusing to publish a partial kit.")
        # Read BYTES and decode explicitly. read_text() applies universal
        # newline translation, which rewrites CRLF to LF — that changes the
        # checksum, and therefore the cached prompt prefix, depending on which
        # machine did the publish. Bytes in, bytes out, no translation.
        text = path.read_bytes().decode("utf-8")
        if fname.endswith(".json"):
            text = INDEX_BANNER + text
        parts.append(text)

    body = "\n\n".join(parts)

    return body, list(files)


# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------

def upload(name: str, text: str, meta: dict, url: str = "", secret: str = "") -> dict:
    """PUT one assembled kit to the Worker.

    url and secret default to the environment variables, so the original way of
    running this script is unchanged; --target passes them explicitly.
    """
    ADMIN_URL_ = (url or ADMIN_URL).rstrip("/")
    ADMIN_SECRET_ = secret or ADMIN_SECRET
    if not ADMIN_URL_ or not ADMIN_SECRET_:
        raise SystemExit(
            "PP_KIT_ADMIN_URL and PP_KIT_ADMIN_SECRET must both be set.\n"
            "  setx PP_KIT_ADMIN_URL    https://your-worker.workers.dev\n"
            "  setx PP_KIT_ADMIN_SECRET your-admin-secret\n"
            "(open a NEW terminal after setx — it does not affect the current one)"
        )
    body = json.dumps({"text": text, "meta": meta}).encode("utf-8")
    req = urllib.request.Request(
        f"{ADMIN_URL_}/admin/kits/{name}", data=body, method="PUT",
        headers={
            "Content-Type": "application/json",
            "X-Admin-Secret": ADMIN_SECRET_,
            # Cloudflare's browser-integrity check rejects urllib's default
            # "Python-urllib/3.x" with a 1010 at the edge — the request never
            # reaches the Worker, and the 403 looks exactly like a bad admin
            # secret. Identifying the tool properly gets it through.
            "User-Agent": "paraplanner-kit-publisher/1.0",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        # Two very different failures arrive as 403 and they need different
        # fixes, so name which one this is instead of leaving it to be guessed.
        if "1010" in detail or "error code" in detail:
            raise SystemExit(
                f"upload of '{name}' was blocked by Cloudflare's edge, not by your\n"
                f"Worker (error 1010 — automated-client check). The admin secret was\n"
                f"never checked. If this persists, turn off Browser Integrity Check\n"
                f"for this route in Security -> Settings.\n\n{detail}"
            )
        if e.code == 403:
            raise SystemExit(
                f"upload of '{name}' rejected: the Worker did not accept the admin\n"
                f"secret. Check PP_KIT_ADMIN_SECRET matches the ADMIN_SECRET set on\n"
                f"the Worker exactly.\n\n{detail}"
            )
        raise SystemExit(f"upload of '{name}' failed ({e.code}):\n{detail}")
    except urllib.error.URLError as e:
        raise SystemExit(f"could not reach {ADMIN_URL_} — {e.reason}")


def local_digests() -> dict:
    """sha256 of each kit as assembled from the files on this machine.

    What promote.py compares the Workers against: the repo is the source of
    truth for kits, so "is the live kit current?" means "does its checksum equal
    what these files assemble to?".
    """
    return {name: hashlib.sha256(assemble(name)[0].encode("utf-8")).hexdigest()
            for name in SPECS}


def kit_version(name: str) -> str:
    """The set version the kit's manifest carries ('' if it has none)."""
    try:
        return str(json.loads((KITS_DIR / name / "MANIFEST.json").read_text(encoding="utf-8-sig"))
                   .get("kb_version") or "")
    except (OSError, ValueError):
        return ""


def publish_one(name: str, url: str, secret: str) -> dict:
    """Assemble one kit and upload it; return the server's confirmed metadata."""
    text, files = assemble(name)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    meta = {"version": f"{kit_version(name)}-{stamp}-{digest[:8]}", "kit_version": kit_version(name), "sha256": digest, "files": files,
            "bytes": len(text.encode("utf-8")),
            "published_at": datetime.now(timezone.utc).isoformat()}
    result = upload(name, text, meta, url, secret)
    server_sha = result.get("meta", {}).get("sha256")
    if server_sha != digest:
        raise SystemExit(f"MISMATCH on '{name}': server stored {server_sha}, we sent "
                         f"{digest}. Investigate before using.")
    return result["meta"]


def compliance(kb: Path, out: Path | None, send: tuple[str, str, str] | None) -> None:
    """Assemble the compliance kits from the knowledge base, report them, and publish
    them when `send` names a Worker (address, secret, what to call it)."""
    print(f"Assembling from {kb / 'kits'}\n")
    built = []
    for name in compliance_kits.NAMES:       # assemble both first: all or nothing
        try:
            built.append((name, *compliance_kits.assemble(kb, name)))
        except compliance_kits.KitError as exc:
            raise SystemExit(f"REFUSED: {exc}")
    if send:
        print(f"Publishing to {send[2]}\n")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    for name, text, files, m in built:
        data = text.encode("utf-8")
        print(f"{name}")
        print(f"  files   {len(files)}: {', '.join(files)}")
        print(f"  size    {len(data):,} bytes (~{len(text)//4:,} tokens)")
        print(f"  sha256  {hashlib.sha256(data).hexdigest()}")
        print(f"  version {m.get('kb_version')}, master {(m.get('compliance_core') or {}).get('version')}")
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{name}.txt").write_bytes(data)
        if send:
            digest, version = hashlib.sha256(data).hexdigest(), str(m.get("kb_version") or "")
            meta = {"version": f"{version}-{stamp}-{digest[:8]}", "kit_version": version, "sha256": digest,
                    "files": files, "bytes": len(data), "published_at": datetime.now(timezone.utc).isoformat()}
            server_sha = upload(name, text, meta, send[0], send[1]).get("meta", {}).get("sha256")
            if server_sha != digest:
                raise SystemExit(f"  MISMATCH: server stored {server_sha}, we sent {digest}. Investigate before using.")
            print("  published, checksum confirmed by the server")
        print()
    if not send:
        print("Dry run — nothing uploaded.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="assemble and report, upload nothing")
    ap.add_argument("--out", type=Path,
                    help="also write the assembled kits to this directory")
    ap.add_argument("--target", metavar="NAME",
                    help="which Worker, by name from ParaIQ-targets.json "
                         "(e.g. demo or live). Omit to use PP_KIT_ADMIN_URL.")
    ap.add_argument("--yes", action="store_true",
                    help="skip the typed confirmation for a protected target")
    ap.add_argument("--compliance", action="store_true",
                    help="the two compliance kits instead, from the knowledge base folder")
    ap.add_argument("--kb", type=Path,
                    default=os.environ.get("PARAIQ_KB_DIR") or r"C:\paraplanner-knowledgebase",
                    help="knowledge base folder, for --compliance")
    args = ap.parse_args()

    url, secret, label = ADMIN_URL, ADMIN_SECRET, ADMIN_URL or "(no address set)"
    if args.target:
        try:
            tgt = targets.get_target(args.target)
        except targets.TargetError as exc:
            raise SystemExit(str(exc))
        url, secret, label = tgt.url, tgt.secret, f"{tgt.name} ({tgt.url})"
        if not args.dry_run and not targets.confirm_protected(
                tgt, "About to publish the two compliance kits." if args.compliance else "About to publish all four kits.", args.yes):
            raise SystemExit("Stopped. Nothing was published.")
    if args.compliance:
        return compliance(Path(args.kb), args.out, None if args.dry_run else (url, secret, label))

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    print(f"Assembling from {KITS_DIR}\n")
    if not args.dry_run:
        print(f"Publishing to {label}\n")

    for name in SPECS:
        text, files = assemble(name)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        meta = {
            "version": f"{kit_version(name)}-{stamp}-{digest[:8]}", "kit_version": kit_version(name),
            "sha256": digest,
            "files": files,
            "bytes": len(text.encode("utf-8")),
            "published_at": datetime.now(timezone.utc).isoformat(),
        }

        print(f"{name}")
        print(f"  files   {len(files)}: {', '.join(files)}")
        print(f"  size    {meta['bytes']:,} bytes (~{len(text)//4:,} tokens)")
        print(f"  sha256  {digest}")
        print(f"  version {meta['version']}")

        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / f"{name}.txt").write_bytes(text.encode("utf-8"))
            (args.out / f"{name}.meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        if not args.dry_run:
            result = upload(name, text, meta, url, secret)
            # The server reports the checksum IT computed. Comparing them here
            # closes the loop: if these differ the bytes changed in transit, and
            # a kit that is almost right is the dangerous kind.
            server_sha = result.get("meta", {}).get("sha256")
            if server_sha != digest:
                raise SystemExit(f"  MISMATCH: server stored {server_sha}, "
                                 f"we sent {digest}. Investigate before using.")
            print(f"  published, checksum confirmed by the server")
        print()

    if args.dry_run:
        print("Dry run — nothing uploaded.")
    else:
        print(f"Done. Check {url}/admin to see them.")


if __name__ == "__main__":
    sys.exit(main())
