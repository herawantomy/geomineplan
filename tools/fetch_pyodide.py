"""Download the Pyodide runtime and the wheels the in-browser app needs into ``tools/_pyodide_cache/`` (git-ignored).

The atlas build (``tools/build_site.py``) copies them into ``site/app/pyodide/`` so the page runs Python with no
CDN at run time. Every file is checked against the SHA-256 published by its source (the jsDelivr npm index for the
Pyodide core, ``pyodide-lock.json`` for the Pyodide wheels, PyPI for the pure-Python wheels).

Usage (from the repository root)::

    python tools/fetch_pyodide.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

VERSION = "314.0.8"     # Pyodide release (Python 3.14)
CORE = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
PACKAGES = ("numpy", "pandas", "scipy", "shapely", "pyyaml")   # from the Pyodide distribution (+ their depends)
PYPI = {"openpyxl": "3.1.5", "et-xmlfile": "2.0.0"}             # pure-Python wheels from PyPI
CACHE = Path(__file__).resolve().parent / "_pyodide_cache" / VERSION
NPM_INDEX = f"https://data.jsdelivr.com/v1/packages/npm/pyodide@{VERSION}"
FULL = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "geomineplan-site-build"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def fetch(url: str, dst: Path, sha256_hex: str) -> None:
    if dst.is_file() and hashlib.sha256(dst.read_bytes()).hexdigest() == sha256_hex:
        return
    data = get(url)
    got = hashlib.sha256(data).hexdigest()
    if got != sha256_hex:
        raise SystemExit(f"checksum mismatch for {url}: {got} != {sha256_hex}")
    dst.write_bytes(data)
    print(f"  {dst.name} ({len(data) / 1e6:.1f} MB)")


def wheel_list(lock: dict) -> list[str]:
    pk = lock["packages"]
    seen: list[str] = []

    def walk(n: str) -> None:
        n = n.lower()
        if n not in seen:
            seen.append(n)
            for d in pk[n]["depends"]:
                walk(d)

    for n in PACKAGES:
        walk(n)
    return seen


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    print(f"Pyodide {VERSION} -> {CACHE}")
    idx = {f["name"]: f["hash"] for f in json.loads(get(NPM_INDEX))["files"] if "hash" in f}
    for name in CORE:
        fetch(f"https://cdn.jsdelivr.net/npm/pyodide@{VERSION}/{name}", CACHE / name,
              base64.b64decode(idx[name]).hex())
    lock = json.loads((CACHE / "pyodide-lock.json").read_text(encoding="utf-8"))
    names = wheel_list(lock)
    for n in names:
        p = lock["packages"][n]
        fetch(FULL + p["file_name"], CACHE / p["file_name"], p["sha256"])
    extra = []
    for name, ver in PYPI.items():
        info = json.loads(get(f"https://pypi.org/pypi/{name}/{ver}/json"))
        whl = next(u for u in info["urls"] if u["filename"].endswith("-py3-none-any.whl")
                   or u["filename"].endswith("-py2.py3-none-any.whl"))
        fetch(whl["url"], CACHE / whl["filename"], whl["digests"]["sha256"])
        extra.append(whl["filename"])
    manifest = {"version": VERSION, "core": list(CORE),
                "packages": [lock["packages"][n]["file_name"] for n in names], "pypi": extra}
    (CACHE / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    total = sum(f.stat().st_size for f in CACHE.iterdir() if f.is_file())
    print(f"done: {total / 1e6:.1f} MB")


if __name__ == "__main__":
    sys.exit(main())
