# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""The modules the suite knows, in sidebar order. No bpy import here, so
tools can read it too."""

import os
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
MODULES_DIR = os.path.join(HERE, "modules")
LOCK = os.path.join(HERE, "modules.lock.toml")
PREVIEW = os.path.join(HERE, "preview.lock.toml")    # modules of test builds only, not in the public version

_lock = None


def lock():
    """modules.lock.toml (written by tools/sync_modules.py) as dict per
    module id. The installed zip has no blender_manifest.toml per module:
    Blender refuses archives with more than one manifest."""
    global _lock
    if _lock is None:
        _lock = {}
        for path in (LOCK, PREVIEW):
            try:
                with open(path, "rb") as fh:
                    _lock.update(tomllib.load(fh).get("modules", {}))
            except (OSError, tomllib.TOMLDecodeError):
                pass
    return _lock


def forget_lock():
    """Read it again: an update has replaced the file."""
    global _lock
    _lock = None


class ModuleInfo:
    def __init__(self, module_id, label, icon):
        self.id = module_id
        self.label = label          # short name on the switcher button
        self.name = "cs." + module_id[3:]
        self.icon = icon

    @property
    def path(self):
        return os.path.join(MODULES_DIR, self.id)

    def manifest(self):
        """version and blender_version_min: from the module's own manifest
        when it has one (updated on its own, or a checkout), else from the
        lock, {} if it is not vendored."""
        try:
            with open(os.path.join(self.path, "blender_manifest.toml"), "rb") as fh:
                return tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError):
            return lock().get(self.id, {})

    def version(self):
        return self.manifest().get("version", "")

    def blender_min(self):
        """blender_version_min as tuple, (0, 0, 0) when unknown."""
        text = self.manifest().get("blender_version_min", "0.0.0")
        parts = [int(p) for p in text.split(".")[:3] if p.isdigit()]
        return tuple(parts + [0] * (3 - len(parts)))


MODULES = (
    ModuleInfo("cs_sticker", "Sticker", "IMAGE_RGB_ALPHA"),
    ModuleInfo("cs_charm", "Charm", "LINKED"),
    ModuleInfo("cs_weapon", "Weapon", "TOOL_SETTINGS"),
    ModuleInfo("cs_agent", "Agent", "ARMATURE_DATA"),
    ModuleInfo("cs_map", "Map", "WORLD"),
    ModuleInfo("cs_chicken", "Chicken", "FORCE_BOID"),
) + tuple(ModuleInfo(mid, m["label"], m["icon"]) for mid, m in lock().items() if "label" in m)

BY_ID = {m.id: m for m in MODULES}
