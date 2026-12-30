# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Copy the modules from their own repos into cs_blend/modules/.

    python tools/sync_modules.py                      # every module at HEAD
    python tools/sync_modules.py cs_sticker=v2.1.0    # one module at a tag
    python tools/sync_modules.py --check              # vendored == lock?

Each module comes from the sibling repo (../cs.sticker for cs_sticker) by
``git archive <ref> <package>``: only committed files, so no exported
game assets. The commit and version of every module go into
cs_blend/modules.lock.toml. Never edit cs_blend/modules/<id>/ by hand.

--check exits 1 when a vendored module differs from its locked commit or
is missing, and lists repos that have newer commits than the lock.
Runs with any Python 3.11+ (Blender's own python.exe works).
"""

import argparse
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "cs_blend")
MODULES_DIR = os.path.join(PKG, "modules")
LOCK = os.path.join(PKG, "modules.lock.toml")
sys.path.insert(0, PKG)

import catalog  # noqa: E402  (cs_blend/catalog.py, no bpy)

MODULE_IDS = tuple(m.id for m in catalog.MODULES)


def repo_dir(module_id):
    return os.path.join(os.path.dirname(ROOT), "cs." + module_id[3:])


def git(repo, *args, binary=False):
    out = subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)
    return out.stdout if binary else out.stdout.decode("utf-8").strip()


def archive(repo, ref, module_id):
    """Files of the package at ref: {relative path: bytes}."""
    data = git(repo, "archive", "--format=tar", ref, module_id, binary=True)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar.getmembers():
            if member.isfile():
                rel = member.name[len(module_id) + 1:]
                files[rel] = tar.extractfile(member).read()
    return files


def tree_digest(files):
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.replace("\\", "/").encode() + b"\0" + files[rel] + b"\0")
    return h.hexdigest()


def vendored_files(module_id):
    base = os.path.join(MODULES_DIR, module_id)
    files = {}
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as fh:
                files[os.path.relpath(path, base).replace(os.sep, "/")] = fh.read()
    return files


def read_lock():
    return dict(catalog.lock())


def write_lock(lock):
    for path, preview in ((LOCK, False), (catalog.PREVIEW, True)):
        lines = ["# Written by tools/sync_modules.py, do not edit.", ""]
        for module_id in MODULE_IDS:
            entry = lock.get(module_id)
            if not entry or ("label" in entry) != preview:
                continue
            lines.append(f"[modules.{module_id}]")
            for key in ("label", "icon", "version", "blender_version_min", "ref", "commit"):
                if key in entry:
                    lines.append(f'{key} = "{entry[key]}"')
            lines.append("")
        if len(lines) > 2:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(lines))


def sync(module_id, ref, lock):
    repo = repo_dir(module_id)
    commit = git(repo, "rev-parse", ref + "^{commit}")
    files = archive(repo, commit, module_id)
    if "blender_manifest.toml" not in files:
        raise SystemExit(f"{module_id}: no blender_manifest.toml at {ref}")
    manifest = tomllib.loads(files["blender_manifest.toml"].decode("utf-8"))
    dest = os.path.join(MODULES_DIR, module_id)
    shutil.rmtree(dest, ignore_errors=True)
    for rel, data in files.items():
        path = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    lock[module_id] = {**{k: v for k, v in lock.get(module_id, {}).items() if k in ("label", "icon")},
                       "version": manifest["version"],
                       "blender_version_min": manifest.get("blender_version_min", ""),
                       "ref": ref, "commit": commit}
    dirty = git(repo, "status", "--porcelain", "--", module_id)
    note = " (repo has uncommitted changes, not copied)" if dirty else ""
    print(f"{module_id:12} {manifest['version']:8} {ref} {commit[:10]}{note}")


def check(lock):
    bad = 0
    for module_id in MODULE_IDS:
        entry = lock.get(module_id)
        if entry is None:
            print(f"{module_id:12} MISSING from the lock")
            bad += 1
            continue
        repo = repo_dir(module_id)
        expected = tree_digest(archive(repo, entry["commit"], module_id))
        if tree_digest(vendored_files(module_id)) != expected:
            print(f"{module_id:12} DIFFERS from {entry['commit'][:10]} (edited by hand?)")
            bad += 1
            continue
        ahead = git(repo, "rev-list", "--count", f"{entry['commit']}..HEAD", "--", module_id)
        info = f", repo {ahead} commit(s) ahead" if ahead != "0" else ""
        print(f"{module_id:12} ok {entry['version']}{info}")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("refs", nargs="*", help="module_id=ref, e.g. cs_sticker=v2.1.0 (default: HEAD)")
    ap.add_argument("--check", action="store_true", help="compare vendored modules with the lock")
    ap.add_argument("--only", nargs="*", default=None, help="sync only these module ids")
    args = ap.parse_args()

    lock = read_lock()
    if args.check:
        sys.exit(1 if check(lock) else 0)

    refs = {}
    for item in args.refs:
        module_id, _, ref = item.partition("=")
        if module_id not in MODULE_IDS or not ref:
            ap.error(f"bad argument {item!r}, expected <module_id>=<ref>")
        refs[module_id] = ref
    targets = args.only if args.only is not None else (list(refs) if refs else MODULE_IDS)
    for module_id in targets:
        if module_id not in MODULE_IDS:
            ap.error(f"unknown module {module_id!r}")
        sync(module_id, refs.get(module_id, "HEAD"), lock)
    write_lock(lock)


if __name__ == "__main__":
    main()
