# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Build the installable zip: dist/cs_blend-<version>.zip

The zip holds a single top-level folder ``cs_blend/`` with the suite
code, the vendored modules, manifest, LICENSE.md and COMMERCIAL.md (no
tests, tools or repo docs). That layout installs both as an extension and
as a legacy add-on.

    python tools/build_zip.py

The modules' own blender_manifest.toml stay out: Blender refuses an
archive with more than one manifest (version and Blender minimum of every
module are in cs_blend/modules.lock.toml).

``bundled/`` folders of the modules (personal full builds of the single
add-ons hold exported game assets there) never go into this zip.
The personal full build (--with-assets) follows in #4.
"""

import argparse
import os
import re
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "cs_blend")
DIST = os.path.join(ROOT, "dist")

EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", "bundled"}
EXCLUDE_EXT = {".pyc", ".pyo", ".blend1", ".orig", ".bak"}
LICENSE_FILES = ("LICENSE.md", "COMMERCIAL.md")


def version():
    with open(os.path.join(PKG, "blender_manifest.toml"), encoding="utf-8") as fh:
        m = re.search(r'^version\s*=\s*"([^"]+)"', fh.read(), re.M)
    if not m:
        raise SystemExit("version not found in blender_manifest.toml")
    return m.group(1)


def main():
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, f"cs_blend-{version()}.zip")
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9, allowZip64=True) as zf:
        for name in LICENSE_FILES:
            zf.write(os.path.join(ROOT, name), f"cs_blend/{name}")
        for folder, dirs, files in os.walk(PKG):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS)
            nested = os.path.dirname(folder) == os.path.join(PKG, "modules")
            for name in sorted(files):
                if os.path.splitext(name)[1].lower() in EXCLUDE_EXT:
                    continue
                if nested and name == "blender_manifest.toml":
                    continue  # one manifest per archive, the modules' data is in the lock
                path = os.path.join(folder, name)
                zf.write(path, os.path.relpath(path, ROOT).replace(os.sep, "/"))
                count += 1
    print(f"{out}: {count + len(LICENSE_FILES)} files, {os.path.getsize(out) / 1024:.0f} KiB")
    return out


if __name__ == "__main__":
    argparse.ArgumentParser(description="Build the installable add-on zip.").parse_args()
    main()
