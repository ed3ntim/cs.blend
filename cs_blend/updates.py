# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Updates of the suite and of every module on its own.

Once a day (needs Allow Online Access) the public GitHub releases of the
suite and of the loaded modules are compared with what is installed. One
popup and one click update everything, after a restart of Blender the new
versions run. Modules without a public repo only come with the suite.

An updated module brings its blender_manifest.toml along; catalog.py reads
its version from there instead of the lock file."""

import os

from . import catalog, loader
from .kit import buttons, updater

HERE = os.path.dirname(os.path.abspath(__file__))
SUITE = "cs.blend"


def _module_kits():
    """{module id: Kit} of the loaded modules that have a public repo."""
    kits = {mid: getattr(loader.state(mid).module.preferences, "KIT", None) for mid in loader.loaded_ids()}
    return {mid: kit for mid, kit in kits.items() if kit is not None and kit.repo}


class SuiteKit(buttons.Kit):
    def check(self, popup=False):
        self.kits = _module_kits()    # on the main thread, find() runs in another one
        super().check(popup)

    def _newer(self, suite=True):
        """(parts with a newer release, errors)."""
        jobs = [(SUITE, self.repo, self.asset, self.version)] if suite else []
        jobs += [(mid, kit.repo, kit.asset, catalog.BY_ID[mid].version()) for mid, kit in self.kits.items()]
        found, errors = [], []
        for key, repo, asset, installed in jobs:
            try:
                release = updater.latest_release(repo, asset)
                if updater.is_newer(release["version"], installed):
                    found.append({**release, "key": key, "installed": installed})
            except updater.NoRelease:
                pass
            except updater.UpdateError as exc:
                errors.append(exc)
        return found, errors

    def find(self):
        found, errors = self._newer()
        if not found:
            if errors:
                raise errors[0]
            return None
        if found[0]["key"] == SUITE:
            found = found[:1]    # brings its own modules
        return {"version": ", ".join(f"{self.name(r)} {r['version']}" for r in found), "parts": found}

    @staticmethod
    def name(part):
        return SUITE if part["key"] == SUITE else catalog.BY_ID[part["key"]].name

    def apply(self, release):
        if updater.is_checkout(self.addon_dir):
            raise updater.UpdateError("Runs from a git checkout, update it with git")
        done, parts = [], list(release["parts"])
        for part in parts:
            try:
                if part["key"] == SUITE:
                    keep = [f"modules/{mid}/{path}" for mid, kit in self.kits.items() for path in kit.protected]
                    updater.install(part, self.addon_dir, self.package, keep, self.blender)
                    # a module may have a newer release than the one in the suite's zip
                    catalog.forget_lock()
                    parts += self._newer(suite=False)[0]
                else:
                    info = catalog.BY_ID[part["key"]]
                    updater.install(part, info.path, info.id, self.kits[info.id].protected, self.blender)
            except updater.UpdateError as exc:
                text = f"{self.name(part)}: {exc}"
                if done:
                    text += f" ({', '.join(done)} installed, restart Blender)"
                raise updater.UpdateError(text) from exc
            done.append(self.name(part))

    def news(self):
        return ("New versions are available",
                *(f"{self.name(p)} {p['version']} (installed: {p['installed']})" for p in self.release["parts"]),
                "Your settings and libraries are kept.")


KIT = SuiteKit(
    prefix="cs_blend", title=SUITE, package="cs_blend", version=buttons.manifest_version(HERE), addon_dir=HERE,
    repo="ed3ntim/cs.blend", asset="cs_blend.zip", website="https://ed3n.gallery/apps/cs-blend/",
    user_path=lambda: loader.HOST.user_path("suite"))


def register():
    KIT.register()


def unregister():
    KIT.unregister()
