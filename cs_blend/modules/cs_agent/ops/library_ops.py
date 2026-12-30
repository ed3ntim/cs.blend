# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Library operators: refresh, open the user folder, clear model templates."""

import bpy

from .. import utils
from ..library import registry
from . import spawn


class CSAGENT_OT_refresh_library(bpy.types.Operator):
    """Rescan the agent library (bundled set and user folder)"""
    bl_idname = "cs_agent.refresh_library"
    bl_label = "Refresh Library"

    def execute(self, context):
        catalog = registry.refresh(context)
        msg = f"{len(catalog.agents)} agents, {len(catalog.patches)} patches"
        if catalog.report.warnings:
            self.report({"WARNING"}, f"{msg}, {len(catalog.report.warnings)} warning(s)")
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class CSAGENT_OT_open_user_folder(bpy.types.Operator):
    """Open the agent library folder in the file browser of the system"""
    bl_idname = "cs_agent.open_user_folder"
    bl_label = "Open Folder"

    @classmethod
    def poll(cls, context):
        return bool(utils.user_library_dir())

    def execute(self, context):
        bpy.ops.wm.path_open(filepath=utils.user_library_dir())
        return {"FINISHED"}


class CSAGENT_OT_clear_templates(bpy.types.Operator):
    """Forget the imported model templates, the next spawn imports the
    models again (after a new export or a changed bone orientation)"""
    bl_idname = "cs_agent.clear_templates"
    bl_label = "Reload Templates"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        count = spawn.clear_templates()
        self.report({"INFO"}, f"{count} template(s) removed")
        return {"FINISHED"}


classes = (CSAGENT_OT_refresh_library, CSAGENT_OT_open_user_folder, CSAGENT_OT_clear_templates)
