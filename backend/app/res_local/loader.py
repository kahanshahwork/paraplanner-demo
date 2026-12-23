"""Development only: read the resources from the files in this folder.

This folder is never copied into an installer. The installed app has no local
resources and always fetches them from the resource service with its licence key.
"""
from __future__ import annotations

from pathlib import Path

DIR = Path(__file__).resolve().parent

SPEC = {
    "comprehension": ["1_identity_and_craft.md", "2_guards.md", "3_output_spec.md"],
    "readiness": ["1_identity_and_craft.md", "2_guards.md",
                  "requirement_index.json", "3_output_spec.md"],
    "soa": None,
    "roa": None,      # like soa: the layer files, in layer order
}

INDEX_BANNER = (
    "========================================================================\n"
    "REQUIREMENT INDEX — generated from the writer kit; the ONLY source of\n"
    "requirements (guard RG-5). JSON follows.\n"
    "========================================================================\n"
)


def files(name: str) -> list[str]:
    listed = SPEC[name]
    if listed is not None:
        return listed
    soa_dir = DIR / name
    if not soa_dir.is_dir():
        raise RuntimeError(f"the folder {soa_dir} does not exist")
    found = sorted(
        (f for f in soa_dir.iterdir() if f.is_file() and f.name.startswith("layer")),
        key=lambda f: int("".join(c for c in f.name.split("_")[0] if c.isdigit()) or 0),
    )
    if not found:
        raise RuntimeError(f"no layer files were found in {soa_dir}")
    return [f.name for f in found]


def assemble(name: str) -> str:
    if name not in SPEC:
        raise RuntimeError(f"no resource named '{name}'")
    parts = []
    for fname in files(name):
        path = DIR / name / fname
        if not path.is_file():
            raise RuntimeError(f"{path} is missing")
        text = path.read_bytes().decode("utf-8")
        if fname.endswith(".json"):
            text = INDEX_BANNER + text
        parts.append(text)
    return "\n\n".join(parts)
