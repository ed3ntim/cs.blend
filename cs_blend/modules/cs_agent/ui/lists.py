# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""UILists: agent library, patch library, patch slots of an agent."""

import bpy

from ..library import registry

# Rarity -> built-in color-tag icon (closest match to the CS2 agent colors).
RARITY_ICONS = {
    "common": "STRIP_COLOR_09",
    "rare": "STRIP_COLOR_05",
    "mythical": "STRIP_COLOR_06",
    "legendary": "STRIP_COLOR_07",
    "ancient": "STRIP_COLOR_01",
}
TEAM_ICONS = {"CT": "STRIP_COLOR_05", "T": "STRIP_COLOR_03"}


class CSAGENT_UL_library(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        agent = registry.get_catalog().get(item.agent_id)
        icon_id = registry.preview_icon(agent) if agent else 0
        row = layout.row(align=True)
        text = f"{item.name} | {item.faction}" if item.faction else item.name
        if icon_id:
            row.label(text=text, icon_value=icon_id)
        else:
            row.label(text=text, icon="ERROR" if item.has_missing else "ARMATURE_DATA")
        sub = row.row(align=True)
        sub.alignment = "RIGHT"
        if item.patchable:
            sub.label(text="", icon="TEXTURE")
        if item.has_missing:
            sub.label(text="", icon="ERROR")
        sub.label(text=item.team or "-")
        sub.label(text="", icon=RARITY_ICONS.get(item.rarity, "BLANK1"))

    def filter_items(self, context, data, propname):
        # Filtering happens in registry.sync_items; keep the given order.
        return [], []


class CSAGENT_UL_patches(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        patch = registry.get_catalog().get_patch(item.patch_id)
        icon_id = registry.preview_icon(patch) if patch else 0
        text = f"{item.name}  ({item.collection})" if item.collection else item.name
        if icon_id:
            layout.label(text=text, icon_value=icon_id)
        else:
            layout.label(text=text, icon="TEXTURE")

    def filter_items(self, context, data, propname):
        return [], []


class CSAGENT_UL_slots(bpy.types.UIList):
    """Patch slots of the active agent."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        row.label(text=item.name)
        sub = row.row()
        sub.alignment = "RIGHT"
        sub.label(text=item.patch_name or "empty")


class CSAGENT_UL_gloves(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        from ..ops import gloves
        icon_id = gloves.preview_icon(item.skin_id)
        if icon_id:
            layout.label(text=item.name, icon_value=icon_id)
        else:
            layout.label(text=item.name, icon="HAND")

    def filter_items(self, context, data, propname):
        return [], []


classes = (CSAGENT_UL_library, CSAGENT_UL_patches, CSAGENT_UL_slots, CSAGENT_UL_gloves)
