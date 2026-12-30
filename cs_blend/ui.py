# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Sidebar tab cs.blend: the module switcher on top, below it only the
panels of the chosen module (their poll is gated by the loader)."""

import bpy
from bpy.props import StringProperty

from . import catalog, loader, preferences


class CSBLEND_OT_set_module(bpy.types.Operator):
    """Show this module in the cs.blend tab"""
    bl_idname = "cs_blend.set_module"
    bl_label = "Show Module"
    bl_options = {"INTERNAL"}

    module: StringProperty()

    @classmethod
    def description(cls, context, properties):
        info = catalog.BY_ID.get(properties.module)
        return f"Show {info.name}" if info else cls.__doc__

    def execute(self, context):
        prefs = preferences.get()
        if prefs is None or self.module not in loader.loaded_ids():
            return {"CANCELLED"}
        prefs.active_module = self.module
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
        return {"FINISHED"}


class CSBLEND_PT_switcher(bpy.types.Panel):
    bl_idname = "CSBLEND_PT_switcher"
    bl_label = "cs.blend"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = loader.CATEGORY
    bl_options = {"HIDE_HEADER"}

    def draw(self, context):
        layout = self.layout
        loaded = loader.loaded_ids()
        if not loaded:
            layout.label(text="No module loaded", icon="INFO")
            layout.operator("preferences.addon_show", text="Open Preferences",
                            icon="PREFERENCES").module = loader.ADDON_ID
            return
        active = loader.active_module()
        grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for module_id in loaded:
            info = catalog.BY_ID[module_id]
            op = grid.operator(CSBLEND_OT_set_module.bl_idname, text=info.label,
                               icon=info.icon, depress=module_id == active)
            op.module = module_id


classes = (CSBLEND_OT_set_module, CSBLEND_PT_switcher)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
