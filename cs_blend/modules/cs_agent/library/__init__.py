# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Agent and patch database.

    catalog.py   Agent / Patch, loading libraries, search + filter
    gltf.py      reads glTF JSON (materials, skin, mesh roles)
    patches.py   patch slots of the CS2 character material, UV mapping
    rig.py       canonical bone names of the CS2 skeleton
    registry.py  Blender glue: shared catalog, UI list mirrors, previews

Everything except the registry is pure Python and unit tested without
Blender (tests/test_library.py).
"""


def register():
    from . import registry
    registry.register()


def unregister():
    from . import registry
    registry.unregister()
