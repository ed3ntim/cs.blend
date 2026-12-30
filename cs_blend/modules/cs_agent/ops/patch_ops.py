# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Patch operators: put a library patch or a custom image into a slot of
the active agent, clear slots, reset slot adjustments."""

import os

import bpy
from bpy.props import IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .. import utils
from ..library import registry
from ..nodes import patch_nodes


def _slot(context, index):
    root = utils.active_agent(context)
    if root is None:
        return None, None
    patches = root.cs_agent.patches
    if index < 0:
        index = root.cs_agent.patch_index
    if 0 <= index < len(patches):
        return root, patches[index]
    return root, None


def set_slot_image(root, item, path, patch_id="", name=""):
    """Assign an image to a slot and show it (one material update)."""
    item["image_path"] = path
    item["patch_id"] = patch_id
    item["patch_name"] = name or os.path.splitext(os.path.basename(path))[0]
    item["enabled"] = True
    return patch_nodes.apply_slot(root, item)


class _SlotOp:
    bl_options = {"REGISTER", "UNDO"}

    slot: IntProperty(name="Slot", default=-1, description="Slot index (-1 = active slot)",
                      options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        root = utils.active_agent(context)
        return root is not None and len(root.cs_agent.patches) > 0


class CSAGENT_OT_apply_patch(_SlotOp, bpy.types.Operator):
    """Put the patch selected in the patch list into the slot"""
    bl_idname = "cs_agent.apply_patch"
    bl_label = "Apply Patch"

    def execute(self, context):
        root, item = _slot(context, self.slot)
        patch = registry.selected_patch(context)
        if item is None or patch is None:
            self.report({"ERROR"}, "Pick a patch slot and a patch")
            return {"CANCELLED"}
        if not os.path.isfile(patch.image):
            self.report({"ERROR"}, f"Patch image missing: {patch.image}")
            return {"CANCELLED"}
        if not set_slot_image(root, item, patch.image, patch.id, patch.name):
            self.report({"ERROR"}, "Patch material not found (was the material replaced?)")
            return {"CANCELLED"}
        return {"FINISHED"}


class CSAGENT_OT_patch_from_file(_SlotOp, bpy.types.Operator, ImportHelper):
    """Use any image (PNG with alpha) as patch in the slot"""
    bl_idname = "cs_agent.patch_from_file"
    bl_label = "Custom Patch Image"

    filter_glob: StringProperty(default="*.png;*.tga;*.jpg;*.jpeg;*.webp", options={"HIDDEN"})

    def execute(self, context):
        root, item = _slot(context, self.slot)
        if item is None:
            return {"CANCELLED"}
        if not os.path.isfile(self.filepath):
            self.report({"ERROR"}, f"Not a file: {self.filepath}")
            return {"CANCELLED"}
        set_slot_image(root, item, self.filepath)
        return {"FINISHED"}


class CSAGENT_OT_clear_patch(_SlotOp, bpy.types.Operator):
    """Remove the patch from the slot"""
    bl_idname = "cs_agent.clear_patch"
    bl_label = "Clear Patch"

    def execute(self, context):
        root, item = _slot(context, self.slot)
        if item is None:
            return {"CANCELLED"}
        item["image_path"] = ""
        item["patch_id"] = ""
        item["patch_name"] = ""
        item["enabled"] = False
        patch_nodes.apply_slot(root, item)
        return {"FINISHED"}


class CSAGENT_OT_reset_patch(_SlotOp, bpy.types.Operator):
    """Reset size, rotation and offset of the slot to the model's values"""
    bl_idname = "cs_agent.reset_patch"
    bl_label = "Reset Placement"

    def execute(self, context):
        root, item = _slot(context, self.slot)
        if item is None:
            return {"CANCELLED"}
        item["size"] = 1.0
        item["rotation"] = 0.0
        item["offset"] = (0.0, 0.0)
        patch_nodes.apply_slot(root, item)
        return {"FINISHED"}


classes = (CSAGENT_OT_apply_patch, CSAGENT_OT_patch_from_file, CSAGENT_OT_clear_patch,
           CSAGENT_OT_reset_patch)
