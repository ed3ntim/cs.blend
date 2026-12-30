# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""3D Viewport sidebar panels (tab "cs.agent"): Library, Placement,
Active Agent with the sections Patches, Gloves, Special Shader and
Integrations."""

import bpy

from .. import api, utils
from ..kit import ui
from ..library import registry
from ..nodes import special_shader
from ..ops import gloves
from ..ops.spawn import agent_of
from .lists import RARITY_ICONS

TAB = "cs.agent"


class _Panel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = TAB


class CSAGENT_PT_library(_Panel, bpy.types.Panel):
    bl_label = "Library"
    bl_idname = "CSAGENT_PT_library"

    def draw(self, context):
        layout = self.layout
        state = context.window_manager.cs_agent
        catalog = registry.get_catalog()
        ui.search(layout, state, "cs_agent.refresh_library")
        if not catalog.agents:
            ui.empty(layout, "agents", utils.ADDON_ID)
            ui.warnings(layout, "cs_agent_warnings", catalog.report.warnings)
            return
        layout.row(align=True).prop(state, "filter_team", expand=True)
        layout.prop(state, "filter_collection", text="")
        layout.template_list("CSAGENT_UL_library", "", state, "items", state, "index", rows=6)
        ui.count(layout, len(state.items), registry.match_count(), "agents")

        agent = registry.selected_agent(context)
        if agent is not None:
            ui.info(layout, "cs_agent_preview", agent.name, (
                (agent.faction, "COMMUNITY"),
                (agent.collection, "OUTLINER_COLLECTION"),
                (agent.rarity_label, RARITY_ICONS.get(agent.rarity, "BLANK1")),
                ("Patches supported" if agent.patchable else "", "TEXTURE"),
                ("Model file missing" if agent.missing_files() else "", "ERROR"),
            ), registry.preview_icon(agent))
        ui.warnings(layout, "cs_agent_warnings", catalog.report.warnings)


class CSAGENT_PT_placement(_Panel, bpy.types.Panel):
    bl_label = "Placement"
    bl_idname = "CSAGENT_PT_placement"

    def draw(self, context):
        layout = self.layout
        s = context.scene.cs_agent_place
        col = layout.column(align=True)
        col.prop(s, "scale")
        col.prop(s, "rotation")
        layout.prop(s, "show_defusekit")
        layout.prop(s, "align_to_surface")
        layout.prop(s, "parent_to_target")
        ui.primary(layout, "cs_agent.spawn", "Spawn at Cursor", "PIVOT_CURSOR").mode = "CURSOR"
        layout.operator("cs_agent.spawn", text="Spawn on Selected", icon="SNAP_FACE").mode = "SELECTED"


class CSAGENT_PT_active(_Panel, bpy.types.Panel):
    bl_label = "Active Agent"
    bl_idname = "CSAGENT_PT_active"

    @classmethod
    def poll(cls, context):
        return utils.active_agent(context) is not None

    def draw(self, context):
        layout = self.layout
        root = utils.active_agent(context)
        state = root.cs_agent
        agent = agent_of(root)
        ui.head(layout, agent.display_name if agent else root.name, "cs_agent.select_in_library")
        if agent is None:
            layout.label(text="Not in the current library", icon="INFO")

        body = ui.section(layout, "cs_agent_transform", "Transform")
        if body is not None:
            col = body.column(align=True)
            col.prop(state, "scale")
            col.prop(state, "rotation")
            row = body.row(align=True)
            row.prop(state, "show_gloves", toggle=True)
            row.prop(state, "show_defusekit", toggle=True)

        rigged = root.type == "ARMATURE"
        if rigged:
            body = ui.section(layout, "cs_agent_rig", "Rig")
            if body is not None:
                body.label(text=f"{len(root.data.bones)} bones", icon="BONE_DATA")
                row = body.row(align=True)
                row.operator("cs_agent.pose_mode", icon="POSE_HLT")
                row.operator("cs_agent.rest_pose", icon="LOOP_BACK")
                if "eye_target" in root.data.bones:
                    body.label(text="Gaze: move bone eye_target", icon="HIDE_OFF")
        else:
            layout.label(text="No armature in this model", icon="INFO")

        body = ui.section(layout, "cs_agent_material", "Material", closed=True)
        if body is not None:
            body.prop(state, "roughness_min")
        for key, title, draw, show, closed in (
                ("patches", "Patches", draw_patches, True, False),
                ("gloves", "Gloves", draw_gloves, rigged, True),
                ("special_shader", "Special Shader", draw_special_shader, rigged, True),
                ("integrations", "Integrations", draw_integrations, True, True)):
            body = ui.section(layout, f"cs_agent_{key}", title, closed) if show else None
            if body is not None:
                draw(body, context)
        ui.delete(layout, "cs_agent.delete", "Delete Agent")


def draw_patches(layout, context):
    root = utils.active_agent(context)
    state = root.cs_agent
    if not state.patches:
        layout.label(text="This agent has no patch slots", icon="INFO")
        return
    layout.template_list("CSAGENT_UL_slots", "", state, "patches", state, "patch_index",
                         rows=3, type="DEFAULT")
    if not 0 <= state.patch_index < len(state.patches):
        return
    item = state.patches[state.patch_index]

    # Patch picker
    wm = context.window_manager.cs_agent
    box = layout.box()
    box.label(text="Patch Library", icon="TEXTURE")
    box.prop(wm, "patch_search", text="", icon="VIEWZOOM")
    box.prop(wm, "patch_collection", text="")
    box.template_list("CSAGENT_UL_patches", "", wm, "patch_items", wm, "patch_index", rows=4)
    total, shown = registry.patch_match_count(), len(wm.patch_items)
    text = f"{total} of {len(registry.get_catalog().patches)} patches"
    if shown < total:
        text += f" (first {shown})"
    box.label(text=text)
    patch = registry.selected_patch(context)
    if patch is not None:
        icon_id = registry.preview_icon(patch)
        if icon_id:
            box.template_icon(icon_value=icon_id, scale=4.0)
    row = box.row(align=True)
    row.operator("cs_agent.apply_patch", icon="CHECKMARK")
    row.operator("cs_agent.patch_from_file", text="Custom Image", icon="FILEBROWSER")

    # Slot settings
    box = layout.box()
    row = box.row()
    row.label(text=f"{item.name}: {item.patch_name or 'empty'}", icon="TEXTURE")
    row.operator("cs_agent.clear_patch", text="", icon="X")
    col = box.column(align=True)
    col.prop(item, "size")
    col.prop(item, "rotation")
    col.prop(item, "offset")
    box.prop(item, "show_backing")
    box.operator("cs_agent.reset_patch", icon="LOOP_BACK")


def draw_gloves(layout, context):
    root = utils.active_agent(context)
    api = gloves.weapon_api()

    # Worn gloves
    worn = gloves.custom_gloves(root)
    if not worn:
        layout.label(text="Agent's own gloves", icon="HAND")
    for glove in worn:
        box = layout.box()
        skin_id = glove.get("cs_weapon_skin", glove.get(utils.PROP_GLOVE, ""))
        icon_id = gloves.preview_icon(skin_id, api) if api is not None else 0
        info = api.skin_info(glove) if api is not None else None
        name = info["name"] if info else glove.name
        row = box.row()
        if icon_id:
            row.label(text=name, icon_value=icon_id)
        else:
            row.label(text=name, icon="HAND")
        row.operator("cs_agent.default_gloves", text="", icon="X")
        if gloves.is_stale(glove):
            col = box.column()
            col.alert = True
            col.label(text="Changed in cs.weapon", icon="ERROR")
            col.operator("cs_agent.refit_gloves", icon="FILE_REFRESH").glove = glove.name
        state = getattr(glove, "cs_weapon", None)
        if state is not None:
            col = box.column(align=True)
            col.prop(state, "seed")
            col.prop(state, "wear")
        if gloves.finger_parts(root):
            box.label(text="Bare fingers in the agent's skin tone", icon="INFO")

    if api is None:
        layout.label(text="Install cs.weapon for glove skins", icon="INFO")
        return

    # Picker
    wm = context.window_manager.cs_agent
    if gloves.needs_sync(wm):
        gloves.schedule_sync()
    box = layout.box()
    box.label(text="Picker", icon="HAND")
    if not gloves.glove_skins(api):
        text = ("cs.weapon library: gloves without skeleton (export --rig)"
                if gloves.glove_count_without_rig(api) else "cs.weapon library has no gloves")
        box.label(text=text, icon="INFO")
        return
    box.prop(wm, "glove_search", text="", icon="VIEWZOOM")
    box.prop(wm, "glove_type", text="")
    box.template_list("CSAGENT_UL_gloves", "", wm, "glove_items", wm, "glove_index", rows=6)
    box.label(text=f"{len(wm.glove_items)} of {len(gloves.glove_skins(api))} glove skins")
    picked = gloves.selected_glove(wm)
    if picked:
        icon_id = gloves.preview_icon(picked, api)
        if icon_id:
            box.template_icon(icon_value=icon_id, scale=6.0)
        col = box.column(align=True)
        col.prop(wm, "glove_seed")
        col.prop(wm, "glove_wear")
    box.operator("cs_agent.apply_gloves", icon="CHECKMARK")


def draw_special_shader(layout, context):
    s = utils.active_agent(context).cs_agent
    layout.row(align=True).prop(s, "special_shader", expand=True)
    effect = s.special_shader
    if effect == special_shader.NONE:
        return
    if not special_shader.available(effect):
        col = layout.column()
        col.alert = True
        col.label(text="Texture missing in the agent library", icon="ERROR")
        layout.label(text="Update Library in the preferences", icon="INFO")
        return
    col = layout.column(align=True)
    if effect == special_shader.RAIN:
        col.prop(s, "rain_wetness", slider=True)
        col.prop(s, "rain_water")
        col = layout.column(align=True)
        col.prop(s, "rain_speed")
        col.prop(s, "rain_time")
        col.prop(s, "rain_animate")
    else:
        col.prop(s, "frost_amount", slider=True)
        col.prop(s, "frost_melt", slider=True)


def draw_integrations(layout, context):
    root = utils.active_agent(context)
    for kind, label, partner in (("gloves", "Gloves", ""),
                                 ("animation", "Animation", "cs.anim")):
        found = api.providers(kind, root)
        if not found and not partner:
            continue  # gloves from cs.weapon: own panel
        box = layout.box()
        box.label(text=label, icon="HAND" if kind == "gloves" else "ACTION")
        for provider in found:
            try:
                provider.draw(box, context, root)
            except Exception as exc:  # a broken partner must not break the panel
                box.label(text=f"{getattr(provider, 'label', provider)}: {exc}", icon="ERROR")
        if not found:
            box.label(text=f"Install {partner} for {label.lower()}", icon="INFO")
    hands = api.hand_bones(root)
    if hands:
        layout.label(text="Hands: " + ", ".join(hands.values()), icon="BONE_DATA")


classes = (CSAGENT_PT_library, CSAGENT_PT_placement, CSAGENT_PT_active)
