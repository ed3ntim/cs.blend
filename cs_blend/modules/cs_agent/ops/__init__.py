# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Operators and the logic behind them.

    spawn.py        glTF import, templates, per-agent copies and patch materials
    placement.py    3D cursor / on-selected placement, stored alignment
    agent_ops.py    spawn, delete, pose helpers, transform and part updates
    patch_ops.py    patches: library patch or custom image into a slot
    gloves.py       glove skins from cs.weapon bound to the agent's rig
    glove_ops.py    choose, refit and remove those gloves
    library_ops.py  refresh, open folder, reload templates
"""

import bpy

from . import agent_ops, glove_ops, library_ops, patch_ops

_classes = (*library_ops.classes, *agent_ops.classes, *patch_ops.classes, *glove_ops.classes)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
