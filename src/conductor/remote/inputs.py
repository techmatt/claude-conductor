"""Build inputs (175): `[remote] build_inputs` lists the globs a project's builds read
(sources, configs, farm files), and the wasm bundle and the farm tree's `native_build` are
keyed on those files' contents rather than the commit. A commit that touches none of them
(docs, a results script) reuses the last bundle and skips the native build.

Why: helium-hustle 308, a doc-only or results-script commit rebuilt the wasm bundle
(~36-100 s) before the next farm, so an item read three times to get a warm time.

The bundle key is `in` + 12 hex of (the inputs digest, the native fingerprint): the
fingerprint gate still decides trust, so a glob list that misses a file the native code
reads still gets a fresh bundle as soon as the fingerprint moves. Without `build_inputs`,
keys are the commit's (`client.repo_key`), as before."""

from __future__ import annotations

import hashlib
from pathlib import Path

from . import tree
from ..globs import matches

PREFIX = "in"


def digest(globs: list[str], root: Path, pinned: Path | None) -> str:
    """The hash of every repo file a glob covers: path and content. From the farm tree's own
    record when pinned (its sha256s are already there), else read from `root`."""
    if pinned is not None:
        shas = {rel: v[2] for rel, v in tree.files(pinned).items() if isinstance(v, list) and len(v) == 3}
    else:
        shas = {rel: "" for rel in tree.source_files(root)}
    h = hashlib.sha256()
    for rel in sorted(rel for rel in shas if any(matches(rel, g) for g in globs)):
        sha = shas[rel] or tree._sha(root / rel)
        h.update(f"{rel}\0{sha}\n".encode())
    return h.hexdigest()


def bundle_key(inputs: str, fingerprint: str) -> str:
    return PREFIX + hashlib.sha256(f"{inputs}\0{fingerprint}".encode()).hexdigest()[:12]


def native_build(r, cwd: Path, pinned: Path | None, inputs: str, run, say) -> int:
    """`native_build` in the farm tree, skipped when the tree's last good build had the same
    inputs (`tree.built`). Returns its exit code (0 when skipped)."""
    if pinned is not None and inputs and tree.built(pinned) == inputs:
        say("native_build skipped: its build inputs are unchanged since this farm tree's last build")
        return 0
    built = run(r.native_build, cwd)
    if built.returncode != 0:
        say(f"native_build failed ({built.returncode}): {(built.stderr or '').strip()[-500:]}")
    elif pinned is not None and inputs:
        tree.mark_built(pinned, inputs)
    return built.returncode
