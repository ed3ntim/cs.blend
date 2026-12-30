# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Glove operators: put a cs.weapon glove skin on the active agent, fit
it again after a change in cs.weapon, back to the agent's own gloves."""

import bpy
from bpy.props import FloatProperty, IntProperty, StringProperty

from .. import utils
from . import gloves


class _GloveOp:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        root = utils.active_agent(context)
        return root is not None and root.type == "ARMATURE"


def _apply(op, context, root, skin_id, seed, wear):
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        glove, warnings = gloves.apply_gloves(context, root, skin_id, seed, wear)
    except RuntimeError as exc:
        op.report({"ERROR"}, str(exc))
        return {"CANCELLED"}
    utils.select_only(context, root)
    utils.report_warnings(op, warnings)
    if not warnings:
        op.report({"INFO"}, f"Gloves: {glove.name}")
    return {"FINISHED"}


class CSAGENT_OT_apply_gloves(_GloveOp, bpy.types.Operator):
    """Put the gloves picked in the list on the active agent (replaces the
    agent's own gloves; they follow every pose of the agent)"""
    bl_idname = "cs_agent.apply_gloves"
    bl_label = "Apply Gloves"

    skin: StringProperty(name="Gloves", description="cs.weapon skin id; empty = picked in the list",
                         options={"SKIP_SAVE"})
    seed: IntProperty(name="Pattern", default=-1, min=-1, max=1000, options={"SKIP_SAVE"},
                      description="Pattern template (paint seed); -1 = the picker's value")
    wear: FloatProperty(name="Float", default=-1.0, min=-1.0, max=1.0, precision=6, options={"SKIP_SAVE"},
                        description="Wear (float value); -1 = the picker's value")

    @classmethod
    def poll(cls, context):
        return super().poll(context) and gloves.weapon_api() is not None

    def execute(self, context):
        state = context.window_manager.cs_agent
        skin = self.skin or gloves.selected_glove(state)
        if not skin:
            self.report({"ERROR"}, "Pick gloves in the list (the cs.weapon library needs gloves "
                                   "exported with --rig)")
            return {"CANCELLED"}
        seed = self.seed if self.seed >= 0 else state.glove_seed
        wear = self.wear if self.wear >= 0 else state.glove_wear
        return _apply(self, context, utils.active_agent(context), skin, seed, wear)


class CSAGENT_OT_refit_gloves(_GloveOp, bpy.types.Operator):
    """Fit the agent's cs.weapon gloves again (after another glove model
    was chosen for them in cs.weapon). Keeps skin, pattern and float"""
    bl_idname = "cs_agent.refit_gloves"
    bl_label = "Fit Gloves Again"

    glove: StringProperty(options={"SKIP_SAVE", "HIDDEN"})

    def execute(self, context):
        root = utils.active_agent(context)
        found = gloves.custom_gloves(root)
        glove = next((g for g in found if g.name == self.glove), found[0] if found else None)
        if glove is None:
            self.report({"ERROR"}, "The agent has no gloves from cs.weapon")
            return {"CANCELLED"}
        state = getattr(glove, "cs_weapon", None)
        skin_id = glove.get("cs_weapon_skin", glove.get(utils.PROP_GLOVE, ""))
        seed = int(state.seed) if state is not None else 0
        wear = float(state.wear) if state is not None else 0.01
        return _apply(self, context, root, skin_id, seed, wear)


class CSAGENT_OT_default_gloves(_GloveOp, bpy.types.Operator):
    """Remove the cs.weapon gloves and show the agent's own gloves again"""
    bl_idname = "cs_agent.default_gloves"
    bl_label = "Default Gloves"

    @classmethod
    def poll(cls, context):
        root = utils.active_agent(context)
        return root is not None and bool(gloves.custom_gloves(root))

    def execute(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        root = utils.active_agent(context)
        gloves.remove_gloves(root)
        utils.select_only(context, root)
        return {"FINISHED"}


classes = (CSAGENT_OT_apply_gloves, CSAGENT_OT_refit_gloves, CSAGENT_OT_default_gloves)
