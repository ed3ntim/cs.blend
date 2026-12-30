# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Updates of the suite and of every module on its own.

At first online startup, refresh public modules from their release zips.
Afterwards, once a day (needs Allow Online Access), the public GitHub releases of the
suite and of the loaded modules are compared with what is installed. One
popup and one click update everything, after a restart of Blender the new
versions run. Modules without a public repo only come with the suite.

An updated module brings its blender_manifest.toml along; catalog.py reads
its version from there instead of the lock file."""

import os
import time
from types import SimpleNamespace

import bpy

from . import catalog, loader
from .kit import buttons, updater

HERE = os.path.dirname(os.path.abspath(__file__))
SUITE = "cs.blend"


# Recovery metadata for missing and broken modules, whose preferences cannot be imported.
# Never infer a repository from a private module or from the lock file.
_PUBLIC = {
    "cs_sticker": ("stickers/bundled",),
    "cs_charm": ("charms/bundled",),
    "cs_weapon": ("weapons/bundled",),
    "cs_agent": ("agents/bundled",),
    "cs_map": (),
    "cs_chicken": ("chickens/bundled",),
}


def _module_kits():
    """Snapshot public module settings on the main thread."""
    kits = {}
    for mid, protected in _PUBLIC.items():
        state = loader.state(mid)
        if state.loaded:
            kit = getattr(state.module.preferences, "KIT", None)
            if kit and kit.repo:
                kits[mid] = kit
        elif state.status in (loader.MISSING, loader.ERROR) and not loader.standalone_key(mid):
            info = catalog.BY_ID[mid]
            if info.blender_min() <= loader.blender_version():
                kits[mid] = SimpleNamespace(repo="ed3ntim/" + info.name, asset=mid + ".zip",
                                            protected=protected)
    return kits


def _installed(mid):
    info = catalog.BY_ID[mid]
    if not os.path.isfile(os.path.join(info.path, "__init__.py")):
        return "0.0.0"
    return info.version()


_replaced = set()    # broken modules with new files, they stay ERROR until the restart


def _broken(mid):
    return loader.state(mid).status == loader.ERROR and mid not in _replaced


def _wants(mid, version):
    """Newer than the installed module; a broken one also gets its own version again."""
    if _broken(mid):
        return not updater.is_newer(_installed(mid), version)
    return updater.is_newer(version, _installed(mid))


def _notice(lines):
    if bpy.app.background or not bpy.context.window_manager.windows:
        return

    def draw(self, context):
        for line in lines:
            self.layout.label(text=line)
    bpy.context.window_manager.popup_menu(draw, title="cs.blend", icon="INFO")


class SuiteKit(buttons.Kit):
    def _daily_check(self):
        if self.busy or self.installed or not bpy.app.online_access or not self._cache():
            return None
        cache = self._read_cache()
        # Existing profiles already checked for updates before this feature.
        pending = cache.get("initial_pending")
        if updater.is_checkout(self.addon_dir) or (os.path.exists(self._cache()) and not pending):
            return super()._daily_check()
        kits = _module_kits()
        if pending:
            kits = {mid: kit for mid, kit in kits.items() if mid in pending}
        if not kits:
            return super()._daily_check()
        if any(getattr(kit, "job", None) is not None for kit in kits.values()):
            return 5.0
        self.update_text = "Checking for the latest modules ..."
        self._run(lambda: ("initial", self._initial_update(kits)))
        return None

    def _initial_update(self, kits):
        """Worker: one failed download must not block other modules."""
        if updater.is_checkout(self.addon_dir):
            raise updater.UpdateError("Runs from a git checkout, update it with git")
        done, failed = [], {}
        for mid, kit in kits.items():
            info = catalog.BY_ID[mid]
            try:
                release = updater.latest_release(kit.repo, kit.asset)
                if not _wants(mid, release["version"]):
                    continue
                if not release.get("digest"):
                    raise updater.UpdateError("No checksum for automatic installation")
                updater.install(release, info.path, mid, kit.protected, self.blender)
                _replaced.add(mid)
                done.append(f"{info.name} {release['version']}")
            except (updater.UpdateError, OSError) as exc:
                failed[mid] = f"{info.name}: {exc}"
        return done, failed

    def _poll_update(self):
        if self._thread.is_alive():
            return 0.2
        value, error = self._result
        if error or value[0] != "initial":
            return super()._poll_update()
        self._thread = None
        done, failed = value[1]
        # A failing repository must not indefinitely postpone the normal
        # daily check for the suite and the other modules.
        cache = self._read_cache()
        retry = bool(cache.get("initial_pending"))
        self._write_cache(checked=cache.get("checked", time.time()), initial_pending=list(failed))
        self.release = None
        self.installed = ", ".join(done)
        self.update_error = bool(failed)
        lines = []
        if done:
            lines = ["Restart Blender to use the updated modules.", *done]
        if failed:
            lines += ["Some modules could not update. Retry at next startup.", *failed.values()]
        self.update_text = lines[0] if lines else "Modules are up to date"
        buttons._redraw()
        if lines:
            _notice(lines)
        if retry and not done:
            return super()._daily_check()
        return None

    def check(self, popup=False):
        self.kits = _module_kits()    # on the main thread, find() runs in another one
        super().check(popup)

    def _newer(self, suite=True):
        """(parts with a newer release, errors)."""
        jobs = [(SUITE, self.repo, self.asset)] if suite else []
        jobs += [(mid, kit.repo, kit.asset) for mid, kit in self.kits.items()]
        found, errors = [], []
        for key, repo, asset in jobs:
            try:
                release = updater.latest_release(repo, asset)
                if key == SUITE:
                    installed, wanted = self.version, updater.is_newer(release["version"], self.version)
                else:
                    installed, wanted = "not working" if _broken(key) else _installed(key), _wants(key, release["version"])
                if wanted:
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
                    # Disabled public modules may also have large local libraries.
                    protected = {**_PUBLIC, **{mid: kit.protected for mid, kit in self.kits.items()}}
                    keep = [f"modules/{mid}/{path}" for mid, paths in protected.items() for path in paths]
                    updater.install(part, self.addon_dir, self.package, keep, self.blender)
                    # a module may have a newer release than the one in the suite's zip
                    catalog.forget_lock()
                    _replaced.update(catalog.BY_ID)
                    parts += self._newer(suite=False)[0]
                else:
                    info = catalog.BY_ID[part["key"]]
                    updater.install(part, info.path, info.id, self.kits[info.id].protected, self.blender)
                    _replaced.add(info.id)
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
