# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""cs.blend - all cs. add-ons by ed3n in one extension.

The add-ons are vendored unchanged under modules/ (tools/sync_modules.py)
and registered in host mode: loader.py loads them, preferences.py keeps
their settings, ui.py adds the module switcher of the sidebar tab.

Works both as a Blender 5.2+ extension (blender_manifest.toml) and as a
legacy add-on (bl_info)."""

bl_info = {
    "name": "cs.blend",
    "author": "ed3n",
    "version": (1, 0, 0),
    "blender": (5, 2, 0),
    "location": "3D Viewport > Sidebar > cs.blend",
    "description": "All cs. add-ons in one: stickers, charms, weapons, agents, maps "
                   "and chickens",
    "category": "Object",
    "support": "COMMUNITY",
}

# Support "Reload Scripts": re-import submodules if already loaded.
if "bpy" in locals():
    import importlib

    for _mod in (catalog, loader, updates, preferences, ui):  # noqa: F821
        importlib.reload(_mod)

import bpy  # noqa: E402

from . import catalog, loader, preferences, ui, updates  # noqa: E402


def register():
    ui.register()          # switcher first: it stays the top panel of the tab
    preferences.register()  # switches only, the settings follow in apply()
    loader.apply()
    updates.register()


def unregister():
    updates.unregister()
    preferences.unregister()
    loader.unload_all()
    ui.unregister()
